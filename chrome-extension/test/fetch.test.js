import assert from "node:assert/strict";
import test from "node:test";

import { createFetcher, MAX_LOAD_MORE_CALLS } from "../fetch.js";

const NOW = new Date("2026-01-01T00:00:00.000Z");

function assignment(id, due) {
  return {
    courseId: "1",
    assignmentId: String(id),
    title: `A${id}`,
    url: `https://www.mycourseville.com/?q=courseville/worksheet/1/${id}`,
    due,
  };
}

function rows(assignments, shown = assignments.length) {
  return { assignments, shown, unparsed: 0, skipped: 0 };
}

// Scripted transport + parser. Pages are identified by markers in the HTML.
function fakeFetcher({ batches, pageRows, courses = [{ cv_cid: "1", title: "Course One" }] }) {
  const calls = { loadMore: [], sleeps: 0 };
  const requestText = async (url, options = {}) => {
    if (url.includes("cvhomepanel_get_filter")) {
      return JSON.stringify({ data: courses });
    }
    if (url.includes("loadmoreassignmentrows")) {
      const body = new URLSearchParams(options.body.toString());
      calls.loadMore.push(body.get("next"));
      const batch = batches[Number(body.get("next"))];
      if (!batch) throw new Error(`unexpected load-more next=${body.get("next")}`);
      return JSON.stringify(batch);
    }
    return `PAGE1${"x".repeat(300)}`;
  };
  const parsePage = async (html) => {
    if (html.includes("PAGE1")) {
      return { rows: pageRows, hasMore: true, hasTable: true };
    }
    for (const [marker, batchRows] of Object.entries(batches)) {
      void marker;
      void batchRows;
    }
    // Include the batch marker the fake transport embedded in data.html.
    const match = /BATCH(\d+)/.exec(html);
    return { rows: batches[Number(match[1])].rows, hasMore: true, hasTable: true };
  };
  const fetcher = createFetcher({
    requestText,
    parsePage,
    sleep: async () => { calls.sleeps += 1; },
    delayMs: 3000,
    now: () => NOW,
  });
  return { fetcher, calls };
}

test("default stops loading batches once a batch is all past due", async () => {
  const future = assignment(1, "2026-10-06T16:59:00.000Z");
  const past = assignment(2, "2025-01-01T16:59:00.000Z");
  const { fetcher, calls } = fakeFetcher({
    pageRows: rows([future]),
    batches: {
      1: { status: 1, data: { html: "BATCH1" }, all: false, next: 2, rows: rows([past]) },
      2: { status: 1, data: { html: "BATCH2" }, all: true, rows: rows([assignment(3, "2024-01-01T00:00:00.000Z")]) },
    },
  });
  const snapshot = await fetcher.fetchSnapshot({ semester: "2026/1" });
  assert.deepEqual(calls.loadMore, ["1"]);
  assert.deepEqual(snapshot.assignments, [future]);
  // courses + assignments page + one load-more = 3 requests, each slept first.
  assert.equal(calls.sleeps, 3);
});

test("includePast loads every batch and sorts ascending", async () => {
  const page = assignment(1, "2026-10-06T16:59:00.000Z");
  const batch1 = assignment(2, "2026-05-01T16:59:00.000Z");
  const batch2 = assignment(3, "2025-01-01T16:59:00.000Z");
  const { fetcher, calls } = fakeFetcher({
    pageRows: rows([page]),
    batches: {
      1: { status: 1, data: { html: "BATCH1" }, all: false, next: 2, rows: rows([batch1]) },
      2: { status: 1, data: { html: "BATCH2" }, all: true, rows: rows([batch2]) },
    },
  });
  const snapshot = await fetcher.fetchSnapshot({ semester: "2026/1", includePast: true });
  assert.deepEqual(calls.loadMore, ["1", "2"]);
  assert.deepEqual(snapshot.assignments, [batch2, batch1, page]);
});

test("load-more stops at the hard call cap", async () => {
  const batches = {};
  for (let next = 1; next <= MAX_LOAD_MORE_CALLS + 5; next += 1) {
    batches[next] = {
      status: 1,
      data: { html: `BATCH${next}` },
      all: false,
      next: next + 1,
      rows: rows([assignment(next, "2026-10-06T16:59:00.000Z")]),
    };
  }
  const { fetcher, calls } = fakeFetcher({
    pageRows: rows([assignment(0, "2026-10-06T16:59:00.000Z")]),
    batches,
  });
  await fetcher.fetchSnapshot({ semester: "2026/1", includePast: true });
  assert.equal(calls.loadMore.length, MAX_LOAD_MORE_CALLS);
});

function twoCourseFetcher(withTable) {
  const upcoming = assignment(7, "2026-10-06T16:59:00.000Z");
  upcoming.courseId = "2";
  const fetcher = createFetcher({
    requestText: async (url) => {
      if (url.includes("cvhomepanel")) {
        return JSON.stringify({
          data: [
            { cv_cid: "1", title: "Empty" },
            { cv_cid: "2", title: "Has table" },
          ],
        });
      }
      const marker = url.includes("/course/2/") ? "TWOPAGE" : "ONEPAGE";
      return marker + "x".repeat(300);
    },
    parsePage: async (html) => {
      if (html.includes("TWOPAGE") && withTable) {
        return { rows: rows([upcoming]), hasMore: false, hasTable: true };
      }
      return { rows: rows([]), hasMore: false, hasTable: false };
    },
    sleep: async () => {},
    delayMs: 0,
    now: () => NOW,
  });
  return { fetcher, upcoming };
}

test("a course without an assignment table contributes zero rows, others still sync", async () => {
  const { fetcher, upcoming } = twoCourseFetcher(true);
  const snapshot = await fetcher.fetchSnapshot({ semester: "2026/1" });
  assert.deepEqual(snapshot.assignments, [upcoming]);
});

test("every course lacking a table fails loudly instead of returning empty", async () => {
  const { fetcher } = twoCourseFetcher(false);
  await assert.rejects(
    fetcher.fetchSnapshot({ semester: "2026/1" }),
    /no course returned an assignment table/,
  );
});

test("progress events report phase, course position, and found count", async () => {
  const events = [];
  const upcoming = assignment(7, "2026-10-06T16:59:00.000Z");
  const fetcher = createFetcher({
    requestText: async (url) => {
      if (url.includes("cvhomepanel")) {
        return JSON.stringify({
          data: [
            { cv_cid: "1", title: "Empty" },
            { cv_cid: "2", title: "Has table" },
          ],
        });
      }
      return (url.includes("/course/2/") ? "TWOPAGE" : "ONEPAGE") + "x".repeat(300);
    },
    parsePage: async (html) => (html.includes("TWOPAGE")
      ? { rows: rows([upcoming]), hasMore: false, hasTable: true }
      : { rows: rows([]), hasMore: false, hasTable: false }),
    onProgress: (event) => { events.push(event); },
    sleep: async () => {},
    delayMs: 0,
    now: () => NOW,
  });
  await fetcher.fetchSnapshot({ semester: "2026/1" });
  assert.equal(events[0].phase, "courses");
  assert.equal(events[0].totalCourses, 2);
  const last = events[events.length - 1];
  assert.equal(last.completedCourses, 2);
  assert.equal(last.totalCourses, 2);
  assert.equal(last.assignmentsFound, 1);
});

test("courses fetch through a bounded 3-lane pool, results merged in order", async () => {
  let active = 0;
  let maxActive = 0;
  const courseIds = ["1", "2", "3", "4", "5", "6"];
  const fetcher = createFetcher({
    requestText: async (url) => {
      if (url.includes("cvhomepanel")) {
        return JSON.stringify({
          data: courseIds.map((id) => ({ cv_cid: id, title: `Course ${id}` })),
        });
      }
      active += 1;
      maxActive = Math.max(maxActive, active);
      await new Promise((resolve) => setTimeout(resolve, 15));
      active -= 1;
      return "x".repeat(300);
    },
    parsePage: async (html) => {
      void html;
      return {
        rows: rows([assignment(1, "2026-10-06T16:59:00.000Z")]),
        hasMore: false,
        hasTable: true,
      };
    },
    sleep: async () => {},
    delayMs: 0,
    now: () => NOW,
  });
  const snapshot = await fetcher.fetchSnapshot({ semester: "2026/1" });
  assert.equal(snapshot.assignments.length, 6);
  assert.ok(maxActive > 1, `expected overlap, maxActive=${maxActive}`);
  assert.ok(maxActive <= 3, `expected pool bound respected, maxActive=${maxActive}`);
});

test("a failed course sleeps 2s and reruns alone, then succeeds", async () => {
  const upcoming = assignment(7, "2026-10-06T16:59:00.000Z");
  const sleeps = [];
  let pageAttempts = 0;
  const fetcher = createFetcher({
    requestText: async (url) => {
      if (url.includes("cvhomepanel")) {
        return JSON.stringify({ data: [{ cv_cid: "1", title: "Flaky" }] });
      }
      pageAttempts += 1;
      if (pageAttempts === 1) throw new Error("HTTP 503 from MCV");
      return "x".repeat(300);
    },
    parsePage: async () => ({ rows: rows([upcoming]), hasMore: false, hasTable: true }),
    sleep: async (ms) => { sleeps.push(ms); },
    delayMs: 0,
    now: () => NOW,
  });
  const snapshot = await fetcher.fetchSnapshot({ semester: "2026/1" });
  assert.equal(pageAttempts, 2);
  assert.deepEqual(sleeps, [2000]);
  assert.deepEqual(snapshot.assignments, [upcoming]);
  assert.deepEqual(snapshot.failures, []);
});

test("a course that fails twice is reported while other courses still sync", async () => {
  const upcoming = assignment(7, "2026-10-06T16:59:00.000Z");
  upcoming.courseId = "2";
  let attemptsFor1 = 0;
  const fetcher = createFetcher({
    requestText: async (url) => {
      if (url.includes("cvhomepanel")) {
        return JSON.stringify({
          data: [
            { cv_cid: "1", title: "Broken" },
            { cv_cid: "2", title: "Fine" },
          ],
        });
      }
      if (url.includes("/course/1/")) {
        attemptsFor1 += 1;
        throw new Error("HTTP 500 from MCV");
      }
      return "x".repeat(300);
    },
    parsePage: async () => ({ rows: rows([upcoming]), hasMore: false, hasTable: true }),
    sleep: async () => {},
    delayMs: 0,
    now: () => NOW,
  });
  const snapshot = await fetcher.fetchSnapshot({ semester: "2026/1" });
  assert.equal(attemptsFor1, 2);
  assert.deepEqual(snapshot.assignments, [upcoming]);
  assert.equal(snapshot.failures.length, 1);
  assert.equal(snapshot.failures[0].courseId, "1");
  assert.equal(snapshot.failures[0].courseName, "Broken");
  assert.match(snapshot.failures[0].error, /HTTP 500/);
});

test("snapshot without a semester resolves the latest from the course list page", async () => {
  const upcoming = assignment(3, "2026-10-06T16:59:00.000Z");
  let yearsemSent = null;
  const fetcher = createFetcher({
    parseSemesters: async () => ({
      current: "2026/1",
      semesters: [
        { value: "2027/2", label: "2027/2", selected: false },
        { value: "2026/1", label: "2026/1", selected: false },
      ],
    }),
    requestText: async (url, options = {}) => {
      if (url.includes("cvhomepanel_get_filter")) {
        yearsemSent = new URLSearchParams(options.body.toString()).get("yearsem");
        return JSON.stringify({ data: [{ cv_cid: "1", title: "Course One" }] });
      }
      return "x".repeat(300);
    },
    parsePage: async () => ({ rows: rows([upcoming]), hasMore: false, hasTable: true }),
    sleep: async () => {},
    delayMs: 0,
    now: () => NOW,
  });
  const snapshot = await fetcher.fetchSnapshot({});
  assert.equal(yearsemSent, "2026/1");
  assert.equal(snapshot.semester, "2026/1");
  assert.deepEqual(snapshot.assignments, [upcoming]);
});

test("empty course list fails loudly", async () => {
  const { fetcher } = fakeFetcher({
    pageRows: rows([]),
    batches: {},
    courses: [],
  });
  await assert.rejects(
    fetcher.fetchSnapshot({ semester: "2026/1" }),
    /empty; check the semester/,
  );
});
