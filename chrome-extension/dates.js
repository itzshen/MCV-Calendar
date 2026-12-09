// Mirror of src/mcvsync/dates.py: only the verified English format is parsed.
const MONTHS = [
    "january", "february", "march", "april", "may", "june",
    "july", "august", "september", "october", "november", "december",
];
const DUE_RE = /^(\d{1,2}) ([A-Za-z]+) (\d{4}) at (\d{1,2}):(\d{2})$/;
const BANGKOK_MS = 7 * 3_600_000;
/** "Due on 06 October 2026 at 23:59" (Asia/Bangkok) -> Date, else null. */
export function parseDue(text) {
    const match = DUE_RE.exec(text.replace(/^Due on /, "").trim());
    if (match === null)
        return null;
    const [, dayS, monthS, yearS, hourS, minuteS] = match;
    if (dayS === undefined || monthS === undefined || yearS === undefined
        || hourS === undefined || minuteS === undefined) {
        return null;
    }
    const month = MONTHS.indexOf(monthS.toLowerCase());
    if (month === -1)
        return null;
    let year = Number(yearS);
    if (year >= 2400)
        year -= 543; // Buddhist Era -> CE
    const day = Number(dayS);
    const hour = Number(hourS);
    const minute = Number(minuteS);
    const utcMs = Date.UTC(year, month, day, hour, minute);
    const check = new Date(utcMs);
    // Date.UTC silently rolls overflows (31 Feb); reject those.
    const valid = check.getUTCFullYear() === year && check.getUTCMonth() === month
        && check.getUTCDate() === day && check.getUTCHours() === hour
        && check.getUTCMinutes() === minute;
    return valid ? new Date(utcMs - BANGKOK_MS) : null;
}
