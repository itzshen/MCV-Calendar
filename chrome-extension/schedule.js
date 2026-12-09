// Anchored auto-sync scheduling math (pure; background.js owns the alarms).
// Slots stay on cadence (12:00, 18:00, 00:00…) regardless of run duration;
// missed slots collapse into a single catch-up run.

export const RETRY_DELAY_MS = 15 * 60 * 1000;

export function anchoredNext(slotMs, intervalMinutes, nowMs) {
  const step = intervalMinutes * 60 * 1000;
  let next = slotMs;
  while (next <= nowMs) {
    next += step;
  }
  return next;
}

export function isDue(slotMs, nowMs) {
  return slotMs != null && nowMs >= slotMs;
}
