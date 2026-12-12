import assert from "node:assert/strict";
import test from "node:test";
import { bangkokIso, eventBody, planSync, syncCalendar } from "../chrome-extension/calendar.js";
function assignment(id, due, title = `HW ${String(id)}`) {
    return {
        courseId: "1",
        assignmentId: String(id),
        title,
        url: `https://www.mycourseville.com/?q=courseville/worksheet/1/${String(id)}`,
        due,
    };
}
const COURSES = { 1: "Course One" };
const DUE = "2026-10-06T16:59:00.000Z"; // 23:59 in Bangkok
function snap(assignments) {
    return {
        semester: "2026/1", courses: COURSES, assignments,
        unparsed: 0, skipped: 0, failures: [], fetchedAt: 0,
    };
}
test("bangkokIso renders wall time with +07:00 offset", () => {
    assert.equal(bangkokIso(Date.parse(DUE)), "2026-10-06T23:59:00+07:00");
    assert.equal(bangkokIso(Date.parse(DUE) - 30 * 60_000), "2026-10-06T23:29:00+07:00");
});
test("eventBody is a 30-minute event ending at the due time", () => {
    const body = eventBody(assignment(1, DUE), COURSES);
    assert.equal(body.summary, "[Course One] HW 1");
    assert.equal(body.description, assignment(1, DUE).url);
    assert.equal(body.start.dateTime, "2026-10-06T23:29:00+07:00");
    assert.equal(body.end.dateTime, "2026-10-06T23:59:00+07:00");
});
test("planSync classifies create/update/skip/orphan", () => {
    const snapshot = snap([
        assignment(1, DUE),
        assignment(2, "2026-10-07T16:59:00.000Z"),
        assignment(3, DUE),
    ]);
    const state = {
        "1:1": { eventId: "e1", due: DUE, title: "HW 1" },
        "1:2": { eventId: "e2", due: DUE, title: "HW 2" },
        "1:9": { eventId: "e9", due: DUE, title: "HW 9" },
    };
    const { actions, orphans } = planSync(snapshot, state);
    assert.deepEqual(actions.map((a) => a.kind), ["skip", "update", "create"]);
    assert.deepEqual(orphans, ["1:9"]);
});
function fakeSync(opts = {}) {
    const calls = [];
    let created = 0;
    const request = async (token, method, path) => {
        calls.push({ token, method, path });
        if (opts.onRequest !== undefined) {
            const scripted = await opts.onRequest(token, method, path, calls.length);
            if (scripted !== null)
                return scripted;
        }
        if (path === "/users/me/calendarList") {
            return {
                status: 200,
                data: { items: opts.calendarFound === false ? [] : [{ id: "cal1", summary: "MCV Deadlines" }] },
            };
        }
        if (method === "POST") {
            created += 1;
            return { status: 200, data: { id: `ev-new-${String(created)}` } };
        }
        return { status: 200, data: {} };
    };
    const deps = {
        request,
        getToken: async () => "tok-1",
        refreshToken: async () => "tok-2",
        persist: opts.persistState ?? (async () => undefined),
    };
    return {
        calls,
        run: (snapshot, state, calendarId) => syncCalendar(deps, snapshot, state, calendarId, true),
    };
}
test("sync creates events, records state, and discovers the calendar", async () => {
    const { run, calls } = fakeSync();
    const outcome = await run(snap([assignment(1, DUE), assignment(2, DUE)]), {});
    assert.equal(outcome.calendarId, "cal1");
    assert.deepEqual((({ created, updated, skipped }) => ({ created, updated, skipped }))(outcome.results), { created: 2, updated: 0, skipped: 0 });
    assert.equal(outcome.state["1:1"]?.eventId, "ev-new-1");
    assert.ok(calls.some((c) => c.method === "POST" && c.path === "/calendars/cal1/events"));
});
test("second identical sync is a no-op", async () => {
    const { run, calls } = fakeSync();
    const snapshot = snap([assignment(1, DUE)]);
    const first = await run(snapshot, {}, "cal1");
    const postsBefore = calls.filter((c) => c.method === "POST").length;
    const second = await run(snapshot, first.state, "cal1");
    assert.equal(second.results.skipped, 1);
    assert.equal(second.results.created, 0);
    assert.equal(calls.filter((c) => c.method === "POST").length, postsBefore);
});
test("changed due time patches the existing event", async () => {
    const { run, calls } = fakeSync();
    const later = "2026-10-08T16:59:00.000Z";
    const state = { "1:1": { eventId: "e1", due: DUE, title: "HW 1" } };
    const outcome = await run(snap([assignment(1, later)]), state, "cal1");
    assert.equal(outcome.results.updated, 1);
    assert.ok(calls.some((c) => c.method === "PATCH" && c.path === "/calendars/cal1/events/e1"));
    assert.equal(outcome.state["1:1"]?.due, later);
});
test("update against a deleted event (404) recreates it", async () => {
    const { run } = fakeSync({
        onRequest: async (_token, method) => (method === "PATCH" ? { status: 404, data: {} } : null),
    });
    const state = { "1:1": { eventId: "gone", due: DUE, title: "HW 1" } };
    const outcome = await run(snap([assignment(1, "2026-10-08T16:59:00.000Z")]), state, "cal1");
    assert.equal(outcome.results.created, 1);
    assert.equal(outcome.results.updated, 0);
    assert.notEqual(outcome.state["1:1"]?.eventId, "gone");
});
test("401 refreshes the token once and retries", async () => {
    let posts = 0;
    const { run } = fakeSync({
        onRequest: async (token, method) => {
            if (method !== "POST")
                return null;
            posts += 1;
            return posts === 1 && token === "tok-1" ? { status: 401, data: {} } : null;
        },
    });
    const outcome = await run(snap([assignment(1, DUE)]), {}, "cal1");
    assert.equal(outcome.results.created, 1);
    assert.equal(posts, 2);
});
test("state is persisted after each successful mutation, so a failure resumes cleanly", async () => {
    const persisted = [];
    let posts = 0;
    const { run } = fakeSync({
        persistState: async (state) => { persisted.push(JSON.parse(JSON.stringify(state))); },
        onRequest: async (_token, method) => {
            if (method !== "POST")
                return null;
            posts += 1;
            return posts === 2 ? { status: 500, data: { error: { message: "boom" } } } : null;
        },
    });
    await assert.rejects(run(snap([assignment(1, DUE), assignment(2, DUE)]), {}, "cal1"), /HTTP 500|boom/);
    assert.equal(persisted.length, 1);
    assert.equal(persisted[0]?.["1:1"]?.eventId, "ev-new-1");
});
test("missing MCV Deadlines calendar gives an actionable error", async () => {
    const { run } = fakeSync({ calendarFound: false });
    await assert.rejects(run(snap([assignment(1, DUE)]), {}), /Create it once/);
});
