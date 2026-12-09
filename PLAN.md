# MCV → Calendar/Notion Sync: Project Plan & Agent Handoff

This document is the single source of truth for building the project. It is written so that a smaller coding model can execute one task at a time without needing the full conversation history. **Read the "Rules for the executing agent" section before doing anything.**

---

## 1. Goal

Build a tool that reads assignment deadlines from MyCourseVille (MCV, Chulalongkorn University's LMS) and creates or updates matching events in Google Calendar (primary target) and optionally Notion.

- **Version 1:** Python CLI. Exploratory, throwaway-friendly.
- **Final target:** Chrome extension (Manifest V3) that reuses the user's already-logged-in browser session, so it never handles a password.

## 2. Key constraints and facts

- MCV has no simple public API for students. (A community project mentions an official OAuth2 API at `/api/v1/public/get/*`, but it appears to require app registration. **Unverified; do not rely on it.**)
- The owner can open DevTools (Network tab) in their own browser, but the agent cannot see the browser. The agent learns page structure only from files saved in `samples/` or snippets the owner pastes.
- Most pages are **server-rendered HTML** (BeautifulSoup in Python, `DOMParser` in the extension), but the **course list comes from a JSON AJAX endpoint** (see 3c). Assignment data is still unverified; it may be HTML or JSON, and P2 decides.
- The main site looks Drupal-style (`?q=courseville/...` URLs and a `SESS…` session cookie). The old Laravel-style password login at `/api/chulalogin` **no longer exists (404)**, so password login is not used. See Section 3.0.
- Dates are likely Thai-formatted and may use the Buddhist Era (BE 2569 = 2026 CE). Timezone is `Asia/Bangkok` (UTC+7, no DST).
- Unofficial reference projects exist (`CEDT-Chula/mcv-api-python-unofficial` and a course-material downloader), but their login flow is outdated. **Do not `pip install` them and do not copy their code.** Their notes on course and page endpoints are still useful hints (Section 3c), and each hint must be verified against the live site.

## 3. Authentication and site structure

### 3.0 Current approach: reuse the browser's session cookie (verified)

**Password login is no longer used.** The login flows in 3a, 3b and 3c all request `/api/chulalogin`, which now returns **404** (tested by the owner on 2026-10-13: both variants failed at the first GET, before any password was sent). Those sections are kept for reference only and are **outdated for login**. Do not implement or reintroduce password login.

Verified from the owner's browser (DevTools, logged in):
- `GET https://www.mycourseville.com/?q=courseville&type=course&role=all` returns **200**, a document of about 7 kB: the logged-in course list page.
- Cookies sent: `SESSeb912a58562fbbdf6ad5e9a19524d1c0` (the login session), `has_js=1` (harmless UI flag), plus `_ga*` (Google Analytics) and `feedback-dialog`, which are irrelevant. There was **no** `laravel_session` or `XSRF-TOKEN`. The `HttpOnly`, `Secure` and `SameSite` columns were blank.
- The session cookie's expiry column was truncated; it appeared to start with `2026-10-1…`, so it may expire within days. Expect to refresh it often.
- Drupal derives this cookie name from the site's domain, so it should be stable, but make it configurable anyway.

How the Python prototype authenticates:
1. The owner logs in to MCV in their own browser and copies **only the value** of the `SESSeb912…` cookie (DevTools → Network → first request → Cookies tab).
2. Resolution order (P1c): (a) `MCV_SESSION` environment variable if set (cmd: `set "MCV_SESSION=..."`; PowerShell: `$env:MCV_SESSION='...'`) — wins immediately, no waiting; (b) otherwise the MCV Cookie Helper extension receiver: the program listens on `127.0.0.1:18765` for up to 60 s (Enter skips) while the owner clicks the extension in the Chrome profile they are logged into MCV with, which reads the cookie via `chrome.cookies` and POSTs it over loopback (in memory only); (c) otherwise a hidden `getpass` prompt accepting either the raw cookie value or a pasted Copy-as-cURL command (Network tab → right-click the `?q=courseville/ajax/...` request → Copy → Copy as cURL), from which the `SESS…` pair is extracted. The cookie name defaults to `SESSeb912a58562fbbdf6ad5e9a19524d1c0` and can be overridden with `MCV_SESSION_COOKIE_NAME` (for env/prompt sources; the extension sends whatever `SESS…` cookie it finds).
3. The code builds a `requests.Session`, sets that cookie for `www.mycourseville.com` plus `has_js=1`, GETs `/?q=courseville&type=course&role=all`, and validates that the response is a logged-in page.
4. If validation fails, raise `SessionExpiredError("MCV session is missing or expired. Log in in your browser and copy a fresh cookie value.")`. Do not retry, and never fall back to password login.

Validation: a logged-in page contains `select#all-yearsem-select` or a logout link (match by element or URL, not by English display text). **What a logged-out response looks like has not been observed yet.** On any validation failure, P1 saves the response HTML to `samples/debug_login_failure.html` (gitignored) so the owner can inspect it and the check can be made reliable.

**The session cookie is equivalent to a password.** Never print, log (not even partially), commit, or paste it. The owner should never screenshot the cookie Value column, and can log out of MCV in the browser to invalidate a leaked session.

### 3a. OUTDATED: login flow from the unofficial wrapper's README (`/api/chulalogin` returns 404)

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

### 3b. OUTDATED: login code from the wrapper (Variant A; `/api/chulalogin` returns 404)

**Do not implement the login steps below; see 3.0.** They are kept only as a record. The course-list HTML structure further down may also be stale; prefer the JSON endpoint in 3c and verify everything against saved samples.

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

### 3c. Third source: a newer parser (login OUTDATED; endpoint hints still useful)

A second, more recent parser (a course-material downloader) uses a simpler login and reveals real endpoints. Summarized in our own words; **do not copy its code** (no license was seen).

**Login (Variant B), OUTDATED, do not implement (404):**
1. `requests.Session()` with cookie `has_js=1`.
2. GET `https://www.mycourseville.com/` and keep the cookies.
3. GET `https://www.mycourseville.com/api/oauth/authorize?response_type=code&client_id=mycourseville.com&redirect_uri=https://www.mycourseville.com&login_page=itchula` and keep the cookies. (The OAuth authorize URL is a fixed, known string here, which resolves the README's vague step 5.)
4. GET `/api/chulalogin` and extract the token with the regex `<input type="hidden" name="_token" value="([A-Za-z0-9]+)">`.
5. POST `/api/chulalogin` with form data `{"username", "password", "_token"}` (no `remember`).
6. There is **no table-redirect step** in this variant; the POST response is itself the logged-in page. Success was detected by the text `Log out` in that response. **That check depends on the site's UI language** (a Thai UI would likely fail), so also verify with a follow-up GET `/` and look for a logout link by URL or element, not by display text.

**Endpoints this reveals (all relative to `https://www.mycourseville.com`):**
- Semester list: GET `/?q=courseville&type=course&role=all` (**verified**: 200 when logged in; the older form `/?type=course&role=all` from the reference code is unverified). The semesters are the `value` of each `<option>` in `select#all-yearsem-select` (unverified; confirm in the saved page).
- **Courses per semester (JSON, unverified on the live site):** POST `/?q=courseville/ajax/cvhomepanel_get_filter` with form data `{"yearsem": <value>, "role": "all", "type": "course"}`. The response is JSON shaped like `{"data": [ {...course...} ]}`. Course objects include at least `course_no`, `title` and `cv_cid`. **`cv_cid` is the course id.** No CSRF token was sent. P2 must save the raw JSON to reveal the other fields.
- Course page: GET `/?q=courseville/course/{cv_cid}`.
- The `?q=courseville/...` URL style is Drupal's clean-URL-off format, which confirms the Drupal guess.

**Course page structure hints (from the materials parser; assignments may follow similar conventions, but that is only a hypothesis):**
- materials area: `div.cvui-color-set-1-wrapper`
- rows are `tr` elements with `td[data-col="title"]` and `td[data-col="action"]`
- folders are `div.cv-course-home-folder-container` with `div[data-part="title"]`

**Implications:**
- The course list needs **no HTML parsing**: use the JSON endpoint. The homepage `data-info` parsing from 3b is no longer needed.
- In the extension, the same endpoint can be called with `fetch(..., {method: "POST", body: new URLSearchParams(...), credentials: "include"})`.
- Assignments live at `/?q=courseville/course/{cv_cid}/assignment` (see 3d).

**Not to copy from that parser:**
- Accepting the password as a CLI flag (`-p`), which leaks into shell history. Use `getpass` or an env var only.
- Keeping the password on the object, no request timeouts, and the English-only `Log out` check.
- Its default delay of 10 seconds applies to file downloads only; page requests were not throttled.

### 3d. Assignment table structure (verified from a DevTools screenshot of a real page)

**Page URL (confirmed):** `https://www.mycourseville.com/?q=courseville/course/{cv_cid}/assignment`. Course ids are not sequential or guessable, so always take them from the course JSON (3c), never generate them.

**Verified in a real saved file (`samples/assignments_86310.html`):** the assignment rows ARE present in the raw server-sent HTML. A browser without JavaScript only shows a "Preparing the content / loading" placeholder, and the page's XHR calls (`cvcoursemenu.js`, `cvpageassignment.js`, `getactivepanelcontent`, `refreshsider`, `fb_group_info`) carry no assignment data, so **do not fetch them or look for a data endpoint**. Parse the static HTML only. Verified details from the raw file:
- the title cell is `<td class="">` containing `<a href="?q=courseville/worksheet/{A}/{B}" target="_blank">TITLE</a>` followed by a `div.sr-only` about individual or group work;
- the out-date cell has a `div.sr-only` such as `Out on 15 September 2026` (CE year, no time) plus the visual badge;
- the due cell is `td.cv-due-col` with the visual badge, and its `div.sr-only` should read `Due on ... at HH:MM` (seen in DevTools; confirm it is present in the raw file, see P4);
- the raw HTML may have **no `<tbody>`** (DevTools inserts one automatically), so never depend on `tbody` in selectors.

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
- Anchor on structure first (`table#cv-assignment-table tr`, **without** `tbody`; skip header rows, which have no worksheet link), then apply a regex only to the small `sr-only` text inside the row, never to the whole page.
- Title and link: the `<a>` in the row whose `href` contains `courseville/worksheet/`. The href is **relative** (starts with `?q=`); resolve it with `urljoin("https://www.mycourseville.com/", href)`. Page content is Thai and English, so decode as UTF-8.
- Ids: the href path is `worksheet/{A}/{B}`. **Confirmed:** `A` (e.g. `86310`) is the course id, the same number as in the assignments page URL `/?q=courseville/course/86310/assignment`; `B` (e.g. `2176657`) is the assignment id. Dedup key: `A:B`.
- Due regex (English UI): `Due on (\d{1,2}) ([A-Za-z]+) (\d{4}) at (\d{1,2}):(\d{2})`, interpreted in `Asia/Bangkok`.
- Every assignment is expected to have a deadline, so a row with no due text at all is simply skipped. But if due text IS present and fails the regex (Thai UI or changed wording), skip the row, count it, and log a warning with the raw text. The CLI must print a summary such as "3 rows could not be parsed" so failures are never silent. Never guess a date.
- Skip rows that have no worksheet link.
- The `sr-only` text under the title says whether it is individual work; the group wording is unknown. Optional: store it as a note.
- The "Your Work" pencil icon seems to be orange or grey. Its meaning is unverified (possibly submittable vs. closed). Ignore it until a sample confirms it.
- The page lists old assignments too (including past due dates). Sync only assignments due now or later by default; add `--include-past` to override.
- The popover text `Due right after 23:59` suggests the deadline is the end of that minute, so use the stated time as the due time.

### 3e. Pagination: "Load more items" (verified from DevTools)

The assignments page only contains the **first 5 rows**. Under the table it shows a message like `Showing 5 items from 6 published items.` and a **Load more items** button. Verified on a course with 6 items and one with 83.

- **Endpoint:** `POST https://www.mycourseville.com/?q=courseville/ajax/loadmoreassignmentrows`
- **Form data:** `cv_cid=<course id>&next=<number of items already shown>`. The first call uses `next=5`; later calls use the `next` value returned by the previous response (10, 15, ...). Derive the first `next` from the number of data rows actually on the page, not from a hard-coded 5.
- **Response** (`Content-Type: application/json`):
  ```json
  {"status": 1,
   "data": {"html": "<tr>...</tr>"},
   "all": false,
   "next": 10,
   "loadmoremsg": "Showing 10 items from 83 published items."}
  ```
  - `data.html` holds **only the additional rows** (5 per call), in the same markup as the page rows in 3d (title link, `Out on ...` and `Due on ... at HH:MM` in `div.sr-only`, a `Submitted at ...` cell, and so on).
  - `all` is `true` when nothing remains. `next` and `loadmoremsg` were observed on responses where more items remain; treat them as optional when `all` is true. `loadmoremsg` is English text, so use it for sanity checks only, never for control flow.
  - Parse the fragment with the **same row parser** as the page; wrap it in `<table>...</table>` first because parsers tend to drop a bare `<tr>`.
- **Rows are sorted by due date, newest first**, so older assignments arrive in later batches. **Default behavior:** stop loading as soon as a loaded batch's last parsable row is already past due (everything after it is older). `--include-past` loads everything (an 83-item course needs about 16 calls).
- **Safety rules:** apply the request delay to every call; raise a specific error if `status` is not 1 or the body is not JSON; hard maximum of 50 calls per course; stop if `html` is empty or `next` does not advance. Send `X-Requested-With: XMLHttpRequest` and a `Referer` of the course's assignments page, as the site's own jQuery would (assumption; verify it works).
- **When to call the endpoint:** only when the first page shows that more items exist (the "Showing N items from M published items" message and/or the button). The exact markup of that message and button has **not** been seen in a saved file yet. It must come from a saved sample (see P4b); do not guess it.
- **Other item types:** some rows use a "?" icon instead of "HW" (quiz or survey). Their link pattern is unverified, so rows that lack a `courseville/worksheet/` link must be counted and reported, never silently dropped.
- **Submission status** is visible in the Feedbacks cell as `Submitted at <date time>` (a row with `-` has no submission). English text, so language-dependent. Not used yet.

---

## 4. Rules for the executing agent

1. **Never hard-code, log, print, or commit credentials, cookies, or tokens.** The MCV session cookie value is as sensitive as a password: read it only from the `MCV_SESSION` environment variable, the MCV Cookie Helper extension receiver in memory (loopback only, only while a command runs, P1c), or `getpass` (raw value or pasted cURL), never persisted to disk, never from a command-line flag, and never print or log it, not even partially. Add a `.gitignore` that excludes `.env`, `samples/`, `*.cookies`, `token.json`, `credentials.json`, and `state.json`.
2. **Do one task at a time.** Finish its acceptance criteria, then stop and report. Do not start the next task.
3. **Do not guess HTML structure.** Selectors must be written against real saved files in `samples/`. If a sample file is missing, stop and ask the user to provide it.
4. **Be polite to the server:** add a configurable delay between requests (default 3 seconds, adjustable with `--delay`), fetch only the current semester's courses, never loop-hammer, and cache fetched HTML to disk during development.
5. **Keep it simple:** standard library plus `requests`, `beautifulsoup4`, and `tzdata` (the Google/Notion client libraries arrive with P6/P7). No frameworks.
6. **Small files, typed functions, docstrings.** Parsing code must be pure functions (HTML string in, dataclasses out) so they are testable offline.
7. If something in this plan turns out to be wrong, **say so and propose a fix** rather than silently working around it.
8. Never scrape or send other students' data. Anonymize samples before sharing them anywhere.
9. **The agent never runs commands that use the real session cookie.** `MCV_SESSION` is set only in the owner's own terminal. The agent writes the code and offline tests (mocked responses or saved samples), then tells the owner which live command to run (for example `mcv-sync selftest-login`) and what to report back.
10. **Do not push.** Commits are fine; only push when the owner asks. Never commit secrets (see rule 1). See AGENTS.md.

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
    auth.py                # session-cookie auth -> requests.Session
    extension_cookie.py    # loopback receiver for MCV Cookie Helper (P1c)
    dates.py               # MCV due string -> aware datetime
    fetch.py               # HTTP, load(Samples | Live) -> Snapshot, save samples
    ics.py                 # .ics export
    models.py              # Assignment, Snapshot, Samples | Live union
    parse.py               # pure HTML/JSON -> dataclasses
    cli.py                 # argparse entry point
  tests/
    test_auth.py
    test_dates.py
    test_fetch.py
    test_ics.py
    test_parse.py
```

P6 and P7 add `gcal.py` / `notion.py` and their state store when implemented.

---

## 7. Phased task list

Each task has a goal, steps, and acceptance criteria. Complete in order.

### Phase 1: Python prototype

#### P0. Project skeleton
- Create the layout above, `pyproject.toml` (deps: `requests`, `beautifulsoup4`, `tzdata`), and `.gitignore` per Rule 1.
- **Done when:** `pip install -e .` works and `python -m mcvsync.cli --help` prints usage.

#### P1. Session-cookie authentication (`auth.py`)
Password login is gone (`/api/chulalogin` returns 404). Implement Section 3.0. **Delete the existing password-login code, the `MCV_USERNAME`/`MCV_PASSWORD` handling and the username prompt** (they stay in git history). Do not implement the outdated variants in 3a, 3b or 3c.
- `get_session_value() -> str`: read `MCV_SESSION` from the environment; if unset, prompt with `getpass`. Reject an empty value with a clear message.
- `make_session(value: str, cookie_name: str = DEFAULT_COOKIE_NAME) -> requests.Session`: set the cookie for `www.mycourseville.com` (path `/`), plus `has_js=1` and a realistic `User-Agent`. Allow overriding the cookie name with `MCV_SESSION_COOKIE_NAME`.
- `validate_session(session) -> list[str]`: GET `/?q=courseville&type=course&role=all` with a `timeout=`, then check for logged-in markers as described in 3.0. Return the semester values found, or raise `SessionExpiredError`. Map network failures to specific, clearly worded errors; never report them as "expired".
- On any validation failure, save the response HTML to `samples/debug_login_failure.html`.
- Never print or log the cookie value, not even partially. Log only the cookie name and the outcome.
- Offline unit tests for `validate_session` using mocked responses (no network, no real cookie).
- Keep the `selftest-login` CLI command name.
- **Done when:** `mcv-sync selftest-login` (run by the **owner**, not the agent) prints "OK: session valid" with the number of semesters found and the *names* (not values) of cookies in use; with a wrong value it prints the expiry message and exits non-zero; offline tests pass.

#### P1b. Automatic Chrome cookie fetch (`browser_cookies.py`)
Fetch the session cookie automatically from the owner's Chrome cookie store instead of manual DevTools copying. Resolution order: Chrome → `MCV_SESSION` → `getpass`.
- On Windows, scan Chrome profiles (`Default\Network\Cookies`, legacy `Default\Cookies`, `Profile N\...`) for an unexpired MCV `SESS…` cookie (name from `MCV_SESSION_COOKIE_NAME` or discovered by host `mycourseville.com`). Copy the (possibly locked) DB plus `-wal`/`-shm` sidecars to a temp dir, read, and delete — the value is held in memory only.
- Decrypt `v10` values: AES key from `Local State` (`os_crypt.encrypted_key`, base64, `DPAPI` prefix stripped) unwrapped with DPAPI (`CryptUnprotectData` via stdlib `ctypes`), then AES-256-GCM via `cryptography` (Windows-only dependency). Plaintext `value` rows (older Chrome) need no key.
- `v20` (Chrome app-bound encryption, ≥127) cannot be decrypted by another process: raise a specific error naming that fact — never attempt an elevation workaround — and let `auth.resolve_session_cookie()` fall back to env/`getpass`. Debug logging may show the 3-byte prefix category (`v10`/`v20`) only; never the value, key, or any partial secret.
- `selftest-login` additionally prints the cookie source (`browser (Chrome)` / `environment (MCV_SESSION)` / `prompt`) and the resolved cookie name.
- Offline tests only: fake SQLite DBs with real AES-GCM `v10` rows and a stubbed DPAPI step, expired/other-host rows, `v20` rejection, temp-copy behaviour, and resolution-order tests. The agent never runs the live fetch.
- Real-Chrome findings (owner-authorized fetch-only probe, 2026-12-09): while Chrome is running its `Cookies` DB is OS-locked — file copy, `mode=ro`, and `immutable=1` all fail — so auto-fetch only works with Chrome fully closed, and the error message now says so. The owner's `Local State` contains `app_bound_encrypted_key` (Chrome 158), so the MCV cookie is very likely `v20` and therefore **not decryptable** by Option A even with Chrome closed; prefix/decrypt remains unverified until the owner closes Chrome and reruns `selftest-login -v`.
- **Superseded by P1c below** (Option A blocked on Chrome 158). The DB-fetch implementation (`browser_cookies.py` + `cryptography`) was deleted in P1c Stage-4 cleanup after live verification; it remains recoverable from git history.

#### P1c. Cookie-helper extension + loopback receiver (`extension/`, `extension_cookie.py`)
Fetch the session cookie via a tiny MV3 extension instead of copying it manually. The extension runs inside Chrome, so `chrome.cookies.getAll()` returns the plaintext cookie (Chrome decrypts internally; `v20`/DB-lock/`HttpOnly` do not apply), and POSTs it to a one-shot Python receiver.
- `extension/manifest.json`/`popup.html`/`popup.js`: `cookies` permission; host permissions for MCV and `http://127.0.0.1:18765/*`. One button: find the unexpired `SESS…` cookie for `mycourseville.com` (prefer `www.`), POST `{name, value}` JSON with header `X-MCVSync-Token: mcv-sync-chrome-helper` (a non-secret anti-CSRF marker; a website cannot set custom headers without a CORS preflight). Popup shows outcome only, never the value. Install once per Chrome profile via `chrome://extensions` → Load unpacked.
- `extension_cookie.receive_extension_cookie(timeout=60)`: binds `127.0.0.1:18765` only, only during one resolve; validates path/token/origin/body-size/JSON (`SESS…` name, non-empty value); always shuts down afterwards; value in memory only, never logged. Enter-to-skip on Windows (`msvcrt.kbhit`); port-busy/timeout fall through.
- Resolution order in `auth.resolve_session_cookie()`: `MCV_SESSION` env (immediate win, no waiting) → extension receiver → hidden prompt accepting a raw value or a pasted Copy-as-cURL (pure parser `auth.parse_pasted_cookie`; cURL without a `SESS…` cookie is a clear one-shot error). Source label `extension (Chrome helper)`; `selftest-login` prints name + source as before.
- Offline tests: receiver over loopback sockets on ephemeral ports (accept/reject/keep-waiting, timeout, skip, shutdown), cURL parser cases with fake values, resolution order, secret-never-logged. No real Chrome/cookie used by the agent.
- The full-program extension remains PLAN Phase 2 (E0–E4) after Python P6; the helper's manifest/permissions/popup carry over, only the POST-to-receiver code is throwaway.
- **Done when:** the **owner**, with `MCV_SESSION` unset, runs `mcv-sync selftest-login`, clicks the extension, and sees `OK: session valid` with `Cookie source: extension (Chrome helper)`; Enter-to-skip reaches the prompt; then Stage-4 cleanup deletes `browser_cookies.py` + `cryptography` and this task is ticked.
- **Live-verified 2026-12-10:** owner's log shows `OK: session valid (54 semester(s) found)`, `Cookie source: extension (Chrome helper)`. Stage-4 cleanup done (DB-fetch module/tests and `cryptography` dependency removed). Note: initial "0 cookies found" in the extension was a wrong-profile install; the exact-name `cookies.get` fallback plus the fetch diagnostic in `popup.js` were added during troubleshooting and remain.
- **Done when:** `mcv-sync selftest-login` (run by the **owner** in a terminal with `MCV_SESSION` unset) prints "OK: session valid" with `Cookie source: browser (Chrome)`; on a `v20` Chrome it instead reports the app-bound error and falls back without printing any secret, and P1b is re-decided (B/C) rather than hacked around.

#### P2. Discovery: save raw HTML (`fetch.py`)
- With the validated session from P1 (the **owner** runs the live command; the agent writes the code and offline tests only, see Rule 9), fetch and save into `samples/`: the semester list page (`/?q=courseville&type=course&role=all`, verified), the raw course JSON, one course page, and one assignments page. An assignment detail page is not needed.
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
- `course_names(json_text) -> dict[str, str]` (`cv_cid -> title`, from the JSON in 3c)
- `parse_assignment_list(html) -> list[Assignment]`: select `table#cv-assignment-table tr` (no `tbody`, see 3d); skip rows with no worksheet link or no due text; count and warn on rows whose due text exists but fails to parse; take the title and href from the `<a>` whose href contains `courseville/worksheet/`; take the due text from `td.cv-due-col .sr-only`; take ids from `worksheet/{A}/{B}`; resolve the href with `urljoin`. Details in 3d.
- `parse_assignment_detail(html, ...) -> Assignment` (only if the list lacks the due date or description)
- Pure functions, tested against `samples/` files. If a field is not found, return `None` and never raise on missing optional fields.
- **Done when:** tests pass on all sample files and a CLI command `list` prints a table of upcoming assignments (due now or later) sorted by due date, with `--include-past` to show all.

#### P4b. Load-more pagination (`fetch.py`, `parse.py`)
Implement Section 3e in two steps. **Stop after step 1 and report.**

**Step 1 (small):** add `--course-id <cv_cid>` to `save-samples` so the owner can save the assignments page of one specific course (for example `samples/assignments_87247.html`). Do not run it (it needs the cookie). Tell the owner the exact command. The owner will run it for a course that has more than 5 assignments.

**Step 2 (after the owner confirms the sample exists):**
- Inspect that saved file to find how the page signals that more items exist (the `Showing N items from M published items` text and/or the `Load more items` button). Do not guess the markup. Report what you found.
- `load_more(json_text) -> Batch(html, next)`: pure function, raises a specific error on `status != 1` or invalid JSON; `next is None` means no batches remain.
- `fetch_rows(client, cv_cid, include_past, now) -> Rows`: parse the page rows, then load more per the rules in 3e (stop early when the batch is past due unless `include_past`; hard cap; delay on every call).
- Reuse the existing row parser on the fragment (wrapped in `<table>`). Report rows that have no `courseville/worksheet/` link instead of dropping them silently.
- `list` uses it for every course. If the number of rows parsed does not match the "published items" count when everything was loaded, print a warning.
- Offline tests only: build a fixture for the load-more response from the example in 3e (use made-up titles), plus tests for stop-early, the call cap and error handling. Never run live commands.
- **Done when:** tests pass, and the owner's live run `mcv-sync list --semester 2026/1 --include-past` shows every assignment that the browser shows for a course with 6 items (and one with many), while the default run loads only the batches needed.

#### P5. ICS export (`ics.py`)
- Generate a valid `.ics` with one `VEVENT` per assignment. Use a stable `UID` derived from the dedup key so re-imports update rather than duplicate.
- Event title: `[COURSE_NAME] Assignment title`. Put the MCV URL in the description. Default duration: a 30-minute event ending at the due time, or an all-day event if there is no time. Add a `VALARM` 1 day before.
- **Done when:** `python -m mcvsync.cli export --out deadlines.ics` produces a file that imports into Google Calendar correctly with the right times (verify manually).

#### P6. Google Calendar sync (`gcal.py`, `state.py`)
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

#### P7. Notion sync (optional, `notion.py`)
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
| What a logged-out or expired-session response looks like (to make the validation check reliable) | P1 |
| Whether the course JSON endpoint in 3c still works on the live site | P2 |
| Markup of the "Showing N items from M" message and the Load more button in a saved page | P4b |
| Whether "?" quiz or survey rows use a different link pattern than `courseville/worksheet/` | P4b |
| Whether the load-more request needs `X-Requested-With` or a `Referer` header | P4b |
| Full field list of the course JSON | P2 |
| Whether `td.cv-due-col .sr-only` with `Due on ... at HH:MM` is present in the raw saved HTML for every row (assignments are in the raw HTML, verified) | P4 |
| Whether the due text is always English (UI language) | P3 |
| Whether the session expires and how often | P1, E1 |
| Whether MV3 service workers can parse HTML (they have no DOM) | E2 |

## 9. Risks and notes

- **Terms of use:** this is an unofficial, read-only tool running with the student's own account. Keep the request volume tiny and do not redistribute scraped data. If an official API becomes available to students, prefer it.
- **robots.txt (checked 2026-12-10, owner-supplied):** the file is stock 2008 Drupal boilerplate. Its `Disallow` paths (admin, login, search, modules, etc.) do not include anything this tool fetches (everything is under `?q=courseville/...`). It does declare `Crawl-delay: 10`, aimed at web crawlers; our tools are faster than that (Python: 3s default per-request delay; extension: all courses concurrently, each lane sleeping before its requests). That is a deliberate deviation for a single-user, own-session tool — robots.txt conventions target public crawlers, not a student reading their own signed-in pages — kept honest by the volume limits above (current semester only, stop-early load-more, call caps). Revisit if MCV ever throttles us.
- **Fragility:** MCV markup can change. Keep selectors in one place and make parser failures loud (clear error plus saved HTML for debugging) rather than silently producing empty results.
- **Time zones:** always store aware datetimes. Never use naive `datetime.now()`.
- **Secrets:** treat `samples/`, `state.json`, and token files as sensitive.

## 10. Suggested prompt template for each task

> You are working on the `mcv-sync` project. Read `AGENTS.md` and `PLAN.md`, especially "Rules for the executing agent." Do ONLY task **<ID>**. Do not run anything that uses the real session cookie, and do not commit. Follow its steps and acceptance criteria exactly. Do not modify unrelated files. If you need information that isn't in the repo (e.g. a sample file), stop and tell me what's missing. When finished, summarize what you changed and how to verify it.

## 11. Progress checklist

- [x] P0 Skeleton
- [x] P1 Session-cookie auth
- [x] P1c Cookie-helper extension + receiver (live-verified by owner 2026-12-10)
- [x] P2 Save samples (user reviews)
- [x] P3 Date parsing
- [x] P4 Parsers
- [x] P4b Load-more pagination
- [x] P5 ICS export
- [x] P6 Google Calendar sync (done in E3 extension)
- [ ] P7 Notion sync (optional)
- [x] E0 Extension skeleton
- [x] E1 Session fetch
- [x] E2 JS parsers
- [x] E3 Calendar via identity
- [x] E4 Alarms and polish