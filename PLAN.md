# MCV → Calendar/Notion Sync: Project Plan & Agent Handoff

This document is the single source of truth for building the project. It is written so that a smaller coding model can execute one task at a time without needing the full conversation history. **Read the "Rules for the executing agent" section before doing anything.**

---

## 1. Goal

Build a tool that reads assignment deadlines from MyCourseVille (MCV, Chulalongkorn University's LMS) and creates or updates matching events in Google Calendar (primary target) and optionally Notion.

- **Version 1:** Python CLI. Exploratory, throwaway-friendly.
- **Final target:** Chrome extension (Manifest V3) that reuses the user's already-logged-in browser session, so it never handles a password.

## 2. Key constraints and facts

- MCV has no simple public API for students. (A community project mentions an official OAuth2 API at `/api/v1/public/get/*`, but it appears to require app registration. **Unverified; do not rely on it.**)
- The user cannot open browser DevTools on their device, so exploration must be done by scripts that save raw HTML to disk, or via "Save page as" in the browser.
- Most pages are **server-rendered HTML** (BeautifulSoup in Python, `DOMParser` in the extension), but the **course list comes from a JSON AJAX endpoint** (see 3c). Assignment data is still unverified; it may be HTML or JSON, and P2 decides.
- MCV is described as Laravel-based on the login side. The `SESS…` cookie name hints that the main site may be Drupal-like. **This is a guess; verify from the saved HTML.**
- Dates are likely Thai-formatted and may use the Buddhist Era (BE 2569 = 2026 CE). Timezone is `Asia/Bangkok` (UTC+7, no DST).
- The reference unofficial wrapper is `CEDT-Chula/mcv-api-python-unofficial`. **Do not `pip install` it** (tiny project, would receive Chula credentials). Re-implement the ~30 lines of login from the flow below.

## 3. Known login flow (from the unofficial wrapper's README)

Cookies needed after login:

```json
{
  "laravel_session": "string",
  "XSRF-TOKEN": "string",
  "SESSeb912a58562fbbdf6ad5e9a19524d1c0": "string"
}
```

Steps (Python, `requests.Session()`):

1. Create a session.
2. GET the site root `https://www.mycourseville.com/` to receive `laravel_session`.
3. Parse the login page HTML for `<input type="hidden" name="_token" value="...">`. This is the CSRF token (README calls it `XSRF-TOKEN`).
4. POST credentials plus the token to `https://www.mycourseville.com/api/chulalogin` with the cookies set.
5. GET `https://www.mycourseville.com/api/`, find the link behind the `เข้าใช้งาน` button (usually `https://www.mycourseville.com/api/oauth/authorize?...`), and GET it. This sets the `SESS…` cookie.
6. The session is now authenticated. Fetch pages and parse the HTML.

### 3b. Second source: actual login code from the wrapper (more concrete than the README)

This is the working login class from the unofficial wrapper, summarized. It differs from the README in places. This is **Variant A**. A newer **Variant B** is in 3c; try B first and fall back to A (then the README flow) if it fails. Re-verify everything against the live site, since the code's age is unknown.

1. Create a `requests.Session()` and set the cookie `has_js=1` (a Drupal-style cookie, which supports the guess that the main site is Drupal).
2. GET `https://www.mycourseville.com/api/chulalogin` (the wrapper accidentally builds `//api/chulalogin` with a double slash; use a single slash).
3. Extract the CSRF token from that HTML with the regex `name="_token" value="(.+?)"`.
4. POST to `https://www.mycourseville.com/api/chulalogin` with form data:
   `{"username": <user>, "password": <pass>, "_token": <csrf>, "remember": "on"}`
   **This resolves the unknown form field names.** `remember` is probably unnecessary; omit it unless login fails without it.
5. The POST response is an HTML page containing a `<table>`. The redirect link is `table → 2nd <tr> → last <td> → <a href>`. GET that URL to finish the login (this is what sets the `SESS…` session cookie). This differs from the README's step 5 (which says to take the link from the `/api/` page's `เข้าใช้งาน` button). **P1 should log which of the two paths actually works.**
6. Validate by GETting `https://www.mycourseville.com/` and checking the page contains a logout control.

**Course list is on the homepage.** After login, `GET /` contains the courses, structured like this:

- each semester is `section.courseville-courseicongroup`
- its heading is `div.courseville-header`
- each course is a `div` with a `data-info` attribute (check what that attribute contains; it may hold the course id or URL)
- inside each course: `div[data-part="courseno"]` and `div[data-part="title"]`

Not covered by the wrapper: **assignment pages.** Their structure is still unknown and must come from saved samples.

**Flaws in the wrapper not to copy:**
- A blanket `except Exception` reports every failure (network, markup change) as "wrong password". Catch specific errors and report the real cause.
- If the POST response has no `<table>`, the code silently skips the redirect step and the validation, so it can return a session that isn't logged in. Always validate, and fail loudly.
- It stores the password on the object (`self.password`). Keep the password only in a local variable, and discard it after login.
- No timeouts on requests. Always pass `timeout=`.
- The `'logout' in text` check is loose. Prefer a specific logout link or element.

### 3c. Third source: a newer parser (Variant B, **try this first**)

A second, more recent parser (a course-material downloader) uses a simpler login and reveals real endpoints. Summarized in our own words; **do not copy its code** (no license was seen).

**Login (Variant B):**
1. `requests.Session()` with cookie `has_js=1`.
2. GET `https://www.mycourseville.com/` and keep the cookies.
3. GET `https://www.mycourseville.com/api/oauth/authorize?response_type=code&client_id=mycourseville.com&redirect_uri=https://www.mycourseville.com&login_page=itchula` and keep the cookies. (The OAuth authorize URL is a fixed, known string here, which resolves the README's vague step 5.)
4. GET `/api/chulalogin` and extract the token with the regex `<input type="hidden" name="_token" value="([A-Za-z0-9]+)">`.
5. POST `/api/chulalogin` with form data `{"username", "password", "_token"}` (no `remember`).
6. There is **no table-redirect step** in this variant; the POST response is itself the logged-in page. Success was detected by the text `Log out` in that response. **That check depends on the site's UI language** (a Thai UI would likely fail), so also verify with a follow-up GET `/` and look for a logout link by URL or element, not by display text.

**Endpoints this reveals (all relative to `https://www.mycourseville.com`):**
- Semester list: GET `/?type=course&role=all`. The semesters are the `value` of each `<option>` in `select#all-yearsem-select`.
- **Courses per semester (JSON):** POST `/?q=courseville/ajax/cvhomepanel_get_filter` with form data `{"yearsem": <value>, "role": "all", "type": "course"}`. The response is JSON shaped like `{"data": [ {...course...} ]}`. Course objects include at least `course_no`, `title` and `cv_cid`. **`cv_cid` is the course id.** No CSRF token was sent. P2 must save the raw JSON to reveal the other fields.
- Course page: GET `/?q=courseville/course/{cv_cid}`.
- The `?q=courseville/...` URL style is Drupal's clean-URL-off format, which confirms the Drupal guess.

**Course page structure hints (from the materials parser; assignments may follow similar conventions, but that is only a hypothesis):**
- materials area: `div.cvui-color-set-1-wrapper`
- rows are `tr` elements with `td[data-col="title"]` and `td[data-col="action"]`
- folders are `div.cv-course-home-folder-container` with `div[data-part="title"]`

**Implications:**
- The course list needs **no HTML parsing**: use the JSON endpoint. The homepage `data-info` parsing from 3b is no longer needed.
- In the extension, the same endpoint can be called with `fetch(..., {method: "POST", body: new URLSearchParams(...), credentials: "include"})`.
- Still unknown: where assignments and their deadlines live. Likely a section or link on the course page (or an AJAX endpoint). P2 must save the course page HTML and list its navigation links so the right URL can be identified.

**Not to copy from that parser:**
- Accepting the password as a CLI flag (`-p`), which leaks into shell history. Use `getpass` or an env var only.
- Keeping the password on the object, no request timeouts, and the English-only `Log out` check.
- Its default delay of 10 seconds applies to file downloads only; page requests were not throttled.

### 3d. Assignment table structure (verified from a DevTools screenshot of a real page)

**Page URL (confirmed):** `https://www.mycourseville.com/?q=courseville/course/{cv_cid}/assignment`. Course ids are not sequential or guessable, so always take them from the course JSON (3c), never generate them.

The assignments page contains this table, with the note "Assignments are sorted descendingly by due dates." above it:

```html
<table aria-label="Assignment list" title="Assignment list" id="cv-assignment-table" class="cvui-table cvui-table-striped cvui-rounded cvui-padded">
  <thead>...</thead>
  <tbody>
    <tr>
      <td>...type icon ("HW")...</td>
      <td class>
        <a href="?q=courseville/worksheet/86310/2176657" target="_blank">Assignment title text</a>
        <div class="sr-only">This assignment is for each individual student</div>
      </td>
      <td>...out date badge...</td>
      <td class="cv-due-col">
        <span class="courseville-post-date" aria-hidden="true">...visual month/day/year badge...</span>
        <span class="cv-fa-button" aria-hidden="true" data-toggle="popover" data-content="Due right after 23:59" ...>...</span>
        <div class="sr-only">Due on 06 October 2026 at 23:59</div>
      </td>
      <td>...your work (pencil icon)...</td>
      <td style="width:200px;">...feedbacks...</td>
    </tr>
    ...
```

Columns: type icon, Title, Out Date, Due Date, Your Work, Feedbacks. **One `tr` = one assignment.**

**Key finding: the due-date cell contains an accessible plain-text string**, `div.sr-only` with the text `Due on 06 October 2026 at 23:59` (day, full English month name, **CE year**, 24h time). Parse that string. Do NOT parse the visual badge (`span.courseville-post-date`), which is split into month/day/year pieces for display.

**Parsing rules:**
- Anchor on structure first (`table#cv-assignment-table tbody tr`), then apply a regex only to the small `sr-only` text inside the row, never to the whole page.
- Title and link: the `<a>` in the row whose `href` contains `courseville/worksheet/`. The href is **relative** (starts with `?q=`); resolve it with `urljoin("https://www.mycourseville.com/", href)`. Page content is Thai and English, so decode as UTF-8.
- Ids: the href path is `worksheet/{A}/{B}`. **Confirmed:** `A` (e.g. `86310`) is the course id, the same number as in the assignments page URL `/?q=courseville/course/86310/assignment`; `B` (e.g. `2176657`) is the assignment id. Dedup key: `A:B`.
- Due regex (English UI): `Due on (\d{1,2}) ([A-Za-z]+) (\d{4}) at (\d{1,2}):(\d{2})`, interpreted in `Asia/Bangkok`.
- Every assignment is expected to have a deadline, so a row with no due text at all is simply skipped. But if due text IS present and fails the regex (Thai UI or changed wording), skip the row, count it, and log a warning with the raw text. The CLI must print a summary such as "3 rows could not be parsed" so failures are never silent. Never guess a date.
- Skip rows that have no worksheet link.
- The `sr-only` text under the title says whether it is individual work; the group wording is unknown. Optional: store it as a note.
- The "Your Work" pencil icon seems to be orange or grey. Its meaning is unverified (possibly submittable vs. closed). Ignore it until a sample confirms it.
- The page lists old assignments too (including past due dates). Sync only assignments due now or later by default; add `--include-past` to override.
- The popover text `Due right after 23:59` suggests the deadline is the end of that minute, so use the stated time as the due time.

---

## 4. Rules for the executing agent

1. **Never hard-code, log, print, or commit credentials, cookies, or tokens.** Read the password via `getpass` or the `MCV_PASSWORD` env variable. Add a `.gitignore` that excludes `.env`, `samples/`, `*.cookies`, `token.json`, `credentials.json`, and `state.json`.
2. **Do one task at a time.** Finish its acceptance criteria, then stop and report. Do not start the next task.
3. **Do not guess HTML structure.** Selectors must be written against real saved files in `samples/`. If a sample file is missing, stop and ask the user to provide it.
4. **Be polite to the server:** add a configurable delay between requests (default 3 seconds, adjustable with `--delay`), fetch only the current semester's courses, never loop-hammer, and cache fetched HTML to disk during development.
5. **Keep it simple:** standard library plus `requests`, `beautifulsoup4`, `python-dateutil`, and the Google client libraries. No frameworks.
6. **Small files, typed functions, docstrings.** Parsing code must be pure functions (HTML string in, dataclasses out) so they are testable offline.
7. If something in this plan turns out to be wrong, **say so and propose a fix** rather than silently working around it.
8. Never scrape or send other students' data. Anonymize samples before sharing them anywhere.

---

## 5. Data model

```python
@dataclass
class Course:
    course_id: str        # MCV's cv_cid from the course JSON
    name: str
    semester: str | None
    url: str

@dataclass
class Assignment:
    course_id: str
    assignment_id: str    # stable id from the URL if available
    title: str
    url: str
    due: datetime         # timezone-aware, Asia/Bangkok; rows without a parsable due date are skipped
    description: str | None
```

**Dedup key:** `f"{course_id}:{assignment_id}"`. If MCV exposes no stable assignment id, fall back to a hash of `course_id + title`.

## 6. Repository layout

```
mcv-sync/
  README.md
  .gitignore
  pyproject.toml
  samples/                 # saved HTML, gitignored
  src/mcvsync/
    __init__.py
    auth.py                # login flow -> requests.Session
    fetch.py               # get course list / assignment pages, with disk cache
    parse.py               # pure HTML -> dataclasses
    dates.py               # Thai/BE date parsing -> aware datetimes
    models.py              # dataclasses above
    state.py               # dedup mapping store (state.json)
    outputs/
      ics.py               # .ics export
      gcal.py              # Google Calendar sync
      notion.py            # optional Notion sync
    cli.py                 # argparse entry point
  tests/
    test_parse.py
    test_dates.py
```

---

## 7. Phased task list

Each task has a goal, steps, and acceptance criteria. Complete in order.

### Phase 1: Python prototype

#### P0. Project skeleton
- Create the layout above, `pyproject.toml` (deps: `requests`, `beautifulsoup4`, `python-dateutil`), and `.gitignore` per Rule 1.
- **Done when:** `pip install -e .` works and `python -m mcvsync.cli --help` prints usage.

#### P1. Login (`auth.py`)
- Implement `login(username, password) -> requests.Session` following Section 3.
- Implement Variant B from Section 3c first, falling back to Variant A (3b) if it fails. The field names are `username`, `password` and `_token`; still confirm them by fetching the login page and printing the `<form>` and `<input>` names (never print values of password fields).
- Log which redirect path worked (table link from the POST response vs. the `/api/` page button), without logging URLs that contain tokens.
- Always validate the session afterward and raise a specific error on failure. Use `timeout=` on every request.
- Use a realistic `User-Agent`. Fail with a clear error if login does not produce the expected cookies.
- Credentials come from `getpass` or env vars only.
- **Done when:** a `--selftest-login` CLI command logs in and prints "OK" plus the *names* (not values) of cookies received.

#### P2. Discovery: save raw HTML (`fetch.py`)
- With the logged-in session, fetch and save into `samples/`: the semester list page (`/?type=course&role=all`), the raw course JSON, one course page, and one assignments page. An assignment detail page is not needed.
- Save the **raw JSON** from the course-list endpoint (3c) as `samples/courses_<yearsem>.json`, for the current semester only.
- The course page URL is `/?q=courseville/course/{cv_cid}`. Save one course page for reference.
- The assignments page URL is known: `/?q=courseville/course/{cv_cid}/assignment` (contains `table#cv-assignment-table`, see 3d). Fetch it for one or two current-semester courses and save as `samples/assignments_<cv_cid>.html`. Check whether the page lists all assignments or paginates.
- Name files clearly, e.g. `samples/course_list.html`. Add a `--save-samples` CLI flag.
- Log the URLs fetched (not cookies).
- **Done when:** `samples/` contains those pages and the user confirms the files open and show real content.
- **STOP here and report.** The user will review or anonymize the samples. Parsing begins only after samples exist.

#### P3. Date parsing (`dates.py`)
- Write `parse_mcv_datetime(text: str) -> datetime | None`. Primary format (verified, see 3d): the English accessible text `Due on 06 October 2026 at 23:59` (day, full English month name, CE year, 24h time), returned as an aware datetime in `Asia/Bangkok`. Do not parse the visual month/day badge.
- Handle Thai month names and BE→CE conversion (subtract 543 when year > 2400) **only if** a Thai-UI sample exists in `samples/`. Otherwise return `None` for unrecognized text and log a warning containing the raw text (no guessing).
- Add tests for every distinct format found in the samples.
- **Done when:** `pytest tests/test_dates.py` passes.

#### P4. Parsers (`parse.py`)
- `parse_course_list(json_text) -> list[Course]` (JSON from the endpoint in 3c)
- `parse_assignment_list(html) -> list[Assignment]`: select `table#cv-assignment-table tbody tr`; skip rows with no worksheet link or no due text; count and warn on rows whose due text exists but fails to parse; take the title and href from the `<a>` whose href contains `courseville/worksheet/`; take the due text from `td.cv-due-col .sr-only`; take ids from `worksheet/{A}/{B}`; resolve the href with `urljoin`. Details in 3d.
- `parse_assignment_detail(html, ...) -> Assignment` (only if the list lacks the due date or description)
- Pure functions, tested against `samples/` files. If a field is not found, return `None` and never raise on missing optional fields.
- **Done when:** tests pass on all sample files and a CLI command `list` prints a table of upcoming assignments (due now or later) sorted by due date, with `--include-past` to show all.

#### P5. ICS export (`outputs/ics.py`)
- Generate a valid `.ics` with one `VEVENT` per assignment. Use a stable `UID` derived from the dedup key so re-imports update rather than duplicate.
- Event title: `[COURSE] Assignment title`. Put the MCV URL in the description. Default duration: a 30-minute event ending at the due time, or an all-day event if there is no time. Add a `VALARM` 1 day before.
- **Done when:** `python -m mcvsync.cli export --out deadlines.ics` produces a file that imports into Google Calendar correctly with the right times (verify manually).

#### P6. Google Calendar sync (`outputs/gcal.py`, `state.py`)
- Use the Google Calendar API with OAuth (installed-app flow). Scope: `https://www.googleapis.com/auth/calendar.events`. Store the token in `token.json` (gitignored).
- Maintain `state.json`: `dedup_key -> {event_id, due_iso, title}`.
- Logic per assignment:
  - not in state: create the event and record it
  - in state with a changed due date or title: update the event
  - in state and unchanged: skip
  - in state but no longer on MCV: report only, do not delete automatically
- Support `--dry-run` that prints planned actions without calling the API.
- Use a dedicated calendar (e.g. "MCV Deadlines") rather than the primary calendar.
- **Done when:** running sync twice creates events the first time and does nothing the second time. Changing a due date in `state.json` simulates an update and triggers an update.

#### P7. Notion sync (optional, `outputs/notion.py`)
- Notion internal integration. Token via env var `NOTION_TOKEN`, database id via `NOTION_DB_ID`.
- Properties: Title, Course (select), Due (date), URL, Key (rich text, used for dedup via a query filter).
- Same create/update/skip logic as P6.
- **Done when:** a second run produces no duplicate pages.

### Phase 2: Chrome extension (Manifest V3)

Start only after Phase 1 parsing is solid. The parsing logic is ported to JS, and the login code disappears entirely because the browser already holds the session.

#### E0. Skeleton
- `manifest.json` (MV3): permissions `storage`, `alarms`, `identity`. Host permissions: `https://www.mycourseville.com/*` and `https://www.googleapis.com/*`.
- Service worker `background.js`, popup `popup.html` and `popup.js`, optional options page.
- **Done when:** the extension loads unpacked in `chrome://extensions` with no errors.

#### E1. Fetch with the user's session
- In the service worker, `fetch(url, {credentials: "include"})` against MCV pages. Detect a logged-out state (redirect to a login page) and show "Please log in to MyCourseVille" in the popup.
- **Done when:** the popup button "Fetch" retrieves the course list HTML when logged in, and shows a clear message when logged out.

#### E2. Port parsers to JS
- Use `DOMParser` (note: not available in service workers; use an offscreen document via `chrome.offscreen`, or run fetch and parse from the popup or a content script). Pick one approach and document it.
- Port `dates.py` logic (BE conversion, Thai months) with the same test cases (use Vitest or plain Node tests).
- **Done when:** the JS output matches the Python output on the same sample HTML files.

#### E3. Google Calendar via `chrome.identity`
- Use `chrome.identity.getAuthToken` (or `launchWebAuthFlow`) with an OAuth client created in Google Cloud Console. Same create/update/skip logic, with state in `chrome.storage.local`.
- **Done when:** the popup "Sync now" creates events once and is idempotent.

#### E4. Scheduling and polish
- `chrome.alarms` every few hours. Badge text shows the count of upcoming deadlines in the next 48 hours. Popup lists upcoming assignments and the last sync status and errors.
- **Done when:** the alarm fires, a sync runs unattended, and errors surface in the popup.

---

## 8. Known unknowns (must be resolved from real data)

| Unknown | Resolved in |
|---|---|
| Exact login form field names | P1 |
| Whether the assignments page paginates | P2 |
| Full field list of the course JSON | P2 |
| Where assignments and due dates live in the HTML, and whether a separate detail page is needed | P2, P4 |
| Whether the due text is always English (UI language) | P3 |
| Whether the session expires and how often | P1, E1 |
| Whether MV3 service workers can parse HTML (they have no DOM) | E2 |

## 9. Risks and notes

- **Terms of use:** this is an unofficial, read-only tool running with the student's own account. Keep the request volume tiny and do not redistribute scraped data. If an official API becomes available to students, prefer it.
- **Fragility:** MCV markup can change. Keep selectors in one place and make parser failures loud (clear error plus saved HTML for debugging) rather than silently producing empty results.
- **Time zones:** always store aware datetimes. Never use naive `datetime.now()`.
- **Secrets:** treat `samples/`, `state.json`, and token files as sensitive.

## 10. Suggested prompt template for each task

> You are working on the `mcv-sync` project. Read `mcv-calendar-sync-plan.md`, especially "Rules for the executing agent." Do ONLY task **<ID>**. Follow its steps and acceptance criteria exactly. Do not modify unrelated files. If you need information that isn't in the repo (e.g. a sample file), stop and tell me what's missing. When finished, summarize what you changed and how to verify it.

## 11. Progress checklist

- [x] P0 Skeleton
- [ ] P1 Login
- [ ] P2 Save samples (user reviews)
- [ ] P3 Date parsing
- [ ] P4 Parsers
- [ ] P5 ICS export
- [ ] P6 Google Calendar sync
- [ ] P7 Notion sync (optional)
- [ ] E0 Extension skeleton
- [ ] E1 Session fetch
- [ ] E2 JS parsers
- [ ] E3 Calendar via identity
- [ ] E4 Alarms and polish