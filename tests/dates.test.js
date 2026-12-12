import assert from "node:assert/strict";
import test from "node:test";
import { parseDue } from "../chrome-extension/dates.js";
const BANGKOK = 7 * 3_600_000;
test("parses the verified English format as a Bangkok instant", () => {
    const cases = [
        ["Due on 10 November 2026 at 23:59", Date.UTC(2026, 10, 10, 23, 59) - BANGKOK],
        ["Due on 06 October 2026 at 23:59", Date.UTC(2026, 9, 6, 23, 59) - BANGKOK],
        ["Due on 9 September 2026 at 09:05", Date.UTC(2026, 8, 9, 9, 5) - BANGKOK],
        ["Due on 06 October 2569 at 23:59", Date.UTC(2026, 9, 6, 23, 59) - BANGKOK], // BE 2569 = CE 2026
    ];
    for (const [text, expected] of cases) {
        assert.equal(parseDue(text)?.getTime(), expected, text);
    }
});
test("unparseable text returns null, never a guessed date", () => {
    const cases = [
        "", "   ", "something else", "Due on 06 October 2026", "Due on 06 Octobor 2026 at 23:59",
        "Due on 31 February 2026 at 23:59",
        "Due on 06 ตุลาคม 2026 at 23:59", // Thai UI: no sample yet, mirrors Python
    ];
    for (const text of cases) {
        assert.equal(parseDue(text), null, text);
    }
});
