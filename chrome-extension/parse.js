// Mirror of src/mcvsync/parse.py. Pure Document/JSON -> typed shapes.
import { parseDue } from "./dates.js";
import { isRecord, msgOf } from "./model.js";
const BASE_URL = "https://www.mycourseville.com";
const WORKSHEET_RE = /courseville\/worksheet\/(\w+)\/(\w+)/;
const LOADMORE_BUTTON_ID = "courseville-assignment-list-loadmore";
export class ParseError extends Error {
}
function emptyRows() {
    return { assignments: [], shown: 0, unparsed: 0, skipped: 0 };
}
export function mergeRows(a, b) {
    return {
        assignments: [...a.assignments, ...b.assignments],
        shown: a.shown + b.shown,
        unparsed: a.unparsed + b.unparsed,
        skipped: a.skipped + b.skipped,
    };
}
function jsonObject(text, what) {
    let value;
    try {
        value = JSON.parse(text);
    }
    catch (err) {
        throw new ParseError(`${what}: invalid JSON: ${msgOf(err)}`);
    }
    if (!isRecord(value))
        throw new ParseError(`${what}: expected a JSON object`);
    return value;
}
function strField(item, key) {
    const value = item[key];
    return typeof value === "string" ? value.trim()
        : typeof value === "number" ? String(value) : "";
}
export function courseNames(text) {
    const data = jsonObject(text, "course list")["data"];
    if (!Array.isArray(data))
        throw new ParseError("course list: expected 'data' list");
    const names = {};
    for (const item of data) {
        if (!isRecord(item))
            continue;
        const courseId = strField(item, "cv_cid");
        if (courseId !== "")
            names[courseId] = strField(item, "title");
    }
    return names;
}
export function loadMore(text) {
    const payload = jsonObject(text, "load-more");
    if (payload["status"] !== 1) {
        throw new ParseError(`load-more failed with status=${String(payload["status"])}`);
    }
    const data = payload["data"];
    const html = isRecord(data) ? data["html"] : undefined;
    if (typeof html !== "string")
        throw new ParseError("load-more response has no data.html");
    if (payload["all"] === true)
        return { html, next: null };
    const next = payload["next"];
    if (typeof next !== "number")
        throw new ParseError("load-more response has no numeric 'next'");
    return { html, next };
}
function parseRow(tr) {
    const anchor = tr.querySelector('a[href*="courseville/worksheet/"]');
    if (anchor === null)
        return { kind: "skipped" };
    const href = anchor.getAttribute("href");
    if (href === null)
        return { kind: "skipped" };
    const match = WORKSHEET_RE.exec(href);
    const courseId = match?.[1];
    const assignmentId = match?.[2];
    if (courseId === undefined || assignmentId === undefined)
        return { kind: "skipped" };
    const dueText = tr.querySelector("td.cv-due-col div.sr-only")?.textContent.trim() ?? "";
    if (dueText === "")
        return { kind: "skipped" };
    const due = parseDue(dueText);
    if (due === null)
        return { kind: "unparsed" };
    return {
        kind: "assignment",
        assignment: {
            courseId,
            assignmentId,
            title: anchor.textContent.trim(),
            url: new URL(href, `${BASE_URL}/`).toString(),
            due: due.toISOString(),
        },
    };
}
function rowsFromTable(table) {
    const rows = emptyRows();
    for (const tr of table.querySelectorAll("tr")) {
        if (tr.querySelector("td") === null)
            continue; // header row
        rows.shown += 1;
        const outcome = parseRow(tr);
        switch (outcome.kind) {
            case "assignment":
                rows.assignments.push(outcome.assignment);
                break;
            case "unparsed":
                rows.unparsed += 1;
                break;
            case "skipped":
                rows.skipped += 1;
                break;
        }
    }
    return rows;
}
function assignmentPage(doc) {
    const table = doc.querySelector("table#cv-assignment-table");
    if (table === null)
        return { rows: emptyRows(), hasMore: false, hasTable: false };
    return {
        rows: rowsFromTable(table),
        hasMore: doc.getElementById(LOADMORE_BUTTON_ID) !== null,
        hasTable: true,
    };
}
function semesters(doc) {
    const select = doc.querySelector("select#all-yearsem-select");
    if (select === null)
        return { options: [], current: null };
    const options = [...select.querySelectorAll("option")]
        .map((option) => option.value.trim())
        .filter((value) => value !== "")
        .map((value) => ({ value }));
    // MCV writes its current semester into data-value (list is newest-first).
    const current = select.getAttribute("data-value")?.trim() || null;
    return { options, current };
}
export function latestSemester(options, current) {
    const first = options[0];
    if (first === undefined)
        return null;
    return current !== null && options.some((s) => s.value === current) ? current : first.value;
}
/** One parse for every MCV page: assignment rows plus the semester list. */
export function parseDocument(doc) {
    const found = semesters(doc);
    return { page: assignmentPage(doc), semesters: found.options, current: found.current };
}
