// Popup: renders entirely from the stored state the service worker writes;
// it only sends fire-and-forget messages (fetch / sync / set interval).
import { getStored, msgOf } from "./model.js";
// eslint-disable-next-line @typescript-eslint/no-unnecessary-type-parameters -- one typed lookup helper; the assertion lives here only
function byId(id) {
    const el = document.getElementById(id);
    if (el === null)
        throw new Error(`missing element #${id}`);
    return el;
}
const fetchBtn = byId("fetch-assignments");
const syncBtn = byId("sync");
const progress = byId("fetch-progress");
const fetchStatus = byId("assignments-status");
const syncStatusEl = byId("sync-status");
const alarmStatus = byId("alarm-status");
const alarmSel = byId("alarm-interval");
const list = byId("assignments");
let stored = {};
let uiError = null;
let renderedFetchedAt = -1;
const ESCAPES = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
function esc(text) {
    return text.replace(/[&<>"']/g, (c) => ESCAPES[c] ?? c);
}
function time(ms) {
    return new Date(ms).toLocaleTimeString();
}
function renderList(snapshot) {
    renderedFetchedAt = snapshot.fetchedAt;
    list.innerHTML = snapshot.assignments.length === 0
        ? '<li class="empty">No upcoming assignments.</li>'
        : snapshot.assignments.slice(0, 30)
            .map((a) => `<li><span class="due">${esc(new Date(a.due).toLocaleString())}</span>`
            + `<span>[${esc(snapshot.courses[a.courseId] ?? a.courseId)}] ${esc(a.title)}</span></li>`)
            .join("");
}
function fetchText(state, snapshot) {
    if (state === undefined)
        return "";
    switch (state.kind) {
        case "running":
            return state.total > 0
                ? `Fetching assignments: ${String(state.done)} of ${String(state.total)} courses done…`
                : "Fetching assignments: loading courses…";
        case "error":
            return `Fetch failed: ${state.error}`;
        case "done": {
            if (snapshot === undefined)
                return "";
            const failures = snapshot.failures.length === 0 ? ""
                : ` Failed: ${snapshot.failures.map((f) => `${f.courseName} (${f.error})`).join("; ")}.`;
            return `${String(snapshot.assignments.length)} upcoming assignment(s) for ${snapshot.semester}; `
                + `${String(snapshot.unparsed)} unparsed, ${String(snapshot.skipped)} skipped.`
                + `${failures} Fetched ${time(snapshot.fetchedAt)}.`;
        }
    }
}
function syncText(status) {
    if (status === undefined)
        return "";
    switch (status.kind) {
        case "running":
            return "Syncing to Google Calendar…";
        case "error":
            return `Sync failed: ${status.error}`;
        case "done": {
            let text = `Synced ${time(status.at)}${status.auto ? " (automatic)" : ""}: `
                + `${String(status.created)} created, ${String(status.updated)} updated, ${String(status.skipped)} unchanged.`;
            if (status.orphans.length > 0) {
                const shown = status.orphans.slice(0, 5).join(", ");
                const more = status.orphans.length - Math.min(5, status.orphans.length);
                text += ` ${String(status.orphans.length)} event(s) no longer on MCV (not deleted): ${shown}${more > 0 ? ` (+${String(more)} more)` : ""}.`;
            }
            if (status.snapshotFailures > 0) {
                text += ` Snapshot had ${String(status.snapshotFailures)} failed course(s); their assignments were not synced.`;
            }
            return text;
        }
    }
}
function render() {
    const fetchState = stored.fetchState;
    const syncStatus = stored.syncStatus;
    const snapshot = stored.snapshot;
    const fetching = fetchState?.kind === "running";
    fetchBtn.disabled = fetching;
    syncBtn.disabled = fetching || syncStatus?.kind === "running" || snapshot === undefined;
    progress.hidden = !fetching;
    if (fetchState?.kind === "running" && fetchState.total > 0) {
        progress.max = fetchState.total;
        progress.value = fetchState.done;
    }
    else if (fetching) {
        progress.removeAttribute("value");
    }
    if (snapshot !== undefined && snapshot.fetchedAt !== renderedFetchedAt)
        renderList(snapshot);
    fetchStatus.textContent = uiError ?? fetchText(fetchState, snapshot);
    fetchStatus.dataset["kind"] = fetchState?.kind === "error" || uiError !== null ? "error"
        : fetchState?.kind === "done" ? "ok" : "info";
    syncStatusEl.textContent = syncText(syncStatus);
    syncStatusEl.dataset["kind"] = syncStatus?.kind === "error" ? "error"
        : syncStatus?.kind === "done" ? "ok" : "info";
    if (document.activeElement !== alarmSel)
        alarmSel.value = String(stored.intervalMin ?? 180);
    const minutes = Number(alarmSel.value);
    alarmStatus.textContent = minutes === 0
        ? "Automatic sync is off."
        : (alarmSel.selectedOptions[0]?.textContent ?? "").trim().toLowerCase()
            + `${stored.nextRunAt !== undefined ? ` · next ${time(stored.nextRunAt)}` : ""}.`;
}
async function send(message) {
    try {
        await chrome.runtime.sendMessage(message);
    }
    catch (err) {
        uiError = msgOf(err);
        render();
    }
}
fetchBtn.addEventListener("click", () => {
    uiError = null;
    void send({ type: "fetchAssignments" });
});
syncBtn.addEventListener("click", () => {
    uiError = null;
    void send({ type: "syncCalendar", interactive: true });
});
alarmSel.addEventListener("change", () => {
    void send({ type: "setInterval", minutes: Number(alarmSel.value) });
});
chrome.storage.onChanged.addListener((_changes, area) => {
    if (area !== "local")
        return;
    void getStored().then((state) => { stored = state; render(); });
});
void getStored().then((state) => { stored = state; render(); });
render();
