// Mirror of src/mcvsync/parse.py. Row logic runs on a parsed Document so it
// works with DOMParser (offscreen document) and jsdom (tests) alike.

import { parseDue } from "./dates.js";
import { BASE_URL } from "./mcv.js";

export const TABLE_ID = "cv-assignment-table";
const WORKSHEET = "courseville/worksheet/";
const WORKSHEET_RE = /courseville\/worksheet\/(\w+)\/(\w+)/;
const LOADMORE_BUTTON_ID = "courseville-assignment-list-loadmore";

export class ParseError extends Error {}

function emptyRows() {
  return { assignments: [], shown: 0, unparsed: 0, skipped: 0 };
}

export function mergeRows(a, b) {
  return {
    assignments: [...a.assignments, ...b.assignments],
    shown: a.shown + b.shown,
    unparsed: a.unparsed + b.unparsed,
    skipped: a.skipped + b.skipped,
  };
}

function jsonObject(jsonText, what) {
  let payload;
  try {
    payload = JSON.parse(jsonText);
  } catch (err) {
    throw new ParseError(`${what}: invalid JSON: ${err.message}`);
  }
  if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
    throw new ParseError(`${what}: expected a JSON object`);
  }
  return payload;
}

export function courseNames(jsonText) {
  const payload = jsonObject(jsonText, "course list");
  const items = payload.data;
  if (!Array.isArray(items)) {
    throw new ParseError("course list: expected 'data' list");
  }
  const names = {};
  for (const item of items) {
    if (!item || typeof item !== "object") continue;
    const courseId = String(item.cv_cid ?? "").trim();
    if (!courseId) continue;
    names[courseId] = String(item.title ?? "").trim();
  }
  return names;
}

export function loadMore(jsonText) {
  const payload = jsonObject(jsonText, "load-more");
  if (payload.status !== 1) {
    throw new ParseError(`load-more failed with status=${payload.status}`);
  }
  const rows = payload.data && typeof payload.data === "object" ? payload.data.html : undefined;
  if (typeof rows !== "string") {
    throw new ParseError("load-more response has no data.html");
  }
  if (payload.all === true) {
    return { html: rows, next: null };
  }
  if (typeof payload.next !== "number") {
    throw new ParseError("load-more response has no numeric 'next'");
  }
  return { html: rows, next: payload.next };
}

function worksheetAnchor(tr) {
  for (const anchor of tr.querySelectorAll("a")) {
    const href = anchor.getAttribute("href");
    if (href && href.includes(WORKSHEET)) {
      return anchor;
    }
  }
  return null;
}

function srText(cell) {
  if (!cell) return "";
  const srOnly = cell.querySelector("div.sr-only");
  return srOnly ? srOnly.textContent.trim() : "";
}

// Returns an assignment, "skipped" (no worksheet link / no due text), or
// "unparsed" (due text present but unreadable).
function parseRow(tr) {
  const anchor = worksheetAnchor(tr);
  if (!anchor) return "skipped";
  const href = anchor.getAttribute("href");
  const match = href ? WORKSHEET_RE.exec(href) : null;
  if (!match) return "skipped";

  const dueText = srText(tr.querySelector("td.cv-due-col"));
  if (!dueText) return "skipped";
  const due = parseDue(dueText);
  if (!due) return "unparsed";

  return {
    courseId: match[1],
    assignmentId: match[2],
    title: anchor.textContent.trim(),
    url: new URL(href, `${BASE_URL}/`).toString(),
    due: due.toISOString(),
  };
}

function rowsFromTable(table) {
  const rows = emptyRows();
  for (const tr of table.querySelectorAll("tr")) {
    if (!tr.querySelector("td")) continue; // header row
    rows.shown += 1;
    const parsed = parseRow(tr);
    if (typeof parsed === "string") {
      rows[parsed] += 1;
    } else {
      rows.assignments.push(parsed);
    }
  }
  return rows;
}

export function semestersFromDocument(doc) {
  const list = doc.querySelector("select#all-yearsem-select");
  if (!list) {
    return [];
  }
  return [...list.querySelectorAll("option")]
    .map((option) => ({
      value: option.value.trim(),
      label: option.textContent.trim() || option.value.trim(),
      // defaultSelected reflects the server-set selected attribute; the live
      // `selected` property defaults to true for the first option regardless.
      selected: option.defaultSelected,
    }))
    .filter((option) => option.value);
}

// MCV writes its current semester into the select's data-value attribute
// (no option carries a selected attribute; the list is newest-first).
export function currentSemesterFromDocument(doc) {
  const value = doc.querySelector("select#all-yearsem-select")?.getAttribute("data-value");
  return value?.trim() || null;
}

export function latestSemester(semesters, current = null) {
  if (!semesters.length) {
    return null;
  }
  if (current && semesters.some((s) => s.value === current)) {
    return current;
  }
  return semesters[0].value;
}

export function assignmentPageFromDocument(doc) {
  const table = doc.querySelector(`table#${TABLE_ID}`);
  if (!table) {
    return { rows: emptyRows(), hasMore: false, hasTable: false };
  }
  return {
    rows: rowsFromTable(table),
    hasMore: doc.getElementById(LOADMORE_BUTTON_ID) !== null,
    hasTable: true,
  };
}
