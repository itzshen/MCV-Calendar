// Snapshot fetching: courses are fetched in batches of CONCURRENCY (each
// course's load-more batches stay sequential); a failed course retries once
// before being reported.
import { msgOf } from "./model.js";
import { courseNames, latestSemester, loadMore, mergeRows } from "./parse.js";
const BASE_URL = "https://www.mycourseville.com";
const COURSE_LIST_URL = `${BASE_URL}/?q=courseville&type=course&role=all`;
const COURSES_JSON_URL = `${BASE_URL}/?q=courseville/ajax/cvhomepanel_get_filter`;
const LOADMORE_URL = `${BASE_URL}/?q=courseville/ajax/loadmoreassignmentrows`;
function assignmentUrl(courseId) {
    return `${BASE_URL}/?q=courseville/course/${courseId}/assignment`;
}
async function fetchText(url, options = {}) {
    const controller = new AbortController();
    const timer = setTimeout(() => { controller.abort(); }, 20_000);
    try {
        const response = await fetch(url, { credentials: "include", signal: controller.signal, ...options });
        if (!response.ok)
            throw new Error(`HTTP ${String(response.status)} from ${url}`);
        return await response.text();
    }
    finally {
        clearTimeout(timer);
    }
}
function sleep(ms) {
    return new Promise((resolve) => { setTimeout(resolve, ms); });
}
export const MAX_LOAD_MORE_CALLS = 50;
const RETRY_DELAY_MS = 2_000;
const CONCURRENCY = 4;
async function get(ctx, url, options) {
    if (ctx.delayMs > 0)
        await ctx.sleep(ctx.delayMs);
    return ctx.requestText(url, options);
}
function expectLen(text, what, minLen = 200) {
    if (text.trim().length < minLen) {
        throw new Error(`${what}: response is only ${String(text.trim().length)} chars; the session may be expired or the page changed`);
    }
    return text;
}
function allPast(rows, nowMs) {
    const last = rows.assignments[rows.assignments.length - 1];
    return last !== undefined && Date.parse(last.due) < nowMs;
}
async function attempt(ctx, fn) {
    try {
        return await fn();
    }
    catch {
        await ctx.sleep(RETRY_DELAY_MS);
        return fn();
    }
}
async function fetchRows(ctx, courseId, includePast, nowMs) {
    const text = expectLen(await get(ctx, assignmentUrl(courseId)), `assignments ${courseId}`);
    const page = (await ctx.parseHtml(text)).page;
    // A course with nothing published yet legitimately has no table: zero rows.
    if (!page.hasTable)
        return { rows: { assignments: [], shown: 0, unparsed: 0, skipped: 0 }, hasTable: false };
    let rows = page.rows;
    let offset = rows.shown;
    let calls = 0;
    while (page.hasMore && calls < MAX_LOAD_MORE_CALLS) {
        if (!includePast && allPast(rows, nowMs))
            break;
        const batch = loadMore(await get(ctx, LOADMORE_URL, {
            method: "POST",
            body: new URLSearchParams({ cv_cid: courseId, next: String(offset) }),
            headers: { "X-Requested-With": "XMLHttpRequest", Referer: assignmentUrl(courseId) },
        }));
        calls += 1;
        if (batch.html.trim() === "")
            break;
        const fragment = (await ctx.parseHtml(`<table>${batch.html}</table>`)).page.rows;
        rows = mergeRows(rows, fragment);
        if (batch.next === null || batch.next <= offset)
            break;
        offset = batch.next;
    }
    return { rows, hasTable: true };
}
export async function fetchSnapshot(deps, includePast) {
    const ctx = {
        parseHtml: deps.parseHtml,
        requestText: deps.requestText ?? fetchText,
        sleep: deps.sleep ?? sleep,
        delayMs: deps.delayMs ?? 3_000,
    };
    const nowMs = deps.now?.() ?? Date.now();
    const listPage = await ctx.parseHtml(expectLen(await get(ctx, COURSE_LIST_URL), "course list page"));
    const semester = latestSemester(listPage.semesters, listPage.current);
    if (semester === null) {
        throw new Error("no semesters found on the MyCourseVille course list; the session may have expired");
    }
    const courses = courseNames(expectLen(await get(ctx, COURSES_JSON_URL, {
        method: "POST",
        body: new URLSearchParams({ yearsem: semester, role: "all", type: "course" }),
    }), `course list ${semester}`, 10));
    const courseIds = Object.keys(courses);
    if (courseIds.length === 0)
        throw new Error(`course list for ${semester}: empty; check the semester`);
    let merged = { assignments: [], shown: 0, unparsed: 0, skipped: 0 };
    const failures = [];
    let tablesSeen = 0;
    let done = 0;
    deps.onProgress?.(0, courseIds.length);
    const outcomes = [];
    for (let i = 0; i < courseIds.length; i += CONCURRENCY) {
        const batch = courseIds.slice(i, i + CONCURRENCY);
        const settled = await Promise.all(batch.map(async (courseId) => {
            try {
                const result = await attempt(ctx, async () => fetchRows(ctx, courseId, includePast, nowMs));
                return { result, failure: null };
            }
            catch (err) {
                return { result: null, failure: { courseId, courseName: courses[courseId] ?? courseId, error: msgOf(err) } };
            }
            finally {
                done += 1;
                deps.onProgress?.(done, courseIds.length);
            }
        }));
        outcomes.push(...settled);
    }
    for (const outcome of outcomes) {
        if (outcome.result) {
            merged = mergeRows(merged, outcome.result.rows);
            if (outcome.result.hasTable)
                tablesSeen += 1;
        }
        else {
            failures.push(outcome.failure);
        }
    }
    if (tablesSeen === 0) {
        throw new Error("no course returned an assignment table; the session may be expired or the page changed");
    }
    const assignments = merged.assignments
        .filter((a) => includePast || Date.parse(a.due) >= nowMs)
        .sort((a, b) => Date.parse(a.due) - Date.parse(b.due));
    return {
        semester, courses, assignments,
        unparsed: merged.unparsed, skipped: merged.skipped, failures, fetchedAt: nowMs,
    };
}
