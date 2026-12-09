import { COURSE_LIST_URL, COURSES_JSON_URL, fetchText } from "./mcv.js";
import { currentSemesterFromDocument, latestSemester, semestersFromDocument } from "./parse.js";

let sessionReady = false;
let fetchState = null;
let lastSnapshot = null;
let syncStatus = null;
let syncRunning = false;
let alarmInterval = null;
let nextSyncAt = null;
let latestSemesterValue = null;
let renderedFetchedAt = null;

function showStatus(el, text, kind = "info") {
  el.textContent = text;
  el.dataset.kind = kind;
}

function setStatus(text, kind = "info") {
  showStatus(document.getElementById("status"), text, kind);
}

function renderAssignmentList(snapshot) {
  const list = document.getElementById("assignments");
  list.replaceChildren();
  if (snapshot.assignments.length === 0) {
    const li = document.createElement("li");
    li.className = "empty";
    li.textContent = "No upcoming assignments.";
    list.appendChild(li);
  }
  for (const a of snapshot.assignments.slice(0, 30)) {
    const li = document.createElement("li");
    const course = snapshot.courses[a.courseId] || a.courseId;
    const due = document.createElement("span");
    due.className = "due";
    due.textContent = new Date(a.due).toLocaleString();
    li.appendChild(due);
    const title = document.createElement("span");
    title.textContent = `[${course}] ${a.title}`;
    li.appendChild(title);
    list.appendChild(li);
  }
  renderedFetchedAt = snapshot.fetchedAt;
}

// The popup closes on focus loss, so fetch progress/result come from storage
// (written by the service worker), never from awaiting the fetch here.
function renderSyncView() {
  const button = document.getElementById("sync");
  const status = document.getElementById("sync-status");
  const running = fetchState?.status === "running";
  button.disabled = !sessionReady || running || syncRunning || !lastSnapshot;
  if (syncRunning) {
    showStatus(status, "Syncing to Google Calendar…");
    return;
  }
  if (!syncStatus) {
    return;
  }
  if (syncStatus.status === "error") {
    showStatus(status, `Sync failed: ${syncStatus.error}`, "error");
    return;
  }
  if (syncStatus.status !== "done") {
    return;
  }
  let text = `Synced ${new Date(syncStatus.at).toLocaleTimeString()}${syncStatus.source === "alarm" ? " (automatic)" : ""}: `
    + `${syncStatus.created} created, ${syncStatus.updated} updated, ${syncStatus.skipped} unchanged.`;
  if (syncStatus.orphans?.length) {
    const shown = syncStatus.orphans.slice(0, 5).join(", ");
    const more = syncStatus.orphans.length - Math.min(5, syncStatus.orphans.length);
    text += ` ${syncStatus.orphans.length} event(s) no longer on MCV (not deleted): ${shown}`
      + `${more > 0 ? ` (+${more} more)` : ""}.`;
  }
  if (syncStatus.snapshotFailures) {
    text += ` Snapshot had ${syncStatus.snapshotFailures} failed course(s); their assignments were not synced.`;
  }
  showStatus(status, text, "ok");
}

function renderAlarmView() {
  const select = document.getElementById("alarm-interval");
  const status = document.getElementById("alarm-status");
  if (document.activeElement !== select && alarmInterval != null) {
    select.value = String(alarmInterval);
  }
  const minutes = Number(select.value);
  if (!minutes) {
    status.textContent = "Automatic sync is off.";
    return;
  }
  const label = select.options[select.selectedIndex]?.textContent || "";
  status.textContent = `${label.toLowerCase()}`
    + (nextSyncAt ? ` · next ${new Date(nextSyncAt).toLocaleTimeString()}` : "")
    + ".";
}

function renderFetchView() {
  const button = document.getElementById("fetch-assignments");
  const status = document.getElementById("assignments-status");
  const progress = document.getElementById("fetch-progress");
  const running = fetchState?.status === "running";
  button.disabled = !sessionReady || running;

  if (lastSnapshot && lastSnapshot.fetchedAt !== renderedFetchedAt) {
    renderAssignmentList(lastSnapshot);
  }

  progress.hidden = !running;
  if (running && fetchState.totalCourses > 0) {
    progress.max = fetchState.totalCourses;
    progress.value = fetchState.completedCourses ?? 0;
  } else if (running) {
    progress.removeAttribute("value"); // indeterminate while courses load
  }

  if (!fetchState) {
    return;
  }
  if (running) {
    if (fetchState.phase === "courses") {
      showStatus(status, `Fetching assignments for ${fetchState.semester}: loading courses…`);
    } else if (fetchState.phase === "assignments") {
      showStatus(status, `Fetching assignments for ${fetchState.semester}: `
        + `${fetchState.completedCourses ?? 0} of ${fetchState.totalCourses} courses done, `
        + `${fetchState.assignmentsFound ?? 0} assignment(s) found so far`
        + `${fetchState.failedCourses ? `, ${fetchState.failedCourses} failed` : ""}. `
        + "Safe to switch tabs or close this popup — fetching continues.");
    } else {
      showStatus(status, `Fetching assignments for ${fetchState.semester}…`);
    }
    return;
  }
  if (fetchState.status === "error") {
    showStatus(status, `Fetch failed: ${fetchState.error}`, "error");
    return;
  }
  if (fetchState.status === "done" && lastSnapshot) {
    const snapshot = lastSnapshot;
    const more = snapshot.assignments.length - Math.min(30, snapshot.assignments.length);
    showStatus(status, `${snapshot.assignments.length} upcoming assignment(s) for ${snapshot.semester}`
      + `${more > 0 ? ` (showing first ${snapshot.assignments.length - more})` : ""}; `
      + `${snapshot.unparsed} unparsed, ${snapshot.skipped} skipped. `
      + (snapshot.failures?.length
        ? `Failed: ${snapshot.failures.map((f) => `${f.courseName} (${f.error})`).join("; ")}. `
        : "")
      + `Fetched ${new Date(snapshot.fetchedAt).toLocaleTimeString()}.`,
    snapshot.failures?.length ? "error" : "ok");
  }
  renderSyncView();
  renderAlarmView();
}

async function loadFetchView() {
  const stored = await chrome.storage.local.get(
    ["fetchState", "lastSnapshot", "syncStatus", "syncIntervalMinutes", "nextSyncAt"],
  );
  fetchState = stored.fetchState ?? null;
  lastSnapshot = stored.lastSnapshot ?? null;
  syncStatus = stored.syncStatus ?? null;
  alarmInterval = stored.syncIntervalMinutes ?? 180;
  nextSyncAt = stored.nextSyncAt ?? null;
  renderFetchView();
}

chrome.storage.onChanged.addListener((changes, area) => {
  if (area !== "local") return;
  if (changes.fetchState) fetchState = changes.fetchState.newValue ?? null;
  if (changes.lastSnapshot) lastSnapshot = changes.lastSnapshot.newValue ?? null;
  if (changes.syncStatus) {
    syncStatus = changes.syncStatus.newValue ?? null;
    syncRunning = false;
  }
  if (changes.syncIntervalMinutes) alarmInterval = changes.syncIntervalMinutes.newValue ?? 0;
  if (changes.nextSyncAt) nextSyncAt = changes.nextSyncAt.newValue ?? null;
  if (
    changes.fetchState || changes.lastSnapshot || changes.syncStatus
    || changes.syncIntervalMinutes || changes.nextSyncAt
  ) renderFetchView();
});

async function loadSemesters() {
  const select = document.getElementById("semester");
  const button = document.getElementById("fetch");
  try {
    const html = await fetchText(COURSE_LIST_URL);
    const doc = new DOMParser().parseFromString(html, "text/html");
    const options = semestersFromDocument(doc);
    if (options.length === 0) {
      setStatus("Please log in to MyCourseVille in this Chrome profile, then reopen the popup.", "error");
      return;
    }
    for (const option of options) {
      const el = document.createElement("option");
      el.value = option.value;
      el.textContent = option.label;
      select.appendChild(el);
    }
    // Always the latest (MCV-current) semester; the dropdown is display-only.
    latestSemesterValue = latestSemester(options, currentSemesterFromDocument(doc));
    select.value = latestSemesterValue;
    button.disabled = false;
    sessionReady = true;
    renderFetchView();
    setStatus(
      `Logged in — ${options.length} semester(s) found. `
      + `Fetching always uses the latest semester (${latestSemesterValue}).`,
      "ok",
    );
  } catch (err) {
    setStatus(`Could not reach MyCourseVille: ${err.message}`, "error");
  }
}

async function fetchCourses() {
  const semester = latestSemesterValue || document.getElementById("semester").value;
  const list = document.getElementById("courses");
  list.replaceChildren();
  setStatus(`Fetching courses for ${semester}…`);
  try {
    const text = await fetchText(COURSES_JSON_URL, {
      method: "POST",
      body: new URLSearchParams({ yearsem: semester, role: "all", type: "course" }),
    });
    let payload;
    try {
      payload = JSON.parse(text);
    } catch {
      throw new Error("course list response was not JSON (session may have expired)");
    }
    if (!payload || !Array.isArray(payload.data)) {
      throw new Error("course list response had no 'data' list");
    }
    const names = [];
    for (const item of payload.data) {
      if (!item || typeof item !== "object") continue;
      const courseId = String(item.cv_cid ?? "").trim();
      const title = String(item.title ?? "").trim();
      if (courseId && title) names.push(title);
    }
    for (const name of names) {
      const li = document.createElement("li");
      li.textContent = name;
      list.appendChild(li);
    }
    setStatus(`${names.length} course(s) for ${semester}:`, "ok");
  } catch (err) {
    setStatus(`Fetch failed: ${err.message}`, "error");
  }
}

async function fetchAssignments() {
  if (fetchState?.status === "running") return;
  try {
    // Awaited only for immediate delivery errors (e.g. worker unreachable);
    // completion reaches the UI through storage, so closing the popup
    // mid-fetch loses nothing.
    await chrome.runtime.sendMessage({
      type: "fetchAssignments",
      includePast: false,
    });
  } catch (err) {
    showStatus(document.getElementById("assignments-status"), `Fetch failed: ${err.message}`, "error");
  }
}

async function syncCalendar() {
  if (syncRunning || !lastSnapshot) return;
  syncRunning = true;
  renderSyncView();
  try {
    const response = await chrome.runtime.sendMessage({ type: "syncCalendar", interactive: true });
    if (response?.syncStatus) syncStatus = response.syncStatus;
    if (response && !response.ok && response.error) {
      syncStatus = { status: "error", at: Date.now(), error: response.error };
    }
  } catch (err) {
    syncStatus = { status: "error", at: Date.now(), error: err.message };
  } finally {
    syncRunning = false;
    renderSyncView();
  }
}

document.getElementById("fetch").addEventListener("click", fetchCourses);
document.getElementById("fetch-assignments").addEventListener("click", fetchAssignments);
document.getElementById("sync").addEventListener("click", syncCalendar);
document.getElementById("alarm-interval").addEventListener("change", async (event) => {
  const minutes = Number(event.target.value);
  alarmInterval = minutes;
  try {
    const response = await chrome.runtime.sendMessage({ type: "setAlarmInterval", minutes });
    nextSyncAt = response?.nextSyncAt ?? null;
  } catch {
    nextSyncAt = null;
  }
  renderAlarmView();
});
loadFetchView();
loadSemesters();
