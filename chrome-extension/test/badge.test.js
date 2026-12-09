import assert from "node:assert/strict";
import test from "node:test";

import { countDueWithin, WINDOW_MS } from "../badge.js";

const NOW = Date.parse("2026-12-10T12:00:00.000Z");

function snapshot(...dues) {
  return { assignments: dues.map((due) => ({ due })) };
}

const iso = (ms) => new Date(ms).toISOString();

test("counts due now and within 48h, inclusive of both ends", () => {
  const got = countDueWithin(
    snapshot(iso(NOW), iso(NOW + WINDOW_MS), iso(NOW + 60 * 1000)),
    NOW,
  );
  assert.equal(got, 3);
});

test("excludes past, beyond-window, and unparseable dues", () => {
  const got = countDueWithin(
    snapshot(iso(NOW - 1), iso(NOW + WINDOW_MS + 1), "not-a-date"),
    NOW,
  );
  assert.equal(got, 0);
});

test("missing snapshot counts as zero", () => {
  assert.equal(countDueWithin(null, NOW), 0);
  assert.equal(countDueWithin({}, NOW), 0);
});
