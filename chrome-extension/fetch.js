// Snapshot fetching pipeline (mirror of fetch.py's load/fetch_rows rules).
// Dependencies are injectable so the loop logic is testable without a browser.

import {
  assignmentUrl, COURSE_LIST_URL, COURSES_JSON_URL, fetchText, LOADMORE_URL,
} from "./mcv.js";
import { courseNames, latestSemester, loadMore, mergeRows, TABLE_ID } from "./parse.js";

export const MAX_LOAD_MORE_CALLS = 50;
const DEFAULT_DELAY_MS = 3000;
const DEFAULT_CONCURRENCY = 3;
const RETRY_DELAY_MS = 2000;

// Run fn over items with at most `limit` in flight, preserving input order.
// A rejected fn is captured (not propagated) so siblings keep running.
async function mapWithConcurrency(items, limit, fn) {
  const results = new Array(items.length);
  let nextIndex = 0;
  async function worker() {
    while (nextIndex < items.length) {
      const index = nextIndex;
      nextIndex += 1;
      try {
        results[index] = await fn(items[index], index);
      } catch (err) {
        results[index] = {
          result: null,
          failure: { courseId: items[index], error: err.message },
        };
      }
    }
  }
  const lanes = Math.max(1, Math.min(limit, items.length));
  await Promise.all(Array.from({ length: lanes }, () => worker()));
  return results;
}

function emptyRows() {
  return { assignments: [], shown: 0, unparsed: 0, skipped: 0 };
}

function expect(text, what, minLen = 200) {
  if (text.trim().length < minLen) {
    throw new Error(
      `${what}: response is only ${text.trim().length} chars; the session may be expired or the page changed`,
    );
  }
  return text;
}

function allPast(rows, now) {
  return rows.assignments.length > 0
    && Date.parse(rows.assignments[rows.assignments.length - 1].due) < now.getTime();
}

export function createFetcher(deps = {}) {
  const requestText = deps.requestText || fetchText;
  const parsePage = deps.parsePage;
  const parseSemesters = deps.parseSemesters || null;
  const onProgress = deps.onProgress || (() => {});
  const sleep = deps.sleep || ((ms) => new Promise((resolve) => setTimeout(resolve, ms)));
  const delayMs = deps.delayMs ?? DEFAULT_DELAY_MS;
  const concurrency = deps.concurrency ?? DEFAULT_CONCURRENCY;
  const now = deps.now || (() => new Date());
  if (!parsePage) {
    throw new Error("createFetcher requires a parsePage function");
  }

  async function request(url, options) {
    if (delayMs > 0) {
      await sleep(delayMs);
    }
    return requestText(url, options);
  }

  async function* moreBatches(courseId, offset) {
    // Browsers silently drop the Referer header on extension fetches; it is
    // sent anyway to mirror the site's own jQuery request shape.
    const headers = {
      "X-Requested-With": "XMLHttpRequest",
      Referer: assignmentUrl(courseId),
    };
    for (let call = 0; call < MAX_LOAD_MORE_CALLS; call += 1) {
      const text = await request(LOADMORE_URL, {
        method: "POST",
        body: new URLSearchParams({ cv_cid: String(courseId), next: String(offset) }),
        headers,
      });
      const batch = loadMore(text);
      if (!batch.html.trim()) {
        console.warn(`course ${courseId}: empty load-more batch`);
        return;
      }
      const page = await parsePage(`<table id="${TABLE_ID}">${batch.html}</table>`);
      yield page.rows;
      if (batch.next === null) {
        return;
      }
      if (batch.next <= offset) {
        console.warn(`course ${courseId}: load-more 'next' did not advance`);
        return;
      }
      offset = batch.next;
    }
    console.warn(`course ${courseId}: stopped after ${MAX_LOAD_MORE_CALLS} load-more calls`);
  }

  async function fetchRows(courseId, { includePast, now: at }) {
    const text = expect(
      await request(assignmentUrl(courseId)),
      `assignments ${courseId}`,
    );
    const page = await parsePage(text);
    // A course with nothing published yet legitimately has no table
    // (samples/assignments_81801.html); that is zero rows, not an error.
    if (!page.hasTable) {
      return { rows: emptyRows(), hasTable: false };
    }
    let rows = page.rows;
    if (!page.hasMore || (!includePast && allPast(rows, at))) {
      return { rows, hasTable: true };
    }
    for await (const batch of moreBatches(courseId, rows.shown)) {
      rows = mergeRows(rows, batch);
      if (!includePast && allPast(batch, at)) {
        break;
      }
    }
    return { rows, hasTable: true };
  }

  async function resolveLatestSemester() {
    if (!parseSemesters) {
      throw new Error("createFetcher requires a parseSemesters function to resolve the latest semester");
    }
    const text = expect(await request(COURSE_LIST_URL), "course list page");
    const parsed = await parseSemesters(text);
    const semesters = Array.isArray(parsed) ? parsed : parsed.semesters;
    const current = Array.isArray(parsed) ? null : parsed.current;
    const semester = latestSemester(semesters, current);
    if (!semester) {
      throw new Error(
        "no semesters found on the MyCourseVille course list; the session may have expired",
      );
    }
    return semester;
  }

  async function fetchSnapshot({ semester = null, includePast = false }) {
    const yearsem = semester || await resolveLatestSemester();
    const text = expect(
      await request(COURSES_JSON_URL, {
        method: "POST",
        body: new URLSearchParams({ yearsem, role: "all", type: "course" }),
      }),
      `course list ${yearsem}`,
      10,
    );
    const courses = courseNames(text);
    if (Object.keys(courses).length === 0) {
      throw new Error(`course list for ${yearsem}: empty; check the semester`);
    }
    const at = now();
    const courseIds = Object.keys(courses);
    await onProgress({
      phase: "courses",
      semester: yearsem,
      completedCourses: 0,
      totalCourses: courseIds.length,
      assignmentsFound: 0,
    });
    let completedCourses = 0;
    let assignmentsFound = 0;
    let tablesSeen = 0;
    let failedCourses = 0;

    // Courses run through a small lane pool (gentle on the server now that
    // syncing is automatic). A failed course sleeps, then reruns alone in its
    // lane; a second failure is reported in the snapshot instead of aborting
    // the courses that succeeded.
    async function fetchCourse(courseId) {
      try {
        return { result: await fetchRows(courseId, { includePast, now: at }), failure: null };
      } catch {
        await sleep(RETRY_DELAY_MS);
        try {
          return { result: await fetchRows(courseId, { includePast, now: at }), failure: null };
        } catch (err) {
          return {
            result: null,
            failure: { courseId, courseName: courses[courseId], error: err.message },
          };
        }
      }
    }

    const perCourse = await mapWithConcurrency(courseIds, concurrency, async (courseId) => {
      const outcome = await fetchCourse(courseId);
      completedCourses += 1;
      if (outcome.result) {
        assignmentsFound += outcome.result.rows.assignments.length;
        if (outcome.result.hasTable) {
          tablesSeen += 1;
        }
      } else {
        failedCourses += 1;
      }
      await onProgress({
        phase: "assignments",
        courseId,
        courseName: courses[courseId],
        completedCourses,
        totalCourses: courseIds.length,
        assignmentsFound,
        failedCourses,
      });
      return outcome;
    });
    const rows = perCourse.reduce(
      (acc, outcome) => (outcome.result ? mergeRows(acc, outcome.result.rows) : acc),
      emptyRows(),
    );
    const failures = perCourse.flatMap((outcome) => (outcome.failure ? [outcome.failure] : []));
    if (tablesSeen === 0) {
      throw new Error(
        "no course returned an assignment table; the session may have expired or the page changed",
      );
    }
    const upcoming = includePast
      ? rows.assignments
      : rows.assignments.filter((a) => Date.parse(a.due) >= at.getTime());
    upcoming.sort((a, b) => Date.parse(a.due) - Date.parse(b.due));
    return {
      semester: yearsem,
      courses,
      assignments: upcoming,
      unparsed: rows.unparsed,
      skipped: rows.skipped,
      failures,
    };
  }

  return { fetchRows, fetchSnapshot };
}
