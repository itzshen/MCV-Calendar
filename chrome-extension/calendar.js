// Google Calendar sync. Injected request/token functions keep it testable
// offline; state is persisted after every mutation so a killed worker
// resumes idempotently instead of recreating events.
import { isRecord } from "./model.js";
const CALENDAR_SUMMARY = "MCV Deadlines";
const THIRTY_MINUTES_MS = 30 * 60_000;
/** Bangkok wall time with explicit +07:00 offset (no DST, fixed offset). */
export function bangkokIso(ms) {
    return `${new Date(ms + 7 * 3_600_000).toISOString().slice(0, 19)}+07:00`;
}
export function eventBody(assignment, courses) {
    const dueMs = Date.parse(assignment.due);
    return {
        summary: `[${courses[assignment.courseId] ?? assignment.courseId}] ${assignment.title}`,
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
        if (previous === undefined) {
            actions.push({ kind: "create", key, assignment });
        }
        else if (previous.due !== assignment.due || previous.title !== assignment.title) {
            actions.push({ kind: "update", key, assignment, eventId: previous.eventId });
        }
        else {
            actions.push({ kind: "skip", key });
        }
    }
    return { actions, orphans: Object.keys(state).filter((key) => !seen.has(key)) };
}
class HttpError extends Error {
    status;
    constructor(status, message) {
        super(message);
        this.status = status;
    }
}
function errorText(data, status) {
    if (isRecord(data) && isRecord(data["error"]) && typeof data["error"]["message"] === "string") {
        return data["error"]["message"];
    }
    return `HTTP ${String(status)}`;
}
export async function syncCalendar(deps, snapshot, state, calendarId, interactive) {
    let token = await deps.getToken(interactive);
    async function call(method, path, body) {
        let response = await deps.request(token, method, path, body);
        if (response.status === 401) {
            token = await deps.refreshToken();
            response = await deps.request(token, method, path, body);
        }
        if (response.status >= 400) {
            throw new HttpError(response.status, `Google Calendar ${method} ${path} failed: ${errorText(response.data, response.status)}`);
        }
        return response.data;
    }
    let calId = calendarId;
    if (calId === undefined) {
        const list = await call("GET", "/users/me/calendarList");
        const items = isRecord(list) && Array.isArray(list["items"]) ? list["items"] : [];
        const found = items.find((item) => isRecord(item) && item["summary"] === CALENDAR_SUMMARY);
        const id = isRecord(found) ? found["id"] : undefined;
        if (typeof id !== "string") {
            throw new Error(`Calendar "${CALENDAR_SUMMARY}" not found. Create it once in Google Calendar `
                + "Settings > Add calendar > Create new calendar, then sync again.");
        }
        calId = id;
    }
    const { actions, orphans } = planSync(snapshot, state);
    const next = { ...state };
    const results = { created: 0, updated: 0, skipped: 0, orphans };
    for (const action of actions) {
        if (action.kind === "skip") {
            results.skipped += 1;
            continue;
        }
        const body = eventBody(action.assignment, snapshot.courses);
        let eventId = action.kind === "update" ? action.eventId : undefined;
        if (eventId !== undefined) {
            try {
                await call("PATCH", `/calendars/${calId}/events/${eventId}`, body);
                results.updated += 1;
            }
            catch (err) {
                if (!(err instanceof HttpError) || err.status !== 404)
                    throw err;
                eventId = undefined; // deleted in Google Calendar: recreate below
            }
        }
        if (eventId === undefined) {
            const created = await call("POST", `/calendars/${calId}/events`, body);
            const id = isRecord(created) ? created["id"] : undefined;
            if (typeof id !== "string")
                throw new Error("Google Calendar create returned no event id");
            eventId = id;
            results.created += 1;
        }
        next[action.key] = { eventId, due: action.assignment.due, title: action.assignment.title };
        await deps.persist({ ...next });
    }
    return { state: next, calendarId: calId, results };
}
