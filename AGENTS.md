# AGENTS.md

Project: **mcv-sync**. Reads assignment deadlines from MyCourseVille (MCV, Chulalongkorn University LMS) and syncs them to Google Calendar (later Notion). Python prototype first, then a Chrome extension.

The full plan, with endpoints, HTML structure, data model and task list, is in **PLAN.md**. Read it — especially §3 (site structure) and §11 (progress checklist, source of truth for status) — before starting any task. This file holds only the rules that always apply. P0–P5 are done; next is P6 unless §11 says otherwise.

## How to work

1. Do **one task at a time**, using the task IDs in PLAN.md (P0, P1, P2, ...). Do only the task you were given.
2. Meet the task's "Done when" criteria, then **stop and report**. Do not start the next task.
3. At the end, summarize: what files you changed, how to verify it, and anything that surprised you.
4. When finished, tick the task in the checklist at the bottom of PLAN.md.
5. If something in PLAN.md turns out to be wrong or missing, say so and propose a fix. Do not silently work around it.
6. If you need information that isn't in the repo (for example a sample HTML file), **stop and ask**. Do not invent it.

## Parallel work: prefer subagents

- **Prefer spawning subagents for parallelizable work inside the assigned task** — e.g. independent module/test investigations, separate parsers or test files, codebase exploration across modules. Launch independent subagents together in one turn rather than serially.
- Give each subagent a self-contained prompt: its bounded scope, expected output, and the hard rules below (especially: no live-cookie commands, no secrets, selectors only against `samples/`). A subagent with fresh context cannot be trusted to know them otherwise.
- Do **not** parallelize: sequential dependencies (a sample must exist before its parser; PLAN.md "stop after step 1" gates), overlapping edits to the same file, trivial one-file changes where spawning costs more than doing it, or the *next* PLAN task — rule 1 above still wins.
- The parent agent owns integration and verification: read subagent diffs/findings yourself and run the full Verify command before reporting. Subagent output is unverified until then.

## Hard rules

- **Do not push.** Commits are fine; only push when the owner asks.
- **Never hard-code, print, log or commit credentials, cookies or tokens.** The MCV session cookie value is as sensitive as a password: read it only from the `MCV_SESSION` environment variable, the MCV Cookie Helper extension receiver in memory (loopback only, only while a command runs, P1c), or a hidden `getpass` prompt (raw value or pasted cURL) — never from a command-line flag, never persisted to disk, and never print or log it, not even partially.
- **Password login is gone.** `/api/chulalogin` returns 404, so authentication uses the owner's browser session cookie (PLAN.md §3.0). Do not implement or reintroduce password login, and do not ask for the MCV username or password.
- **Never run commands that use the real session cookie** (parents or subagents). `MCV_SESSION` is set only in the owner's own terminal. Write the code and offline tests (mocked responses or files in `samples/`), then tell the owner which live command to run and what to report back.
- **Do not guess HTML or JSON structure.** Write selectors only against real files in `samples/`. You may read `samples/` locally to test; never paste their contents into chat or commit messages.
- **Do not `pip install` or copy code from the unofficial MCV wrapper repos.** PLAN.md describes the needed behavior; implement it yourself.
- **Be polite to the server.** Use a configurable delay between requests (default 3 seconds, `--delay` flag), fetch only current-semester courses, cache fetched pages to disk during development, and always set `timeout=` on requests.
- **Treat `samples/`, `state.json`, `token.json`, `credentials.json` and `.env` as sensitive.** They must stay in `.gitignore`.
- Catch specific exceptions and report the real cause. Never turn every failure into "wrong password".
- Never silently produce empty results. If a page doesn't look as expected, fail loudly and save the HTML for debugging.

## Architecture & conventions

- Flow: `cli.py` → `fetch.load(Samples | Live)` → pure parsers in `parse.py` → `Snapshot` (`models.py`) → `list` table or `ics.export_ics`. `auth.py` builds the session; `dates.py` parses due strings. New sync targets (P6/P7) plug in beside `ics.py`.
- Python 3.11+, standard library plus `requests`, `beautifulsoup4` and `tzdata`. No heavy frameworks, no new dependencies for a few lines.
- Parsers are **pure functions** (HTML or JSON text in, dataclasses out) so they can be tested offline against `samples/`. Keep all selectors and regexes in `parse.py` (dates in `dates.py`).
- Always use timezone-aware datetimes in `Asia/Bangkok`. Never use naive `datetime.now()`. `tzdata` is a dependency because Windows has no system timezone database.
- Open every file with `encoding="utf-8"` for both reading and writing (including saved HTML and JSON). Page content contains Thai text, and the Windows default encoding will corrupt it.
- Type hints and short docstrings on all public functions (ruff/mypy strict enforce this — see below).
- Layout: `src/mcvsync/` for code, `src/tests/` for Python tests, `tests/` for extension tests, `samples/` for saved pages (gitignored).

## Commands

On this Windows machine `python` is the Store stub (fails with exit 9009) — use `py -3`. (`pyproject.toml` sets pytest's `pythonpath = ["src"]`, so tests run without installing; the CLI / `mcv-sync` entry point needs the editable install.)

- Install (incl. dev tools): `py -3 -m pip install -e ".[dev]"`
- All tests: `py -3 -m pytest`
- One test file: `py -3 -m pytest src/tests/test_parse.py -q`
- Verify (required before a task is done): `py -3 -m ruff check src && py -3 -m ruff format --check src && py -3 -m mypy && py -3 -m pytest`
- Offline CLI (no cookie): `py -3 -m mcvsync.cli list --from-samples`
- CLI help: `py -3 -m mcvsync.cli --help`

The linter is the enforcement layer for the house rules above: `DTZ` bans naive datetimes, `T20` bans stray `print` (CLI exempt), `BLE` bans blind `except Exception`, `S` checks for leaked secrets, `FIX`/`ERA` ban TODO stubs and commented-out code, and `C90` caps branch complexity. Do not weaken `pyproject.toml` to make code pass; simplify the code instead.
