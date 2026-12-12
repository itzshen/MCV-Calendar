# mcv-sync

Reads assignment deadlines from [MyCourseVille](https://www.mycourseville.com)
(Chulalongkorn University's LMS) and puts them on your calendar:

- **Python CLI** — list deadlines in the terminal and export an `.ics` file
  you can import into Google Calendar (or any iCalendar app).
- **Chrome extension** (`chrome-extension/`, Manifest V3) — fetches with your
  already-logged-in browser session and syncs directly to a dedicated
  "MCV Deadlines" Google Calendar: create / update / skip, so re-runs don't
  duplicate events. It can also re-sync automatically (off / 1h / 3h / 6h /
  12h, default 3h) and shows a badge with the number of deadlines due in the
  next 48 hours.

This is an unofficial, read-only, single-user tool. It reuses your own browser
session — there is **no password login** (MCV's old password endpoint is gone,
404). See [PLAN.md](PLAN.md) for the full design and
[AGENTS.md](AGENTS.md) for the project rules.

**Status:** P0–P5 (Python skeleton, cookie auth, date parsing, parsers,
load-more pagination, `.ics` export) and E0–E4 (extension skeleton, session
fetch, JS parsers, Calendar sync, alarms/polish) are done. P6 Google Calendar
sync is implemented in the extension, not in Python. Notion sync (P7,
optional) is **not** implemented.

## How it works

```
Python:    cli.py -> fetch.load(Samples | Live) -> parse.py -> Snapshot
           -> list table  |  ics.export_ics
Extension: fetch.js (session fetch) -> parse.js (offscreen DOMParser)
           -> calendar.js (Google Calendar API, chrome.identity)
```

- Courses for one semester come from MCV's JSON endpoint; assignments from
  each course page's server-rendered `table#cv-assignment-table`, including
  the "Load more items" batches (`loadmoreassignmentrows`).
- The due time is read from the page's accessible text
  (`Due on 06 October 2026 at 23:59`), in `Asia/Bangkok`.
- Each assignment becomes a 30-minute event ending at the due time, titled
  `[COURSE] Assignment title`, with the MCV link in the description. In the
  `.ics` export the `UID` is derived from the stable `course_id:assignment_id`
  key, so re-importing updates instead of duplicating, and a reminder fires
  one day before.
- Requests are polite by default: one semester at a time, a 3-second delay
  before each request (`--delay`), and load-more stops once a batch is
  entirely past due (unless `--include-past`).

## Python CLI

Requires Python 3.11+. On this Windows machine `python` is the Store stub —
use `py -3` instead (adjust for your platform).

```powershell
py -3 -m pip install -e ".[dev]"     # creates the `mcv-sync` entry point
py -3 -m mcvsync.cli --help
```

### Commands

| Command | What it does |
|---|---|
| `mcv-sync selftest-login` | Validate the MCV session cookie; print the semesters it can see |
| `mcv-sync list --semester 2026/1` | List upcoming assignments live (add `--include-past` for all) |
| `mcv-sync list --from-samples` | List from saved pages in `samples/`, offline, no cookie |
| `mcv-sync export --semester 2026/1 --out deadlines.ics` | Write an `.ics` file (default out: `deadlines.ics`) |
| `mcv-sync save-samples --semester 2026/1` | Save course/assignment pages to `samples/` for offline work |
| `mcv-sync save-samples --course-id <CV_CID>` | Save one course's assignments page |

`list` and `export` take exactly one of `--from-samples` or `--semester`.
All commands accept `--delay SECONDS` (default 3) and `-v`/`--verbose`.
Unparseable rows are never silently dropped: the summary counts rows with an
unreadable due date and rows with no worksheet link.

```powershell
py -3 -m mcvsync.cli selftest-login
py -3 -m mcvsync.cli list --semester 2026/1
py -3 -m mcvsync.cli export --semester 2026/1 --out deadlines.ics
py -3 -m mcvsync.cli list --from-samples   # after save-samples; samples/ is gitignored
```

### Authentication

The MCV session cookie is as sensitive as a password: it is held in memory
only, never printed, logged, saved to disk, or passed as a CLI flag. It is
resolved in this order:

1. **`MCV_SESSION` environment variable** — wins immediately, no waiting.
   (PowerShell: `$env:MCV_SESSION = '...'`; cmd: `set "MCV_SESSION=..."`.)
   The cookie name defaults to the known `SESS…` name; override with
   `MCV_SESSION_COOKIE_NAME`.
2. **MCV Cookie Helper extension** — the CLI listens on `127.0.0.1:18765`
   for up to 60 s (press Enter to skip). Load `src/extension/` unpacked via
   `chrome://extensions` in the Chrome profile where you are logged into MCV,
   then click it; it sends the `SESS…` cookie over loopback.
3. **Hidden prompt** — paste the raw cookie value, or a DevTools
   "Copy as cURL" command from a `?q=courseville/ajax/...` request (the
   `SESS…` pair is extracted from it).

If validation fails the response is saved to
`samples/debug_login_failure.html` and the run exits non-zero.

## Chrome extension

1. Log in to MyCourseVille in Chrome (that session is what the extension uses).
2. Open `chrome://extensions`, enable Developer mode, **Load unpacked**, and
   select the `chrome-extension/` folder.
3. Click the popup: **Fetch assignments**, then **Sync to Google Calendar**
   (signs in via `chrome.identity`). Set the automatic-sync interval in the
   popup if you don't want the default 3 hours.

The manifest ships with an OAuth `client_id` for `chrome.identity`. If you
fork this, replace `oauth2.client_id` in `chrome-extension/manifest.json`
with your own Google Cloud OAuth client (Chrome extension type) requesting
the `calendar.events` and `calendar.calendarlist` scopes.

Extension tests (Node, no network):

```powershell
npm install
npm test
```

## Development

```powershell
py -3 -m pip install -e ".[dev]"
py -3 -m ruff check src && py -3 -m ruff format --check src && py -3 -m mypy && py -3 -m pytest
```

Note: some parser tests read real pages from `samples/` (gitignored, never
committed), so on a fresh clone run `save-samples` first or those tests will
fail with missing files. Everything else runs offline with mocked responses.

Layout:

```
src/mcvsync/        auth, dates, fetch, parse, ics, models, cli
src/extension/      MCV Cookie Helper (sends the session cookie to the CLI)
src/tests/          Python tests            samples/  saved pages (gitignored)
chrome-extension/   MCV Sync extension (fetch + Google Calendar sync)
tests/              Extension tests
```

## Security & privacy

- Never commit or share: the session cookie, `samples/`, `*.ics` exports,
  `state.json`, `token.json`, `credentials.json`, `.env` — all are gitignored.
- To invalidate a leaked session, log out of MCV in the browser.
- MCV has no public student API; this scrapes your own signed-in pages, at
  low volume, for your own deadlines only. Don't redistribute scraped data.

## Limitations

- Due dates are parsed from the English accessible text
  (`Due on DD Month YYYY at HH:MM`, `Asia/Bangkok`). If MCV's wording or your
  UI language differs, those rows are counted and reported — never guessed.
- MCV markup can change; selectors live in `parse.py` / `parse.js` and
  failures are loud (specific error + saved HTML) rather than empty results.
- Notion sync (P7) is planned but not implemented.
