"""One-shot loopback receiver for the MCV Cookie Helper extension (P1c).

The extension (inside Chrome) reads the session cookie via
``chrome.cookies`` and POSTs it here. The receiver binds ``127.0.0.1``
only, only for the duration of one ``auth.resolve_session_cookie`` call,
validates token header/path/body, and is always shut down afterwards.
The cookie value is held in memory only and never logged. The shared
token is not a secret credential: its purpose is to stop websites from
POSTing here (custom headers trigger a CORS preflight they cannot pass).
"""

from __future__ import annotations

import json
import logging
import sys
import threading
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

log = logging.getLogger(__name__)

RECEIVER_HOST = "127.0.0.1"
RECEIVER_PORT = 18765
RECEIVER_PATH = "/mcv-session"
TOKEN_HEADER = "X-MCVSync-Token"  # noqa: S105 - header name, not a password
RECEIVER_TOKEN = "mcv-sync-chrome-helper"  # noqa: S105 - non-secret anti-CSRF marker
MAX_BODY_BYTES = 8192
MAX_VALUE_CHARS = 4096

if sys.platform == "win32":
    import msvcrt

    def enter_pressed() -> bool:
        """Return True (consuming the key) when Enter was just pressed."""
        return msvcrt.kbhit() and msvcrt.getwch() in "\r\n"

else:

    def enter_pressed() -> bool:
        """Return False on non-Windows platforms (no Enter-to-skip)."""
        return False


@dataclass(frozen=True)
class ReceivedCookie:
    """A cookie received from the extension: name plus value (never logged)."""

    name: str
    value: str


def _parse_payload(body: bytes) -> ReceivedCookie | None:
    """Validate a POST body; return the cookie or None (secret-free checks)."""
    try:
        data = json.loads(body.decode("utf-8"))
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    name = data.get("name")
    value = data.get("value")
    if not isinstance(name, str) or not isinstance(value, str):
        return None
    value = value.strip()
    if not name.startswith("SESS") or not value or len(value) > MAX_VALUE_CHARS:
        return None
    return ReceivedCookie(name, value)


def _validate_request(
    path: str, token: str | None, origin: str, length_raw: str
) -> tuple[int | None, int]:
    """Check path/token/origin/size; return ``(error_status, length)``."""
    if path != RECEIVER_PATH:
        return 404, 0
    if token != RECEIVER_TOKEN:
        return 403, 0
    if origin and not origin.startswith("chrome-extension://"):
        return 403, 0
    try:
        length = int(length_raw)
    except ValueError:
        return 400, 0
    if length < 0 or length > MAX_BODY_BYTES:
        return 413, 0
    return None, length


def _make_handler(
    state: dict[str, ReceivedCookie | None], received: threading.Event
) -> type[BaseHTTPRequestHandler]:
    """Build a request handler class bound to this receiver's state."""

    class Handler(BaseHTTPRequestHandler):
        """Accept exactly one validated cookie POST, then signal the waiter."""

        def log_message(self, _format: str, *_args: object) -> None:
            """Silence default request logging (keeps headers/bodies unlogged)."""

        def _reply(self, status: int) -> None:
            body = b'{"ok":true}' if status == 200 else b'{"ok":false}'
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            """Reject every non-POST request."""
            self._reply(404)

        def do_POST(self) -> None:
            """Validate token/origin/size/body, then record the cookie."""
            status, length = _validate_request(
                self.path,
                self.headers.get(TOKEN_HEADER),
                self.headers.get("Origin", ""),
                self.headers.get("Content-Length", ""),
            )
            if status is not None:
                self._reply(status)
                return
            cookie = _parse_payload(self.rfile.read(length) if length else b"")
            if cookie is None:
                self._reply(400)
                return
            state["cookie"] = cookie
            received.set()
            self._reply(200)

    return Handler


def receive_extension_cookie(
    timeout_seconds: float = 60.0,
    *,
    port: int = RECEIVER_PORT,
    skip_check: Callable[[], bool] | None = None,
) -> ReceivedCookie | None:
    """Wait up to ``timeout_seconds`` for the extension to POST the cookie.

    Returns ``None`` on timeout or when ``skip_check`` (Enter pressed, by
    default on Windows) fires. Raises ``OSError`` if the port cannot be
    bound. The server is always shut down before returning. ``port`` is
    overridable for tests; production must use ``RECEIVER_PORT`` (the port
    hard-coded in the extension).
    """
    state: dict[str, ReceivedCookie | None] = {"cookie": None}
    received = threading.Event()
    server = ThreadingHTTPServer((RECEIVER_HOST, port), _make_handler(state, received))
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
    thread.start()
    skip = skip_check or enter_pressed
    try:
        deadline = time.monotonic() + timeout_seconds
        while not received.wait(0.05):
            if skip() or time.monotonic() >= deadline:
                break
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
    cookie = state["cookie"]
    if cookie is not None:
        log.debug("extension receiver got cookie name=%s", cookie.name)
    return cookie
