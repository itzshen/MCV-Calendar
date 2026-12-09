import { countDueWithin } from "./badge.js";
import { createCalendarSync } from "./calendar.js";
import { createFetcher } from "./fetch.js";
import { anchoredNext, isDue, RETRY_DELAY_MS } from "./schedule.js";

const ALARM_NAME = "mcv-sync";
const DEFAULT_INTERVAL_MINUTES = 180;

let creatingOffscreen = null;

async function ensureOffscreen() {
  if (await chrome.offscreen.hasDocument()) {
    return;
  }
  creatingOffscreen ??= chrome.offscreen.createDocument({
    url: "offscreen.html",
    reasons: ["DOM_PARSER"],
    justification: "Parse MyCourseVille HTML pages; service workers have no DOMParser.",
  });
  await creatingOffscreen;
}

async function parsePage(html) {
  await ensureOffscreen();
  return chrome.runtime.sendMessage({ type: "parsePage", html });
}

// Progress and the final snapshot live in storage, not in the popup: the
// popup closes on focus loss, but the service worker and storage do not.
async function runFetch(semester, includePast) {
  let lastProgress = null;
  const fetcher = createFetcher({
    parsePage,
    onProgress: (progress) => {
      lastProgress = progress;
      return chrome.storage.local.set({
        fetchState: {
          status: "running",
          semester,
          includePast,
          ...progress,
          updatedAt: Date.now(),
        },
      });
    },
  });
  await chrome.storage.local.set({
    fetchState: { status: "running", semester, includePast, phase: "starting", updatedAt: Date.now() },
  });
  try {
    const snapshot = await fetcher.fetchSnapshot({ semester, includePast });
    await chrome.storage.local.set({
      lastSnapshot: { ...snapshot, semester, fetchedAt: Date.now() },
      fetchState: {
        status: "done",
        semester,
        includePast,
        phase: "done",
        completedCourses: lastProgress?.totalCourses ?? 0,
        totalCourses: lastProgress?.totalCourses ?? 0,
        assignmentsFound: snapshot.assignments.length,
        failedCourses: snapshot.failures?.length ?? 0,
        updatedAt: Date.now(),
      },
    });
    return { ok: true, snapshot };
  } catch (err) {
    await chrome.storage.local.set({
      fetchState: {
        status: "error",
        semester,
        includePast,
        ...lastProgress,
        error: err.message,
        updatedAt: Date.now(),
      },
    });
    return { ok: false, error: err.message };
  }
}

async function getAuthToken(interactive, forceRefresh = false) {
  if (forceRefresh) {
    try {
      const cached = await chrome.identity.getAuthToken({ interactive: false });
      const token = typeof cached === "string" ? cached : cached?.token;
      if (token) {
        await chrome.identity.removeCachedAuthToken({ token });
      }
    } catch {
      // No cached token to drop; the fresh request below decides the outcome.
    }
  }
  let result;
  try {
    result = await chrome.identity.getAuthToken({ interactive });
  } catch (err) {
    throw new Error(`Google sign-in failed: ${err.message}`);
  }
  const token = typeof result === "string" ? result : result?.token;
  if (!token) {
    throw new Error("Google sign-in was cancelled or returned no token.");
  }
  return token;
}

async function calendarRequest(token, method, path, body) {
  const response = await fetch(`https://www.googleapis.com/calendar/v3${path}`, {
    method,
    headers: {
      Authorization: `Bearer ${token}`,
      ...(body ? { "Content-Type": "application/json" } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = response.status === 204 ? null : await response.json().catch(() => null);
  return { status: response.status, data };
}

async function runSync(interactive, source = "manual") {
  try {
    const clientId = chrome.runtime.getManifest().oauth2?.client_id || "";
    if (!clientId || clientId.startsWith("REPLACE_WITH")) {
      throw new Error(
        "Set oauth2.client_id in manifest.json to your Google OAuth client ID, then reload the extension.",
      );
    }
    const stored = await chrome.storage.local.get(["lastSnapshot", "syncState", "calendarId"]);
    if (!stored.lastSnapshot) {
      throw new Error("No fetched snapshot to sync. Run Fetch assignments first.");
    }
    const syncer = createCalendarSync({
      request: calendarRequest,
      getToken: (wantInteractive) => getAuthToken(wantInteractive),
      refreshToken: () => getAuthToken(false, true),
      persistState: (state) => chrome.storage.local.set({ syncState: state }),
    });
    const outcome = await syncer.sync({
      snapshot: stored.lastSnapshot,
      state: stored.syncState ?? {},
      calendarId: stored.calendarId ?? null,
      interactive,
    });
    const syncStatus = {
      status: "done",
      source,
      at: Date.now(),
      ...outcome.results,
      snapshotFailures: stored.lastSnapshot.failures?.length ?? 0,
    };
    await chrome.storage.local.set({
      syncState: outcome.state,
      calendarId: outcome.calendarId,
      syncStatus,
    });
    return { ok: true, syncStatus };
  } catch (err) {
    const syncStatus = { status: "error", source, at: Date.now(), error: err.message };
    await chrome.storage.local.set({ syncStatus });
    return { ok: false, error: err.message };
  }
}

async function updateBadge() {
  const stored = await chrome.storage.local.get("lastSnapshot");
  const count = countDueWithin(stored.lastSnapshot, Date.now());
  await chrome.action.setBadgeText({ text: count > 0 ? String(count > 99 ? "99+" : count) : "" });
  await chrome.action.setBadgeBackgroundColor({ color: "#d93025" });
}

async function readSchedule() {
  const stored = await chrome.storage.local.get(["syncIntervalMinutes", "nextSyncAt", "retryAt"]);
  return {
    interval: stored.syncIntervalMinutes ?? DEFAULT_INTERVAL_MINUTES,
    nextSyncAt: stored.nextSyncAt ?? null,
    retryAt: stored.retryAt ?? null,
  };
}

async function armAlarm() {
  const { interval, nextSyncAt, retryAt } = await readSchedule();
  if (!interval) {
    await chrome.alarms.clear(ALARM_NAME);
    return;
  }
  let next = nextSyncAt;
  if (!next) {
    next = Date.now() + interval * 60 * 1000;
    await chrome.storage.local.set({ nextSyncAt: next });
  }
  const candidates = [next, retryAt].filter((value) => value != null);
  await chrome.alarms.clear(ALARM_NAME);
  await chrome.alarms.create(ALARM_NAME, { when: Math.min(...candidates) });
}

async function executePipeline() {
  const stored = await chrome.storage.local.get("semester");
  if (!stored.semester) {
    const error = "No semester selected yet. Open the popup once to choose one.";
    await chrome.storage.local.set({
      syncStatus: { status: "error", source: "alarm", at: Date.now(), error },
    });
    return { success: false, retryable: false };
  }
  const fetched = await runFetch(stored.semester, false);
  if (!fetched.ok) {
    return { success: false, retryable: true };
  }
  const synced = await runSync(false, "alarm");
  return { success: synced.ok, retryable: true };
}

let autoSyncRunning = false;

async function runAutoSync(reason) {
  if (autoSyncRunning) {
    return;
  }
  autoSyncRunning = true;
  try {
    const schedule = await readSchedule();
    if (!schedule.interval) {
      return;
    }
    const now = Date.now();
    const patch = {};
    if (reason === "retry") {
      patch.retryAt = null;
    } else if (schedule.nextSyncAt) {
      // Consume the due slot up front; the cadence stays anchored.
      patch.nextSyncAt = anchoredNext(schedule.nextSyncAt, schedule.interval, now);
    }
    if (Object.keys(patch).length > 0) {
      await chrome.storage.local.set(patch);
    }
    const outcome = await executePipeline();
    if (!outcome.success && outcome.retryable && reason !== "retry") {
      const retryAt = Date.now() + RETRY_DELAY_MS;
      const latest = await readSchedule();
      if (!latest.nextSyncAt || retryAt < latest.nextSyncAt) {
        await chrome.storage.local.set({ retryAt });
      }
    }
    await updateBadge();
  } finally {
    autoSyncRunning = false;
    await armAlarm();
  }
}

async function setAlarmInterval(minutes) {
  if (!minutes) {
    await chrome.alarms.clear(ALARM_NAME);
    await chrome.storage.local.set({ syncIntervalMinutes: 0, nextSyncAt: null, retryAt: null });
    return { ok: true, nextSyncAt: null };
  }
  const nextSyncAt = Date.now() + minutes * 60 * 1000;
  await chrome.storage.local.set({ syncIntervalMinutes: minutes, nextSyncAt, retryAt: null });
  await armAlarm();
  return { ok: true, nextSyncAt };
}

chrome.runtime.onInstalled.addListener(async () => {
  const stored = await chrome.storage.local.get("syncIntervalMinutes");
  if (stored.syncIntervalMinutes === undefined) {
    await chrome.storage.local.set({ syncIntervalMinutes: DEFAULT_INTERVAL_MINUTES });
  }
  await armAlarm();
  await updateBadge();
});

chrome.runtime.onStartup.addListener(async () => {
  const { interval, nextSyncAt, retryAt } = await readSchedule();
  if (!interval) {
    await chrome.alarms.clear(ALARM_NAME);
    return;
  }
  const now = Date.now();
  if (isDue(retryAt, now) && !isDue(nextSyncAt, now)) {
    await runAutoSync("retry");
  } else if (isDue(nextSyncAt, now)) {
    // Missed while Chrome was closed: catch up immediately on open.
    await runAutoSync("alarm");
  } else {
    await armAlarm();
  }
  await updateBadge();
});

chrome.alarms.onAlarm.addListener(async (alarm) => {
  if (alarm.name !== ALARM_NAME) {
    return;
  }
  const { retryAt, nextSyncAt } = await readSchedule();
  const now = Date.now();
  const reason = isDue(retryAt, now) && !isDue(nextSyncAt, now) ? "retry" : "alarm";
  await runAutoSync(reason);
});

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (!message) {
    return false;
  }
  if (message.type === "fetchAssignments") {
    runFetch(message.semester, Boolean(message.includePast)).then(async (result) => {
      await updateBadge();
      sendResponse(result);
    });
    return true;
  }
  if (message.type === "syncCalendar") {
    runSync(Boolean(message.interactive)).then(sendResponse);
    return true;
  }
  if (message.type === "setAlarmInterval") {
    setAlarmInterval(Number(message.minutes)).then(sendResponse);
    return true;
  }
  return false;
});
