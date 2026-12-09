// Google Calendar sync (PLAN.md P6 spec, implemented for the extension).
// The API client and token source are injected so the sync logic is testable
// offline with fakes.

export const CALENDAR_SUMMARY = "MCV Deadlines";
const THIRTY_MINUTES_MS = 30 * 60 * 1000;

function pad(value) {
  return String(value).padStart(2, "0");
}

// Render an instant as Bangkok wall time with explicit +07:00 offset.
export function bangkokIso(ms) {
  const shifted = new Date(ms + 7 * 60 * 60 * 1000);
  const date = `${shifted.getUTCFullYear()}-${pad(shifted.getUTCMonth() + 1)}-${pad(shifted.getUTCDate())}`;
  const time = `${pad(shifted.getUTCHours())}:${pad(shifted.getUTCMinutes())}:${pad(shifted.getUTCSeconds())}`;
  return `${date}T${time}+07:00`;
}

export function eventBody(assignment, courses) {
  const dueMs = Date.parse(assignment.due);
  const course = courses[assignment.courseId] || assignment.courseId;
  return {
    summary: `[${course}] ${assignment.title}`,
    description: assignment.url,
    start: { dateTime: bangkokIso(dueMs - THIRTY_MINUTES_MS) },
    end: { dateTime: bangkokIso(dueMs) },
  };
}

export function planSync(snapshot, state) {
  const actions = [];
  const seen = new Set();
  for (const assignment of snapshot.assignments) {
    const key = `${assignment.courseId}:${assignment.assignmentId}`;
    seen.add(key);
    const previous = state[key];
    if (!previous) {
      actions.push({ type: "create", key, assignment });
    } else if (previous.due !== assignment.due || previous.title !== assignment.title) {
      actions.push({ type: "update", key, assignment, eventId: previous.eventId });
    } else {
      actions.push({ type: "skip", key, assignment });
    }
  }
  const orphans = Object.keys(state).filter((key) => !seen.has(key));
  return { actions, orphans };
}

export function createCalendarSync(deps) {
  const request = deps.request;
  if (!request) {
    throw new Error("createCalendarSync requires a request function");
  }
  const getToken = deps.getToken;
  const refreshToken = deps.refreshToken || (async () => getToken(false));
  const persistState = deps.persistState || null;

  async function sync({ snapshot, state = {}, calendarId = null, interactive = true }) {
    let token = await getToken(interactive);

    async function call(method, path, body) {
      let response = await request(token, method, path, body);
      if (response.status === 401) {
        token = await refreshToken();
        response = await request(token, method, path, body);
      }
      if (response.status >= 400) {
        const message = response.data?.error?.message || `HTTP ${response.status}`;
        const err = new Error(`Google Calendar ${method} ${path} failed: ${message}`);
        err.status = response.status;
        throw err;
      }
      return response.data;
    }

    let calId = calendarId;
    if (!calId) {
      const list = await call("GET", "/users/me/calendarList");
      const found = (list.items || []).find((item) => item.summary === CALENDAR_SUMMARY);
      if (!found) {
        throw new Error(
          `Calendar "${CALENDAR_SUMMARY}" not found. Create it once in Google Calendar `
          + "Settings > Add calendar > Create new calendar, then sync again.",
        );
      }
      calId = found.id;
    }

    const { actions, orphans } = planSync(snapshot, state);
    const nextState = { ...state };
    const results = { created: 0, updated: 0, skipped: 0, orphans };

    for (const action of actions) {
      if (action.type === "skip") {
        results.skipped += 1;
        continue;
      }
      const body = eventBody(action.assignment, snapshot.courses);
      let eventId = action.eventId;
      if (action.type === "update") {
        try {
          await call("PATCH", `/calendars/${calId}/events/${eventId}`, body);
          results.updated += 1;
        } catch (err) {
          if (err.status !== 404) throw err;
          eventId = null; // event deleted in Google Calendar: recreate below
        }
      }
      if (action.type === "create" || !eventId) {
        const created = await call("POST", `/calendars/${calId}/events`, body);
        eventId = created.id;
        results.created += 1;
      }
      nextState[action.key] = {
        eventId,
        due: action.assignment.due,
        title: action.assignment.title,
      };
      // Persist after each mutation so a killed worker resumes idempotently
      // instead of recreating events it already created.
      if (persistState) {
        await persistState({ ...nextState });
      }
    }

    return { state: nextState, calendarId: calId, results };
  }

  return { sync };
}
