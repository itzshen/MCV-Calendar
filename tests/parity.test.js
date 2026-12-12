import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { existsSync, readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { JSDOM } from "jsdom";
import { courseNames, parseDocument } from "../chrome-extension/parse.js";
// Parity oracle: run the Python parsers on the same gitignored samples/ files
// and require identical output. Skipped when samples are absent (fresh clone).
const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, "..");
const samplesDir = join(root, "samples");
const PYTHON_SCRIPT = [
    "import json",
    "from pathlib import Path",
    "from mcvsync.parse import assignment_page, course_names",
    "out = {'assignments': {}, 'courses': {}}",
    "for p in sorted(Path('samples').glob('assignments_*.html')):",
    "    html = p.read_text(encoding='utf-8')",
    "    page = assignment_page(html)",
    "    out['assignments'][p.name] = {",
    "        'has_more': page.has_more,",
    "        'has_table': 'id=\"cv-assignment-table\"' in html,",
    "        'shown': page.rows.shown, 'unparsed': page.rows.unparsed,",
    "        'skipped': page.rows.skipped,",
    "        'assignments': [",
    "            {'courseId': a.course_id, 'assignmentId': a.assignment_id,",
    "             'title': a.title, 'url': a.url, 'due': a.due.isoformat()}",
    "            for a in page.rows.assignments],",
    "    }",
    "for p in sorted(Path('samples').glob('courses_*.json')):",
    "    out['courses'][p.name] = course_names(p.read_text(encoding='utf-8'))",
    "print(json.dumps(out))",
].join("\n");
function pythonResults() {
    const raw = execFileSync("py", ["-3", "-c", PYTHON_SCRIPT], {
        cwd: root,
        env: { ...process.env, PYTHONPATH: "src" },
        encoding: "utf8",
        maxBuffer: 16 * 1024 * 1024,
    });
    return JSON.parse(raw);
}
function normalize(assignments) {
    return assignments.map((a) => ({ ...a, due: new Date(a.due).toISOString() }));
}
test("JS parsers match Python output on every saved sample", (t) => {
    if (!existsSync(samplesDir) || readdirSync(samplesDir).filter((f) => f.startsWith("assignments_")).length === 0) {
        t.skip("no samples/ files present");
        return;
    }
    const expected = pythonResults();
    for (const [name, want] of Object.entries(expected.assignments)) {
        const html = readFileSync(join(samplesDir, name), "utf8");
        const doc = new JSDOM(html).window.document;
        const got = parseDocument(doc).page;
        assert.equal(got.hasMore, want.has_more, `${name} hasMore`);
        assert.equal(got.hasTable, want.has_table, `${name} hasTable`);
        assert.equal(got.rows.shown, want.shown, `${name} shown`);
        assert.equal(got.rows.unparsed, want.unparsed, `${name} unparsed`);
        assert.equal(got.rows.skipped, want.skipped, `${name} skipped`);
        assert.deepEqual(normalize(got.rows.assignments), normalize(want.assignments), `${name} assignments`);
    }
    for (const [name, want] of Object.entries(expected.courses)) {
        const text = readFileSync(join(samplesDir, name), "utf8");
        assert.deepEqual(courseNames(text), want, `${name} courses`);
    }
});
