import { COURSE_LIST_URL, COURSES_JSON_URL, fetchText } from "./mcv.js";

let sessionReady = false;
let fetchState = null;
let lastSnapshot = null;
let syncStatus = null;
let syncRunning = false;
let alarmInterval = null;
let nextSyncAt = null;
let renderedFetchedAt = null;

function setStatus(text) {
  document.getElementById("status").textContent = text;
}

function renderAssignmentList(snapshot) {
  const list = document.getElementById("assignments");
  list.replaceChildren();
  for (const a of snapshot.assignments.slice(0, 30)) {
    const li = document.createElement("li");
    const course = snapshot.courses[a.courseId] || a.courseId;
    li.textContent = `${new Date(a.due).toLocaleString()} — [${course}] ${a.title}`;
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
    status.textContent = "Syncing to Google Calendar…";
    return;
  }
  if (!syncStatus) {
    return;
  }
  if (syncStatus.status === "error") {
    status.textContent = `Sync failed: ${syncStatus.error}`;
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
  status.textContent = text;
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
  const running = fetchState?.status === "running";
  button.disabled = !sessionReady || running;

  if (lastSnapshot && lastSnapshot.fetchedAt !== renderedFetchedAt) {
    renderAssignmentList(lastSnapshot);
  }

  if (!fetchState) {
    return;
  }
  if (running) {
    if (fetchState.phase === "courses") {
      status.textContent = `Fetching assignments for ${fetchState.semester}: loading courses…`;
    } else if (fetchState.phase === "assignments") {
      status.textContent = `Fetching assignments for ${fetchState.semester}: `
        + `${fetchState.completedCourses ?? 0} of ${fetchState.totalCourses} courses done, `
        + `${fetchState.assignmentsFound ?? 0} assignment(s) found so far`
        + `${fetchState.failedCourses ? `, ${fetchState.failedCourses} failed` : ""}. `
        + "Safe to switch tabs or close this popup — fetching continues.";
    } else {
      status.textContent = `Fetching assignments for ${fetchState.semester}…`;
    }
    return;
  }
  if (fetchState.status === "error") {
    status.textContent = `Fetch failed: ${fetchState.error}`;
    return;
  }
  if (fetchState.status === "done" && lastSnapshot) {
    const snapshot = lastSnapshot;
    const more = snapshot.assignments.length - Math.min(30, snapshot.assignments.length);
    status.textContent = `${snapshot.assignments.length} upcoming assignment(s) for ${snapshot.semester}`
      + `${more > 0 ? ` (showing first ${snapshot.assignments.length - more})` : ""}; `
      + `${snapshot.unparsed} unparsed, ${snapshot.skipped} skipped. `
      + (snapshot.failures?.length
        ? `Failed: ${snapshot.failures.map((f) => `${f.courseName} (${f.error})`).join("; ")}. `
        : "")
      + `Fetched ${new Date(snapshot.fetchedAt).toLocaleTimeString()}.`;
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
    const list = doc.querySelector("select#all-yearsem-select");
    const options = list
      ? [...list.querySelectorAll("option")]
          .map((option) => ({
            value: option.value.trim(),
            label: option.textContent.trim() || option.value.trim(),
            selected: option.selected,
          }))
          .filter((option) => option.value)
      : [];
    if (options.length === 0) {
      setStatus("Please log in to MyCourseVille in this Chrome profile, then reopen the popup.");
      return;
    }
    for (const option of options) {
      const el = document.createElement("option");
      el.value = option.value;
      el.textContent = option.label;
      select.appendChild(el);
    }
    const stored = await chrome.storage.local.get("semester");
    const wanted = options.find((o) => o.value === stored.semester)
      || options.find((o) => o.selected)
      || options[0];
    select.value = wanted.value;
    if (stored.semester !== wanted.value) {
      await chrome.storage.local.set({ semester: wanted.value });
    }
    select.disabled = false;
    button.disabled = false;
    sessionReady = true;
    renderFetchView();
    setStatus(`Logged in — ${options.length} semester(s) found. Choose a semester and fetch.`);
  } catch (err) {
    setStatus(`Could not reach MyCourseVille: ${err.message}`);
  }
}

async function fetchCourses() {
  const semester = document.getElementById("semester").value;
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
    setStatus(`${names.length} course(s) for ${semester}:`);
  } catch (err) {
    setStatus(`Fetch failed: ${err.message}`);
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
      semester: document.getElementById("semester").value,
      includePast: false,
    });
  } catch (err) {
    document.getElementById("assignments-status").textContent = `Fetch failed: ${err.message}`;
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

document.getElementById("semester").addEventListener("change", async (event) => {
  await chrome.storage.local.set({ semester: event.target.value });
});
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
