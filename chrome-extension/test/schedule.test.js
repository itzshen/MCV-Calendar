import assert from "node:assert/strict";
import test from "node:test";

import { anchoredNext, isDue } from "../schedule.js";

const SLOT = Date.parse("2026-12-10T12:00:00.000Z"); // noon
const SIX_HOURS = 360;

test("next slot is one interval after the consumed slot", () => {
  assert.equal(
    anchoredNext(SLOT, SIX_HOURS, SLOT + 30 * 60 * 1000),
    Date.parse("2026-12-10T18:00:00.000Z"),
  );
});

test("a future slot is returned unchanged", () => {
  assert.equal(anchoredNext(SLOT, SIX_HOURS, SLOT - 60 * 60 * 1000), SLOT);
});

test("long-overdue slots collapse to the next future cadence slot", () => {
  assert.equal(
    anchoredNext(SLOT, SIX_HOURS, Date.parse("2026-12-11T13:00:00.000Z")),
    Date.parse("2026-12-11T18:00:00.000Z"),
  );
});

test("isDue is false for null and past slots not yet reached", () => {
  assert.equal(isDue(null, SLOT), false);
  assert.equal(isDue(SLOT + 1, SLOT), false);
  assert.equal(isDue(SLOT, SLOT), true);
});
