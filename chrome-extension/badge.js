// Count of assignments due within the next 48 hours, for the action badge.

export const WINDOW_MS = 48 * 60 * 60 * 1000;

export function countDueWithin(snapshot, nowMs, windowMs = WINDOW_MS) {
  if (!snapshot || !Array.isArray(snapshot.assignments)) {
    return 0;
  }
  let count = 0;
  for (const assignment of snapshot.assignments) {
    const due = Date.parse(assignment.due);
    if (Number.isFinite(due) && due >= nowMs && due <= nowMs + windowMs) {
      count += 1;
    }
  }
  return count;
}
