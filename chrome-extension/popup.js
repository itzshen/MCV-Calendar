// Popup: renders from the single StoredState object in chrome.storage.local
// and sends fire-and-forget messages (fetch / sync / set interval).
import { planSync } from "./calendar.js";
import { msgOf } from "./model.js";

const DEFAULT_VISIBLE = 25;
const BADGE_WINDOW_MS = 48 * 3_600_000;
const DAY_MS = 24 * 3_600_000;

const ESCAPES = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };

const ICON_REFRESH = '<svg width="13" height="13" viewBox="0 0 16 16" fill="none" aria-hidden="true">'
    + '<path d="M13.5 8a5.5 5.5 0 1 1-1.4-3.65M13.5 2.5v2.75h-2.75" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>';
const ICON_SPINNER = '<svg class="spin" width="13" height="13" viewBox="0 0 16 16" fill="none" aria-hidden="true">'
    + '<circle cx="8" cy="8" r="5.5" stroke="currentColor" stroke-opacity="0.3" stroke-width="1.8"/>'
    + '<path d="M13.5 8A5.5 5.5 0 0 0 8 2.5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>';
const ICON_CAL = '<svg width="13" height="13" viewBox="0 0 16 16" fill="none" aria-hidden="true">'
    + '<rect x="2" y="3" width="12" height="11" rx="2" stroke="currentColor" stroke-width="1.5"/>'
    + '<path d="M5 1.5V4M11 1.5V4M2 6.5H14" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg>';

const DUE_FORMATTER = new Intl.DateTimeFormat("en-US", {
    weekday: "short",
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
    timeZone: "Asia/Bangkok",
});

export function esc(text) {
    return text.replace(/[&<>"']/g, (c) => ESCAPES[c] ?? c);
}

export function safeHref(url) {
    if (typeof url !== "string" || url === "")
        return null;
    try {
        const parsed = new URL(url);
        return parsed.protocol === "https:" || parsed.protocol === "http:" ? parsed.toString() : null;
    }
    catch {
        return null;
    }
}

export function urgencyOf(dueMs, nowMs) {
    const diff = dueMs - nowMs;
    if (diff < 0)
        return "past";
    if (diff <= DAY_MS)
        return "soon";
    if (diff <= BADGE_WINDOW_MS)
        return "upcoming";
    return "later";
}

export function formatRelativeDue(dueMs, nowMs) {
    const diff = dueMs - nowMs;
    if (diff < 0)
        return "Past due";
    if (diff < 60_000)
        return "Due now";
    if (diff < 3_600_000)
        return `In ${String(Math.floor(diff / 60_000))}m`;
    if (diff < DAY_MS)
        return `In ${String(Math.floor(diff / 3_600_000))}h`;
    if (diff < BADGE_WINDOW_MS) {
        const hours = Math.floor((diff % DAY_MS) / 3_600_000);
        return hours > 0 ? `In 1d ${String(hours)}h` : "In 1d";
    }
    return `In ${String(Math.floor(diff / DAY_MS))}d`;
}

export function formatDueDate(dueMs) {
    return DUE_FORMATTER.format(new Date(dueMs));
}

function formatClock(ms) {
    return new Date(ms).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
}

export function summarizeFetch(state, snapshot, uiError) {
    if (uiError !== null)
        return { text: uiError, kind: "error" };
    if (state === undefined)
        return { text: "", kind: "info" };
    switch (state.kind) {
        case "running":
            return {
                text: state.total > 0
                    ? `Fetching ${String(state.done)} of ${String(state.total)} courses…`
                    : "Loading course list…",
                kind: "info",
            };
        case "error":
            return { text: `Fetch failed: ${state.error}`, kind: "error" };
        case "done": {
            if (snapshot === undefined)
                return { text: "", kind: "info" };
            const parts = [`Fetched ${formatClock(snapshot.fetchedAt)}`, `${String(snapshot.assignments.length)} upcoming`];
            if (snapshot.skipped > 0)
                parts.push(`${String(snapshot.skipped)} skipped`);
            if (snapshot.unparsed > 0)
                parts.push(`${String(snapshot.unparsed)} unreadable date(s)`);
            let text = parts.join(" · ");
            if (snapshot.failures.length > 0) {
                text += `\nFailed: ${snapshot.failures.map((f) => `${f.courseName} (${f.error})`).join("; ")}.`;
            }
            const kind = snapshot.failures.length > 0 || snapshot.unparsed > 0 ? "warn" : "ok";
            return { text, kind };
        }
    }
}

export function summarizeSync(syncStatus, snapshot, planCounts, hasSyncedBefore) {
    if (syncStatus?.kind === "running")
        return { text: "Syncing to Google Calendar…", kind: "info" };
    if (syncStatus?.kind === "error")
        return { text: `Sync failed: ${syncStatus.error}`, kind: "error" };
    if (snapshot === undefined)
        return { text: "Fetch assignments first to sync to Google Calendar.", kind: "info" };

    const pending = planCounts.create + planCounts.update;
    if (syncStatus?.kind === "done" && syncStatus.at >= snapshot.fetchedAt && pending === 0) {
        let text = `Synced ${formatClock(syncStatus.at)}${syncStatus.auto ? " (auto)" : ""} · `
            + `${String(syncStatus.created)} created, ${String(syncStatus.updated)} updated, ${String(syncStatus.skipped)} unchanged.`;
        if (syncStatus.snapshotFailures > 0) {
            text += ` (${String(syncStatus.snapshotFailures)} failed course(s) omitted.)`;
        }
        return { text, kind: syncStatus.snapshotFailures > 0 ? "warn" : "ok" };
    }
    if (pending > 0) {
        const changes = [];
        if (planCounts.create > 0)
            changes.push(`${String(planCounts.create)} new`);
        if (planCounts.update > 0)
            changes.push(`${String(planCounts.update)} updated`);
        const suffix = planCounts.skip > 0 ? ` (${String(planCounts.skip)} already synced)` : "";
        return { text: `Ready to sync: ${changes.join(", ")}${suffix}.`, kind: "info" };
    }
    if (hasSyncedBefore)
        return { text: `All ${String(snapshot.assignments.length)} assignment(s) up to date.`, kind: "ok" };
    return { text: "No upcoming assignments to sync.", kind: "info" };
}

function renderAssignmentHtml(assignment, courseName, syncKind, showSyncTag, nowMs) {
    const dueMs = Date.parse(assignment.due);
    const urgency = urgencyOf(dueMs, nowMs);
    const rel = formatRelativeDue(dueMs, nowMs);
    const exact = formatDueDate(dueMs);
    const href = safeHref(assignment.url);
    const titleHtml = href === null
        ? `<span class="item-title">${esc(assignment.title)}</span>`
        : `<a class="item-title" href="${esc(href)}" target="_blank" rel="noopener noreferrer">${esc(assignment.title)}</a>`;
    const syncLabel = syncKind === "skip" ? "Synced"
        : syncKind === "update" ? "Updated" : "New";
    const syncTagHtml = showSyncTag
        ? `<span class="sync-tag" data-sync="${syncKind}">${syncLabel}</span>`
        : "";
    return `<li class="assignment-item" data-urgency="${urgency}">`
        + `<div class="item-meta"><span class="course-name" title="${esc(courseName)}">${esc(courseName)}</span>${syncTagHtml}</div>`
        + titleHtml
        + `<div class="item-due"><span>${esc(exact)}</span><span class="due-rel" data-urgency="${urgency}">${esc(rel)}</span></div>`
        + `</li>`;
}

export function mountPopup(doc, chromeApi, nowFn = () => Date.now()) {
    function byId(id) {
        const el = doc.getElementById(id);
        if (el === null)
            throw new Error(`missing element #${id}`);
        return el;
    }

    const fetchBtn = byId("fetch-assignments");
    const syncBtn = byId("sync");
    const semesterBadge = byId("semester-badge");
    const urgentBadge = byId("urgent-badge");
    const assignmentsCount = byId("assignments-count");
    const courseFilterEl = byId("course-filter");
    const progress = byId("fetch-progress");
    const fetchStatus = byId("assignments-status");
    const list = byId("assignments");
    const showMoreBtn = byId("show-more");
    const syncStatusEl = byId("sync-status");
    const orphansDetails = byId("orphans-details");
    const orphansSummary = byId("orphans-summary");
    const orphansList = byId("orphans-list");
    const alarmStatus = byId("alarm-status");
    const alarmSel = byId("alarm-interval");

    let stored = {};
    let uiError = null;
    let courseFilter = "";
    let showAll = false;
    let lastListKey = "";
    let lastFilterKey = "";

    function syncFilterOptions(snapshot) {
        const filterKey = snapshot === undefined ? "none" : `${String(snapshot.fetchedAt)}|${String(snapshot.assignments.length)}`;
        if (filterKey === lastFilterKey)
            return;
        lastFilterKey = filterKey;
        if (snapshot === undefined || snapshot.assignments.length === 0) {
            courseFilter = "";
            courseFilterEl.hidden = true;
            courseFilterEl.innerHTML = "";
            return;
        }
        const counts = new Map();
        for (const a of snapshot.assignments) {
            counts.set(a.courseId, (counts.get(a.courseId) ?? 0) + 1);
        }
        if (counts.size < 2) {
            courseFilter = "";
            courseFilterEl.hidden = true;
            courseFilterEl.innerHTML = "";
            return;
        }
        if (courseFilter !== "" && !counts.has(courseFilter))
            courseFilter = "";
        const entries = [...counts.entries()].sort((a, b) => {
            const nameA = snapshot.courses[a[0]] ?? a[0];
            const nameB = snapshot.courses[b[0]] ?? b[0];
            return nameA.localeCompare(nameB);
        });
        courseFilterEl.hidden = false;
        courseFilterEl.innerHTML = `<option value="">All courses (${String(snapshot.assignments.length)})</option>`
            + entries.map(([id, n]) => {
                const label = `${snapshot.courses[id] ?? id} (${String(n)})`;
                return `<option value="${esc(id)}">${esc(label)}</option>`;
            }).join("");
        courseFilterEl.value = courseFilter;
    }

    function renderList(snapshot, actionMap, hasSyncedBefore, nowMs) {
        if (snapshot === undefined) {
            list.innerHTML = '<li class="empty-state"><strong>No assignments fetched yet</strong>'
                + '<p>Log in to MyCourseVille in Chrome, then click Fetch assignments.</p></li>';
            showMoreBtn.hidden = true;
            return;
        }
        const filtered = courseFilter === ""
            ? snapshot.assignments
            : snapshot.assignments.filter((a) => a.courseId === courseFilter);
        if (filtered.length === 0) {
            list.innerHTML = `<li class="empty-state"><strong>No upcoming deadlines</strong>`
                + `<p>${courseFilter === "" ? `You're all caught up for ${esc(snapshot.semester)}.` : "No upcoming assignments for this course."}</p></li>`;
            showMoreBtn.hidden = true;
            return;
        }
        const visible = showAll ? filtered : filtered.slice(0, DEFAULT_VISIBLE);
        list.innerHTML = visible.map((a) => {
            const key = `${a.courseId}:${a.assignmentId}`;
            const courseName = snapshot.courses[a.courseId] ?? a.courseId;
            const syncKind = actionMap.get(key) ?? "create";
            return renderAssignmentHtml(a, courseName, syncKind, hasSyncedBefore, nowMs);
        }).join("");
        const remaining = filtered.length - visible.length;
        if (remaining > 0) {
            showMoreBtn.hidden = false;
            showMoreBtn.textContent = `Show all ${String(filtered.length)} assignments (+${String(remaining)} more)`;
        }
        else {
            showMoreBtn.hidden = true;
        }
    }

    function render() {
        const nowMs = nowFn();
        const fetchState = stored.fetchState;
        const syncStatus = stored.syncStatus;
        const snapshot = stored.snapshot;
        const syncState = stored.syncState ?? {};
        const hasSyncedBefore = stored.calendarId !== undefined || Object.keys(syncState).length > 0;
        const fetching = fetchState?.kind === "running";
        const syncing = syncStatus?.kind === "running";

        const actionMap = new Map();
        const planCounts = { create: 0, update: 0, skip: 0 };
        if (snapshot !== undefined) {
            const { actions } = planSync(snapshot, syncState);
            for (const action of actions) {
                actionMap.set(action.key, action.kind);
                planCounts[action.kind] += 1;
            }
        }
        const pendingSync = planCounts.create + planCounts.update;

        // Header badges
        if (snapshot !== undefined) {
            semesterBadge.hidden = false;
            semesterBadge.textContent = snapshot.semester;
            const urgentCount = snapshot.assignments.filter((a) => {
                const due = Date.parse(a.due);
                return due >= nowMs && due <= nowMs + BADGE_WINDOW_MS;
            }).length;
            urgentBadge.hidden = urgentCount === 0;
            if (urgentCount > 0)
                urgentBadge.textContent = `${String(urgentCount)} due ≤48h`;
            assignmentsCount.hidden = false;
            assignmentsCount.textContent = String(snapshot.assignments.length);
        }
        else {
            semesterBadge.hidden = true;
            urgentBadge.hidden = true;
            assignmentsCount.hidden = true;
        }

        // Action buttons
        fetchBtn.disabled = fetching;
        fetchBtn.innerHTML = fetching
            ? `${ICON_SPINNER}<span>Fetching…</span>`
            : `${ICON_REFRESH}<span>${snapshot === undefined ? "Fetch assignments" : "Refresh"}</span>`;
        fetchBtn.classList.toggle("primary", snapshot === undefined || pendingSync === 0);

        syncBtn.disabled = fetching || syncing || snapshot === undefined;
        syncBtn.classList.toggle("primary", snapshot !== undefined && pendingSync > 0);
        if (syncing) {
            syncBtn.innerHTML = `${ICON_SPINNER}<span>Syncing…</span>`;
        }
        else if (snapshot !== undefined && pendingSync > 0) {
            syncBtn.innerHTML = `${ICON_CAL}<span>Sync Calendar</span><span class="btn-badge">${String(pendingSync)}</span>`;
        }
        else {
            syncBtn.innerHTML = `${ICON_CAL}<span>${hasSyncedBefore && snapshot !== undefined ? "Re-sync" : "Sync Calendar"}</span>`;
        }

        // Fetch progress
        progress.hidden = !fetching;
        if (fetchState?.kind === "running" && fetchState.total > 0) {
            progress.max = fetchState.total;
            progress.value = fetchState.done;
        }
        else if (fetching) {
            progress.removeAttribute("value");
        }

        // Fetch status
        const fetchSummary = summarizeFetch(fetchState, snapshot, uiError);
        fetchStatus.textContent = fetchSummary.text;
        fetchStatus.dataset["kind"] = fetchSummary.kind;

        // Assignments filter + list
        syncFilterOptions(snapshot);
        const listKey = snapshot === undefined
            ? `empty|${String(hasSyncedBefore)}`
            : `${String(snapshot.fetchedAt)}|${String(hasSyncedBefore)}|${String(planCounts.create)}:${String(planCounts.update)}:${String(planCounts.skip)}|${courseFilter}|${String(showAll)}`;
        if (listKey !== lastListKey) {
            lastListKey = listKey;
            renderList(snapshot, actionMap, hasSyncedBefore, nowMs);
        }

        // Sync status + orphans
        const syncInfo = summarizeSync(syncStatus, snapshot, planCounts, hasSyncedBefore);
        syncStatusEl.textContent = syncInfo.text;
        syncStatusEl.dataset["kind"] = syncInfo.kind;

        const orphans = syncStatus?.kind === "done" ? syncStatus.orphans : [];
        if (orphans.length > 0) {
            orphansDetails.hidden = false;
            orphansSummary.textContent = `${String(orphans.length)} removed from MCV (kept in Calendar)`;
            orphansList.innerHTML = orphans
                .map((key) => `<li>${esc(syncState[key]?.title ?? key)}</li>`)
                .join("");
        }
        else {
            orphansDetails.hidden = true;
            orphansList.innerHTML = "";
        }

        // Automatic sync schedule
        if (doc.activeElement !== alarmSel)
            alarmSel.value = String(stored.intervalMin ?? 180);
        const minutes = Number(alarmSel.value);
        alarmStatus.textContent = minutes === 0
            ? "Disabled"
            : stored.nextRunAt !== undefined
                ? `Next run at ${formatClock(stored.nextRunAt)}`
                : "Enabled";
    }

    async function loadStored() {
        const wrap = await chromeApi.storage.local.get("state");
        stored = wrap?.state ?? {};
        render();
    }

    async function send(message) {
        try {
            await chromeApi.runtime.sendMessage(message);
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
    courseFilterEl.addEventListener("change", () => {
        courseFilter = courseFilterEl.value;
        showAll = false;
        render();
    });
    showMoreBtn.addEventListener("click", () => {
        showAll = true;
        render();
    });
    chromeApi.storage.onChanged.addListener((_changes, area) => {
        if (area === "local")
            void loadStored();
    });

    render();
    void loadStored();
    return { render, loadStored };
}

if (typeof document !== "undefined" && typeof chrome !== "undefined" && chrome.storage?.local !== undefined) {
    mountPopup(document, chrome);
}
