import { createCalendarSync } from "./calendar.js";
import { createFetcher } from "./fetch.js";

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

async function runSync(interactive) {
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
    });
    const outcome = await syncer.sync({
      snapshot: stored.lastSnapshot,
      state: stored.syncState ?? {},
      calendarId: stored.calendarId ?? null,
      interactive,
    });
    const syncStatus = {
      status: "done",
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
    const syncStatus = { status: "error", at: Date.now(), error: err.message };
    await chrome.storage.local.set({ syncStatus });
    return { ok: false, error: err.message };
  }
}

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (!message) {
    return false;
  }
  if (message.type === "fetchAssignments") {
    runFetch(message.semester, Boolean(message.includePast)).then(sendResponse);
    return true;
  }
  if (message.type === "syncCalendar") {
    runSync(Boolean(message.interactive)).then(sendResponse);
    return true;
  }
  return false;
});
