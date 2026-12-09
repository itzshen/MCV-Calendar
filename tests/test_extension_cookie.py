"""Offline tests for extension_cookie.py, the cURL parser, and resolve order.

Receiver tests use real loopback sockets on an ephemeral port; no Chrome,
no MCV network, and no real cookie values are involved.
"""

import getpass
import http.client
import json
import socket
import threading
from unittest.mock import patch

import pytest

from mcvsync import auth
from mcvsync.extension_cookie import (
    RECEIVER_PATH,
    RECEIVER_TOKEN,
    TOKEN_HEADER,
    ReceivedCookie,
    receive_extension_cookie,
)


def _free_port() -> int:
    """Return a currently-free loopback port (small race, fine for tests)."""
    sock = socket.socket()
    try:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])
    finally:
        sock.close()


def _post(
    port: int,
    body: bytes,
    *,
    path: str = RECEIVER_PATH,
    token: str | None = RECEIVER_TOKEN,
    origin: str = "chrome-extension://test-id",
) -> int:
    """POST to the receiver and return the HTTP status code."""
    headers = {"Content-Type": "application/json", "Origin": origin}
    if token is not None:
        headers[TOKEN_HEADER] = token
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request("POST", path, body=body, headers=headers)
        response = conn.getresponse()
        response.read()
        return response.status
    finally:
        conn.close()


def _valid_body() -> bytes:
    return json.dumps({"name": "SESSabc", "value": "fake-value"}).encode()


def _run_receiver(port: int, results: dict[str, object], timeout: float = 5.0) -> threading.Thread:
    """Start the receiver in a thread, recording its return value."""

    def target() -> None:
        results["cookie"] = receive_extension_cookie(timeout, port=port, skip_check=lambda: False)

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    return thread


def test_receiver_accepts_valid_post_and_shuts_down() -> None:
    port = _free_port()
    results: dict[str, object] = {}
    thread = _run_receiver(port, results)
    assert _post(port, _valid_body()) == 200
    thread.join(timeout=5)
    assert not thread.is_alive()
    assert results["cookie"] == ReceivedCookie("SESSabc", "fake-value")


def test_receiver_rejects_bad_requests_then_accepts_valid() -> None:
    port = _free_port()
    results: dict[str, object] = {}
    thread = _run_receiver(port, results)
    assert _post(port, _valid_body(), path="/elsewhere") == 404
    assert _post(port, _valid_body(), token="wrong-token") == 403
    assert _post(port, _valid_body(), origin="https://evil.example") == 403
    assert _post(port, b"not json") == 400
    assert _post(port, json.dumps({"name": "OTHER", "value": "x"}).encode()) == 400
    assert _post(port, _valid_body()) == 200
    thread.join(timeout=5)
    assert results["cookie"] == ReceivedCookie("SESSabc", "fake-value")


def test_receiver_timeout_and_skip_return_none() -> None:
    port = _free_port()
    assert receive_extension_cookie(0.2, port=port, skip_check=lambda: False) is None
    assert receive_extension_cookie(5.0, port=port, skip_check=lambda: True) is None


def test_parse_pasted_cookie_from_curl() -> None:
    bash = (
        "curl 'https://www.mycourseville.com/?q=courseville/ajax/x' "
        "-H 'Cookie: has_js=1; SESSabc=fake-val_1; _ga=xyz'"
    )
    assert auth.parse_pasted_cookie(bash, None) == ("SESSabc", "fake-val_1")
    assert auth.parse_pasted_cookie(bash, "SESSabc") == ("SESSabc", "fake-val_1")
    assert auth.parse_pasted_cookie(bash, "SESSother") is None
    assert auth.parse_pasted_cookie("no cookies here", None) is None


def test_resolve_prefers_env_and_never_starts_receiver(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MCV_SESSION", "env-value")
    with patch.object(
        auth, "receive_extension_cookie", side_effect=AssertionError("must not start")
    ):
        resolved = auth.resolve_session_cookie()
    assert (resolved.value, resolved.source) == ("env-value", "environment (MCV_SESSION)")


def test_resolve_uses_extension_when_env_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MCV_SESSION", raising=False)
    with patch.object(
        auth,
        "receive_extension_cookie",
        return_value=ReceivedCookie("SESSext", "ext-value"),
    ):
        resolved = auth.resolve_session_cookie()
    assert (resolved.value, resolved.cookie_name, resolved.source) == (
        "ext-value",
        "SESSext",
        "extension (Chrome helper)",
    )


def test_resolve_falls_back_to_curl_prompt(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MCV_SESSION", raising=False)
    monkeypatch.delenv("MCV_SESSION_COOKIE_NAME", raising=False)
    curl = "curl 'https://www.mycourseville.com/?q=x' -H 'Cookie: SESSabc=pasted-val'"
    with (
        patch.object(auth, "receive_extension_cookie", return_value=None),
        patch.object(getpass, "getpass", return_value=curl),
    ):
        resolved = auth.resolve_session_cookie()
    assert (resolved.value, resolved.cookie_name, resolved.source) == (
        "pasted-val",
        "SESSabc",
        "prompt (pasted cURL)",
    )


def test_resolve_falls_back_to_raw_prompt(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MCV_SESSION", raising=False)
    with (
        patch.object(auth, "receive_extension_cookie", side_effect=OSError("port busy")),
        patch.object(getpass, "getpass", return_value="raw-value"),
    ):
        resolved = auth.resolve_session_cookie()
    assert (resolved.value, resolved.source) == ("raw-value", "prompt")


def test_resolve_rejects_curl_without_session_cookie(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("MCV_SESSION", raising=False)
    with (
        patch.object(auth, "receive_extension_cookie", return_value=None),
        patch.object(
            getpass, "getpass", return_value="curl https://example.invalid -H 'Accept: */*'"
        ),
        pytest.raises(SystemExit, match="contained no session cookie"),
    ):
        auth.resolve_session_cookie()


def test_resolve_never_logs_the_value(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    secret = "super_secret_cookie_value"
    monkeypatch.delenv("MCV_SESSION", raising=False)
    with (
        patch.object(
            auth, "receive_extension_cookie", return_value=ReceivedCookie("SESSb", secret)
        ),
        caplog.at_level("DEBUG"),
    ):
        auth.resolve_session_cookie()
    assert all(secret not in record.getMessage() for record in caplog.records)
