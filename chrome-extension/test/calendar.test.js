import assert from "node:assert/strict";
import test from "node:test";

import { bangkokIso, createCalendarSync, eventBody, planSync } from "../calendar.js";

function assignment(id, due, title = `HW ${id}`) {
  return {
    courseId: "1",
    assignmentId: String(id),
    title,
    url: `https://www.mycourseville.com/?q=courseville/worksheet/1/${id}`,
    due,
  };
}

const COURSES = { 1: "Course One" };
const DUE = "2026-10-06T16:59:00.000Z"; // 23:59 in Bangkok

test("bangkokIso renders wall time with +07:00 offset", () => {
  assert.equal(bangkokIso(Date.parse(DUE)), "2026-10-06T23:59:00+07:00");
  assert.equal(bangkokIso(Date.parse(DUE) - 30 * 60 * 1000), "2026-10-06T23:29:00+07:00");
});

test("eventBody is a 30-minute event ending at the due time", () => {
  const body = eventBody(assignment(1, DUE), COURSES);
  assert.equal(body.summary, "[Course One] HW 1");
  assert.equal(body.description, assignment(1, DUE).url);
  assert.equal(body.start.dateTime, "2026-10-06T23:29:00+07:00");
  assert.equal(body.end.dateTime, "2026-10-06T23:59:00+07:00");
});

test("planSync classifies create/update/skip/orphan", () => {
  const snapshot = {
    assignments: [
      assignment(1, DUE), // skip: unchanged
      assignment(2, "2026-10-07T16:59:00.000Z"), // update: due changed
      assignment(3, DUE), // create: new
    ],
  };
  const state = {
    "1:1": { eventId: "e1", due: DUE, title: "HW 1" },
    "1:2": { eventId: "e2", due: DUE, title: "HW 2" },
    "1:9": { eventId: "e9", due: DUE, title: "HW 9" },
  };
  const { actions, orphans } = planSync(snapshot, state);
  assert.deepEqual(actions.map((a) => a.type), ["skip", "update", "create"]);
  assert.deepEqual(orphans, ["1:9"]);
});

// Fake Calendar API. `overrides` may script per-call responses.
function fakeSync({ calendarFound = true, onRequest, persistState } = {}) {
  const calls = [];
  let created = 0;
  const request = async (token, method, path, body) => {
    calls.push({ token, method, path, body });
    if (onRequest) {
      const scripted = await onRequest(token, method, path, body, calls.length);
      if (scripted) return scripted;
    }
    if (path === "/users/me/calendarList") {
      return {
        status: 200,
        data: { items: calendarFound ? [{ id: "cal1", summary: "MCV Deadlines" }] : [] },
      };
    }
    if (method === "POST") {
      created += 1;
      return { status: 200, data: { id: `ev-new-${created}` } };
    }
    return { status: 200, data: {} };
  };
  const syncer = createCalendarSync({
    request,
    getToken: async () => "tok-1",
    refreshToken: async () => "tok-2",
    persistState,
  });
  return { syncer, calls };
}

test("sync creates events, records state, and discovers the calendar", async () => {
  const { syncer, calls } = fakeSync();
  const snapshot = { courses: COURSES, assignments: [assignment(1, DUE), assignment(2, DUE)] };
  const outcome = await syncer.sync({ snapshot, state: {} });
  assert.equal(outcome.calendarId, "cal1");
  assert.deepEqual(
    (({ created, updated, skipped }) => ({ created, updated, skipped }))(outcome.results),
    { created: 2, updated: 0, skipped: 0 },
  );
  assert.equal(outcome.state["1:1"].eventId, "ev-new-1");
  assert.equal(outcome.state["1:2"].due, DUE);
  assert.ok(calls.some((c) => c.method === "POST" && c.path === "/calendars/cal1/events"));
});

test("second identical sync is a no-op", async () => {
  const { syncer, calls } = fakeSync();
  const snapshot = { courses: COURSES, assignments: [assignment(1, DUE)] };
  const first = await syncer.sync({ snapshot, state: {}, calendarId: "cal1" });
  const postsBefore = calls.filter((c) => c.method === "POST").length;
  const second = await syncer.sync({ snapshot, state: first.state, calendarId: "cal1" });
  assert.equal(second.results.skipped, 1);
  assert.equal(second.results.created, 0);
  assert.equal(calls.filter((c) => c.method === "POST").length, postsBefore);
});

test("changed due time patches the existing event", async () => {
  const { syncer, calls } = fakeSync();
  const later = "2026-10-08T16:59:00.000Z";
  const snapshot = { courses: COURSES, assignments: [assignment(1, later)] };
  const state = { "1:1": { eventId: "e1", due: DUE, title: "HW 1" } };
  const outcome = await syncer.sync({ snapshot, state, calendarId: "cal1" });
  assert.equal(outcome.results.updated, 1);
  assert.ok(calls.some((c) => c.method === "PATCH" && c.path === "/calendars/cal1/events/e1"));
  assert.equal(outcome.state["1:1"].due, later);
});

test("update against a deleted event (404) recreates it", async () => {
  const { syncer } = fakeSync({
    onRequest: async (_token, method) => (method === "PATCH" ? { status: 404, data: {} } : null),
  });
  const snapshot = { courses: COURSES, assignments: [assignment(1, "2026-10-08T16:59:00.000Z")] };
  const state = { "1:1": { eventId: "gone", due: DUE, title: "HW 1" } };
  const outcome = await syncer.sync({ snapshot, state, calendarId: "cal1" });
  assert.equal(outcome.results.created, 1);
  assert.equal(outcome.results.updated, 0);
  assert.notEqual(outcome.state["1:1"].eventId, "gone");
});

test("401 refreshes the token once and retries", async () => {
  let posts = 0;
  const { syncer } = fakeSync({
    onRequest: async (token, method) => {
      if (method !== "POST") return null;
      posts += 1;
      return posts === 1 && token === "tok-1" ? { status: 401, data: {} } : null;
    },
  });
  const snapshot = { courses: COURSES, assignments: [assignment(1, DUE)] };
  const outcome = await syncer.sync({ snapshot, state: {}, calendarId: "cal1" });
  assert.equal(outcome.results.created, 1);
  assert.equal(posts, 2);
});

test("state is persisted after each successful mutation, so a failure resumes cleanly", async () => {
  const persisted = [];
  let posts = 0;
  const { syncer } = fakeSync({
    persistState: async (state) => { persisted.push(JSON.parse(JSON.stringify(state))); },
    onRequest: async (_token, method) => {
      if (method !== "POST") return null;
      posts += 1;
      return posts === 2 ? { status: 500, data: { error: { message: "boom" } } } : null;
    },
  });
  const snapshot = { courses: COURSES, assignments: [assignment(1, DUE), assignment(2, DUE)] };
  await assert.rejects(
    syncer.sync({ snapshot, state: {}, calendarId: "cal1" }),
    /HTTP 500|boom/,
  );
  assert.equal(persisted.length, 1);
  assert.equal(persisted[0]["1:1"].eventId, "ev-new-1");
});

test("missing MCV Deadlines calendar gives an actionable error", async () => {
  const { syncer } = fakeSync({ calendarFound: false });
  const snapshot = { courses: COURSES, assignments: [assignment(1, DUE)] };
  await assert.rejects(syncer.sync({ snapshot, state: {} }), /Create it once/);
});
