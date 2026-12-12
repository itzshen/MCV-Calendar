import assert from "node:assert/strict";
import test from "node:test";
import { fetchSnapshot, MAX_LOAD_MORE_CALLS } from "../chrome-extension/fetch.js";
const NOW = Date.parse("2026-01-01T00:00:00.000Z");
const PAD = "x".repeat(300);
function assignment(id, due, courseId = "1") {
    return {
        courseId,
        assignmentId: String(id),
        title: `A${String(id)}`,
        url: `https://www.mycourseville.com/?q=courseville/worksheet/${courseId}/${String(id)}`,
        due,
    };
}
function rows(assignments, shown = assignments.length) {
    return { assignments, shown, unparsed: 0, skipped: 0 };
}
function parsed(page, semesters = [{ value: "2026/1" }], current = "2026/1") {
    return { page, semesters, current };
}
function fakeFetcher(args) {
    const calls = {
        loadMore: [], sleeps: [], progress: [],
        yearsem: null, attempts: new Map(), active: 0, maxActive: 0,
    };
    const courses = args.courses ?? [{ cv_cid: "1", title: "Course One" }];
    const bodyParams = (options) => new URLSearchParams(options?.body instanceof URLSearchParams ? String(options.body) : "");
    const requestText = async (url, options) => {
        if (url.includes("cvhomepanel_get_filter")) {
            calls.yearsem = bodyParams(options).get("yearsem");
            return JSON.stringify({ data: courses });
        }
        if (url.includes("loadmoreassignmentrows")) {
            const next = bodyParams(options).get("next") ?? "";
            calls.loadMore.push(next);
            const batch = args.batches?.[next];
            if (batch === undefined)
                throw new Error(`unexpected load-more next=${next}`);
            return JSON.stringify({
                status: 1, data: { html: `BATCH${next}` },
                ...(batch.next === null ? { all: true } : { all: false, next: batch.next }),
            });
        }
        const courseMatch = /\/course\/(\w+)\//.exec(url);
        if (courseMatch?.[1] !== undefined) {
            const courseId = courseMatch[1];
            const attempt = (calls.attempts.get(courseId) ?? 0) + 1;
            calls.attempts.set(courseId, attempt);
            if (attempt <= (args.failPages?.[courseId] ?? 0))
                throw new Error("HTTP 503 from MCV");
            if (args.pageDelayMs) {
                calls.active += 1;
                calls.maxActive = Math.max(calls.maxActive, calls.active);
                await new Promise((resolve) => setTimeout(resolve, args.pageDelayMs));
                calls.active -= 1;
            }
            return `PAGE:${courseId}|${PAD}`;
        }
        return `LISTPAGE${PAD}`;
    };
    const parseHtml = async (html) => {
        if (html.startsWith("LISTPAGE")) {
            return parsed({ rows: rows([]), hasTable: false, hasMore: false }, args.semesters, args.current);
        }
        const batchMatch = /BATCH(\d+)/.exec(html);
        if (batchMatch?.[1] !== undefined) {
            const batch = args.batches?.[batchMatch[1]];
            if (batch === undefined)
                throw new Error("bad batch marker");
            return parsed({ rows: batch.rows, hasTable: true, hasMore: true });
        }
        const pageMatch = /PAGE:(\w+)\|/.exec(html);
        const courseId = pageMatch?.[1] ?? "";
        const coursePage = args.pages?.[courseId];
        if (coursePage !== undefined) {
            return parsed({ rows: coursePage.rows, hasTable: coursePage.hasTable, hasMore: false });
        }
        return parsed({ rows: args.pageRows ?? rows([]), hasTable: true, hasMore: args.pageHasMore ?? false });
    };
    const run = async (includePast = false) => fetchSnapshot({
        requestText,
        parseHtml,
        sleep: async (ms) => { calls.sleeps.push(ms); },
        delayMs: args.delayMs ?? 3_000,
        now: () => NOW,
        onProgress: (done, total) => { calls.progress.push([done, total]); },
    }, includePast);
    return { run, calls };
}
test("default stops loading batches once a batch is all past due", async () => {
    const future = assignment(1, "2026-10-06T16:59:00.000Z");
    const past = assignment(2, "2025-01-01T16:59:00.000Z");
    const { run, calls } = fakeFetcher({
        pageRows: rows([future]), pageHasMore: true,
        batches: {
            "1": { next: 2, rows: rows([past]) },
            "2": { next: null, rows: rows([assignment(3, "2024-01-01T00:00:00.000Z")]) },
        },
    });
    const snapshot = await run();
    assert.deepEqual(calls.loadMore, ["1"]);
    assert.deepEqual(snapshot.assignments, [future]);
    assert.equal(calls.yearsem, "2026/1");
    // list page + courses + assignments page + one load-more, each slept first.
    assert.equal(calls.sleeps.length, 4);
});
test("includePast loads every batch and sorts ascending", async () => {
    const page = assignment(1, "2026-10-06T16:59:00.000Z");
    const batch1 = assignment(2, "2026-05-01T16:59:00.000Z");
    const batch2 = assignment(3, "2025-01-01T16:59:00.000Z");
    const { run, calls } = fakeFetcher({
        pageRows: rows([page]), pageHasMore: true,
        batches: { "1": { next: 2, rows: rows([batch1]) }, "2": { next: null, rows: rows([batch2]) } },
    });
    const snapshot = await run(true);
    assert.deepEqual(calls.loadMore, ["1", "2"]);
    assert.deepEqual(snapshot.assignments, [batch2, batch1, page]);
});
test("load-more stops at the hard call cap", async () => {
    const batches = {};
    for (let next = 1; next <= MAX_LOAD_MORE_CALLS + 5; next += 1) {
        batches[String(next)] = { next: next + 1, rows: rows([assignment(next, "2026-10-06T16:59:00.000Z")]) };
    }
    const { run, calls } = fakeFetcher({
        pageRows: rows([assignment(0, "2026-10-06T16:59:00.000Z")]), pageHasMore: true, batches,
    });
    await run(true);
    assert.equal(calls.loadMore.length, MAX_LOAD_MORE_CALLS);
});
test("a course without an assignment table contributes zero rows, others still sync", async () => {
    const upcoming = assignment(7, "2026-10-06T16:59:00.000Z", "2");
    const { run } = fakeFetcher({
        courses: [{ cv_cid: "1", title: "Empty" }, { cv_cid: "2", title: "Has table" }],
        pages: {
            "1": { rows: rows([]), hasTable: false },
            "2": { rows: rows([upcoming]), hasTable: true },
        },
    });
    const snapshot = await run();
    assert.deepEqual(snapshot.assignments, [upcoming]);
});
test("every course lacking a table fails loudly instead of returning empty", async () => {
    const { run } = fakeFetcher({
        courses: [{ cv_cid: "1", title: "Empty" }, { cv_cid: "2", title: "Also empty" }],
        pages: { "1": { rows: rows([]), hasTable: false }, "2": { rows: rows([]), hasTable: false } },
    });
    await assert.rejects(run(), /no course returned an assignment table/);
});
test("progress events report done/total from 0 to complete", async () => {
    const { run, calls } = fakeFetcher({
        courses: [{ cv_cid: "1", title: "Empty" }, { cv_cid: "2", title: "Has table" }],
        pages: {
            "1": { rows: rows([]), hasTable: false },
            "2": { rows: rows([assignment(7, "2026-10-06T16:59:00.000Z", "2")]), hasTable: true },
        },
    });
    await run();
    assert.deepEqual(calls.progress[0], [0, 2]);
    assert.deepEqual(calls.progress[calls.progress.length - 1], [2, 2]);
});
test("a failed course sleeps 2s and retries once, then succeeds", async () => {
    const upcoming = assignment(7, "2026-10-06T16:59:00.000Z");
    const { run, calls } = fakeFetcher({
        courses: [{ cv_cid: "1", title: "Flaky" }],
        pages: { "1": { rows: rows([upcoming]), hasTable: true } },
        failPages: { "1": 1 },
        delayMs: 0,
    });
    const snapshot = await run();
    assert.equal(calls.attempts.get("1"), 2);
    assert.deepEqual(calls.sleeps, [2_000]);
    assert.deepEqual(snapshot.assignments, [upcoming]);
    assert.deepEqual(snapshot.failures, []);
});
test("a course that fails twice is reported while other courses still sync", async () => {
    const upcoming = assignment(7, "2026-10-06T16:59:00.000Z", "2");
    const { run, calls } = fakeFetcher({
        courses: [{ cv_cid: "1", title: "Broken" }, { cv_cid: "2", title: "Fine" }],
        pages: { "2": { rows: rows([upcoming]), hasTable: true } },
        failPages: { "1": Number.POSITIVE_INFINITY },
        delayMs: 0,
    });
    const snapshot = await run();
    assert.equal(calls.attempts.get("1"), 2);
    assert.deepEqual(snapshot.assignments, [upcoming]);
    assert.equal(snapshot.failures.length, 1);
    const failure = snapshot.failures.at(0);
    assert.ok(failure !== undefined);
    assert.equal(failure.courseId, "1");
    assert.equal(failure.courseName, "Broken");
    assert.match(failure.error, /HTTP 503/);
});
test("the MCV-current semester (data-value) wins over the first option", async () => {
    const { run, calls } = fakeFetcher({
        pageRows: rows([assignment(3, "2026-10-06T16:59:00.000Z")]),
        semesters: [{ value: "2027/2" }, { value: "2026/1" }],
        current: "2026/1",
    });
    const snapshot = await run();
    assert.equal(calls.yearsem, "2026/1");
    assert.equal(snapshot.semester, "2026/1");
});
test("courses fetch in batches of at most 4, results merged", async () => {
    const courseIds = ["1", "2", "3", "4", "5", "6"];
    const pages = {};
    for (const id of courseIds) {
        pages[id] = { rows: rows([assignment(Number(id), "2026-10-06T16:59:00.000Z", id)]), hasTable: true };
    }
    const { run, calls } = fakeFetcher({
        courses: courseIds.map((id) => ({ cv_cid: id, title: `Course ${id}` })),
        pages, pageDelayMs: 15, delayMs: 0,
    });
    const snapshot = await run();
    assert.equal(snapshot.assignments.length, 6);
    assert.ok(calls.maxActive > 1, `expected overlap, maxActive=${calls.maxActive}`);
    assert.ok(calls.maxActive <= 4, `expected batch bound respected, maxActive=${calls.maxActive}`);
});
test("empty course list fails loudly", async () => {
    const { run } = fakeFetcher({ pageRows: rows([]), courses: [] });
    await assert.rejects(run(), /empty; check the semester/);
});
