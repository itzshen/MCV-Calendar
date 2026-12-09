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

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (!message || message.type !== "fetchAssignments") {
    return false;
  }
  runFetch(message.semester, Boolean(message.includePast)).then(sendResponse);
  return true;
});
