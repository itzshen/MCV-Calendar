// Mirror of src/mcvsync/dates.py: only the verified English format is parsed.
// Thai month names have no sample yet, so they return null like Python.

const MONTHS = new Map([
  ["january", 0],
  ["february", 1],
  ["march", 2],
  ["april", 3],
  ["may", 4],
  ["june", 5],
  ["july", 6],
  ["august", 7],
  ["september", 8],
  ["october", 9],
  ["november", 10],
  ["december", 11],
]);

const DUE_RE = /^(\d{1,2}) ([A-Za-z]+) (\d{4}) at (\d{1,2}):(\d{2})$/;
const BE_YEAR_MIN = 2400; // Buddhist Era years are >= 2400
const BE_OFFSET = 543;
const BANGKOK_OFFSET_MS = 7 * 60 * 60 * 1000; // Asia/Bangkok: UTC+7, no DST

export function parseDue(text) {
  if (!text || !text.trim()) {
    return null;
  }
  const match = DUE_RE.exec(text.replace(/^Due on /, "").trim());
  if (!match) {
    return null;
  }
  const month = MONTHS.get(match[2].toLowerCase());
  if (month === undefined) {
    return null;
  }
  let year = Number(match[3]);
  const day = Number(match[1]);
  const hour = Number(match[4]);
  const minute = Number(match[5]);
  if (year >= BE_YEAR_MIN) {
    year -= BE_OFFSET;
  }
  const utcMs = Date.UTC(year, month, day, hour, minute) - BANGKOK_OFFSET_MS;
  // Date.UTC silently rolls overflow values (e.g. 31 Feb); reject those.
  const check = new Date(Date.UTC(year, month, day, hour, minute));
  if (
    check.getUTCFullYear() !== year
    || check.getUTCMonth() !== month
    || check.getUTCDate() !== day
    || check.getUTCHours() !== hour
    || check.getUTCMinutes() !== minute
  ) {
    return null;
  }
  return new Date(utcMs);
}
