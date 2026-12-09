import assert from "node:assert/strict";
import test from "node:test";

import { JSDOM } from "jsdom";

import {
  assignmentPageFromDocument,
  courseNames,
  currentSemesterFromDocument,
  latestSemester,
  loadMore,
  ParseError,
  semestersFromDocument,
} from "../parse.js";

function page(body, { loadMoreButton = true } = {}) {
  const html = `<table id="cv-assignment-table"><thead><th>x</th></thead><tbody>${body}</tbody></table>`
    + (loadMoreButton ? '<button id="courseville-assignment-list-loadmore"></button>' : "");
  return new JSDOM(html).window.document;
}

function row(id, title, due) {
  return `<tr><td>icon</td><td><a href="?q=courseville/worksheet/1/${id}">${title}</a></td>`
    + `<td class="cv-due-col"><div class="sr-only">${due}</div></td></tr>`;
}

test("courseNames maps cv_cid to trimmed title", () => {
  const names = courseNames(JSON.stringify({
    data: [
      { cv_cid: " 1 ", title: " Course One " },
      { title: "no id" },
      { cv_cid: "2", title: "Course Two" },
    ],
  }));
  assert.deepEqual(names, { 1: "Course One", 2: "Course Two" });
  assert.deepEqual(courseNames('{"data": []}'), {});
});

test("courseNames rejects bad input", () => {
  for (const text of ["", "not json", '{"other": []}', "[]"]) {
    assert.throws(() => courseNames(text), ParseError, text);
  }
});

test("assignmentPage parses a row into an assignment", () => {
  const parsed = assignmentPageFromDocument(page(
    row(42, "Homework 1", "Due on 06 October 2026 at 23:59"),
  ));
  assert.equal(parsed.hasTable, true);
  assert.equal(parsed.hasMore, true);
  assert.deepEqual(
    (({ shown, unparsed, skipped }) => ({ shown, unparsed, skipped }))(parsed.rows),
    { shown: 1, unparsed: 0, skipped: 0 },
  );
  assert.deepEqual(parsed.rows.assignments, [{
    courseId: "1",
    assignmentId: "42",
    title: "Homework 1",
    url: "https://www.mycourseville.com/?q=courseville/worksheet/1/42",
    due: "2026-10-06T16:59:00.000Z",
  }]);
});

test("unreadable due date is counted, not guessed", () => {
  const parsed = assignmentPageFromDocument(page(row(1, "x", "Due someday")));
  assert.deepEqual(parsed.rows.assignments, []);
  assert.deepEqual(
    (({ shown, unparsed, skipped }) => ({ shown, unparsed, skipped }))(parsed.rows),
    { shown: 1, unparsed: 1, skipped: 0 },
  );
});

test("row without a worksheet link is counted as skipped", () => {
  const parsed = assignmentPageFromDocument(page(
    '<tr><td>quiz</td><td><a href="?q=courseville/quiz/1">q</a></td></tr>',
  ));
  assert.deepEqual(parsed.rows.assignments, []);
  assert.equal(parsed.rows.shown, 1);
  assert.equal(parsed.rows.skipped, 1);
});

test("row with no due text is skipped, and no load-more button means hasMore false", () => {
  const parsed = assignmentPageFromDocument(
    page(row(1, "x", ""), { loadMoreButton: false }),
  );
  assert.equal(parsed.hasMore, false);
  assert.deepEqual(parsed.rows.assignments, []);
  assert.equal(parsed.rows.skipped, 1);
});

test("page without the table reports hasTable false and no rows", () => {
  const doc = new JSDOM("<html></html>").window.document;
  const parsed = assignmentPageFromDocument(doc);
  assert.equal(parsed.hasTable, false);
  assert.deepEqual(parsed.rows.assignments, []);
  assert.equal(parsed.rows.shown, 0);
});

test("latestSemester prefers the select's data-value (MCV current), else the first option", () => {
  const doc = new JSDOM(
    '<select id="all-yearsem-select" data-value="2026/1">'
    + '<option value="2027/2">2027/2</option>'
    + '<option value="2026/2">2026/2</option>'
    + '<option value="2026/1">2026/1</option>'
    + '<option value="2009/1">2009/1</option>'
    + "</select>",
  ).window.document;
  const semesters = semestersFromDocument(doc);
  assert.deepEqual(semesters.map((s) => s.value), ["2027/2", "2026/2", "2026/1", "2009/1"]);
  assert.equal(currentSemesterFromDocument(doc), "2026/1");
  assert.equal(latestSemester(semesters, currentSemesterFromDocument(doc)), "2026/1");

  const unmarked = new JSDOM(
    '<select id="all-yearsem-select">'
    + '<option value="2026/2"></option><option value="2026/1"></option>'
    + "</select>",
  ).window.document;
  assert.equal(currentSemesterFromDocument(unmarked), null);
  assert.equal(latestSemester(semestersFromDocument(unmarked), null), "2026/2");
  assert.equal(latestSemester([], null), null);
  assert.deepEqual(semestersFromDocument(new JSDOM("<p>x</p>").window.document), []);
});

test("loadMore parses success and all-done", () => {
  const more = loadMore(JSON.stringify({ status: 1, data: { html: "<tr></tr>" }, all: false, next: 10 }));
  assert.deepEqual(more, { html: "<tr></tr>", next: 10 });
  const done = loadMore(JSON.stringify({ status: 1, data: { html: "<tr></tr>" }, all: true }));
  assert.equal(done.next, null);
});

test("loadMore rejects bad responses", () => {
  const bad = [
    "not json",
    JSON.stringify({ status: 0, data: { html: "" } }),
    JSON.stringify({ status: 1, data: {} }),
    JSON.stringify({ status: 1, data: { html: "" }, all: false }),
  ];
  for (const text of bad) {
    assert.throws(() => loadMore(text), ParseError, text);
  }
});
