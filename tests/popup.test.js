import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { JSDOM } from "jsdom";
import {
    esc,
    formatDueDate,
    formatRelativeDue,
    mountPopup,
    safeHref,
    summarizeFetch,
    summarizeSync,
    urgencyOf,
} from "../chrome-extension/popup.js";

const POPUP_HTML = fs.readFileSync(
    fileURLToPath(new URL("../chrome-extension/popup.html", import.meta.url)),
    "utf8",
);
const NOW = Date.parse("2026-10-06T12:00:00.000Z"); // 19:00 Bangkok

function createChromeMock(initialState = {}) {
    let state = initialState;
    const listeners = [];
    const sent = [];
    let failSend = null;
    const api = {
        storage: {
            local: {
                get: async () => ({ state }),
            },
            onChanged: {
                addListener: (fn) => { listeners.push(fn); },
            },
        },
        runtime: {
            sendMessage: async (msg) => {
                sent.push(msg);
                if (failSend !== null)
                    throw new Error(failSend);
                return { ok: true };
            },
        },
    };
    return {
        api,
        sent,
        setFailSend: (msg) => { failSend = msg; },
        emitState: async (next) => {
            state = next;
            for (const fn of listeners)
                fn({}, "local");
            await new Promise((resolve) => { setTimeout(resolve, 0); });
        },
    };
}

function setupDom(initialState = {}) {
    const dom = new JSDOM(POPUP_HTML);
    const mock = createChromeMock(initialState);
    const ctrl = mountPopup(dom.window.document, mock.api, () => NOW);
    return { doc: dom.window.document, window: dom.window, mock, ctrl };
}

function makeAssignment(courseId, id, offsetHours, title = `Assignment ${String(id)}`) {
    return {
        courseId,
        assignmentId: String(id),
        title,
        url: `https://www.mycourseville.com/?q=courseville/worksheet/${courseId}/${String(id)}`,
        due: new Date(NOW + offsetHours * 3_600_000).toISOString(),
    };
}

test("esc and safeHref sanitize text and URLs", () => {
    assert.equal(esc('<script>"&\'</script>'), "&lt;script&gt;&quot;&amp;&#39;&lt;/script&gt;");
    assert.equal(safeHref("https://www.mycourseville.com/?q=x"), "https://www.mycourseville.com/?q=x");
    assert.equal(safeHref("javascript:alert(1)"), null);
    assert.equal(safeHref("not a url"), null);
});

test("urgencyOf and relative/exact date formatters behave deterministically", () => {
    assert.equal(urgencyOf(NOW - 1000, NOW), "past");
    assert.equal(urgencyOf(NOW + 2 * 3_600_000, NOW), "soon");
    assert.equal(urgencyOf(NOW + 30 * 3_600_000, NOW), "upcoming");
    assert.equal(urgencyOf(NOW + 72 * 3_600_000, NOW), "later");

    assert.equal(formatRelativeDue(NOW - 5000, NOW), "Past due");
    assert.equal(formatRelativeDue(NOW + 20_000, NOW), "Due now");
    assert.equal(formatRelativeDue(NOW + 45 * 60_000, NOW), "In 45m");
    assert.equal(formatRelativeDue(NOW + 5 * 3_600_000, NOW), "In 5h");
    assert.equal(formatRelativeDue(NOW + 28 * 3_600_000, NOW), "In 1d 4h");
    assert.equal(formatRelativeDue(NOW + 72 * 3_600_000, NOW), "In 3d");

    assert.equal(formatDueDate(Date.parse("2026-10-06T16:59:00.000Z")), "Tue, Oct 6, 23:59");
});

test("summarizeFetch marks warnings for course failures or unparsed rows", () => {
    const baseSnap = {
        semester: "2026/1",
        courses: { 1: "Algorithms" },
        assignments: [],
        unparsed: 0,
        skipped: 0,
        failures: [],
        fetchedAt: NOW,
    };
    assert.equal(summarizeFetch({ kind: "done" }, baseSnap, null).kind, "ok");
    const warnSnap = { ...baseSnap, unparsed: 1, failures: [{ courseId: "1", courseName: "Algorithms", error: "HTTP 500" }] };
    const summary = summarizeFetch({ kind: "done" }, warnSnap, null);
    assert.equal(summary.kind, "warn");
    assert.match(summary.text, /1 unreadable date/);
    assert.match(summary.text, /Algorithms \(HTTP 500\)/);
    assert.equal(summarizeFetch({ kind: "done" }, baseSnap, "Worker offline").kind, "error");
});

test("summarizeSync distinguishes pending changes from up-to-date sync", () => {
    const snap = { semester: "2026/1", courses: {}, assignments: [makeAssignment("1", 1, 5)], unparsed: 0, skipped: 0, failures: [], fetchedAt: NOW };
    assert.equal(summarizeSync(undefined, undefined, { create: 0, update: 0, skip: 0 }, false).kind, "info");
    const pending = summarizeSync(undefined, snap, { create: 2, update: 1, skip: 3 }, true);
    assert.match(pending.text, /Ready to sync: 2 new, 1 updated \(3 already synced\)/);
    const done = summarizeSync({ kind: "done", at: NOW + 1000, auto: true, created: 2, updated: 0, skipped: 1, orphans: [], snapshotFailures: 0 }, snap, { create: 0, update: 0, skip: 3 }, true);
    assert.equal(done.kind, "ok");
    assert.match(done.text, /\(auto\)/);
});

test("mountPopup renders initial empty state, progress, assignments, filter, pagination, and sync state", async () => {
    const { doc, window, mock, ctrl } = setupDom({});
    await ctrl.loadStored();

    const fetchBtn = doc.getElementById("fetch-assignments");
    const syncBtn = doc.getElementById("sync");
    assert.equal(fetchBtn.disabled, false);
    assert.equal(fetchBtn.classList.contains("primary"), true);
    assert.equal(syncBtn.disabled, true);
    assert.match(doc.getElementById("assignments").textContent, /No assignments fetched yet/);

    // Running fetch state
    await mock.emitState({ fetchState: { kind: "running", done: 2, total: 5 } });
    assert.equal(fetchBtn.disabled, true);
    assert.equal(doc.getElementById("fetch-progress").hidden, false);
    assert.equal(doc.getElementById("fetch-progress").value, 2);
    assert.match(doc.getElementById("assignments-status").textContent, /Fetching 2 of 5 courses/);

    // Loaded snapshot with 2 courses and 28 assignments (> DEFAULT_VISIBLE=25)
    const assignments = [
        makeAssignment("101", 1, 6, 'Lab <1> "Intro"'),
        makeAssignment("202", 2, 30, "Essay 1"),
    ];
    for (let i = 3; i <= 28; i += 1) {
        assignments.push(makeAssignment("101", i, 60 + i, `HW ${String(i)}`));
    }
    await mock.emitState({
        fetchState: { kind: "done" },
        snapshot: {
            semester: "2026/1",
            courses: { 101: "Systems", 202: "Ethics" },
            assignments,
            unparsed: 0,
            skipped: 2,
            failures: [],
            fetchedAt: NOW,
        },
        syncState: {
            "101:1": { eventId: "e1", due: assignments[0].due, title: assignments[0].title },
        },
        calendarId: "cal-1",
        intervalMin: 360,
        nextRunAt: NOW + 360 * 60_000,
    });

    assert.equal(doc.getElementById("semester-badge").textContent, "2026/1");
    assert.equal(doc.getElementById("urgent-badge").textContent, "2 due ≤48h");
    assert.equal(doc.getElementById("assignments-count").textContent, "28");
    assert.equal(syncBtn.disabled, false);
    assert.equal(syncBtn.classList.contains("primary"), true);
    assert.match(syncBtn.textContent, /27/); // 27 unsynced assignments

    // Shows 25 initially + show-more button
    assert.equal(doc.querySelectorAll("#assignments .assignment-item").length, 25);
    const showMore = doc.getElementById("show-more");
    assert.equal(showMore.hidden, false);
    assert.match(showMore.textContent, /Show all 28/);
    showMore.click();
    assert.equal(doc.querySelectorAll("#assignments .assignment-item").length, 28);
    assert.equal(showMore.hidden, true);

    // XSS safety + clickable link check
    const firstLink = doc.querySelector("#assignments .assignment-item a.item-title");
    assert.equal(firstLink.textContent, 'Lab <1> "Intro"');
    assert.equal(firstLink.getAttribute("href"), "https://www.mycourseville.com/?q=courseville/worksheet/101/1");
    assert.equal(doc.querySelector("#assignments .assignment-item .sync-tag").textContent, "Synced");

    // Course filter narrows list
    const filter = doc.getElementById("course-filter");
    assert.equal(filter.hidden, false);
    filter.value = "202";
    filter.dispatchEvent(new window.Event("change"));
    assert.equal(doc.querySelectorAll("#assignments .assignment-item").length, 1);
    assert.match(doc.querySelector("#assignments .assignment-item").textContent, /Essay 1/);

    // Orphans display human-readable titles from syncState
    await mock.emitState({
        fetchState: { kind: "done" },
        snapshot: {
            semester: "2026/1",
            courses: { 101: "Systems" },
            assignments: [assignments[0]],
            unparsed: 0,
            skipped: 0,
            failures: [],
            fetchedAt: NOW,
        },
        syncState: {
            "101:1": { eventId: "e1", due: assignments[0].due, title: assignments[0].title },
            "101:99": { eventId: "e99", due: assignments[0].due, title: "Old Dropped Quiz" },
        },
        syncStatus: {
            kind: "done",
            at: NOW + 5000,
            auto: false,
            created: 0,
            updated: 0,
            skipped: 1,
            orphans: ["101:99"],
            snapshotFailures: 0,
        },
        calendarId: "cal-1",
    });
    const orphans = doc.getElementById("orphans-details");
    assert.equal(orphans.hidden, false);
    assert.match(doc.getElementById("orphans-list").textContent, /Old Dropped Quiz/);

    // Button clicks + error surfacing
    mock.setFailSend("Service worker unavailable");
    fetchBtn.click();
    await new Promise((resolve) => { setTimeout(resolve, 0); });
    assert.equal(mock.sent[0].type, "fetchAssignments");
    assert.equal(doc.getElementById("assignments-status").dataset["kind"], "error");
    assert.match(doc.getElementById("assignments-status").textContent, /Service worker unavailable/);
});
