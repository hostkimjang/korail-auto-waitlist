from __future__ import annotations

import ast
import asyncio
import base64
import inspect
import json
import shutil
import subprocess
from collections.abc import Callable
from contextlib import suppress
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock, call

import pytest
from pydoll.connection.connection_handler import ConnectionHandler
from pydoll.elements.web_element import WebElement
from websockets.protocol import State

import rail_waitlist.korail_pydoll_auth_actor as auth_actor_module
import rail_waitlist.korail_pydoll_auth_contracts as auth_contracts_module
import rail_waitlist.korail_pydoll_browser as browser_module
from rail_waitlist.korail_pydoll_browser import (
    KorailCredentialInput,
    PydollKorailBrowserClient,
    _PydollSession,
)
from rail_waitlist.korail_sidecar.browser_contracts import (
    BrowserProtectionDetected,
    BrowserRateLimited,
    BrowserSourceUnavailable,
)
from rail_waitlist.korail_sidecar.browser_service_availability import BrowserProviderUnavailable
from rail_waitlist.korail_sidecar.provider_cooldown import (
    MemoryProviderCooldown,
    ProviderCooldownDeferred,
    RedisProviderCooldown,
)
from rail_waitlist.korail_sidecar.pydoll import dynpath_install_forensics as dynpath_forensics
from rail_waitlist.korail_sidecar.pydoll import login_page_forensics as page_forensics
from rail_waitlist.korail_sidecar.pydoll import login_submission_context as observation_module
from rail_waitlist.korail_sidecar.pydoll import login_submission_pacing as pacing_module
from rail_waitlist.korail_sidecar.pydoll.cdp_stealth import stack_stealth_probe_source
from rail_waitlist.korail_sidecar.pydoll.login_click_observability import (
    MODAL_DOM_PROBE_SCRIPT,
    MODAL_DOM_PROBE_TIMEOUT_MS,
    POST_CLICK_DOM_SNAPSHOT_DELAY_SECONDS,
    POST_CLICK_DOM_SNAPSHOT_SCRIPT,
    POST_CLICK_DOM_SNAPSHOT_TIMEOUT_MS,
)
from rail_waitlist.korail_sidecar.pydoll.login_driver import login_step
from rail_waitlist.korail_sidecar.pydoll.login_submission import (
    LoginRequestDiagnostic,
    PydollLoginResponseUnavailable,
    PydollLoginSubmission,
)
from rail_waitlist.korail_sidecar.pydoll.login_submission_pacing import (
    LoginSubmissionPurpose,
    login_submission_pacing,
)
from rail_waitlist.korail_sidecar.pydoll.page_contracts import PageContextLost, PydollPageSnapshot


@pytest.mark.parametrize(
    ("status", "mime", "body", "expected", "body_reads"),
    [
        (200, "application/json", '{"strResult":"SUCC"}', "authenticated", 1),
        (200, "text/html; charset=utf-8", '{"strResult":"SUCC"}', "authenticated", 1),
        (200, " TEXT/HTML ; charset=UTF-8", '{"strResult":"SUCC"}', "authenticated", 1),
        (200, "text/html", '{"strResult":"SUCC","h_msg_cd":""}', "authenticated", 1),
        (200, "text/html", '{"strResult":"SUCC","h_msg_cd":null}', "authenticated", 1),
        (
            200,
            "text/html",
            '{"strResult":"SUCC","h_msg_cd":"WRT300004"}',
            "logged_out",
            1,
        ),
        (
            200,
            "application/json",
            '{"strResult":"SUCC","h_msg_cd":"WRT300004"}',
            "logged_out",
            1,
        ),
        (200, "text/html", '{"strResult":"FAIL"}', "logged_out", 1),
        (200, "text/html", "<html>Temporary error</html>", "source_unavailable", 1),
        (200, "text/html", '{"strResult":', "source_unavailable", 1),
        (200, "application/json", '{"strResult":', "source_unavailable", 1),
        (200, "text/html", "null", "source_unavailable", 1),
        (200, "text/html", "[]", "source_unavailable", 1),
        (200, "text/html", '"SUCC"', "source_unavailable", 1),
        (200, "text/html", "{}", "source_unavailable", 1),
        (200, "text/html", '{"strResult":1}', "source_unavailable", 1),
        (200, "text/html", '{"strResult":"SUCC","h_msg_cd":0}', "source_unavailable", 1),
        (200, "text/html", '{"strResult":"SUCC","h_msg_cd":{}}', "source_unavailable", 1),
        (
            200,
            "text/html",
            '{"errCode":"macro_err1","errMsg":"fixture-private-message"}',
            "source_unavailable",
            1,
        ),
        (200, "text/plain", '{"strResult":"SUCC"}', "source_unavailable", 0),
        (200, "", '{"strResult":"SUCC"}', "source_unavailable", 0),
        (200, "text/html-other", '{"strResult":"SUCC"}', "source_unavailable", 0),
        (429, "text/html", '{"strResult":"SUCC"}', "rate_limited", 0),
        (403, "text/html", '{"strResult":"SUCC"}', "protected", 0),
        (500, "text/html", '{"strResult":"SUCC"}', "source_unavailable", 0),
    ],
    ids=(
        "json-authenticated",
        "official-html-json-authenticated",
        "mime-case-and-parameters",
        "empty-message-code-authenticated",
        "null-message-code-authenticated",
        "official-html-json-logged-out",
        "json-logged-out",
        "explicit-failure",
        "html-error-page",
        "invalid-html-json",
        "invalid-json",
        "null-payload",
        "array-payload",
        "scalar-payload",
        "missing-result",
        "non-string-result",
        "numeric-message-code",
        "object-message-code",
        "protection-error-code-is-observed",
        "unsupported-mime",
        "missing-mime",
        "mime-prefix-is-not-html",
        "rate-limit-precedes-body",
        "protection-precedes-body",
        "server-error-precedes-body",
    ),
)
@pytest.mark.asyncio
async def test_official_session_probe_executes_json_mime_and_failure_boundaries(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    status: int,
    mime: str,
    body: str,
    expected: str,
    body_reads: int,
) -> None:
    """Execute the production browser script with fixture fetch, without network I/O."""

    caplog.set_level("INFO")
    expected_value: dict[str, object] = {"outcome": expected}
    if "errCode" in body:
        expected_value["err_code"] = "macro_err1"
    node = shutil.which("node")
    if node is None:
        # make verify-api installs the browser extra, whose pinned Playwright
        # runtime already includes Node. This regression must not silently skip.
        from playwright._impl._driver import compute_driver_executable

        node, _ = compute_driver_executable()
        assert Path(node).is_file(), "The browser verification runtime must include Node.js"
    session = _PydollSession("https://www.korail.com/ticket/search/general", 1000, True)
    harness = """
        const fs = require('node:fs');
        const vm = require('node:vm');
        const fixture = JSON.parse(fs.readFileSync(0, 'utf8'));
        let calls = 0;
        let reads = 0;
        const context = {
          fetch: async (url, options) => {
            calls++;
            if (url !== '/ebizweb/common/loginCheck?Device=BH&Version=999999999'
                || options.method !== 'GET' || options.credentials !== 'same-origin'
                || options.cache !== 'no-store') throw new Error('Unexpected probe');
            return {
              status: fixture.status,
              ok: fixture.status >= 200 && fixture.status < 300,
              headers: { get: name => name === 'content-type' ? fixture.mime : null },
              json: async () => { reads++; return JSON.parse(fixture.body); },
            };
          },
        };
        Promise.resolve(vm.runInNewContext(fixture.script, context, { timeout: 1000 }))
          .then(value => process.stdout.write(JSON.stringify({ value, calls, reads })))
          .catch(() => { process.exitCode = 1; });
    """
    executions: list[str] = []

    async def execute(script: str, **kwargs: object) -> dict[str, object]:
        assert kwargs == {"return_by_value": True, "await_promise": True, "timeout": 1000}
        completed = await asyncio.to_thread(
            subprocess.run,
            [node, "-e", harness],
            input=json.dumps({"script": script, "status": status, "mime": mime, "body": body}),
            text=True,
            capture_output=True,
            # 30s covers node cold start and transient CPU contention under
            # full-suite load; the 5s cap flaked intermittently (card
            # t_e60b0849, same cold-start class as card t_e5c1bb1e).
            timeout=30,
            check=True,
        )
        result = json.loads(completed.stdout)
        assert result == {"value": expected_value, "calls": 1, "reads": body_reads}
        executions.append(expected)
        return {"result": {"result": {"value": result["value"]}}}

    monkeypatch.setattr(session._login_driver, "_execute_script", execute)
    if expected in {"authenticated", "logged_out"}:
        assert await session._probe_official_authenticated_session() is (
            expected == "authenticated"
        )
    else:
        error_type = {
            "source_unavailable": BrowserSourceUnavailable,
            "rate_limited": BrowserRateLimited,
            "protected": BrowserProtectionDetected,
        }[expected]
        with pytest.raises(error_type):
            await session._probe_official_authenticated_session()
    assert executions == [expected]
    probe_logs = [
        row.getMessage()
        for row in caplog.records
        if "login session probe response" in row.getMessage()
    ]
    if "err_code" in expected_value:
        assert probe_logs == [
            "KORAIL login session probe response outcome=source_unavailable "
            "login_err_codes=('macro_err1',)"
        ]
    else:
        assert probe_logs == []
    assert "fixture-private-message" not in caplog.text
    completed_logs = [
        row.getMessage()
        for row in caplog.records
        if "login session probe completed" in row.getMessage()
    ]
    assert completed_logs == [f"KORAIL login session probe completed outcome={expected}"]


def _credential() -> KorailCredentialInput:
    return KorailCredentialInput(
        login_id="fixture-account",
        password="fixture-password",
        version="credential-v1",
    )


def _login_post_data() -> str:
    return json.dumps(
        {
            "UserId": "fixture-account",
            "selInputFlg": "2",
            "hidMemberFlg": "1",
            "txtDv": "2",
            "encUserId": "fixture-private-encrypted-account",
            "keyname": "fixture-private-key",
            "encUserPwd": "fixture-private-encrypted-password",
            "useKeySec": "N",
            "deviceId": "fixture-private-device",
        }
    )


def _partial_login_post_data() -> str:
    # GitHub issue #16: the live DynaPath login POST can carry only part of the
    # closed wire field set, which the observer classifies as ``partial_login``.
    return json.dumps(
        {
            "UserId": "fixture-account",
            "encUserPwd": "fixture-private-encrypted-password",
            "deviceId": "fixture-private-device",
        }
    )


class ObservedLoginTab:
    def __init__(self) -> None:
        self.network_events_enabled = True
        self.callbacks: dict[int, tuple[object, Callable[[dict[str, object]], object]]] = {}
        self.removed: list[int] = []
        self.go_to = AsyncMock()
        self.command_calls: list[dict[str, object]] = []
        self.response_bodies: dict[str, object] = {}
        self.stack_traces: dict[str, dict[str, object]] = {}

    async def on(self, event: object, callback: Callable[[dict[str, object]], object]) -> int:
        callback_id = len(self.callbacks) + 1
        self.callbacks[callback_id] = (event, callback)
        return callback_id

    async def bring_to_front(self) -> None:
        # Public pydoll seam (t_f1dcf1fe); the driver classifies the return
        # value (t_c49fbbe9) and _execute_command yields no visibility reading
        # for the activation probes, so these submission flows stay confirmed
        # foreground and keep their historical behavior.
        return None

    async def remove_callback(self, callback_id: int) -> None:
        self.removed.append(callback_id)
        del self.callbacks[callback_id]

    def emit(self, event: str, params: dict[str, object]) -> None:
        for binding, callback in tuple(self.callbacks.values()):
            if binding == event:
                result = callback({"params": params})
                if asyncio.iscoroutine(result):
                    try:
                        result.send(None)
                    except StopIteration:
                        pass
                    else:
                        result.close()
                        raise AssertionError("fixture callback unexpectedly suspended")

    async def emit_async(self, event: str, params: dict[str, object]) -> None:
        for binding, callback in tuple(self.callbacks.values()):
            if binding == event:
                result = callback({"params": params})
                if inspect.isawaitable(result):
                    await result

    def request(
        self,
        request_id: str = "login",
        *,
        url: str = "https://www.korail.com/dynamic-login",
        method: str = "POST",
        resource_type: str = "XHR",
        post_data: object = None,
        initiator: object = None,
    ) -> None:
        request_data: dict[str, object] = {"method": method, "url": url}
        if post_data is not None:
            request_data["postData"] = post_data
        params: dict[str, object] = {
            "requestId": request_id,
            "type": resource_type,
            "request": request_data,
        }
        if initiator is not None:
            params["initiator"] = initiator
        self.emit(
            "request",
            params,
        )

    def response(
        self,
        status: int = 200,
        *,
        request_id: str = "login",
        url: str = "https://www.korail.com/dynamic-login",
        resource_type: str = "XHR",
        mime: object = None,
    ) -> None:
        response_data: dict[str, object] = {"status": status, "url": url}
        if mime is not None:
            response_data["mimeType"] = mime
        self.emit(
            "response",
            {
                "requestId": request_id,
                "type": resource_type,
                "response": response_data,
            },
        )

    def finish(self, request_id: str = "login", *, encoded_data_length: object = 512) -> None:
        self.emit(
            "finished",
            {"requestId": request_id, "encodedDataLength": encoded_data_length},
        )

    async def _execute_command(self, command: dict[str, object]) -> object:
        self.command_calls.append(command)
        params = command.get("params")
        stack_trace_id = params.get("stackTraceId") if isinstance(params, dict) else None
        identifier = stack_trace_id.get("id") if isinstance(stack_trace_id, dict) else None
        if command.get("method") == "Debugger.getStackTrace":
            stack = self.stack_traces.get(str(identifier))
            return {"result": {"stackTrace": stack}} if stack is not None else {"result": {}}
        request_id = params.get("requestId") if isinstance(params, dict) else None
        return self.response_bodies.get(
            request_id if isinstance(request_id, str) else "",
            {"result": {}},
        )


def prepare_observed_login(
    monkeypatch: pytest.MonkeyPatch,
    *,
    timeout_ms: int = 1000,
) -> tuple[_PydollSession, ObservedLoginTab, AsyncMock]:
    monkeypatch.setattr(
        observation_module,
        "_submission_events",
        lambda: ("request", "response", "finished", "failed"),
    )
    # The submission-observer contract is input-mode independent; keep the vendor
    # humanize path so the submit click stub still fires the login POST.
    session = _PydollSession(
        "https://www.korail.com/ticket/search/general",
        timeout_ms,
        True,
        humanized_login_input=False,
    )
    tab = ObservedLoginTab()
    session._tab = tab
    input_control = SimpleNamespace(
        clear=AsyncMock(),
        type_text=AsyncMock(),
        execute_script=AsyncMock(return_value={"result": {"result": {"value": True}}}),
        # Card t_e12aa556: the passive pre-click read rides the cleanup-safe
        # raw route; the fixture serves the same True shells there so default
        # fixture flows keep reading ``preserved`` after the route switch.
        _object_id="fixture-field",
        _resolve_routing=lambda: (None, None),
        _execute_command=AsyncMock(return_value={"result": {"result": {"value": True}}}),
    )
    submit = AsyncMock()
    monkeypatch.setattr(session, "_has_authenticated_header", AsyncMock(return_value=False))
    monkeypatch.setattr(session._login_driver, "_find_login_controls", AsyncMock(return_value=None))
    monkeypatch.setattr(
        session,
        "_wait_for_unique_login_method_tab",
        AsyncMock(return_value=SimpleNamespace(click=AsyncMock())),
    )
    monkeypatch.setattr(
        session,
        "_wait_for_login_controls",
        AsyncMock(
            return_value=(
                input_control,
                input_control,
                SimpleNamespace(click=lambda **_kwargs: submit()),
            )
        ),
    )
    monkeypatch.setattr(
        session,
        "_snapshot",
        AsyncMock(
            return_value=PydollPageSnapshot(
                "로그인 처리", (), url="https://www.korail.com/ticket/login"
            )
        ),
    )
    monkeypatch.setattr(session, "_confirm_authenticated_search", AsyncMock(return_value=True))
    # Card t_6af54778 (P0-3): the post-click snapshot delay rides the
    # evidence-only sleep seam; pin it here so no fixture test ever waits the
    # real seconds and no existing tick-calibrated clock seam is consumed.
    session._login_driver._evidence_sleep = AsyncMock()
    return session, tab, submit


@pytest.mark.asyncio
@pytest.mark.parametrize("in_place", [False, True])
@pytest.mark.parametrize("authenticated", [False, True])
async def test_terminal_login_log_keeps_only_closed_request_facts(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    in_place: bool,
    authenticated: bool,
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    monkeypatch.setattr(
        session,
        "_probe_official_authenticated_session",
        AsyncMock(return_value=authenticated),
    )
    caplog.set_level("INFO")

    async def submitted() -> None:
        url = "https://www.korail.com/ebizweb/common/loginProcess?fixture-private-query"
        tab.request(
            "fixture-private-request-id",
            url=url,
            post_data=_login_post_data(),
        )
        tab.response(
            200,
            request_id="fixture-private-request-id",
            url=url,
            mime="application/json",
        )
        tab.finish("fixture-private-request-id")
        tab.response_bodies["fixture-private-request-id"] = {
            "result": {
                "body": json.dumps(
                    {
                        "strResult": "FAIL",
                        "h_msg_cd": "fixture-private-response-code",
                        "h_msg_txt": "fixture-private-response-message",
                    }
                ),
                "base64Encoded": False,
            }
        }

    submit.side_effect = submitted
    if not authenticated:
        ticks = iter((0.0, 0.0, 2.0))
        session._login_driver._monotonic = lambda: next(ticks, 2.0)
        session._login_driver._sleep = AsyncMock()

    result = (
        await session._authenticate_in_place(_credential())
        if in_place
        else await session.ensure_authenticated(_credential())
    )

    assert result is authenticated
    submit.assert_awaited_once()
    assert tab.callbacks == {}
    windows = _window_lines(caplog)
    assert len(windows) == 1
    window_result = "authenticated" if authenticated else "deadline_reached"
    assert f"result={window_result} " in windows[0]
    observations = [
        row.getMessage()
        for row in caplog.records
        if "login submission terminal observation" in row.getMessage()
    ]
    assert len(observations) == 1
    expected_outcome = "authenticated" if authenticated else "auth_required"
    assert f"outcome={expected_outcome}" in observations[0]
    rows = json.loads(observations[0].partition("requests=")[2])
    assert rows[0]["request_role"] == "login_submission"
    assert rows[0]["payload_role"] == "login_submission"
    assert rows[0]["status"] == 200
    assert rows[0]["terminal"] == "completed"
    assert rows[0]["response_auth_outcome"] == ("not_observed" if authenticated else "rejected")
    body_commands = [
        command
        for command in tab.command_calls
        if command.get("method") == "Network.getResponseBody"
    ]
    assert len(body_commands) == (0 if authenticated else 1)
    for private_value in (
        "fixture-account",
        "fixture-password",
        "fixture-private-encrypted-account",
        "fixture-private-encrypted-password",
        "fixture-private-query",
        "fixture-private-request-id",
        "fixture-private-response-code",
        "fixture-private-response-message",
        "https://",
    ):
        assert private_value not in observations[0]


@pytest.mark.asyncio
async def test_public_key_bootstrap_is_not_mistaken_for_protected_login_transport(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    probe = AsyncMock(return_value=False)
    monkeypatch.setattr(session, "_probe_official_authenticated_session", probe)
    caplog.set_level("INFO")

    # Card t_4f4bb04c (review round): the production observer no longer enables the
    # CDP Debugger domain, so async-parent column fingerprints (the bootstrap/submit
    # call sites) are unreachable and those transports degrade to ``unresolved`` rows
    # with ``parent_id`` completion. Policy candidacy follows the exact wire field set
    # instead of roles: the payload-free bootstrap transport stays outside the candidate
    # set (the window keeps its pre-Debugger ``missing`` semantics), while the login
    # POST below carries it and its response body becomes readable again.

    async def submitted() -> None:
        key_url = "https://www.korail.com/ebizweb/tour/mypage/pwd_action/pblk"
        tab.request("key", url=key_url, method="GET", resource_type="Fetch")
        tab.response(200, request_id="key", url=key_url, resource_type="Fetch")
        tab.finish("key")
        assert session._login_driver._submission is not None
        assert session._login_driver._submission.snapshot().state == "missing"

        bundle_url = "https://cdn.korail.com/bundle/bundle.fcfd32491c1f6e0b2541.js?v=1.0.221"
        tab.stack_traces["bootstrap-parent"] = {
            "callFrames": [
                {
                    "functionName": "callApi",
                    "url": bundle_url,
                    "lineNumber": 2,
                    "columnNumber": 30054,
                }
            ]
        }
        bootstrap_url = "https://www.korail.com/fixture-bootstrap-transport"
        await tab.emit_async(
            "request",
            {
                "requestId": "bootstrap",
                "type": "Fetch",
                "request": {"method": "POST", "url": bootstrap_url},
                "initiator": {
                    "type": "script",
                    "stack": {
                        "callFrames": [
                            {
                                "functionName": "requestWrapper",
                                "url": bundle_url,
                                "lineNumber": 403,
                                "columnNumber": 3377,
                            }
                        ]
                        * 9,
                        "parentId": {"id": "bootstrap-parent"},
                    },
                },
            },
        )
        tab.response(
            200,
            request_id="bootstrap",
            url=bootstrap_url,
            resource_type="Fetch",
            mime="application/json",
        )
        tab.finish("bootstrap", encoded_data_length=64)
        # Content identity (review round): the payload-free bootstrap transport is not
        # a policy candidate, so the window keeps the pre-Debugger "missing" semantics
        # and the probe gate stays shut until the confirmed login row arrives.
        assert session._login_driver._submission.snapshot().state == "missing"

        tab.stack_traces["login-parent"] = {
            "callFrames": [
                {
                    "functionName": "callApi",
                    "url": bundle_url,
                    "lineNumber": 2,
                    "columnNumber": 30620,
                }
            ]
        }
        login_url = "https://www.korail.com/fixture-protection-transport"
        await tab.emit_async(
            "request",
            {
                "requestId": "login",
                "type": "Fetch",
                "request": {
                    "method": "POST",
                    "url": login_url,
                    "postData": _login_post_data(),
                },
                "initiator": {
                    "type": "script",
                    "stack": {
                        "callFrames": [
                            {
                                "functionName": "requestWrapper",
                                "url": bundle_url,
                                "lineNumber": 403,
                                "columnNumber": 3511,
                            }
                        ],
                        "parentId": {"id": "login-parent"},
                    },
                },
            },
        )
        tab.response(
            200,
            request_id="login",
            url=login_url,
            resource_type="Fetch",
            mime="application/json",
        )
        tab.finish("login", encoded_data_length=64)
        tab.response_bodies["login"] = {
            "result": {
                "body": '{"transport":"fixture-private-envelope"}',
                "base64Encoded": False,
            }
        }

    submit.side_effect = submitted
    ticks = iter((0.0, 0.0, 2.0))
    session._login_driver._monotonic = lambda: next(ticks, 2.0)
    session._login_driver._sleep = AsyncMock()

    assert await session.ensure_authenticated(_credential()) is False
    probe.assert_awaited_once()
    observation = next(
        row.getMessage()
        for row in caplog.records
        if "login submission terminal observation" in row.getMessage()
    )
    rows = json.loads(observation.partition("requests=")[2])
    assert [(row["path_family"], row["request_role"]) for row in rows] == [
        ("public_key", "login_bootstrap"),
        ("official_other", "unresolved"),
        ("official_other", "unresolved"),
    ]
    assert rows[0]["response_auth_outcome"] == "not_observed"
    assert rows[1]["response_auth_outcome"] == "not_observed"
    # The confirmed login row is the sole policy candidate again, so the negative
    # probe's body read runs and reduces the envelope to the closed outcome.
    assert rows[2]["response_auth_outcome"] == "not_login_result"
    assert rows[2]["response_schema_fields"] == ["transport"]
    assert [row["initiator_completion_reason"] for row in rows[1:]] == [
        "parent_id",
        "parent_id",
    ]
    assert rows[1]["initiator_public_frames_truncated"] is True
    assert len(rows[1]["initiator_public_frames"]) == 8
    assert rows[2]["initiator_public_frames_truncated"] is False
    assert "fixture-private-envelope" not in observation


@pytest.mark.asyncio
async def test_bootstrap_only_corner_never_opens_the_probe_gate(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # t_4f4bb04c review round (scenario A, D2): key bootstrap plus one degraded
    # wrapper transport, no login submission. Content-based candidacy keeps the
    # policy set empty, so the window retains the pre-debugger ``missing``
    # semantics: the session probe never fires and the attempt ends as an
    # unavailable source instead of an authentication direction verdict.
    session, tab, submit = prepare_observed_login(monkeypatch)
    probe = AsyncMock(return_value=False)
    monkeypatch.setattr(session, "_probe_official_authenticated_session", probe)
    caplog.set_level("INFO")

    async def submitted() -> None:
        key_url = "https://www.korail.com/ebizweb/tour/mypage/pwd_action/pblk"
        tab.request("key", url=key_url, method="GET", resource_type="Fetch")
        tab.response(200, request_id="key", url=key_url, resource_type="Fetch")
        tab.finish("key")
        bootstrap_url = "https://www.korail.com/fixture-bootstrap-transport"
        tab.request(
            "bootstrap",
            url=bootstrap_url,
            post_data=json.dumps({"stage": "key-exchange"}),
        )
        tab.response(
            200,
            request_id="bootstrap",
            url=bootstrap_url,
            resource_type="Fetch",
            mime="application/json",
        )
        tab.finish("bootstrap", encoded_data_length=64)

    submit.side_effect = submitted
    ticks = iter((0.0, 0.0, 2.0))
    session._login_driver._monotonic = lambda: next(ticks, 2.0)
    session._login_driver._sleep = AsyncMock()

    with pytest.raises(BrowserSourceUnavailable) as caught:
        await session.ensure_authenticated(_credential())
    assert caught.value.stage == "login_response"
    probe.assert_not_awaited()
    window_line = next(
        row.getMessage()
        for row in caplog.records
        if "KORAIL login observation window" in row.getMessage()
    )
    assert "probes=0" in window_line
    assert "last_poll_state=missing" in window_line


@pytest.mark.asyncio
async def test_wrapper_bootstrap_and_confirmed_login_restore_protection_detection(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # t_4f4bb04c review round (scenario B, D1): the standard wrapper shape — a
    # degraded bootstrap transport, then the login POST whose body carries the
    # exact closed field set. Content-based candidacy selects that one
    # confirmed row, so the negative probe's body read runs again and the
    # protection envelope (errCode macro_err1) is detected instead of silently
    # degrading to ``unavailable``; the raw private message stays out of logs.
    session, tab, submit = prepare_observed_login(monkeypatch)
    probe = AsyncMock(return_value=False)
    monkeypatch.setattr(session, "_probe_official_authenticated_session", probe)
    caplog.set_level("INFO")

    async def submitted() -> None:
        bootstrap_url = "https://www.korail.com/fixture-bootstrap-transport"
        tab.request(
            "bootstrap",
            url=bootstrap_url,
            post_data=json.dumps({"stage": "key-exchange"}),
        )
        tab.response(
            200,
            request_id="bootstrap",
            url=bootstrap_url,
            resource_type="Fetch",
            mime="application/json",
        )
        tab.finish("bootstrap", encoded_data_length=64)
        login_url = "https://www.korail.com/fixture-wrapped-login-transport"
        tab.request("login", url=login_url, post_data=_login_post_data())
        tab.response(
            200,
            request_id="login",
            url=login_url,
            resource_type="Fetch",
            mime="application/json",
        )
        tab.finish("login", encoded_data_length=64)
        tab.response_bodies["login"] = {
            "result": {
                "body": '{"errCode":"macro_err1","errMsg":"fixture-private-message"}',
                "base64Encoded": False,
            }
        }

    submit.side_effect = submitted
    ticks = iter((0.0, 0.0, 2.0))
    session._login_driver._monotonic = lambda: next(ticks, 2.0)
    session._login_driver._sleep = AsyncMock()

    with pytest.raises(BrowserProtectionDetected) as caught:
        await session.ensure_authenticated(_credential())
    assert caught.value.trigger == "marker_macro_err1"
    assert caught.value.stage == "login_response"
    probe.assert_awaited_once()
    joined = "\n".join(row.getMessage() for row in caplog.records)
    assert "fixture-private-message" not in joined


@pytest.mark.asyncio
async def test_partial_login_fallback_restores_confirmation_and_protection_detection(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # GitHub issue #16 driver scenario: the live DynaPath login POST arrives as
    # ``partial_login`` next to the bootstrap and an unrelated POST. Before the
    # fallback the confirmed set stayed empty, the window deadlocked at
    # ``missing`` and the attempt ended as HTTP 503 stage=login_response even
    # though the real login had succeeded. The fallback candidate now completes
    # the window, and its protection body is detected through the usual path.
    session, tab, submit = prepare_observed_login(monkeypatch)
    probe = AsyncMock(return_value=False)
    monkeypatch.setattr(session, "_probe_official_authenticated_session", probe)
    caplog.set_level("INFO")

    async def submitted() -> None:
        key_url = "https://www.korail.com/ebizweb/tour/mypage/pwd_action/pblk"
        tab.request("key", url=key_url, method="GET", resource_type="Fetch")
        tab.response(200, request_id="key", url=key_url, resource_type="Fetch")
        tab.finish("key")
        login_url = "https://www.korail.com/fixture-partial-login-transport"
        tab.request("login", url=login_url, post_data=_partial_login_post_data())
        tab.response(
            200,
            request_id="login",
            url=login_url,
            resource_type="Fetch",
            mime="application/json",
        )
        tab.finish("login", encoded_data_length=64)
        other_url = "https://www.korail.com/fixture-unrelated-post"
        tab.request("other", url=other_url, post_data=json.dumps({"ping": "fixture"}))
        tab.response(
            200,
            request_id="other",
            url=other_url,
            resource_type="Fetch",
            mime="application/json",
        )
        tab.finish("other", encoded_data_length=64)
        tab.response_bodies["login"] = {
            "result": {
                "body": '{"errCode":"macro_err1","errMsg":"fixture-private-message"}',
                "base64Encoded": False,
            }
        }

    submit.side_effect = submitted
    ticks = iter((0.0, 0.0, 2.0))
    session._login_driver._monotonic = lambda: next(ticks, 2.0)
    session._login_driver._sleep = AsyncMock()

    with pytest.raises(BrowserProtectionDetected) as caught:
        await session.ensure_authenticated(_credential())
    assert caught.value.trigger == "marker_macro_err1"
    assert caught.value.stage == "login_response"
    probe.assert_awaited_once()
    joined = "\n".join(row.getMessage() for row in caplog.records)
    assert "fixture-private-message" not in joined


@pytest.mark.asyncio
async def test_diagnostic_accepted_body_cannot_override_negative_session_probe(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    monkeypatch.setattr(
        session,
        "_probe_official_authenticated_session",
        AsyncMock(return_value=False),
    )
    caplog.set_level("INFO")

    async def submitted() -> None:
        url = "https://www.korail.com/ebizweb/common/loginProcess"
        tab.request(post_data=_login_post_data(), url=url)
        tab.response(url=url, mime="application/json")
        tab.finish()
        tab.response_bodies["login"] = {
            "result": {
                "body": json.dumps(
                    {
                        "strResult": "SUCC",
                        "h_msg_cd": "IRZ000001",
                        "hc14100En": {"strCustNo": "fixture-private-customer"},
                    }
                ),
                "base64Encoded": False,
            }
        }

    submit.side_effect = submitted
    ticks = iter((0.0, 0.0, 2.0))
    session._login_driver._monotonic = lambda: next(ticks, 2.0)
    session._login_driver._sleep = AsyncMock()

    assert await session.ensure_authenticated(_credential()) is False
    observation = next(
        row.getMessage()
        for row in caplog.records
        if "login submission terminal observation" in row.getMessage()
    )
    rows = json.loads(observation.partition("requests=")[2])
    assert rows[0]["response_auth_outcome"] == "accepted"
    assert [
        command.get("method")
        for command in tab.command_calls
        if command.get("method") == "Network.getResponseBody"
    ] == ["Network.getResponseBody"]
    assert "fixture-private-customer" not in observation


@pytest.mark.asyncio
async def test_macro_response_is_promoted_to_provider_protection(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    monkeypatch.setattr(
        session,
        "_probe_official_authenticated_session",
        AsyncMock(return_value=False),
    )
    caplog.set_level("INFO")

    body = json.dumps(
        {
            "dynaPathResultCode": "-8002",
            "errCode": "macro_err1",
            "errEngMsg": "fixture-private-english",
            "errMsg": "fixture-private-message",
            "globalFlag": "fixture-private-flag",
            "requestId": "fixture-private-request",
        }
    )

    async def submitted() -> None:
        url = "https://www.korail.com/fixture-protection-transport"
        tab.request(post_data=_login_post_data(), url=url, resource_type="Fetch")
        tab.response(200, url=url, resource_type="Fetch", mime="application/json")
        tab.finish()
        tab.response_bodies["login"] = {"result": {"body": body, "base64Encoded": False}}

    submit.side_effect = submitted
    ticks = iter((0.0, 0.0, 2.0))
    session._login_driver._monotonic = lambda: next(ticks, 2.0)
    session._login_driver._sleep = AsyncMock()

    with pytest.raises(BrowserProtectionDetected) as captured:
        await session.ensure_authenticated(_credential())
    assert (captured.value.trigger, captured.value.stage) == (
        "marker_macro_err1",
        "login_response",
    )
    observation = next(
        row.getMessage()
        for row in caplog.records
        if "login submission failure observation" in row.getMessage()
    )
    rows = json.loads(observation.partition("requests=")[2])
    assert rows[0]["payload_role"] == "login_submission"
    assert rows[0]["request_payload_shape"] == "exact_login"
    assert rows[0]["response_auth_outcome"] == "protection"
    # The closed error code and the closed DynaPath result code are the only response
    # values that may be logged (t_808380fb: needed to verify -8002 server provenance).
    assert rows[0]["response_err_codes"] == ["macro_err1"]
    assert rows[0]["response_dyna_path_result_code"] == "-8002"
    assert rows[0]["response_body_length"] == len(body.encode("utf-8"))
    assert (
        "KORAIL login protection response stage=login_response trigger=marker_macro_err1 "
        "response_auth_outcome=protection login_err_codes=('macro_err1',)"
    ) in caplog.text
    assert rows[0]["response_schema_fields"] == [
        "dynaPathResultCode",
        "errCode",
        "errEngMsg",
        "errMsg",
        "globalFlag",
        "requestId",
    ]
    evidence = next(
        row.getMessage()
        for row in caplog.records
        if "KORAIL login dynapath response evidence" in row.getMessage()
    )
    assert (
        "stage=login_response http_status=200 "
        f"response_body_length={len(body.encode('utf-8'))} "
        "dyna_path_result_code=-8002"
    ) in evidence
    for private_value in (
        "fixture-private-english",
        "fixture-private-message",
        "fixture-private-flag",
        "fixture-private-request",
    ):
        assert private_value not in caplog.text
    assert tab.callbacks == {}


@pytest.mark.asyncio
async def test_protected_login_with_diagnostics_stops_at_one_submission(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Diagnostics cannot change the protection verdict or introduce a retry."""

    session, tab, submit = prepare_observed_login(monkeypatch)
    monkeypatch.setenv("KORAIL_BROWSER_LOGIN_DIAG", "true")
    monkeypatch.setattr(
        session,
        "_probe_official_authenticated_session",
        AsyncMock(return_value=False),
    )
    caplog.set_level("INFO")

    async def submitted() -> None:
        url = "https://www.korail.com/fixture-protection-transport"
        tab.request(post_data=_login_post_data(), url=url, resource_type="Fetch")
        tab.response(200, url=url, resource_type="Fetch", mime="application/json")
        tab.finish()
        tab.response_bodies["login"] = {
            "result": {
                "body": json.dumps(
                    {
                        "dynaPathResultCode": "fixture-private-result",
                        "errCode": "macro_err1",
                        "errEngMsg": "fixture-private-english",
                        "errMsg": "fixture-private-message",
                        "globalFlag": "fixture-private-flag",
                        "requestId": "fixture-private-request",
                    }
                ),
                "base64Encoded": False,
            }
        }

    submit.side_effect = submitted
    ticks = iter((0.0, 0.0, 2.0))
    session._login_driver._monotonic = lambda: next(ticks, 2.0)
    session._login_driver._sleep = AsyncMock()

    with pytest.raises(BrowserProtectionDetected) as captured:
        await session.ensure_authenticated(_credential())
    assert (captured.value.trigger, captured.value.stage) == (
        "marker_macro_err1",
        "login_response",
    )
    assert submit.await_count == 1
    add_scripts = [
        command
        for command in tab.command_calls
        if command.get("method") == "Page.addScriptToEvaluateOnNewDocument"
    ]
    assert not add_scripts
    assert (
        "KORAIL login protection response stage=login_response trigger=marker_macro_err1 "
        "response_auth_outcome=protection login_err_codes=('macro_err1',)"
    ) in caplog.text
    assert tab.callbacks == {}


@pytest.fixture(autouse=True)
def _default_login_diag_env(monkeypatch: pytest.MonkeyPatch) -> None:
    # Every driver test must be independent of a KORAIL_BROWSER_LOGIN_DIAG value
    # exported in the host environment; diagnosis mode is opt-in (card t_79b108be).
    monkeypatch.delenv("KORAIL_BROWSER_LOGIN_DIAG", raising=False)


def _emit_protected_submission(tab: ObservedLoginTab, submit: AsyncMock) -> None:
    """Make the mocked submit produce the deployed macro_err1 protection verdict."""

    async def submitted() -> None:
        url = "https://www.korail.com/fixture-protection-transport"
        tab.request(post_data=_login_post_data(), url=url, resource_type="Fetch")
        tab.response(200, url=url, resource_type="Fetch", mime="application/json")
        tab.finish()
        tab.response_bodies["login"] = {
            "result": {
                "body": json.dumps(
                    {
                        "dynaPathResultCode": "fixture-private-result",
                        "errCode": "macro_err1",
                        "errEngMsg": "fixture-private-english",
                        "errMsg": "fixture-private-message",
                        "globalFlag": "fixture-private-flag",
                        "requestId": "fixture-private-request",
                    }
                ),
                "base64Encoded": False,
            }
        }

    submit.side_effect = submitted


def _fasten_login_pacing(session: _PydollSession) -> None:
    session._login_driver._sleep = AsyncMock()
    session._login_driver._random_uniform = lambda _low, _high: 0.0


@pytest.mark.asyncio
async def test_login_diag_off_sends_no_stack_stealth_probes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With the switch off, only the independent observations evaluate the page."""

    session, tab, submit = prepare_observed_login(monkeypatch)
    monkeypatch.delenv("KORAIL_BROWSER_LOGIN_DIAG", raising=False)
    monkeypatch.setattr(
        session, "_probe_official_authenticated_session", AsyncMock(return_value=False)
    )
    _emit_protected_submission(tab, submit)
    _fasten_login_pacing(session)

    with pytest.raises(BrowserProtectionDetected) as captured:
        await session.ensure_authenticated(_credential())
    assert captured.value.trigger == "marker_macro_err1"

    # t_f1dcf1fe: the login path now always sends the activation visibility
    # re-reads; they belong to the tab-activation contract, not to the diag
    # switch. t_b439f1cc added the dynapath install probe and t_d4c8a242 the
    # page-environment probe on the same capture; both are contract calls, not
    # diag probes. The post-click DOM snapshot is also independent of this switch.
    def _is_visibility_reread(command: dict[str, object]) -> bool:
        params = command.get("params")
        return (
            command.get("method") == "Runtime.evaluate"
            and isinstance(params, dict)
            and params.get("expression") == page_forensics.VISIBILITY_PROBE_SOURCE
        )

    def _is_dynpath_capture(command: dict[str, object]) -> bool:
        params = command.get("params")
        return (
            command.get("method") == "Runtime.evaluate"
            and isinstance(params, dict)
            and (
                params.get("expression") == dynpath_forensics.DYNAPATH_INSTALL_PROBE_SOURCE
                or params.get("expression") == dynpath_forensics.DYNAPATH_ENV_PROBE_SOURCE
            )
        )

    def _is_post_click_snapshot(command: dict[str, object]) -> bool:
        params = command.get("params")
        return (
            isinstance(params, dict) and params.get("expression") == POST_CLICK_DOM_SNAPSHOT_SCRIPT
        )

    def _is_modal_probe(command: dict[str, object]) -> bool:
        params = command.get("params")
        return isinstance(params, dict) and params.get("expression") == MODAL_DOM_PROBE_SCRIPT

    evaluates = [c for c in tab.command_calls if c.get("method") == "Runtime.evaluate"]
    assert all(
        _is_visibility_reread(c)
        or _is_dynpath_capture(c)
        or _is_post_click_snapshot(c)
        or _is_modal_probe(c)
        for c in evaluates
    )
    assert sum(1 for c in evaluates if _is_visibility_reread(c)) == 4  # 2 points x before/after
    # install + env after navigate, then the submit-time install probe.
    assert sum(1 for c in evaluates if _is_dynpath_capture(c)) == 3
    assert sum(1 for c in evaluates if _is_post_click_snapshot(c)) == 1
    # Card t_a089ede3: the failure-time modal probe rides the same observation
    # seam exactly once per failed attempt (the protected raise above).
    assert sum(1 for c in evaluates if _is_modal_probe(c)) == 1


@pytest.mark.asyncio
async def test_login_diag_mode_probes_at_every_login_checkpoint(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """①+③: main navi, login navi (immediate install), pre-submit, rejection — four probes."""

    session, tab, submit = prepare_observed_login(monkeypatch)
    monkeypatch.setenv("KORAIL_BROWSER_LOGIN_DIAG", "true")
    monkeypatch.setattr(
        session, "_probe_official_authenticated_session", AsyncMock(return_value=False)
    )
    evidence = {
        "installed": True,
        "calls": 0,
        "owner": "railwait>none",
        "descriptorKind": "accessor",
        "samples": [],
    }
    tab.response_bodies[""] = {"result": {"result": {"value": json.dumps(evidence)}}}

    events: list[object] = []

    async def record_goto(url: str, timeout: int) -> None:
        events.append(("goto", url))

    tab.go_to.side_effect = record_goto

    original_command = tab._execute_command

    async def record_command(command: dict[str, object]) -> object:
        if command.get("method") == "Runtime.evaluate":
            params = command.get("params")
            assert isinstance(params, dict)
            assert params["expression"] == stack_stealth_probe_source()
            assert params["returnByValue"] is True
            events.append(("probe",))
        return await original_command(command)

    monkeypatch.setattr(tab, "_execute_command", record_command)

    _emit_protected_submission(tab, submit)

    original_submit = submit.side_effect

    async def recorded_submit() -> None:
        events.append(("submit",))
        await original_submit()

    submit.side_effect = recorded_submit
    _fasten_login_pacing(session)
    caplog.set_level("INFO")

    with pytest.raises(BrowserProtectionDetected):
        await session.ensure_authenticated(_credential())

    stages = [
        m.split("stage=")[1].split(" ")[0]
        for m in (row.getMessage() for row in caplog.records)
        if "KORAIL LOGIN DIAG stack-stealth" in m
    ]
    assert stages == [
        "after_main_navigate",
        "after_login_navigate",
        "pre_submit",
        "submission_failure",
    ]
    assert all(
        '"installed": true' in m
        for m in (
            row.getMessage()
            for row in caplog.records
            if "KORAIL LOGIN DIAG stack-stealth" in row.getMessage()
        )
    )
    assert "fixture-private" not in caplog.text

    probes = [index for index, event in enumerate(events) if event == ("probe",)]
    gotos = [index for index, event in enumerate(events) if str(event).startswith("('goto'")]
    submit_index = events.index(("submit",))
    assert len(probes) == 4
    assert gotos[0] < probes[0]  # captured only after the main page load
    assert gotos[1] < probes[1]  # captured only after the login page load
    assert probes[2] < submit_index  # pre-submit snapshot precedes the credential click
    assert probes[3] > submit_index  # rejection snapshot follows the marker


@pytest.mark.asyncio
async def test_page_marker_protection_still_records_login_response_error_code(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    probe = AsyncMock(return_value=False)
    monkeypatch.setattr(session, "_probe_official_authenticated_session", probe)
    monkeypatch.setattr(
        session,
        "_snapshot",
        AsyncMock(
            return_value=PydollPageSnapshot(
                "macro_err1", (), url="https://www.korail.com/ticket/login"
            )
        ),
    )
    session._login_driver._sleep = AsyncMock()
    caplog.set_level("INFO")

    async def submitted() -> None:
        url = "https://www.korail.com/ebizweb/common/loginProcess"
        tab.request(post_data=_login_post_data(), url=url)
        tab.response(200, url=url, mime="application/json")
        tab.finish()
        tab.response_bodies["login"] = {
            "result": {
                "body": json.dumps({"errCode": "macro_err1", "errMsg": "fixture-private-message"}),
                "base64Encoded": False,
            }
        }

    submit.side_effect = submitted
    with pytest.raises(BrowserProtectionDetected) as captured:
        await session.ensure_authenticated(_credential())

    # The page marker wins before any session probe, as before; only diagnostics change.
    assert captured.value.stage == "authenticate"
    probe.assert_not_awaited()
    assert (
        "KORAIL login protection response stage=authenticate "
        f"trigger={captured.value.trigger} response_auth_outcome=protection "
        "login_err_codes=('macro_err1',)"
    ) in caplog.text
    evidence = next(
        row.getMessage()
        for row in caplog.records
        if "KORAIL login dynapath response evidence" in row.getMessage()
    )
    assert "dyna_path_result_code=absent" in evidence
    assert "http_status=200" in evidence
    assert "fixture-private-message" not in caplog.text
    assert tab.callbacks == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("failing_sink", [False, True], ids=["collector", "logger"])
async def test_dynapath_evidence_failure_keeps_the_protection_verdict(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    failing_sink: bool,
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    monkeypatch.setattr(
        session,
        "_probe_official_authenticated_session",
        AsyncMock(return_value=False),
    )
    monkeypatch.setattr(
        session,
        "_snapshot",
        AsyncMock(
            return_value=PydollPageSnapshot(
                "macro_err1", (), url="https://www.korail.com/ticket/login"
            )
        ),
    )
    session._login_driver._sleep = AsyncMock()
    caplog.set_level("INFO")

    async def submitted() -> None:
        url = "https://www.korail.com/ebizweb/common/loginProcess"
        tab.request(post_data=_login_post_data(), url=url)
        tab.response(200, url=url, mime="application/json")
        tab.finish()
        tab.response_bodies["login"] = {
            "result": {
                "body": json.dumps({"errCode": "macro_err1"}),
                "base64Encoded": False,
            }
        }
        owner = session._login_driver._submission
        assert owner is not None
        if failing_sink:
            logger = session._login_driver._event_logger
            warn = logger.warning

            def flaky_warning(msg: str, *args: object) -> None:
                if msg.startswith("KORAIL login dynapath response evidence"):
                    raise RuntimeError("fixture evidence logger failure")
                warn(msg, *args)

            monkeypatch.setattr(logger, "warning", flaky_warning)
        else:
            real_diagnostics = owner.diagnostics
            failed = False

            def flaky_diagnostics() -> tuple[LoginRequestDiagnostic, ...]:
                nonlocal failed
                if not failed:
                    failed = True
                    raise RuntimeError("fixture evidence collector failure")
                return real_diagnostics()

            monkeypatch.setattr(owner, "diagnostics", flaky_diagnostics)

    submit.side_effect = submitted
    with pytest.raises(BrowserProtectionDetected) as captured:
        await session.ensure_authenticated(_credential())

    assert captured.value.stage == "authenticate"
    evidence = [
        row.getMessage()
        for row in caplog.records
        if "KORAIL login dynapath response evidence" in row.getMessage()
    ]
    if failing_sink:
        assert evidence == []
    else:
        assert evidence == [
            "KORAIL login dynapath response evidence stage=authenticate http_status=unavailable "
            "response_body_length=unavailable dyna_path_result_code=unavailable"
        ]
    assert (
        "KORAIL login protection response stage=authenticate "
        f"trigger={captured.value.trigger} response_auth_outcome=protection "
        "login_err_codes=('macro_err1',)"
    ) in caplog.text
    assert tab.callbacks == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("purpose", list(LoginSubmissionPurpose))
@pytest.mark.parametrize("status", [200, 403, 429])
@pytest.mark.parametrize("response_delay", [0.0, 4.9])
async def test_slow_pacing_preserves_the_submission_window(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    purpose: LoginSubmissionPurpose,
    status: int,
    response_delay: float,
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch, timeout_ms=5000)
    driver = session._login_driver
    now = 0.0
    monkeypatch.setattr(
        session,
        "_observe_login_submission_context",
        partial(session._observe_login_submission_context, monotonic=lambda: now),
    )
    probe = AsyncMock(return_value=True)
    monkeypatch.setattr(session, "_probe_official_authenticated_session", probe)
    operations: list[tuple[str, int]] = []

    async def command(
        _eval: str, _script: str, _count: int, _key: str, operation: str, *_args: str
    ) -> int | list[object]:
        nonlocal now
        # Each call succeeds within its own 3s timeout, but together they
        # outlast the shortest supported submission window.
        operations.append((operation, len(tab.callbacks)))
        now += 2.0
        return 0 if operation == "record" else ["provider_unavailable", 0, 0]

    redis = AsyncMock()
    redis.execute_command.side_effect = command
    pacer = RedisProviderCooldown(redis, login_submission_min_interval_seconds=0)

    async def submitted() -> None:
        nonlocal now
        tab.request(post_data=_login_post_data())
        now += response_delay
        tab.response(status)
        if status == 200:
            tab.finish()

    submit.side_effect = submitted
    with (
        caplog.at_level("INFO"),
        login_submission_pacing(pacer, purpose),
        pacing_module.observe_login_submission() as attempt,
    ):
        if status == 200:
            assert await session.ensure_authenticated(_credential()) is True
            probe.assert_awaited_once()
        else:
            expected = BrowserProtectionDetected if status == 403 else BrowserRateLimited
            with pytest.raises(expected):
                await session.ensure_authenticated(_credential())
            probe.assert_not_awaited()

    # The entry admission read probes the login key then the legacy key; the
    # submit-time record re-checks the login key, writes, then re-checks it.
    assert operations == [("read", 4), ("read", 4), ("record", 4), ("read", 4), ("read", 4)]
    assert attempt.submission_dispatched
    submit.assert_awaited_once()
    (line,) = _window_lines(caplog)
    assert "armed=true raw_requests=1 accepted=1 " in line
    assert tab.callbacks == {}
    assert driver._submission is None
    assert driver._submission_context is None


@pytest.mark.asyncio
@pytest.mark.parametrize("purpose", list(LoginSubmissionPurpose))
@pytest.mark.parametrize("failure", ["attach", "arm"])
async def test_observer_setup_failure_never_dispatches(
    monkeypatch: pytest.MonkeyPatch,
    purpose: LoginSubmissionPurpose,
    failure: str,
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    pacer = MemoryProviderCooldown(clock=lambda: 100.0, login_submission_min_interval_seconds=300)
    if failure == "attach":
        original_on = tab.on

        async def attach(event: object, callback: Callable[[dict[str, object]], object]) -> int:
            if event == "finished":
                raise RuntimeError("fixture attachment failure")
            return await original_on(event, callback)

        monkeypatch.setattr(tab, "on", attach)
    else:

        def fail_arm(_owner: PydollLoginSubmission) -> None:
            raise BrowserSourceUnavailable("login_response")

        monkeypatch.setattr(PydollLoginSubmission, "arm", fail_arm)

    with (
        login_submission_pacing(pacer, purpose),
        pacing_module.observe_login_submission() as attempt,
        pytest.raises(BrowserSourceUnavailable) as caught,
    ):
        await session._submit_login_form(_credential())

    assert caught.value.stage == "login_response"
    assert not attempt.submission_dispatched
    assert not attempt.background_submission_started
    submit.assert_not_awaited()
    assert tab.removed == ([1, 2] if failure == "attach" else [1, 2, 3, 4])
    assert tab.callbacks == {}
    assert session._login_driver._submission is None
    assert session._login_driver._submission_context is None
    # Only a failure after the ledger write retains the conservative timestamp.
    assert (pacer.login_submission_remaining() > 0) is (failure == "arm")


def prepare_protected_click(
    monkeypatch: pytest.MonkeyPatch, *, status: int, classified: bool, click_error: bool
) -> tuple[_PydollSession, ObservedLoginTab, AsyncMock, AsyncMock]:
    session, tab, submit = prepare_observed_login(monkeypatch, timeout_ms=25_000)
    probe = AsyncMock(return_value=True)
    monkeypatch.setattr(session, "_probe_official_authenticated_session", probe)

    async def submitted() -> None:
        tab.request(post_data=_login_post_data() if classified else None)
        tab.response(status)
        owner = session._login_driver._submission
        assert owner is not None
        (row,) = owner.diagnostics()
        assert ("login_submission" in (row.request_role, row.payload_role)) is classified
        if click_error:
            raise BrowserSourceUnavailable("login_submit")

    submit.side_effect = submitted
    return session, tab, submit, probe


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [403, 429])
@pytest.mark.parametrize("purpose", list(LoginSubmissionPurpose))
@pytest.mark.parametrize("classified", [False, True], ids=["unknown", "login"])
@pytest.mark.parametrize("click_error", [False, True], ids=["returned", "raised"])
async def test_protected_click_preserves_only_observed_background_submission(
    monkeypatch: pytest.MonkeyPatch,
    status: int,
    purpose: LoginSubmissionPurpose,
    classified: bool,
    click_error: bool,
) -> None:
    session, tab, submit, probe = prepare_protected_click(
        monkeypatch, status=status, classified=classified, click_error=click_error
    )
    expected = BrowserProtectionDetected if status == 403 else BrowserRateLimited
    with (
        pacing_module.observe_login_submission() as attempt,
        login_submission_pacing(MemoryProviderCooldown(), purpose),
        pytest.raises(expected),
    ):
        await session.ensure_authenticated(_credential())

    submit.assert_awaited_once()
    probe.assert_not_awaited()
    assert not tab.callbacks and session._login_driver._submission is None
    assert attempt.submission_dispatched
    assert attempt.background_submission_started is (
        purpose is LoginSubmissionPurpose.BACKGROUND and classified
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [403, 429])
@pytest.mark.parametrize("boundary", ["click_error", "retry_deadline"])
async def test_protection_survives_submission_boundary(
    monkeypatch: pytest.MonkeyPatch, status: int, boundary: str
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    driver = session._login_driver
    probe = AsyncMock(return_value=True)
    monkeypatch.setattr(session, "_probe_official_authenticated_session", probe)

    async def submitted() -> None:
        tab.request(post_data=_login_post_data())
        if boundary == "click_error":
            tab.response(status)
            raise BrowserSourceUnavailable("login_submit")

    async def advance(delay: float) -> None:
        assert delay == 0.1
        tab.response(status)
        driver._monotonic = lambda: 2.0

    submit.side_effect = submitted
    if boundary == "retry_deadline":
        lost = {"error": {"code": -32000, "message": "Cannot find context with specified id"}}
        read = AsyncMock(return_value=lost)
        monkeypatch.setattr(session._search_driver, "_execute_script", read)
        monkeypatch.setattr(driver, "_snapshot", session._search_driver.snapshot)
        driver._monotonic = lambda: 0.0
        driver._sleep = advance
    expected = BrowserProtectionDetected if status == 403 else BrowserRateLimited
    with pytest.raises(expected):
        await session.ensure_authenticated(_credential())
    submit.assert_awaited_once()
    probe.assert_not_awaited()
    if boundary == "retry_deadline":
        read.assert_awaited_once()
    assert tab.callbacks == {}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "boundary",
    ["rearm_read", "rearm_header", "expired_probe", "expired_after_probe", "expired_next_tick"],
)
async def test_wait_cannot_cross_the_original_submission_window(
    monkeypatch: pytest.MonkeyPatch, boundary: str
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    driver = session._login_driver
    owner_time = 0.0
    replaced = False
    valid_negative = boundary in {"expired_after_probe", "expired_next_tick"}
    monkeypatch.setattr(
        session,
        "_observe_login_submission_context",
        partial(session._observe_login_submission_context, monotonic=lambda: owner_time),
    )

    def complete(key: str) -> None:
        tab.request(key, post_data=_login_post_data())
        tab.response(request_id=key)
        tab.finish(key)

    def replace_window() -> None:
        assert driver._submission is not None
        driver._submission.close()
        driver._submission.arm()
        complete("replacement")

    async def snapshot() -> PydollPageSnapshot:
        if boundary == "rearm_read":
            replace_window()
        return PydollPageSnapshot("", (), url="https://www.korail.com/ticket/login")

    async def header() -> bool:
        nonlocal replaced
        if boundary == "rearm_header" and driver._submission is not None:
            if not replaced:
                replace_window()
                replaced = True
            return True
        return False

    async def check() -> bool:
        nonlocal owner_time
        if boundary == "expired_probe":
            owner_time = 60.0
        return not valid_negative

    async def advance(_: float) -> None:
        nonlocal owner_time
        if valid_negative:
            owner_time = 60.0

    submit.side_effect = lambda: complete("first")
    probe = AsyncMock(side_effect=check)
    monkeypatch.setattr(driver, "_snapshot", snapshot)
    monkeypatch.setattr(session, "_has_authenticated_header", header)
    monkeypatch.setattr(session, "_probe_official_authenticated_session", probe)
    extra_tick = boundary in {"rearm_header", "expired_next_tick"}
    ticks = iter((0.0, 0.0, 0.0, 2.0) if extra_tick else (0.0, 0.0, 2.0))
    driver._monotonic = lambda: next(ticks, 2.0)
    driver._sleep = advance
    if valid_negative:
        assert await session.ensure_authenticated(_credential()) is False
    else:
        with pytest.raises(PydollLoginResponseUnavailable) as error:
            await session.ensure_authenticated(_credential())
        assert error.value.stage == "login_response"
    assert probe.await_count == int(boundary.startswith("expired"))
    submit.assert_awaited_once()
    assert tab.callbacks == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("recovered", [False, True], ids=["normal", "recovered"])
@pytest.mark.parametrize(
    "boundary",
    ["authenticated", "late_true", "unavailable", "incomplete", "read_error", "403", "429"],
)
async def test_submission_poll_transition(
    monkeypatch: pytest.MonkeyPatch, boundary: str, recovered: bool
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch, timeout_ms=5000)
    driver = session._login_driver
    now = 0.0
    driver._monotonic = lambda: now
    monkeypatch.setattr(
        session,
        "_observe_login_submission_context",
        partial(session._observe_login_submission_context, monotonic=driver._monotonic),
    )
    submit.side_effect = lambda: tab.request(post_data=_login_post_data())

    async def snapshot() -> PydollPageSnapshot:
        if recovered and read.await_count == 1:
            raise PageContextLost()
        if boundary != "incomplete":
            tab.response(int(boundary) if boundary in {"403", "429"} else 200)
            tab.finish()
        if boundary in {"read_error", "403", "429"}:
            raise TimeoutError
        return PydollPageSnapshot("", (), url="https://www.korail.com/ticket/login")

    async def check() -> bool:
        nonlocal now
        if boundary == "unavailable":
            raise BrowserSourceUnavailable("session_keepalive")
        if boundary == "late_true":
            now = 5.01
        return True

    async def advance(_: float) -> None:
        nonlocal now
        now = 0.1 if recovered and read.await_count == 1 else 5.1

    driver._sleep = advance
    read = AsyncMock(side_effect=snapshot)
    probe = AsyncMock(side_effect=check)
    monkeypatch.setattr(driver, "_snapshot", read)
    monkeypatch.setattr(session, "_probe_official_authenticated_session", probe)
    if boundary == "authenticated":
        assert await session.ensure_authenticated(_credential()) is True
    else:
        expected = {"403": BrowserProtectionDetected, "429": BrowserRateLimited}
        with pytest.raises(expected.get(boundary, PydollLoginResponseUnavailable)):
            await session.ensure_authenticated(_credential())
    assert probe.await_count == int(boundary in {"authenticated", "late_true", "unavailable"})
    assert read.await_count == 1 + int(recovered)
    submit.assert_awaited_once()
    assert not tab.callbacks


@pytest.mark.asyncio
@pytest.mark.parametrize("boundary", ["before_retry", "during_retry"])
async def test_submission_poll_expired_recovery_has_no_official_result(
    monkeypatch: pytest.MonkeyPatch, boundary: str
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    driver = session._login_driver
    ticks = iter((0.0, 0.0, 0.1))
    driver._monotonic = lambda: next(ticks, 2.0)
    probe = AsyncMock(return_value=True)
    monkeypatch.setattr(session, "_probe_official_authenticated_session", probe)

    async def submitted() -> None:
        tab.request(post_data=_login_post_data())
        tab.response()
        tab.finish()

    def expire() -> None:
        assert driver._submission is not None
        driver._submission._monotonic = lambda: float("inf")

    async def advance(_: float) -> None:
        if boundary == "before_retry":
            expire()

    async def snapshot() -> PydollPageSnapshot:
        if read.await_count == 1:
            raise PageContextLost()
        expire()
        return PydollPageSnapshot("", (), url="https://www.korail.com/ticket/login")

    submit.side_effect = submitted
    driver._sleep = advance
    read = AsyncMock(side_effect=snapshot)
    monkeypatch.setattr(driver, "_snapshot", read)
    with pytest.raises(PydollLoginResponseUnavailable):
        await session.ensure_authenticated(_credential())
    assert read.await_count == (1 if boundary == "before_retry" else 2)
    submit.assert_awaited_once()
    probe.assert_not_awaited()
    assert not tab.callbacks


@pytest.mark.asyncio
@pytest.mark.parametrize("recovered", [False, True], ids=["normal", "recovered"])
@pytest.mark.parametrize("boundary", ["close", "rearm", "owner", "revision", "mode"])
@pytest.mark.parametrize("stage", ["positive_probe", "negative_probe", "after_negative"])
async def test_submission_poll_cannot_reuse_stale_evidence(
    monkeypatch: pytest.MonkeyPatch, recovered: bool, boundary: str, stage: str
) -> None:
    from copy import copy

    session, tab, submit = prepare_observed_login(monkeypatch, timeout_ms=5000)
    driver = session._login_driver
    now = 0.0
    driver._monotonic = lambda: now
    monkeypatch.setattr(
        session,
        "_observe_login_submission_context",
        partial(session._observe_login_submission_context, monotonic=driver._monotonic),
    )

    def complete(key: str) -> None:
        tab.request(key, post_data=_login_post_data())
        tab.response(request_id=key)
        tab.finish(key)

    def invalidate() -> None:
        nonlocal now
        owner = driver._submission
        assert owner is not None
        if boundary == "owner":
            # Same epoch, revision and completed snapshot, but a different observer.
            driver._submission = copy(owner)
        elif boundary == "mode":
            monkeypatch.setattr(owner, "authentication_verification_mode", lambda: "blocked")
        elif boundary == "revision":
            complete("later")
        else:
            owner.close()
            if boundary == "rearm":
                owner.arm()
                complete("replacement")
        if stage == "after_negative":
            now = 5.01

    async def snapshot() -> PydollPageSnapshot:
        if recovered and read.await_count == 1:
            raise PageContextLost()
        if probe.await_count:
            invalidate()
        return PydollPageSnapshot("", (), url="https://www.korail.com/ticket/login")

    async def check() -> bool:
        if stage != "after_negative":
            invalidate()
        return stage == "positive_probe"

    async def advance(_: float) -> None:
        nonlocal now
        now = 5.1 if probe.await_count and stage != "after_negative" else now + 0.1

    submit.side_effect = lambda: complete("login")
    driver._sleep = advance
    read = AsyncMock(side_effect=snapshot)
    probe = AsyncMock(side_effect=check)
    monkeypatch.setattr(driver, "_snapshot", read)
    monkeypatch.setattr(session, "_probe_official_authenticated_session", probe)
    with pytest.raises(PydollLoginResponseUnavailable) as failure:
        await session.ensure_authenticated(_credential())
    assert failure.value.retry_after_seconds == 300
    assert read.await_count == 1 + int(recovered) + int(stage == "after_negative")
    submit.assert_awaited_once()
    probe.assert_awaited_once()
    assert not tab.callbacks


def prepare_negative_probe_poll(
    monkeypatch: pytest.MonkeyPatch, *, timeout: int, recovered: bool, expiry: str
) -> tuple[_PydollSession, Callable[[], None]]:
    """One clock, two deadlines: the observer starts before the click returns."""
    session, tab, submit = prepare_observed_login(monkeypatch, timeout_ms=timeout * 1000)
    driver = session._login_driver
    now_ms = 0
    end_ms = timeout * 1000
    reads: list[int] = []
    checks: list[int] = []
    driver._monotonic = lambda: now_ms / 1000
    monkeypatch.setattr(
        session,
        "_observe_login_submission_context",
        partial(session._observe_login_submission_context, monotonic=driver._monotonic),
    )

    async def submitted() -> None:
        nonlocal now_ms
        tab.request(post_data=_login_post_data())
        tab.response(mime="application/json")
        tab.finish()
        tab.response_bodies["login"] = {"result": {"body": "{}", "base64Encoded": False}}
        now_ms = 1550

    async def read(*args: object, **kwargs: object) -> object:
        nonlocal now_ms
        reads.append(now_ms)
        if recovered and len(reads) == 1:
            return {"error": {"code": -32000, "message": "Execution context was destroyed."}}
        if expiry == "during_read" and now_ms == end_ms - 50:
            now_ms = end_ms + 10
        page = {
            "url": "https://www.korail.com/ticket/login",
            "body": "",
            "title": "",
            "rows": [],
            "reservationRows": [],
            "protectionTexts": [],
        }
        return {"result": {"result": {"value": page}}}

    async def logged_out() -> bool:
        nonlocal now_ms
        now_ms = 1650
        checks.append(now_ms)
        return False

    async def advance(delay: float) -> None:
        nonlocal now_ms
        assert delay == 0.1
        now_ms += 100
        if expiry == "before_read" and now_ms == end_ms - 50:
            now_ms = end_ms + 10

    def verify() -> None:
        submit.assert_awaited_once()
        assert checks == [1650]
        assert sum(c.get("method") == "Network.getResponseBody" for c in tab.command_calls) == 1
        # A lost first read consumes one tick, not a new window or a second probe.
        first = [1550, 1650] if recovered else [1550]
        stop = end_ms - 50 if expiry == "before_read" else end_ms
        assert reads == first + list(range(1750, stop, 100))
        assert now_ms >= end_ms
        assert not tab.callbacks

    submit.side_effect = submitted
    driver._sleep = advance
    monkeypatch.setattr(session._search_driver, "_execute_script", read)
    monkeypatch.setattr(driver, "_snapshot", session._search_driver.snapshot)
    monkeypatch.setattr(session, "_probe_official_authenticated_session", logged_out)
    return session, verify


@pytest.mark.asyncio
@pytest.mark.parametrize("in_place", [False, True], ids=["initial", "in_place"])
@pytest.mark.parametrize("timeout", [5, 25])
@pytest.mark.parametrize("recovered", [False, True], ids=["normal", "recovered"])
@pytest.mark.parametrize("expiry", ["before_read", "during_read", "after_read"])
async def test_negative_probe_poll_expiry(
    monkeypatch: pytest.MonkeyPatch, timeout: int, recovered: bool, expiry: str, in_place: bool
) -> None:
    session, verify = prepare_negative_probe_poll(
        monkeypatch, timeout=timeout, recovered=recovered, expiry=expiry
    )
    login = session._authenticate_in_place if in_place else session.ensure_authenticated
    try:
        assert await login(_credential()) is False
    finally:
        verify()


def prepare_negative_probe_deadline(
    monkeypatch: pytest.MonkeyPatch, *, timeout: int, boundary: str, recovered: bool
) -> tuple[_PydollSession, ObservedLoginTab, AsyncMock, AsyncMock]:
    """Only the official check supplies a verdict; the body is diagnostic."""
    session, tab, submit = prepare_observed_login(monkeypatch, timeout_ms=timeout * 1000)
    driver = session._login_driver
    now = 0.0
    # After the probe, mode, active group and diagnostic entry sample the same clock.
    lead_us = {"group_check": 2, "diagnostic_entry": 3, "after_entry": 4}.get(boundary)

    def monotonic() -> float:
        nonlocal now
        if lead_us is not None and probe.await_count and now < timeout:
            now = round(now + 0.000001, 6)
        return now

    driver._monotonic = monotonic
    monkeypatch.setattr(
        session,
        "_observe_login_submission_context",
        partial(session._observe_login_submission_context, monotonic=monotonic),
    )

    async def submitted() -> None:
        nonlocal now
        tab.request(post_data=_login_post_data())
        tab.response(mime="application/json")
        tab.finish()
        if lead_us is not None:
            now = 1.55

    async def logged_out() -> bool:
        nonlocal now
        if lead_us is not None:
            now = timeout - lead_us / 1_000_000
        else:
            now = timeout + 0.01 if boundary == "late_probe" else timeout - 0.02
        return False

    page = PydollPageSnapshot("", (), url="https://www.korail.com/ticket/login")
    read = AsyncMock(side_effect=[PageContextLost(), page] if recovered else [page])
    monkeypatch.setattr(driver, "_snapshot", read)

    async def advance(_: float) -> None:
        nonlocal now
        if recovered and read.await_count == 1:
            # The replacement read stays inside the observer window either way.
            now = 0.1 if lead_us is None else 1.65
        else:
            now = timeout + (0.1 if lead_us is None else 2)

    execute = tab._execute_command

    async def command(request: dict[str, object]) -> object:
        nonlocal now
        result = await execute(request)
        if request.get("method") != "Network.getResponseBody":
            return result
        owner = driver._submission
        assert owner is not None
        if boundary in {"close", "rearm"}:
            owner.close()
            if boundary == "rearm":
                owner.arm()
        if boundary in {"rearm", "new_group", "403", "429"}:
            tab.request("second", post_data=_login_post_data())
            tab.response(int(boundary) if boundary in {"403", "429"} else 200, request_id="second")
            tab.finish("second")
        if boundary != "immediate":
            now = timeout + 0.01
        if boundary == "timeout":
            raise TimeoutError
        return {"result": {"body": "{}", "base64Encoded": False}}

    driver._sleep = advance
    submit.side_effect = submitted
    probe = AsyncMock(side_effect=logged_out)
    monkeypatch.setattr(session, "_probe_official_authenticated_session", probe)
    monkeypatch.setattr(tab, "_execute_command", command)
    return session, tab, submit, probe


@pytest.mark.asyncio
@pytest.mark.parametrize("timeout", [5, 25])
@pytest.mark.parametrize(
    "boundary",
    ["immediate", "delayed", "timeout", "late_probe", "close", "rearm", "new_group", "403", "429"],
)
@pytest.mark.parametrize("recovered", [False, True], ids=["normal", "recovered"])
async def test_negative_probe_deadline_during_diagnostic_read(
    monkeypatch: pytest.MonkeyPatch, timeout: int, boundary: str, recovered: bool
) -> None:
    session, tab, submit, probe = prepare_negative_probe_deadline(
        monkeypatch, timeout=timeout, boundary=boundary, recovered=recovered
    )
    if boundary in {"immediate", "delayed", "timeout"}:
        assert await session.ensure_authenticated(_credential()) is False
    elif boundary in {"403", "429"}:
        expected = BrowserProtectionDetected if boundary == "403" else BrowserRateLimited
        with pytest.raises(expected):
            await session.ensure_authenticated(_credential())
    else:
        with pytest.raises(PydollLoginResponseUnavailable):
            await session.ensure_authenticated(_credential())
    submit.assert_awaited_once()
    probe.assert_awaited_once()
    assert sum(c.get("method") == "Network.getResponseBody" for c in tab.command_calls) == (
        0 if boundary == "late_probe" else 1
    )
    assert not tab.callbacks


@pytest.mark.asyncio
@pytest.mark.parametrize("in_place", [False, True], ids=["initial", "in_place"])
@pytest.mark.parametrize("timeout", [5, 25])
@pytest.mark.parametrize("recovered", [False, True], ids=["normal", "recovered"])
@pytest.mark.parametrize("boundary", ["group_check", "diagnostic_entry", "after_entry"])
async def test_negative_probe_diagnostic_entry_expiry(
    monkeypatch: pytest.MonkeyPatch, boundary: str, recovered: bool, timeout: int, in_place: bool
) -> None:
    session, tab, submit, probe = prepare_negative_probe_deadline(
        monkeypatch, timeout=timeout, boundary=boundary, recovered=recovered
    )
    login = session._authenticate_in_place if in_place else session.ensure_authenticated
    if boundary == "group_check":
        # Expiry before the group check means the probe was never accepted.
        with pytest.raises(PydollLoginResponseUnavailable) as failure:
            await login(_credential())
        assert failure.value.retry_after_seconds == 300
    else:
        assert await login(_credential()) is False
    submit.assert_awaited_once()
    probe.assert_awaited_once()
    body_reads = sum(c.get("method") == "Network.getResponseBody" for c in tab.command_calls)
    assert body_reads == int(boundary == "after_entry")
    assert not tab.callbacks


@pytest.mark.asyncio
@pytest.mark.parametrize("boundary", ["header", "probe", "negative_probe"])
async def test_closed_window_cannot_confirm_late_evidence(
    monkeypatch: pytest.MonkeyPatch, boundary: str
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    driver = session._login_driver

    def close_window() -> None:
        assert driver._submission is not None
        driver._submission.close()

    async def submitted() -> None:
        tab.request(post_data=_login_post_data())
        tab.response()
        tab.finish()

    async def header() -> bool:
        if boundary == "header" and driver._submission is not None:
            close_window()
            return True
        return False

    async def check() -> bool:
        close_window()
        return boundary == "probe"

    submit.side_effect = submitted
    probe = AsyncMock(side_effect=check)
    monkeypatch.setattr(session, "_has_authenticated_header", header)
    monkeypatch.setattr(session, "_probe_official_authenticated_session", probe)
    ticks = iter((0.0, 0.0, 2.0))
    driver._monotonic = lambda: next(ticks, 2.0)
    driver._sleep = AsyncMock()
    with pytest.raises(PydollLoginResponseUnavailable) as error:
        await session.ensure_authenticated(_credential())
    assert error.value.stage == "login_response"
    assert probe.await_count == (0 if boundary == "header" else 1)
    submit.assert_awaited_once()
    assert tab.callbacks == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("boundary", ["closed", "rearmed", "new_member", "during_read"])
async def test_context_retry_cannot_adopt_a_new_submission_group(
    monkeypatch: pytest.MonkeyPatch, boundary: str
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    driver = session._login_driver
    probe = AsyncMock(return_value=True)
    monkeypatch.setattr(session, "_probe_official_authenticated_session", probe)

    def complete(key: str) -> None:
        tab.request(key, post_data=_login_post_data())
        tab.response(request_id=key)
        tab.finish(key)

    async def advance(_: float) -> None:
        owner = driver._submission
        assert owner is not None
        if boundary in {"closed", "rearmed"}:
            owner.close()
        if boundary == "rearmed":
            owner.arm()
        if boundary in {"new_member", "rearmed"}:
            complete("later")

    reads = 0

    async def snapshot() -> PydollPageSnapshot:
        nonlocal reads
        reads += 1
        if reads == 1:
            raise PageContextLost()
        if boundary == "during_read":
            complete("later")
        return PydollPageSnapshot("", (), url="https://www.korail.com/ticket/search/general")

    submit.side_effect = lambda: complete("first")
    driver._sleep = advance
    monkeypatch.setattr(driver, "_snapshot", snapshot)
    with pytest.raises(PydollLoginResponseUnavailable) as error:
        await session.ensure_authenticated(_credential())
    assert error.value.stage == "login_response"
    assert reads == (2 if boundary == "during_read" else 1)
    probe.assert_not_awaited()
    submit.assert_awaited_once()
    assert tab.callbacks == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("lost_reads", [1, 2])
async def test_navigation_context_loss_keeps_one_submission_window(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, lost_reads: int
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    driver = session._login_driver
    probe = AsyncMock(return_value=True)
    monkeypatch.setattr(session, "_probe_official_authenticated_session", probe)
    # Use the real snapshot decoder: the vendor returns a CDP error, not an exception.
    lost = {"error": {"code": -32000, "message": "Execution context was destroyed."}}
    page = {
        "url": "https://www.korail.com/ticket/search/general",
        "body": "",
        "title": "",
        "rows": [],
        "reservationRows": [],
        "protectionTexts": [],
    }
    read = AsyncMock(side_effect=[lost] * lost_reads + [{"result": {"result": {"value": page}}}])
    monkeypatch.setattr(session._search_driver, "_execute_script", read)
    monkeypatch.setattr(driver, "_snapshot", session._search_driver.snapshot)
    submit.side_effect = lambda: tab.request(post_data=_login_post_data())

    async def advance(delay: float) -> None:
        assert delay == 0.1
        probe.assert_not_awaited()
        tab.response()
        tab.finish()

    driver._sleep = advance
    with caplog.at_level("INFO"):
        if lost_reads == 1:
            assert await session.ensure_authenticated(_credential()) is True
            probe.assert_awaited_once()
        else:
            with pytest.raises(PydollLoginResponseUnavailable) as error:
                await session.ensure_authenticated(_credential())
            assert error.value.retry_after_seconds == 300
            probe.assert_not_awaited()
    submit.assert_awaited_once()
    assert read.await_count == 2
    assert tab.callbacks == {}
    (line,) = _window_lines(caplog)
    assert "ticks=2 " in line
    assert "raw_requests=1 accepted=1 " in line
    if lost_reads == 1:
        assert "result=authenticated " in line and "snapshot_reads=1 " in line
    else:
        assert "snapshot_reads=0 " in line
    assert "Execution context was destroyed" not in caplog.text


@pytest.mark.asyncio
async def test_normal_login_never_probes_until_submission_loading_finished(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    probe = AsyncMock(return_value=True)
    monkeypatch.setattr(session, "_probe_official_authenticated_session", probe)
    submit.side_effect = lambda: tab.request(post_data=_login_post_data())
    stages: list[str] = []

    async def advance(_: float) -> None:
        probe.assert_not_awaited()
        assert session._login_driver._submission is not None
        stages.append(session._login_driver._submission.snapshot().state)
        if len(stages) == 1:
            tab.response()
        else:
            tab.finish()

    session._login_driver._sleep = advance
    with (
        caplog.at_level("INFO"),
        login_submission_pacing(MemoryProviderCooldown(), LoginSubmissionPurpose.REQUIRED),
    ):
        assert await session.ensure_authenticated(_credential()) is True
    assert stages == ["posted", "in_flight"]
    (line,) = _window_lines(caplog)
    fields = dict(field.split("=", 1) for field in line.split()[4:])
    assert fields["flow"] == "required"
    assert fields["result"] == "authenticated"
    assert fields["ticks"] == fields["snapshot_reads"] == "3"
    assert fields["probes"] == fields["accepted"] == "1"
    assert fields["last_poll_state"] == "completed"
    assert fields["last_poll_failure"] == "none"
    submit.assert_awaited_once()
    probe.assert_awaited_once()
    assert tab.callbacks == {}
    # t_b439f1cc: the dyna asset journal registers one extra Network listener for
    # the login navigations and removes it (id 1) when the navigations end; the
    # submission observer's four callbacks then reuse ids 1..4, so the removed
    # ledger gains one leading 1. The observer's own four removals are unchanged.
    assert tab.removed == [1, 1, 2, 3, 4]


@pytest.mark.asyncio
async def test_existing_header_is_not_accepted_while_submission_is_pending(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    header = AsyncMock(side_effect=(False, True))
    monkeypatch.setattr(session, "_has_authenticated_header", header)
    probe = AsyncMock(return_value=True)
    monkeypatch.setattr(session, "_probe_official_authenticated_session", probe)
    submit.side_effect = lambda: tab.request(post_data=_login_post_data())

    async def finish(_: float) -> None:
        assert header.await_count == 1
        probe.assert_not_awaited()
        tab.response()
        tab.finish()

    session._login_driver._sleep = finish
    assert await session.ensure_authenticated(_credential()) is True
    probe.assert_not_awaited()
    assert tab.callbacks == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("positive_evidence", ["header", "official_probe", "none"])
async def test_two_completed_login_posts_still_require_independent_authentication_evidence(
    monkeypatch: pytest.MonkeyPatch,
    positive_evidence: str,
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    header = AsyncMock(side_effect=(False, positive_evidence == "header"))
    monkeypatch.setattr(session, "_has_authenticated_header", header)
    probe = AsyncMock(return_value=positive_evidence == "official_probe")
    monkeypatch.setattr(session, "_probe_official_authenticated_session", probe)

    async def submitted() -> None:
        tab.request(post_data=_login_post_data())
        tab.response()
        tab.request("second", post_data=_login_post_data())
        tab.finish()

    submit.side_effect = submitted

    async def finish_second(_: float) -> None:
        if positive_evidence == "none" and probe.await_count:
            return
        assert header.await_count == 1
        probe.assert_not_awaited()
        assert session._login_driver._submission is not None
        assert session._login_driver._submission.snapshot().safe_to_probe is False
        tab.response(request_id="second")
        tab.finish("second")

    session._login_driver._sleep = finish_second
    if positive_evidence == "none":
        ticks = iter((0.0, 0.0, 0.0, 2.0))
        session._login_driver._monotonic = lambda: next(ticks, 2.0)
    assert await session.ensure_authenticated(_credential()) is (positive_evidence != "none")
    submit.assert_awaited_once()
    if positive_evidence == "header":
        probe.assert_not_awaited()
    else:
        probe.assert_awaited_once()
    assert tab.callbacks == {}
    # t_b439f1cc: the dyna asset journal registers one extra Network listener for
    # the login navigations and removes it (id 1) when the navigations end; the
    # submission observer's four callbacks then reuse ids 1..4, so the removed
    # ledger gains one leading 1. The observer's own four removals are unchanged.
    assert tab.removed == [1, 1, 2, 3, 4]
    tab.request("late-after-close")
    tab.response(500, request_id="late-after-close")
    assert session._login_driver._submission is None


@pytest.mark.asyncio
@pytest.mark.parametrize("arrival_during", ["header", "official_probe"])
async def test_late_post_during_authentication_evidence_blocks_success_until_finished(
    monkeypatch: pytest.MonkeyPatch,
    arrival_during: str,
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    header_reads = 0

    async def read_header() -> bool:
        nonlocal header_reads
        header_reads += 1
        if header_reads == 1:
            return False
        if header_reads == 2:
            if arrival_during == "header":
                tab.request("second", post_data=_login_post_data())
                return True
            return False
        return True

    header = AsyncMock(side_effect=read_header)
    monkeypatch.setattr(session, "_has_authenticated_header", header)

    async def read_probe() -> bool:
        tab.request("second", post_data=_login_post_data())
        return True

    probe = AsyncMock(side_effect=read_probe)
    monkeypatch.setattr(session, "_probe_official_authenticated_session", probe)

    async def submitted() -> None:
        tab.request(post_data=_login_post_data())
        tab.response()
        tab.finish()

    submit.side_effect = submitted
    waits = 0

    async def finish_late_post(_: float) -> None:
        nonlocal waits
        waits += 1
        assert header.await_count == 2
        assert probe.await_count == (arrival_during == "official_probe")
        assert session._login_driver._submission is not None
        assert session._login_driver._submission.snapshot().safe_to_probe is False
        tab.response(request_id="second")
        tab.finish("second")

    session._login_driver._sleep = finish_late_post
    assert await session.ensure_authenticated(_credential()) is True
    assert waits == 1
    submit.assert_awaited_once()
    assert probe.await_count == (arrival_during == "official_probe")
    assert tab.callbacks == {}
    # t_b439f1cc: the dyna asset journal registers one extra Network listener for
    # the login navigations and removes it (id 1) when the navigations end; the
    # submission observer's four callbacks then reuse ids 1..4, so the removed
    # ledger gains one leading 1. The observer's own four removals are unchanged.
    assert tab.removed == [1, 1, 2, 3, 4]


@pytest.mark.asyncio
@pytest.mark.parametrize("probe_result", [False, True])
@pytest.mark.parametrize("completion", ["during_probe", "after_probe"])
async def test_changed_probe_group_never_attests_authentication_or_rejection(
    monkeypatch: pytest.MonkeyPatch,
    probe_result: bool,
    completion: str,
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)

    async def submitted() -> None:
        tab.request(post_data=_login_post_data())
        tab.response()
        tab.finish()

    submit.side_effect = submitted

    async def probe_session() -> bool:
        tab.request("second", post_data=_login_post_data())
        if completion == "during_probe":
            tab.response(request_id="second")
            tab.finish("second")
        return probe_result

    probe = AsyncMock(side_effect=probe_session)
    monkeypatch.setattr(session, "_probe_official_authenticated_session", probe)

    async def finish_pending(_: float) -> None:
        if completion == "after_probe":
            tab.response(request_id="second")
            tab.finish("second")

    session._login_driver._sleep = finish_pending
    ticks = iter((0.0, 0.0, 0.0, 2.0))
    session._login_driver._monotonic = lambda: next(ticks, 2.0)
    with pytest.raises(PydollLoginResponseUnavailable) as error:
        await session.ensure_authenticated(_credential())
    assert error.value.stage == "login_response"
    assert error.value.retry_after_seconds == 300
    # 전송은 완료됐지만 바뀐 그룹의 과거 probe는 인증의 양성·음성 근거가 아니다.
    assert error.value.submission_state == "completed"
    assert error.value.submission_status == 200
    probe.assert_awaited_once()
    submit.assert_awaited_once()
    assert tab.callbacks == {}
    # t_b439f1cc: the dyna asset journal registers one extra Network listener for
    # the login navigations and removes it (id 1) when the navigations end; the
    # submission observer's four callbacks then reuse ids 1..4, so the removed
    # ledger gains one leading 1. The observer's own four removals are unchanged.
    assert tab.removed == [1, 1, 2, 3, 4]


@pytest.mark.asyncio
async def test_late_completed_group_after_negative_probe_cannot_reuse_rejection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    probe = AsyncMock(return_value=False)
    monkeypatch.setattr(session, "_probe_official_authenticated_session", probe)

    async def submitted() -> None:
        tab.request(post_data=_login_post_data())
        tab.response()
        tab.finish()

    submit.side_effect = submitted

    async def arrive_after_probe(_: float) -> None:
        probe.assert_awaited_once()
        tab.request("second", post_data=_login_post_data())
        tab.response(request_id="second")
        tab.finish("second")

    session._login_driver._sleep = arrive_after_probe
    ticks = iter((0.0, 0.0, 2.0))
    session._login_driver._monotonic = lambda: next(ticks, 2.0)
    with pytest.raises(PydollLoginResponseUnavailable):
        await session.ensure_authenticated(_credential())
    probe.assert_awaited_once()
    submit.assert_awaited_once()
    assert tab.callbacks == {}


@pytest.mark.asyncio
async def test_completed_late_post_during_header_read_invalidates_old_positive_header(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    reads = 0

    async def header() -> bool:
        nonlocal reads
        reads += 1
        if reads == 2:
            tab.request("second", post_data=_login_post_data())
            tab.response(request_id="second")
            tab.finish("second")
            return True
        return False

    monkeypatch.setattr(session, "_has_authenticated_header", AsyncMock(side_effect=header))
    probe = AsyncMock(return_value=False)
    monkeypatch.setattr(session, "_probe_official_authenticated_session", probe)

    async def submitted() -> None:
        tab.request(post_data=_login_post_data())
        tab.response()
        tab.finish()

    submit.side_effect = submitted
    session._login_driver._sleep = AsyncMock()
    ticks = iter((0.0, 0.0, 0.0, 2.0))
    session._login_driver._monotonic = lambda: next(ticks, 2.0)
    assert await session.ensure_authenticated(_credential()) is False
    assert reads == 3
    probe.assert_awaited_once()
    submit.assert_awaited_once()
    assert tab.callbacks == {}
    # t_b439f1cc: the dyna asset journal registers one extra Network listener for
    # the login navigations and removes it (id 1) when the navigations end; the
    # submission observer's four callbacks then reuse ids 1..4, so the removed
    # ledger gains one leading 1. The observer's own four removals are unchanged.
    assert tab.removed == [1, 1, 2, 3, 4]


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [500, 403, 429])
async def test_second_login_post_failure_blocks_probe_and_cleans_callbacks(
    monkeypatch: pytest.MonkeyPatch,
    status: int,
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    probe = AsyncMock(return_value=True)
    monkeypatch.setattr(session, "_probe_official_authenticated_session", probe)

    async def submitted() -> None:
        tab.request()
        tab.response()
        tab.finish()
        tab.request("second")
        tab.response(status, request_id="second")

    submit.side_effect = submitted
    expected = {
        500: PydollLoginResponseUnavailable,
        403: BrowserProtectionDetected,
        429: BrowserRateLimited,
    }[status]
    with pytest.raises(expected):
        await session.ensure_authenticated(_credential())
    probe.assert_not_awaited()
    submit.assert_awaited_once()
    assert tab.callbacks == {}
    # t_b439f1cc: the dyna asset journal registers one extra Network listener for
    # the login navigations and removes it (id 1) when the navigations end; the
    # submission observer's four callbacks then reuse ids 1..4, so the removed
    # ledger gains one leading 1. The observer's own four removals are unchanged.
    assert tab.removed == [1, 1, 2, 3, 4]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("header_present", "probe_outcome", "expected"),
    [
        (True, True, "authenticated"),
        (True, False, "unavailable"),
        (False, True, "unavailable"),
    ],
)
@pytest.mark.parametrize("recovered", [False, True], ids=["normal", "recovered"])
async def test_confirmed_integration_failure_requires_two_independent_auth_signals(
    monkeypatch: pytest.MonkeyPatch,
    recovered: bool,
    header_present: bool,
    probe_outcome: bool,
    expected: str,
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    header = AsyncMock(side_effect=(False, header_present))
    probe = AsyncMock(return_value=probe_outcome)
    monkeypatch.setattr(session, "_has_authenticated_header", header)
    monkeypatch.setattr(session, "_probe_official_authenticated_session", probe)
    monkeypatch.setattr(
        session,
        "_snapshot",
        AsyncMock(
            return_value=PydollPageSnapshot(
                "통신 오류",
                (),
                network_responses=((500, "business_xhr"),),
                url="https://www.korail.com/ticket/login",
            )
        ),
    )
    login_url = "https://www.korail.com/ebizweb/common/loginProcess"
    integration_url = "https://www.korail.com/ebizweb/integrate/srCheck.do"

    async def submitted() -> None:
        tab.request(url=login_url, post_data=_login_post_data())
        tab.response(url=login_url)
        tab.finish()
        tab.request("integration", url=integration_url)
        if not recovered:
            finish_integration()

    def finish_integration() -> None:
        tab.response(500, request_id="integration", url=integration_url)
        tab.finish("integration")

    submit.side_effect = submitted

    async def read_page() -> PydollPageSnapshot:
        if recovered and read.await_count == 1:
            raise PageContextLost()
        if recovered:
            finish_integration()
        return await session._snapshot()

    read = AsyncMock(side_effect=read_page)
    monkeypatch.setattr(session._login_driver, "_snapshot", read)
    session._login_driver._sleep = AsyncMock()
    ticks = iter((0.0, 0.0, 0.1, 2.0) if recovered else (0.0, 0.0, 2.0))
    session._login_driver._monotonic = lambda: next(ticks, 2.0)

    if expected == "authenticated":
        assert await session.ensure_authenticated(_credential()) is True
        probe.assert_awaited_once()
    else:
        with pytest.raises(PydollLoginResponseUnavailable):
            await session.ensure_authenticated(_credential())
        if header_present:
            probe.assert_awaited_once()
        else:
            probe.assert_not_awaited()
    assert read.await_count == 1 + int(recovered)
    submit.assert_awaited_once()
    assert tab.callbacks == {}


@pytest.mark.asyncio
async def test_confirmed_login_failure_cannot_be_overridden_by_positive_auth_signals(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    header = AsyncMock(side_effect=(False, True))
    probe = AsyncMock(return_value=True)
    monkeypatch.setattr(session, "_has_authenticated_header", header)
    monkeypatch.setattr(session, "_probe_official_authenticated_session", probe)
    monkeypatch.setattr(
        session,
        "_snapshot",
        AsyncMock(
            return_value=PydollPageSnapshot(
                "통신 오류",
                (),
                network_responses=((500, "business_xhr"),),
                url="https://www.korail.com/ticket/login",
            )
        ),
    )
    login_url = "https://www.korail.com/ebizweb/common/loginProcess"

    async def submitted() -> None:
        tab.request(url=login_url)
        tab.response(500, url=login_url)
        tab.finish()

    submit.side_effect = submitted
    with pytest.raises(PydollLoginResponseUnavailable):
        await session.ensure_authenticated(_credential())
    probe.assert_not_awaited()
    submit.assert_awaited_once()
    assert tab.callbacks == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["http_500", "network", "missing", "incomplete_multi"])
@pytest.mark.parametrize("in_place", [False, True])
async def test_submission_failure_is_source_unavailable_and_never_auth_required(
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
    in_place: bool,
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    probe = AsyncMock(return_value=False)
    monkeypatch.setattr(session, "_probe_official_authenticated_session", probe)

    async def fail() -> None:
        if failure == "missing":
            return
        tab.request(post_data=_login_post_data())
        if failure == "http_500":
            tab.response(500)
        elif failure == "network":
            tab.emit("failed", {"requestId": "login", "errorText": "fixture-error"})
        else:
            tab.request("second", post_data=_login_post_data())
            # 두 번째 정상 요청은 허용하지만 미완료 제출 창은 timeout으로 닫힌다.
            assert session._login_driver._submission is not None
            session._login_driver._submission._monotonic = lambda: float("inf")

    submit.side_effect = fail
    if failure == "missing":
        ticks = iter((0.0, 0.0, 2.0))
        session._login_driver._monotonic = lambda: next(ticks, 2.0)
    with pytest.raises(BrowserSourceUnavailable) as error:
        if in_place:
            await session._authenticate_in_place(_credential())
        else:
            await session.ensure_authenticated(_credential())
    assert error.value.stage == "login_response"
    if failure == "missing":
        assert type(error.value) is BrowserSourceUnavailable
    else:
        assert isinstance(error.value, PydollLoginResponseUnavailable)
        assert error.value.failure_kind == "provider_submission_failed"
        assert error.value.retry_after_seconds == 300
        diagnostics = {
            "http_500": ("failed", "http_error", 500),
            "network": ("failed", "network_error", None),
            "incomplete_multi": ("failed", "timeout", None),
        }
        assert (
            error.value.submission_state,
            error.value.submission_failure,
            error.value.submission_status,
        ) == diagnostics[failure]
    submit.assert_awaited_once()
    probe.assert_not_awaited()
    assert tab.callbacks == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("header_outcome", ["present", "absent", "unavailable", "timeout"])
@pytest.mark.parametrize("in_place", [False, True])
async def test_failure_observes_existing_header_before_disposal_without_retry(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    header_outcome: str,
    in_place: bool,
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    probe = AsyncMock()
    monkeypatch.setattr(session, "_probe_official_authenticated_session", probe)
    session._login_driver._timeout_seconds = 0.05
    caplog.set_level("INFO")

    async def existing_header() -> bool:
        assert tab.callbacks, "Failure evidence must be read before the observer is disposed"
        if header_outcome == "unavailable":
            raise RuntimeError("fixture-private-dom-error")
        if header_outcome == "timeout":
            await asyncio.sleep(60)
        return header_outcome == "present"

    header = AsyncMock(side_effect=existing_header)

    async def failed() -> None:
        tab.request()
        tab.response(500)
        tab.finish()
        monkeypatch.setattr(session, "_has_authenticated_header", header)

    submit.side_effect = failed
    with pytest.raises(PydollLoginResponseUnavailable) as error:
        if in_place:
            await session._authenticate_in_place(_credential())
        else:
            await session.ensure_authenticated(_credential())
    assert error.value.submission_status == 500
    header.assert_awaited_once()
    submit.assert_awaited_once()
    probe.assert_not_awaited()
    assert tab.go_to.await_count == (0 if in_place else 2)
    assert tab.callbacks == {}
    expected_header = "unavailable" if header_outcome == "timeout" else header_outcome
    observations = [
        row.getMessage()
        for row in caplog.records
        if "login submission failure observation" in row.getMessage()
    ]
    assert len(observations) == 1
    assert f"header={expected_header}" in observations[0]
    assert '"status": 500' in observations[0]
    for private_value in (
        "fixture-account",
        "fixture-password",
        "fixture-private-dom-error",
        "dynamic-login",
    ):
        assert private_value not in observations[0]


@pytest.mark.asyncio
async def test_failure_log_serializes_only_verified_public_frame_coordinates(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    probe = AsyncMock()
    monkeypatch.setattr(session, "_probe_official_authenticated_session", probe)
    caplog.set_level("INFO")

    async def failed() -> None:
        tab.emit(
            "request",
            {
                "requestId": "fixture-private-request-id",
                "type": "XHR",
                "request": {
                    "method": "POST",
                    "url": "https://www.korail.com/fixture-private-path?fixture-private-query",
                },
                "initiator": {
                    "stack": {
                        "callFrames": [
                            {
                                "functionName": "fixture-private-function",
                                "url": "https://cdn.korail.com/bundle/"
                                "bundle.fcfd32491c1f6e0b2541.js?fixture-private-script-query",
                                "lineNumber": 2,
                                "columnNumber": 30620,
                            }
                        ]
                    }
                },
            },
        )
        tab.response(500, request_id="fixture-private-request-id")
        tab.finish("fixture-private-request-id")

    submit.side_effect = failed
    with pytest.raises(PydollLoginResponseUnavailable):
        await session.ensure_authenticated(_credential())
    observation = next(
        row.getMessage()
        for row in caplog.records
        if "login submission failure observation" in row.getMessage()
    )
    rows = json.loads(observation.partition("requests=")[2])
    assert rows[0]["public_callsite"] == "login_submit"
    assert rows[0]["initiator_kind"] == "unknown"
    assert rows[0]["initiator_frame_count"] == 1
    assert rows[0]["initiator_source_scopes"] == ["verified_main_bundle"]
    assert rows[0]["response_media"] == "unknown"
    assert rows[0]["initiator_public_frames"] == [
        {
            "source_id": "verified_main_bundle",
            "source_query_present": True,
            "line_0based": 2,
            "utf16_column_0based": 30620,
        }
    ]
    assert "fixture-private" not in observation
    assert "https://" not in observation
    probe.assert_not_awaited()
    submit.assert_awaited_once()
    assert tab.callbacks == {}


@pytest.mark.asyncio
async def test_failure_observation_cancellation_still_releases_owned_listeners(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    reading = asyncio.Event()

    async def existing_header() -> bool:
        reading.set()
        await asyncio.Event().wait()
        return False

    async def failed() -> None:
        tab.request()
        tab.response(500)
        monkeypatch.setattr(session, "_has_authenticated_header", existing_header)

    submit.side_effect = failed
    task = asyncio.create_task(session.ensure_authenticated(_credential()))
    await asyncio.wait_for(reading.wait(), timeout=1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert tab.callbacks == {}
    submit.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("phase", ["posted", "in_flight", "unavailable_probe", "logged_out"])
async def test_login_timeout_requires_explicit_negative_proof_to_return_auth_required(
    monkeypatch: pytest.MonkeyPatch,
    phase: str,
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    probe = AsyncMock(
        side_effect=BrowserSourceUnavailable("session_keepalive")
        if phase == "unavailable_probe"
        else None,
        return_value=False,
    )
    monkeypatch.setattr(session, "_probe_official_authenticated_session", probe)

    async def submitted() -> None:
        tab.request(post_data=_login_post_data())
        if phase != "posted":
            tab.response()
        if phase in {"unavailable_probe", "logged_out"}:
            tab.finish()

    submit.side_effect = submitted
    ticks = iter((0.0, 0.0, 2.0))
    session._login_driver._monotonic = lambda: next(ticks, 2.0)
    session._login_driver._sleep = AsyncMock()
    if phase == "logged_out":
        assert await session.ensure_authenticated(_credential()) is False
        probe.assert_awaited_once()
    else:
        with pytest.raises(BrowserSourceUnavailable) as error:
            await session.ensure_authenticated(_credential())
        assert error.value.stage == "login_response"
        assert isinstance(error.value, PydollLoginResponseUnavailable)
        if phase == "unavailable_probe":
            probe.assert_awaited_once()
        else:
            probe.assert_not_awaited()
    assert tab.callbacks == {}


@pytest.mark.asyncio
async def test_login_business_500_is_classified_at_login_response_stage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)

    async def failed() -> None:
        tab.request()
        tab.response(500)

    submit.side_effect = failed
    monkeypatch.setattr(
        session,
        "_snapshot",
        AsyncMock(
            return_value=PydollPageSnapshot(
                "통신 오류",
                (),
                network_responses=((500, "business_xhr"),),
                url="https://www.korail.com/ticket/login",
            )
        ),
    )
    with pytest.raises(BrowserSourceUnavailable) as error:
        await session.ensure_authenticated(_credential())
    assert isinstance(error.value, PydollLoginResponseUnavailable)
    assert error.value.stage == "login_response"
    assert tab.callbacks == {}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("phase", "step"), [("posted", "snapshot"), ("completed", "snapshot"), ("completed", "header")]
)
async def test_dom_observation_failure_after_dispatch_keeps_provider_retry_metadata(
    monkeypatch: pytest.MonkeyPatch,
    phase: str,
    step: str,
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)

    async def submitted() -> None:
        tab.request(post_data=_login_post_data())
        if phase == "completed":
            tab.response()
            tab.finish()
        if step == "header":
            monkeypatch.setattr(
                session,
                "_has_authenticated_header",
                AsyncMock(side_effect=BrowserSourceUnavailable("fixture_dom")),
            )

    submit.side_effect = submitted
    if step == "snapshot":
        monkeypatch.setattr(
            session, "_snapshot", AsyncMock(side_effect=BrowserSourceUnavailable("fixture_dom"))
        )
    with pytest.raises(PydollLoginResponseUnavailable) as error:
        await session.ensure_authenticated(_credential())
    assert error.value.failure_kind == "provider_submission_failed"
    assert error.value.retry_after_seconds == 300
    assert error.value.stage == "login_response"
    assert tab.callbacks == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [403, 429])
async def test_submission_preserves_explicit_http_protection_before_source_failure(
    monkeypatch: pytest.MonkeyPatch,
    status: int,
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)

    async def blocked() -> None:
        tab.request()
        tab.response(status)

    submit.side_effect = blocked
    expected = BrowserProtectionDetected if status == 403 else BrowserRateLimited
    with pytest.raises(expected):
        await session.ensure_authenticated(_credential())
    assert tab.callbacks == {}


@pytest.mark.asyncio
async def test_provider_maintenance_has_priority_over_login_http_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)

    async def failed() -> None:
        tab.request()
        tab.response(500)

    submit.side_effect = failed
    monkeypatch.setattr(
        session,
        "_snapshot",
        AsyncMock(
            return_value=PydollPageSnapshot(
                "서비스 점검", (), url="https://www.korail.com/rejectservice_job.html"
            )
        ),
    )
    with pytest.raises(BrowserProviderUnavailable) as error:
        await session.ensure_authenticated(_credential())
    assert error.value.trigger == "maintenance_page"
    assert tab.callbacks == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("in_place", [False, True])
async def test_cancellation_releases_login_observer_for_both_authentication_routes(
    monkeypatch: pytest.MonkeyPatch,
    in_place: bool,
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    submit.side_effect = tab.request
    monkeypatch.setattr(session, "_snapshot", AsyncMock(side_effect=asyncio.CancelledError()))
    with pytest.raises(asyncio.CancelledError):
        if in_place:
            await session._authenticate_in_place(_credential())
        else:
            await session.ensure_authenticated(_credential())
    assert tab.callbacks == {}
    assert session._login_driver._submission is None


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["rotate", "close", "exit"])
async def test_browser_releases_submission_listeners_before_tab_or_browser_cleanup(
    monkeypatch: pytest.MonkeyPatch,
    operation: str,
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    submit.side_effect = tab.request
    assert await session._submit_login_form(_credential()) is True
    assert len(tab.callbacks) == 4

    async def lifecycle_cleanup(**_: object) -> None:
        assert tab.callbacks == {}

    monkeypatch.setattr(session._chromium_lifecycle, "replace_tab", lifecycle_cleanup)
    monkeypatch.setattr(session._chromium_lifecycle, "close", lifecycle_cleanup)
    if operation == "rotate":
        await session._replace_tab()
    elif operation == "close":
        await session._close()
    else:
        await session.__aexit__(None, None, None)
    assert tab.callbacks == {}


@pytest.mark.asyncio
async def test_login_driver_resolves_session_monkeypatch_seams_after_construction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _PydollSession(
        "https://www.korail.com/ticket/search/general",
        1_000,
        True,
    )
    go_to = AsyncMock()
    session._tab = SimpleNamespace(go_to=go_to)
    has_authenticated_header = AsyncMock(return_value=False)
    submit_login_form = AsyncMock(return_value=True)
    wait_for_authentication = AsyncMock(return_value=True)
    confirm_authenticated_search = AsyncMock(return_value=True)
    monkeypatch.setattr(session, "_has_authenticated_header", has_authenticated_header)
    monkeypatch.setattr(session, "_submit_login_form", submit_login_form)
    monkeypatch.setattr(session, "_wait_for_login_authentication", wait_for_authentication)
    monkeypatch.setattr(session, "_confirm_authenticated_search", confirm_authenticated_search)

    assert await session.ensure_authenticated(_credential()) is True

    has_authenticated_header.assert_awaited_once_with()
    assert go_to.await_args_list == [
        call("https://www.korail.com/", timeout=1),
        call("https://www.korail.com/ticket/login", timeout=1),
    ]
    submit_login_form.assert_awaited_once_with(_credential())
    wait_for_authentication.assert_awaited_once()
    confirm_authenticated_search.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("in_place", [False, True])
async def test_manual_session_mode_never_navigates_or_submits_when_logged_out(
    monkeypatch: pytest.MonkeyPatch,
    in_place: bool,
) -> None:
    session = _PydollSession(
        "https://www.korail.com/ticket/search/general",
        1_000,
        False,
        manual_session_only=True,
    )
    go_to = AsyncMock()
    session._tab = SimpleNamespace(go_to=go_to)
    has_authenticated_header = AsyncMock(return_value=False)
    probe_authenticated_session = AsyncMock(return_value=False)
    submit_login_form = AsyncMock(return_value=True)
    monkeypatch.setattr(session, "_has_authenticated_header", has_authenticated_header)
    monkeypatch.setattr(
        session,
        "_probe_official_authenticated_session",
        probe_authenticated_session,
    )
    monkeypatch.setattr(session, "_submit_login_form", submit_login_form)

    with pytest.raises(BrowserSourceUnavailable) as raised:
        if in_place:
            await session._authenticate_in_place(_credential())
        else:
            await session.ensure_authenticated(_credential())

    assert raised.value.stage == "manual_login_required"
    has_authenticated_header.assert_awaited_once_with()
    probe_authenticated_session.assert_awaited_once_with()
    go_to.assert_not_awaited()
    submit_login_form.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("in_place", [False, True])
async def test_manual_session_mode_accepts_official_session_from_another_tab(
    monkeypatch: pytest.MonkeyPatch,
    in_place: bool,
) -> None:
    session = _PydollSession(
        "https://www.korail.com/ticket/search/general",
        1_000,
        False,
        manual_session_only=True,
    )
    go_to = AsyncMock()
    session._tab = SimpleNamespace(go_to=go_to)
    has_authenticated_header = AsyncMock(return_value=False)
    probe_authenticated_session = AsyncMock(return_value=True)
    confirm_authenticated_search = AsyncMock(return_value=True)
    submit_login_form = AsyncMock(return_value=True)
    monkeypatch.setattr(session, "_has_authenticated_header", has_authenticated_header)
    monkeypatch.setattr(
        session,
        "_probe_official_authenticated_session",
        probe_authenticated_session,
    )
    monkeypatch.setattr(session, "_confirm_authenticated_search", confirm_authenticated_search)
    monkeypatch.setattr(session, "_submit_login_form", submit_login_form)

    if in_place:
        assert await session._authenticate_in_place(_credential()) is True
        confirm_authenticated_search.assert_not_awaited()
    else:
        assert await session.ensure_authenticated(_credential()) is True
        confirm_authenticated_search.assert_awaited_once()
        assert confirm_authenticated_search.await_args is not None
        attempt = confirm_authenticated_search.await_args.args[0]
        assert attempt.post_submit_check_attempted is True
        assert attempt.post_submit_authenticated is True

    has_authenticated_header.assert_awaited_once_with()
    probe_authenticated_session.assert_awaited_once_with()
    go_to.assert_not_awaited()
    submit_login_form.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("in_place", [False, True])
async def test_manual_session_mode_retains_handoff_when_official_probe_is_unavailable(
    monkeypatch: pytest.MonkeyPatch,
    in_place: bool,
) -> None:
    session = _PydollSession(
        "https://www.korail.com/ticket/search/general",
        1_000,
        False,
        manual_session_only=True,
    )
    go_to = AsyncMock()
    session._tab = SimpleNamespace(go_to=go_to)
    monkeypatch.setattr(session, "_has_authenticated_header", AsyncMock(return_value=False))
    probe_authenticated_session = AsyncMock(
        side_effect=BrowserSourceUnavailable("session_keepalive")
    )
    monkeypatch.setattr(
        session,
        "_probe_official_authenticated_session",
        probe_authenticated_session,
    )
    submit_login_form = AsyncMock(return_value=True)
    monkeypatch.setattr(session, "_submit_login_form", submit_login_form)

    with pytest.raises(BrowserSourceUnavailable) as raised:
        if in_place:
            await session._authenticate_in_place(_credential())
        else:
            await session.ensure_authenticated(_credential())

    assert raised.value.stage == "manual_login_required"
    probe_authenticated_session.assert_awaited_once_with()
    go_to.assert_not_awaited()
    submit_login_form.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("in_place", [False, True])
@pytest.mark.parametrize(
    "error",
    [BrowserProtectionDetected(), BrowserRateLimited()],
    ids=("protected", "rate-limited"),
)
async def test_manual_session_mode_preserves_provider_limits_from_official_probe(
    monkeypatch: pytest.MonkeyPatch,
    in_place: bool,
    error: Exception,
) -> None:
    session = _PydollSession(
        "https://www.korail.com/ticket/search/general",
        1_000,
        False,
        manual_session_only=True,
    )
    go_to = AsyncMock()
    session._tab = SimpleNamespace(go_to=go_to)
    monkeypatch.setattr(session, "_has_authenticated_header", AsyncMock(return_value=False))
    probe_authenticated_session = AsyncMock(side_effect=error)
    monkeypatch.setattr(
        session,
        "_probe_official_authenticated_session",
        probe_authenticated_session,
    )
    submit_login_form = AsyncMock(return_value=True)
    monkeypatch.setattr(session, "_submit_login_form", submit_login_form)

    with pytest.raises(type(error)) as raised:
        if in_place:
            await session._authenticate_in_place(_credential())
        else:
            await session.ensure_authenticated(_credential())

    assert raised.value is error
    probe_authenticated_session.assert_awaited_once_with()
    go_to.assert_not_awaited()
    submit_login_form.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error",
    [BrowserProtectionDetected(), BrowserRateLimited()],
    ids=("protected", "rate-limited"),
)
async def test_in_place_failure_observation_without_a_submission_owner_keeps_the_original_error(
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
) -> None:
    # Owner-absence contract (integration regression, wt/deploy-login-fix @ e80061d): the
    # in-place official probe can fail with a protection or rate-limit verdict while no
    # credential POST ever opened a submission owner. The failure observation must skip
    # itself in that state and re-raise the provider error unchanged instead of surfacing
    # an AttributeError from owner.diagnostics().
    session = _PydollSession(
        "https://www.korail.com/ticket/search/general",
        1_000,
        False,
        manual_session_only=True,
    )
    session._tab = SimpleNamespace(go_to=AsyncMock())
    monkeypatch.setattr(session, "_has_authenticated_header", AsyncMock(return_value=False))
    monkeypatch.setattr(
        session,
        "_probe_official_authenticated_session",
        AsyncMock(side_effect=error),
    )
    monkeypatch.setattr(session, "_submit_login_form", AsyncMock(return_value=True))
    assert session._login_driver._submission is None

    with pytest.raises(type(error)) as raised:
        await session._authenticate_in_place(_credential())

    assert raised.value is error
    assert session._login_driver._submission is None


@pytest.mark.asyncio
async def test_manual_session_mode_accepts_existing_authenticated_profile(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _PydollSession(
        "https://www.korail.com/ticket/search/general",
        1_000,
        False,
        manual_session_only=True,
    )
    session._tab = SimpleNamespace(go_to=AsyncMock())
    monkeypatch.setattr(session, "_has_authenticated_header", AsyncMock(return_value=True))
    confirm_authenticated_search = AsyncMock(return_value=True)
    monkeypatch.setattr(session, "_confirm_authenticated_search", confirm_authenticated_search)

    assert await session.ensure_authenticated(_credential()) is True

    confirm_authenticated_search.assert_awaited_once()


def test_auth_contract_identity_remains_compatible_across_public_facades() -> None:
    assert browser_module.KorailCredentialInput is auth_contracts_module.KorailCredentialInput
    assert auth_actor_module.KorailCredentialInput is auth_contracts_module.KorailCredentialInput
    assert browser_module.KorailLoginMethod is auth_contracts_module.KorailLoginMethod
    assert auth_actor_module.KorailLoginMethod is auth_contracts_module.KorailLoginMethod
    assert PydollKorailBrowserClient is browser_module.PydollKorailBrowserClient


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error",
    [
        asyncio.CancelledError(),
        BrowserProtectionDetected(),
        BrowserRateLimited(),
        BrowserSourceUnavailable("existing_stage"),
    ],
    ids=("cancelled", "protection", "rate_limited", "source_unavailable"),
)
async def test_login_step_preserves_cancellation_and_classified_browser_errors(
    error: BaseException,
) -> None:
    async def fail() -> None:
        raise error

    with pytest.raises(type(error)) as captured:
        await login_step("new_stage", fail())

    assert captured.value is error


def test_login_driver_has_no_browser_or_lifecycle_actor_dependencies() -> None:
    module_path = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "rail_waitlist"
        / "korail_sidecar"
        / "pydoll"
        / "login_driver.py"
    )
    tree = ast.parse(module_path.read_text(encoding="utf-8"), filename=str(module_path))
    imported_modules = {
        node.module
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module is not None
    }

    assert imported_modules.isdisjoint(
        {
            "korail_pydoll_auth_actor",
            "korail_pydoll_browser",
            "korail_pydoll_confirmation_reader",
            "korail_pydoll_http_replay",
            "korail_pydoll_page_safety",
            "korail_pydoll_reservation_actor",
            "korail_pydoll_search_actor",
        }
    )


def _restored_profile_session(
    monkeypatch: pytest.MonkeyPatch,
    *,
    probe: AsyncMock,
    probe_restored_session: bool = True,
) -> tuple[_PydollSession, AsyncMock, AsyncMock, AsyncMock]:
    session = _PydollSession(
        "https://www.korail.com/ticket/search/general",
        1_000,
        False,
        probe_restored_session=probe_restored_session,
    )
    go_to = AsyncMock()
    session._tab = SimpleNamespace(go_to=go_to)
    monkeypatch.setattr(session, "_has_authenticated_header", AsyncMock(return_value=False))
    monkeypatch.setattr(session, "_probe_official_authenticated_session", probe)
    submit_login_form = AsyncMock(return_value=True)
    confirm_authenticated_search = AsyncMock(return_value=True)
    monkeypatch.setattr(session, "_submit_login_form", submit_login_form)
    monkeypatch.setattr(session, "_wait_for_login_authentication", AsyncMock(return_value=True))
    monkeypatch.setattr(session, "_confirm_authenticated_search", confirm_authenticated_search)
    return session, go_to, submit_login_form, confirm_authenticated_search


@pytest.mark.asyncio
async def test_restored_profile_session_is_reused_before_submitting_credentials(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    probe = AsyncMock(return_value=True)
    session, go_to, submit_login_form, confirm = _restored_profile_session(monkeypatch, probe=probe)

    with caplog.at_level("INFO"):
        assert await session.ensure_authenticated(_credential()) is True

    probe.assert_awaited_once_with()
    go_to.assert_not_awaited()
    submit_login_form.assert_not_awaited()
    assert confirm.await_args is not None
    attempt = confirm.await_args.args[0]
    assert attempt.post_submit_check_attempted is True
    assert attempt.post_submit_authenticated is True
    assert "stage=restored_session present=true" in caplog.text


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("probe_restored_session", "probe_result"),
    [
        (True, False),
        (True, BrowserSourceUnavailable("session_keepalive")),
        (False, True),
    ],
    ids=("logged-out", "probe-unavailable", "ephemeral-profile-skips-probe"),
)
async def test_restored_profile_probe_falls_back_to_the_existing_login(
    monkeypatch: pytest.MonkeyPatch,
    probe_restored_session: bool,
    probe_result: object,
) -> None:
    probe = (
        AsyncMock(side_effect=probe_result)
        if isinstance(probe_result, Exception)
        else AsyncMock(return_value=probe_result)
    )
    session, go_to, submit_login_form, _confirm = _restored_profile_session(
        monkeypatch, probe=probe, probe_restored_session=probe_restored_session
    )

    assert await session.ensure_authenticated(_credential()) is True

    assert probe.await_count == (1 if probe_restored_session else 0)
    assert go_to.await_args_list == [
        call("https://www.korail.com/", timeout=1),
        call("https://www.korail.com/ticket/login", timeout=1),
    ]
    submit_login_form.assert_awaited_once_with(_credential())


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error",
    [BrowserProtectionDetected(), BrowserRateLimited()],
    ids=("protected", "rate-limited"),
)
async def test_restored_profile_probe_preserves_provider_limits(
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
) -> None:
    session, go_to, submit_login_form, _confirm = _restored_profile_session(
        monkeypatch, probe=AsyncMock(side_effect=error)
    )

    with pytest.raises(type(error)) as raised:
        await session.ensure_authenticated(_credential())

    assert raised.value is error
    go_to.assert_not_awaited()
    submit_login_form.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error",
    [BrowserProtectionDetected(), BrowserRateLimited()],
    ids=("protected", "rate-limited"),
)
async def test_submission_failure_without_diagnostics_owner_preserves_the_original_error(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    error: Exception,
) -> None:
    """Failure observation without an owner must never replace the provider verdict.

    The forensic observation widened failure handling to run with ``_submission``
    unset (official-probe-only paths never open the submission observer). An
    unguarded ``owner.diagnostics()`` call raised AttributeError there and
    swallowed BrowserProtectionDetected/BrowserRateLimited, losing the provider
    rate-limit verdict and its state. Only the owner-dependent observation may
    be skipped; the original error must propagate untouched.
    """

    session, go_to, submit_login_form, _confirm = _restored_profile_session(
        monkeypatch, probe=AsyncMock(side_effect=error)
    )
    observed_submission_notes: list[bool] = []
    monkeypatch.setattr(
        pacing_module,
        "note_observed_submission",
        lambda: observed_submission_notes.append(True),
    )

    with caplog.at_level("INFO"):
        with pytest.raises(type(error)) as raised:
            await session.ensure_authenticated(_credential())

    assert raised.value is error
    # Without an owner there is no submission evidence, so the pacing note must not fire.
    assert observed_submission_notes == []
    # The owner-independent part of the observation still records the failure layer.
    assert "KORAIL login submission failure observation" in caplog.text
    assert "requests=[]" in caplog.text
    go_to.assert_not_awaited()
    submit_login_form.assert_not_awaited()
    assert session._login_driver._submission is None
    assert session._login_driver._submission_context is None


@pytest.mark.asyncio
async def test_background_login_inside_the_submission_interval_never_opens_the_login_page(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    now = [1_700_000_000.0]
    pacer = MemoryProviderCooldown(
        clock=lambda: now[0],
        login_submission_min_interval_seconds=1800,
        login_submission_jitter_ratio=0,
    )
    await pacer.record_login_submission()
    now[0] += 1777
    probe = AsyncMock(return_value=False)
    session, go_to, submit_login_form, _confirm = _restored_profile_session(
        monkeypatch, probe=probe
    )

    with (
        caplog.at_level("INFO"),
        login_submission_pacing(pacer, LoginSubmissionPurpose.BACKGROUND),
        pytest.raises(ProviderCooldownDeferred) as caught,
    ):
        await session.ensure_authenticated(_credential())

    assert caught.value.retry_after_seconds == 23
    # The credential-free official probe still ran; only the submission was deferred.
    probe.assert_awaited_once_with()
    go_to.assert_not_awaited()
    submit_login_form.assert_not_awaited()
    assert "login submission deferred reason=provider_access_restricted" in caplog.text

    with login_submission_pacing(pacer, LoginSubmissionPurpose.REQUIRED):
        assert await session.ensure_authenticated(_credential()) is True
    submit_login_form.assert_awaited_once_with(_credential())


# --- protection-rejection forensic evidence (2026-11-30) ----------------------------------


@pytest.mark.asyncio
async def test_protection_rejection_records_layer_and_screenshot_path(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    monkeypatch.setattr(
        session,
        "_probe_official_authenticated_session",
        AsyncMock(return_value=False),
    )
    caplog.set_level("INFO")
    calls: list[str] = []

    async def capture() -> str | None:
        calls.append("capture")
        return "/logs/korail-browser-adapter/login-protection-20261130-100233-083909.png"

    session._login_driver._capture_protection_screenshot = capture

    async def submitted() -> None:
        url = "https://www.korail.com/fixture-protection-transport"
        tab.request(post_data=_login_post_data(), url=url, resource_type="Fetch")
        tab.response(200, url=url, resource_type="Fetch", mime="application/json")
        tab.finish()
        tab.response_bodies["login"] = {
            "result": {"body": json.dumps({"errCode": "macro_err1"}), "base64Encoded": False}
        }

    submit.side_effect = submitted
    ticks = iter((0.0, 0.0, 2.0))
    session._login_driver._monotonic = lambda: next(ticks, 2.0)
    session._login_driver._sleep = AsyncMock()

    with pytest.raises(BrowserProtectionDetected):
        await session.ensure_authenticated(_credential())

    assert calls == ["capture"]
    assert (
        "login_err_codes=('macro_err1',) "
        "screenshot=/logs/korail-browser-adapter/login-protection-20261130-100233-083909.png"
    ) in caplog.text
    observation = next(
        row.getMessage()
        for row in caplog.records
        if "login submission failure observation" in row.getMessage()
    )
    assert "failure_layer=server_rejection" in observation


@pytest.mark.asyncio
async def test_marker_8002_captures_masked_png_through_session_ports(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    monkeypatch.setenv("APP_LOG_FILE", str(tmp_path / "current.log"))
    caplog.set_level("INFO")
    png = b"\x89PNG\r\n\x1a\nfixture"
    order: list[str] = []

    async def evaluate(script: str, **kwargs: object) -> object:
        assert kwargs["return_by_value"] is True and kwargs["await_promise"] is True
        order.append("mask" if "createElement" in script else "verify")
        return {"result": {"result": {"value": True}}}

    original_command = tab._execute_command

    async def execute(command: dict[str, object]) -> object:
        if command["method"] == "Page.captureScreenshot":
            assert tab.callbacks  # The failure is observed before the tab is released.
            order.append("capture")
            return {"result": {"data": base64.b64encode(png).decode("ascii")}}
        return await original_command(command)

    monkeypatch.setattr(tab, "execute_script", evaluate, raising=False)
    monkeypatch.setattr(tab, "_execute_command", execute)
    monkeypatch.setattr(
        session,
        "_snapshot",
        AsyncMock(
            return_value=PydollPageSnapshot(
                "Code: 8002", (), url="https://www.korail.com/ticket/login"
            )
        ),
    )
    with pytest.raises(BrowserProtectionDetected) as caught:
        await session.ensure_authenticated(_credential())

    assert caught.value.trigger == "marker_code_8002"
    submit.assert_awaited_once()
    assert tab.go_to.await_count == 2  # main entry + login layer (t_cc134dc3 humanization)
    assert order == ["mask", "capture", "verify"]
    (target,) = tmp_path.glob("login-protection-*.png")
    assert target.read_bytes() == png
    assert f"screenshot={target}" in caplog.text
    assert "failure_layer=server_rejection" in caplog.text
    assert _credential().password not in caplog.text
    assert tab.callbacks == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", ["none", "raises"])
async def test_protection_screenshot_capture_stays_inside_the_verdict(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    outcome: str,
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    monkeypatch.setattr(
        session,
        "_probe_official_authenticated_session",
        AsyncMock(return_value=False),
    )
    caplog.set_level("INFO")

    async def capture() -> str | None:
        if outcome == "raises":
            raise RuntimeError("fixture-private-capture-failure")
        return None

    session._login_driver._capture_protection_screenshot = capture

    async def submitted() -> None:
        url = "https://www.korail.com/fixture-protection-transport"
        tab.request(post_data=_login_post_data(), url=url, resource_type="Fetch")
        tab.response(200, url=url, resource_type="Fetch", mime="application/json")
        tab.finish()
        tab.response_bodies["login"] = {
            "result": {"body": json.dumps({"errCode": "macro_err1"}), "base64Encoded": False}
        }

    submit.side_effect = submitted
    ticks = iter((0.0, 0.0, 2.0))
    session._login_driver._monotonic = lambda: next(ticks, 2.0)
    session._login_driver._sleep = AsyncMock()

    with pytest.raises(BrowserProtectionDetected):
        await session.ensure_authenticated(_credential())

    assert "screenshot=unavailable" in caplog.text
    assert "fixture-private-capture-failure" not in caplog.text


@pytest.mark.asyncio
async def test_protection_without_log_directory_reports_unavailable_screenshot(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    monkeypatch.setattr(
        session,
        "_probe_official_authenticated_session",
        AsyncMock(return_value=False),
    )
    monkeypatch.delenv("APP_LOG_FILE", raising=False)
    caplog.set_level("INFO")

    async def submitted() -> None:
        url = "https://www.korail.com/fixture-protection-transport"
        tab.request(post_data=_login_post_data(), url=url, resource_type="Fetch")
        tab.response(200, url=url, resource_type="Fetch", mime="application/json")
        tab.finish()
        tab.response_bodies["login"] = {
            "result": {"body": json.dumps({"errCode": "macro_err1"}), "base64Encoded": False}
        }

    submit.side_effect = submitted
    ticks = iter((0.0, 0.0, 2.0))
    session._login_driver._monotonic = lambda: next(ticks, 2.0)
    session._login_driver._sleep = AsyncMock()

    with pytest.raises(BrowserProtectionDetected):
        await session.ensure_authenticated(_credential())

    # The session wires real capture; with no log bind it must degrade to one outcome log.
    assert "KORAIL login protection screenshot outcome=disabled" in caplog.text
    assert "screenshot=unavailable" in caplog.text


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("failure", "expected_layer"),
    [("network", "network_failed"), ("missing", "page_load_failed")],
)
async def test_login_failure_observation_separates_network_and_page_layers(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    failure: str,
    expected_layer: str,
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    monkeypatch.setattr(
        session,
        "_probe_official_authenticated_session",
        AsyncMock(return_value=False),
    )
    caplog.set_level("INFO")

    async def fail() -> None:
        if failure == "network":
            tab.request()
            tab.emit("failed", {"requestId": "login", "errorText": "net::ERR_CONNECTION_RESET"})

    submit.side_effect = fail
    if failure == "missing":
        ticks = iter((0.0, 0.0, 2.0))
        session._login_driver._monotonic = lambda: next(ticks, 2.0)

    with pytest.raises(BrowserSourceUnavailable):
        await session.ensure_authenticated(_credential())

    observation = next(
        row.getMessage()
        for row in caplog.records
        if "login submission failure observation" in row.getMessage()
    )
    assert f"failure_layer={expected_layer}" in observation


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("failure", "expected_layer"),
    [("navigate", "network_failed"), ("cdp", "browser_failed"), ("controls", "page_load_failed")],
)
async def test_login_failure_layer_before_submission(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    failure: str,
    expected_layer: str,
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    caplog.set_level("INFO")
    if failure == "controls":
        monkeypatch.setattr(session, "_wait_for_login_controls", AsyncMock(return_value=None))
        assert await session.ensure_authenticated(_credential()) is False
    else:
        exceptions = pytest.importorskip("pydoll.exceptions")
        tab.go_to.side_effect = (
            exceptions.NavigationError("https://fixture.invalid", "net::ERR_NAME_NOT_RESOLVED")
            if failure == "navigate"
            else exceptions.WebSocketConnectionClosed()
        )
        with pytest.raises(BrowserSourceUnavailable):
            await session.ensure_authenticated(_credential())
    submit.assert_not_awaited()
    assert f"failure_layer={expected_layer}" in caplog.text
    assert "fixture.invalid" not in caplog.text


@pytest.mark.asyncio
async def test_observed_protection_outlasts_a_browser_failure(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    monkeypatch.setattr(
        session,
        "_probe_official_authenticated_session",
        AsyncMock(return_value=False),
    )
    caplog.set_level("INFO")
    disconnected = type("ConnectionException", (RuntimeError,), {"__module__": "pydoll.exceptions"})
    monkeypatch.setattr(
        session, "_has_authenticated_header", AsyncMock(side_effect=[False, False, disconnected()])
    )

    async def submitted() -> None:
        url = "https://www.korail.com/fixture-protection-transport"
        tab.request(post_data=_login_post_data(), url=url, resource_type="Fetch")
        tab.response(200, url=url, resource_type="Fetch", mime="application/json")
        tab.finish()
        tab.response_bodies["login"] = {
            "result": {"body": json.dumps({"errCode": "macro_err1"}), "base64Encoded": False}
        }

    submit.side_effect = submitted
    ticks = iter((0.0, 0.0, 2.0))
    session._login_driver._monotonic = lambda: next(ticks, 2.0)
    session._login_driver._sleep = AsyncMock()

    with pytest.raises(BrowserProtectionDetected):
        await session.ensure_authenticated(_credential())

    observation = next(
        row.getMessage()
        for row in caplog.records
        if "login submission failure observation" in row.getMessage()
    )
    assert "failure_layer=server_rejection" in observation


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        (
            {
                "browser_ready": False,
                "submission_state": "completed",
                "submission_status": 200,
                "submission_failure": None,
                "protection_trigger": "marker_macro_err1",
            },
            "server_rejection",
        ),
        (
            {
                "browser_ready": True,
                "submission_state": "completed",
                "submission_status": 403,
                "submission_failure": "http_error",
            },
            "server_rejection",
        ),
        (
            {
                "browser_ready": True,
                "submission_state": "failed",
                "submission_status": None,
                "submission_failure": "network_error",
            },
            "network_failed",
        ),
        (
            {
                "browser_ready": True,
                "submission_state": "pending",
                "submission_status": None,
                "submission_failure": None,
            },
            "page_load_failed",
        ),
        (
            {
                "browser_ready": True,
                "submission_state": "pending",
                "submission_status": None,
                "submission_failure": None,
                "observed_err_codes": ("macro_err1",),
            },
            "server_rejection",
        ),
    ],
)
def test_login_failure_layer_priority_contract(kwargs: dict[str, object], expected: str) -> None:
    from rail_waitlist.korail_sidecar.pydoll.login_failure_layer import (
        classify_login_failure_layer,
    )

    assert classify_login_failure_layer(**cast("dict[str, Any]", kwargs)) == expected


# --- humanized login entry and pre-submit dwell (t_cc134dc3, t_1b26de04 audit) ---------
#
# The audit found two submission-time tells a human browser does not have: jumping
# straight to the login URL with zero prior page presence, and clicking submit a fixed
# few seconds after the form is ready. Both waits below must stay real sleeps bounded
# by these documented module ranges; tests shrink or fake them only through the
# injected random/sleep seams.


@pytest.fixture()
def production_human_dwells(monkeypatch: pytest.MonkeyPatch) -> None:
    """Undo the suite-wide zeroed dwell ranges so these tests assert production bounds."""

    from rail_waitlist.korail_sidecar.pydoll import login_driver

    monkeypatch.setattr(login_driver, "MAIN_PAGE_DWELL_MIN_SECONDS", 8.0)
    monkeypatch.setattr(login_driver, "MAIN_PAGE_DWELL_MAX_SECONDS", 20.0)
    monkeypatch.setattr(login_driver, "PRE_SUBMIT_DWELL_MIN_SECONDS", 10.0)
    monkeypatch.setattr(login_driver, "PRE_SUBMIT_DWELL_MAX_SECONDS", 40.0)


def test_humanization_dwell_ranges_are_documented_module_constants(
    production_human_dwells: None,
) -> None:
    from rail_waitlist.korail_sidecar.pydoll import login_driver

    assert (
        login_driver.MAIN_PAGE_DWELL_MIN_SECONDS,
        login_driver.MAIN_PAGE_DWELL_MAX_SECONDS,
    ) == (8.0, 20.0)
    assert (
        login_driver.PRE_SUBMIT_DWELL_MIN_SECONDS,
        login_driver.PRE_SUBMIT_DWELL_MAX_SECONDS,
    ) == (10.0, 40.0)


def _dwell_recorder(
    session: _PydollSession,
    events: list[object],
) -> None:
    """Route one login driver's randomness and sleeps into one ordered event list."""

    def fake_uniform(low: float, high: float) -> float:
        events.append(("uniform", low, high))
        return 12.0 if low == 8.0 else 37.5

    async def fake_sleep(seconds: float) -> None:
        events.append(("sleep", seconds))

    session._login_driver._random_uniform = fake_uniform
    session._login_driver._sleep = fake_sleep


@pytest.mark.asyncio
async def test_login_entry_loads_the_main_page_then_dwells_before_the_login_layer(
    monkeypatch: pytest.MonkeyPatch,
    production_human_dwells: None,
) -> None:
    probe = AsyncMock(return_value=False)
    session, go_to, submit_login_form, _confirm = _restored_profile_session(
        monkeypatch, probe=probe
    )
    events: list[object] = []

    async def record_goto(url: str, timeout: int) -> None:
        events.append(("goto", url, timeout))

    go_to.side_effect = record_goto
    _dwell_recorder(session, events)

    assert await session.ensure_authenticated(_credential()) is True

    assert events == [
        ("goto", "https://www.korail.com/", 1),
        ("uniform", 8.0, 20.0),
        ("sleep", 12.0),
        ("goto", "https://www.korail.com/ticket/login", 1),
    ]
    # The warm-up is navigation and dwell only: it must not add probes or submissions.
    probe.assert_awaited_once_with()
    submit_login_form.assert_awaited_once_with(_credential())


@pytest.mark.asyncio
async def test_main_page_entry_failure_stops_before_the_login_layer(
    monkeypatch: pytest.MonkeyPatch,
    production_human_dwells: None,
) -> None:
    """A failed main load is fail-closed: no login goto, dwell, or submission follows."""

    probe = AsyncMock(return_value=False)
    session, go_to, submit_login_form, _confirm = _restored_profile_session(
        monkeypatch, probe=probe
    )
    events: list[object] = []
    go_to.side_effect = RuntimeError("fixture-main-load-failed")
    _dwell_recorder(session, events)

    with pytest.raises(BrowserSourceUnavailable) as raised:
        await session.ensure_authenticated(_credential())

    assert raised.value.stage == "login_main_navigate"
    assert go_to.await_count == 1
    assert events == []
    submit_login_form.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("in_place", [False, True])
async def test_pre_submit_dwell_is_random_and_precedes_the_submission_click(
    monkeypatch: pytest.MonkeyPatch,
    production_human_dwells: None,
    in_place: bool,
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    monkeypatch.setattr(
        session,
        "_probe_official_authenticated_session",
        AsyncMock(return_value=True),
    )
    events: list[object] = []

    async def submitted() -> None:
        events.append(("click",))
        url = "https://www.korail.com/ebizweb/common/loginProcess?fixture-private-query"
        tab.request("fixture-private-request-id", url=url, post_data=_login_post_data())
        tab.response(
            200,
            request_id="fixture-private-request-id",
            url=url,
            mime="application/json",
        )
        tab.finish("fixture-private-request-id")
        tab.response_bodies["fixture-private-request-id"] = {
            "result": {
                "body": json.dumps({"strResult": "SUCC"}),
                "base64Encoded": False,
            }
        }

    submit.side_effect = submitted
    _dwell_recorder(session, events)

    result = (
        await session._authenticate_in_place(_credential())
        if in_place
        else await session.ensure_authenticated(_credential())
    )

    assert result is True
    uniform_index = events.index(("uniform", 10.0, 40.0))
    dwell_index = events.index(("sleep", 37.5))
    click_index = events.index(("click",))
    assert uniform_index < dwell_index < click_index
    # The submission observer only arms after the dwell: the first request the
    # provider can see is triggered by the click, never by the warm-up.


@pytest.mark.parametrize("stage", ["before_click", "click", "search_return"])
async def test_failed_prewarm_keeps_dispatch_fact_across_observer_cleanup(monkeypatch, stage):
    session, tab, submit = prepare_observed_login(monkeypatch)
    if stage == "before_click":
        tab.go_to.side_effect = BrowserSourceUnavailable("login_main_navigate")
    elif stage == "click":
        submit.side_effect = BrowserSourceUnavailable("login_submit")
    else:
        submit.side_effect = tab.request
        monkeypatch.setattr(session, "_wait_for_login_authentication", AsyncMock(return_value=True))
        monkeypatch.setattr(
            session,
            "_confirm_authenticated_search",
            AsyncMock(side_effect=BrowserSourceUnavailable("login_return_search")),
        )
    with (
        pacing_module.observe_login_submission() as attempt,
        login_submission_pacing(MemoryProviderCooldown(), LoginSubmissionPurpose.BACKGROUND),
        pytest.raises(BrowserSourceUnavailable),
    ):
        await session.ensure_authenticated(_credential())
    assert not attempt.background_submission_started
    assert tab.callbacks == {}
    assert submit.await_count == (0 if stage == "before_click" else 1)
    assert attempt.submission_dispatched is (stage != "before_click")


# --- card t_f53ba897: observation-window evidence lines ----------------------


def _window_lines(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [
        row.getMessage()
        for row in caplog.records
        if "KORAIL login observation window" in row.getMessage()
    ]


@pytest.mark.asyncio
async def test_window_line_separates_filter_drops_from_silent_wire(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Same harness twice; only the wire differs. Scenario A proves the single
    # log line exposes out-of-filter drops (filter gap), scenario B proves the
    # zero counters expose a silent wire (dispatch death) — the H1/H2 split the
    # card requires without forensic hand work.
    session, tab, submit = prepare_observed_login(monkeypatch)
    caplog.set_level("INFO")

    async def submitted() -> None:
        tab.request("drop-type", url="https://www.korail.com/style.css", resource_type="Script")
        tab.request("drop-host", url="https://cdn.korail.com/bundle.js", resource_type="XHR")
        tab.request(
            "drop-method",
            url="https://www.korail.com/some-other-path",
            method="GET",
            resource_type="XHR",
        )

    submit.side_effect = submitted
    ticks = iter((0.0, 0.0, 2.0))
    session._login_driver._monotonic = lambda: next(ticks, 2.0)
    session._login_driver._sleep = AsyncMock()
    with pytest.raises(BrowserSourceUnavailable):
        await session.ensure_authenticated(_credential())
    lines = _window_lines(caplog)
    assert len(lines) == 1
    line = lines[0]
    assert "result=deadline_reached" in line
    assert "ticks=1" in line
    assert "armed=true" in line
    assert "raw_requests=3" in line
    assert "accepted=0" in line
    assert "dropped_type=1" in line
    assert "dropped_host=1" in line
    assert "dropped_method=1" in line
    assert "excluded_other=0" in line
    assert "last_poll_state=missing" in line
    assert "flow=" in line
    submit.assert_awaited_once()
    assert tab.callbacks == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("cancel_click", [False, True], ids=["click_error", "caller_cancel"])
async def test_window_line_keeps_filter_drops_when_click_aborts(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    cancel_click: bool,
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    _fasten_login_pacing(session)
    probe = AsyncMock()
    monkeypatch.setattr(session, "_probe_official_authenticated_session", probe)
    caplog.set_level("INFO")
    click_started = asyncio.Event()
    hold_click = asyncio.Event()
    original_error: BaseException = BrowserSourceUnavailable("login_submit")

    async def submitted() -> None:
        nonlocal original_error
        tab.request("synthetic", url="https://drop.invalid/fixture-path?fixture-query")
        if not cancel_click:
            raise original_error
        click_started.set()
        try:
            await hold_click.wait()
        except asyncio.CancelledError as error:
            original_error = error
            raise

    submit.side_effect = submitted
    if cancel_click:
        task = asyncio.create_task(session.ensure_authenticated(_credential()))
        try:
            await asyncio.wait_for(click_started.wait(), timeout=5.0)
            task.cancel()
            with pytest.raises(asyncio.CancelledError) as cancelled:
                await task
            assert cancelled.value is original_error
            assert task.cancelled()
        finally:
            if not task.done():
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
    else:
        with pytest.raises(BrowserSourceUnavailable) as unavailable:
            await session.ensure_authenticated(_credential())
        assert unavailable.value is original_error
        assert unavailable.value.stage == "login_submit"

    submit.assert_awaited_once()
    probe.assert_not_awaited()
    assert tab.removed == [1, 1, 2, 3, 4]  # navigation journal, then the submission observer
    assert tab.callbacks == {}
    assert session._login_driver._submission is None
    assert session._login_driver._submission_context is None

    lines = _window_lines(caplog)
    assert len(lines) == 1
    fields = dict(field.split("=", 1) for field in lines[0].split()[4:])
    assert fields["result"] == f"aborted:{type(original_error).__name__}"
    assert fields["ticks"] == fields["probes"] == fields["duration_ms"] == "0"
    assert fields["snapshot_reads"] == "0"
    assert fields["last_poll_failure"] == "none"
    assert fields["last_poll_state"] == "unpolled"
    assert fields["armed"] == "true"
    assert fields["raw_requests"] == fields["dropped_host"] == "1"
    assert fields["accepted"] == "0"
    assert "drop.invalid" not in lines[0]
    assert "fixture-query" not in lines[0]


@pytest.mark.asyncio
@pytest.mark.parametrize("purpose", list(LoginSubmissionPurpose))
@pytest.mark.parametrize("lost_page", [False, True], ids=["owner_expires", "page_read_fails"])
async def test_window_distinguishes_missing_request_from_page_read_failure(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    purpose: LoginSubmissionPurpose,
    lost_page: bool,
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch, timeout_ms=25_000)
    driver = session._login_driver
    probe = AsyncMock(return_value=True)
    monkeypatch.setattr(session, "_probe_official_authenticated_session", probe)
    # Let the submission deadline arrive before the wait deadline, as the
    # observer is armed before the click. Neither case emits a request event.
    ticks = iter((0.0, 0.0, 22.76))
    driver._monotonic = lambda: next(ticks, 26.0)
    snapshot = AsyncMock(return_value=PydollPageSnapshot("", ()))
    monkeypatch.setattr(driver, "_snapshot", snapshot)

    async def advance(_delay: float) -> None:
        if snapshot.await_count == 1:
            assert driver._submission is not None
            if lost_page:
                snapshot.side_effect = RuntimeError("private-fixture-detail")
            else:
                driver._submission._monotonic = lambda: float("inf")

    driver._sleep = advance
    with (
        caplog.at_level("INFO"),
        login_submission_pacing(MemoryProviderCooldown(), purpose),
        pytest.raises(BrowserSourceUnavailable) as caught,
    ):
        await session.ensure_authenticated(_credential())

    assert type(caught.value) is BrowserSourceUnavailable
    assert caught.value.stage == ("login_result_snapshot" if lost_page else "login_response")
    submit.assert_awaited_once()
    probe.assert_not_awaited()
    assert tab.callbacks == {}
    (line,) = _window_lines(caplog)
    fields = dict(field.split("=", 1) for field in line.split()[4:])
    assert fields["flow"] == purpose.value
    assert fields["result"] == "aborted:BrowserSourceUnavailable"
    assert fields["ticks"] == "2"
    assert fields["raw_requests"] == fields["accepted"] == fields["probes"] == "0"
    assert fields["last_poll_state"] == ("missing" if lost_page else "failed")
    assert fields["snapshot_reads"] == ("1" if lost_page else "2")
    assert fields["last_poll_failure"] == ("none" if lost_page else "missing")
    assert "private-fixture-detail" not in line


@pytest.mark.asyncio
async def test_window_line_reads_silent_wire_as_zero_drop_count(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    session, _tab, _submit = prepare_observed_login(monkeypatch)
    caplog.set_level("INFO")
    ticks = iter((0.0, 0.0, 2.0))
    session._login_driver._monotonic = lambda: next(ticks, 2.0)
    session._login_driver._sleep = AsyncMock()
    with pytest.raises(BrowserSourceUnavailable):
        await session.ensure_authenticated(_credential())
    line = _window_lines(caplog)[0]
    assert "result=deadline_reached" in line
    assert "armed=true" in line
    for field in (
        "raw_requests=0",
        "accepted=0",
        "dropped_type=0",
        "dropped_host=0",
        "dropped_method=0",
        "excluded_other=0",
    ):
        assert field in line


@pytest.mark.asyncio
async def test_window_line_counts_probes_and_keeps_terminal_behavior(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # The completed-but-rejected flow must still return False and keep its
    # terminal observation line while the window line adds probes/poll state.
    session, tab, submit = prepare_observed_login(monkeypatch)
    probe = AsyncMock(return_value=False)
    monkeypatch.setattr(session, "_probe_official_authenticated_session", probe)
    caplog.set_level("INFO")

    async def submitted() -> None:
        url = "https://www.korail.com/ebizweb/common/loginProcess?fixture-query"
        tab.request("fixture-request-id", url=url, post_data=_login_post_data())
        tab.response(
            200,
            request_id="fixture-request-id",
            url=url,
            mime="application/json",
        )
        tab.finish("fixture-request-id")
        tab.response_bodies["fixture-request-id"] = {
            "result": {
                "body": json.dumps({"strResult": "FAIL", "h_msg_cd": "fixture-code"}),
                "base64Encoded": False,
            }
        }

    submit.side_effect = submitted
    ticks = iter((0.0, 0.0, 2.0))
    session._login_driver._monotonic = lambda: next(ticks, 2.0)
    session._login_driver._sleep = AsyncMock()

    result = await session.ensure_authenticated(_credential())

    assert result is False
    line = _window_lines(caplog)[0]
    assert "result=deadline_reached" in line
    assert "ticks=1" in line
    assert "probes=1" in line
    assert "accepted=1" in line
    assert "last_poll_state=completed" in line
    terminals = [
        row.getMessage()
        for row in caplog.records
        if "login submission terminal observation" in row.getMessage()
    ]
    assert len(terminals) == 1
    assert "outcome=auth_required" in terminals[0]


# --- card t_6af54778 (P0-3 / P1-1): post-click DOM snapshot + pre-click re-attestation ---
# The deployed failure left one blind window between the dispatched click and
# the terminal observation: whether the page still showed the login form, an
# error text, or a blocking dialog after the press. These markers keep booleans
# only — never values — so the next attempt can be classified without secrets.


def _snapshot_shell(**overrides: object) -> dict[str, object]:
    value: dict[str, object] = {
        "form_present": True,
        "error_text_present": False,
        "dialog_present": False,
        "overlay_present": True,
        "active_element_tag": "input",
    }
    value.update(overrides)
    return {"result": {"result": {"value": value}}}


def _attestation_shell(preserved: bool) -> dict[str, object]:
    return {"result": {"result": {"value": preserved}}}


def marker_messages(caplog: pytest.LogCaptureFixture, needle: str) -> list[str]:
    return [record.getMessage() for record in caplog.records if needle in record.getMessage()]


@pytest.mark.asyncio
async def test_post_click_dom_snapshot_marks_booleans_only(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    submit.side_effect = tab.request
    driver = session._login_driver
    delays: list[float] = []

    async def record_evidence_sleep(seconds: float) -> None:
        delays.append(seconds)

    monkeypatch.setattr(driver, "_evidence_sleep", record_evidence_sleep)
    evaluate = AsyncMock(return_value=_snapshot_shell())
    monkeypatch.setattr(driver, "_execute_observation_command", evaluate)
    caplog.set_level("INFO")

    assert await session._submit_login_form(_credential()) is True

    # The delay rides the evidence-only seam, once, at the cataloged constant.
    assert delays == [POST_CLICK_DOM_SNAPSHOT_DELAY_SECONDS]
    snapshots = marker_messages(caplog, "post-click DOM snapshot")
    assert len(snapshots) == 1
    assert "result=observed" in snapshots[0]
    assert "form_present=true" in snapshots[0]
    assert "error_text_present=false" in snapshots[0]
    assert "dialog_present=false" in snapshots[0]
    assert "overlay_present=true" in snapshots[0]
    assert "active_element_tag=input" in snapshots[0]
    # One document-level probe with the cataloged script and bounded timeout.
    evaluate.assert_awaited_once_with(
        {
            "method": "Runtime.evaluate",
            "params": {
                "expression": POST_CLICK_DOM_SNAPSHOT_SCRIPT,
                "returnByValue": True,
                "awaitPromise": False,
                "timeout": POST_CLICK_DOM_SNAPSHOT_TIMEOUT_MS,
            },
        }
    )
    # Boolean contract: credential values never enter the marker line.
    for private in ("fixture-account", "fixture-password"):
        assert private not in snapshots[0]


@pytest.mark.asyncio
async def test_post_click_snapshot_unavailable_degrades_to_marker(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    submit.side_effect = tab.request
    driver = session._login_driver

    async def record_evidence_sleep(seconds: float) -> None:
        return None

    monkeypatch.setattr(driver, "_evidence_sleep", record_evidence_sleep)
    monkeypatch.setattr(
        driver,
        "_execute_observation_command",
        AsyncMock(side_effect=RuntimeError("execution context destroyed")),
    )
    caplog.set_level("INFO")

    assert await session._submit_login_form(_credential()) is True

    snapshots = marker_messages(caplog, "post-click DOM snapshot")
    assert len(snapshots) == 1
    assert "result=unavailable" in snapshots[0]


@pytest.mark.asyncio
async def test_post_click_snapshot_unreadable_payload_degrades_to_marker(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    submit.side_effect = tab.request
    driver = session._login_driver

    async def record_evidence_sleep(seconds: float) -> None:
        return None

    monkeypatch.setattr(driver, "_evidence_sleep", record_evidence_sleep)
    monkeypatch.setattr(
        driver, "_execute_observation_command", AsyncMock(return_value={"result": "not-a-mapping"})
    )
    caplog.set_level("INFO")

    assert await session._submit_login_form(_credential()) is True

    snapshots = marker_messages(caplog, "post-click DOM snapshot")
    assert len(snapshots) == 1
    assert "result=unreadable" in snapshots[0]


@pytest.mark.asyncio
async def test_post_click_snapshot_delay_never_consumes_injected_sleep_seam(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The product dwell/pacing sleeps stay on their injected seams; the
    # observation delay must never masquerade as one of them.
    session, tab, submit = prepare_observed_login(monkeypatch)
    submit.side_effect = tab.request
    driver = session._login_driver
    sleep_spy = AsyncMock()
    monkeypatch.setattr(driver, "_sleep", sleep_spy)
    evidence_delays: list[float] = []

    async def record_evidence_sleep(seconds: float) -> None:
        evidence_delays.append(seconds)

    monkeypatch.setattr(driver, "_evidence_sleep", record_evidence_sleep)
    monkeypatch.setattr(
        driver, "_execute_observation_command", AsyncMock(return_value=_snapshot_shell())
    )

    assert await session._submit_login_form(_credential()) is True

    assert evidence_delays == [POST_CLICK_DOM_SNAPSHOT_DELAY_SECONDS]
    assert all(
        awaited.args[0] != POST_CLICK_DOM_SNAPSHOT_DELAY_SECONDS
        for awaited in sleep_spy.await_args_list
    )


@pytest.mark.asyncio
async def test_pre_click_value_attestation_records_preserved_for_both_fields(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    caplog.set_level("INFO")

    assert await session._submit_login_form(_credential()) is True

    attestations = sorted(marker_messages(caplog, "pre-click value attestation"))
    assert attestations == sorted(
        [
            "KORAIL login pre-click value attestation field=identity result=preserved",
            "KORAIL login pre-click value attestation field=password result=preserved",
        ]
    )
    # Observation never refuses the click.
    submit.assert_awaited_once()
    for private in ("fixture-account", "fixture-password"):
        assert all(private not in message for message in attestations)


@pytest.mark.asyncio
async def test_pre_click_attestation_cleared_is_recorded_and_click_still_dispatches(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    control = SimpleNamespace(
        clear=AsyncMock(),
        type_text=AsyncMock(),
        execute_script=AsyncMock(
            side_effect=[
                _attestation_shell(True),  # identity clear gate
                _attestation_shell(True),  # password clear gate
                _attestation_shell(True),  # identity attestation
                _attestation_shell(True),  # password attestation
            ]
        ),
        # Card t_e12aa556: the passive re-attestation reads ride the raw route;
        # the shells below are what those reads consume.
        _object_id="fixture-field",
        _resolve_routing=lambda: (None, None),
        _execute_command=AsyncMock(
            side_effect=[
                _attestation_shell(True),  # pre-click re-attestation: identity kept
                _attestation_shell(False),  # pre-click re-attestation: password cleared
            ]
        ),
    )
    monkeypatch.setattr(
        session,
        "_wait_for_login_controls",
        AsyncMock(
            return_value=(control, control, SimpleNamespace(click=lambda **_kwargs: submit()))
        ),
    )
    caplog.set_level("INFO")

    assert await session._submit_login_form(_credential()) is True

    attestations = marker_messages(caplog, "pre-click value attestation")
    assert (
        "KORAIL login pre-click value attestation field=identity result=preserved" in attestations
    )
    assert "KORAIL login pre-click value attestation field=password result=cleared" in attestations
    submit.assert_awaited_once()


@pytest.mark.asyncio
async def test_pre_click_attestation_error_is_recorded_and_click_still_dispatches(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    control = SimpleNamespace(
        clear=AsyncMock(),
        type_text=AsyncMock(),
        execute_script=AsyncMock(
            side_effect=[
                _attestation_shell(True),  # identity clear gate
                _attestation_shell(True),  # password clear gate
                _attestation_shell(True),  # identity attestation
                _attestation_shell(True),  # password attestation
            ]
        ),
        # Card t_e12aa556: the evaluation-error reading arrives through the raw
        # route the passive reader now owns.
        _object_id="fixture-field",
        _resolve_routing=lambda: (None, None),
        _execute_command=AsyncMock(
            side_effect=[
                RuntimeError("reload destroyed the context"),  # re-attestation error
                _attestation_shell(True),  # password re-attestation still runs
            ]
        ),
    )
    monkeypatch.setattr(
        session,
        "_wait_for_login_controls",
        AsyncMock(
            return_value=(control, control, SimpleNamespace(click=lambda **_kwargs: submit()))
        ),
    )
    caplog.set_level("INFO")

    assert await session._submit_login_form(_credential()) is True

    attestations = marker_messages(caplog, "pre-click value attestation")
    assert "KORAIL login pre-click value attestation field=identity result=error" in attestations
    assert (
        "KORAIL login pre-click value attestation field=password result=preserved" in attestations
    )
    submit.assert_awaited_once()


# --- review round 1 (card t_6af54778): item 1 budget cap + cleanup boundary,
# item 3 forensic-slot preservation for observation-only reads ---


@pytest.mark.asyncio
async def test_post_click_snapshot_budget_caps_hung_renderer_and_preserves_owner_state(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # Review round 1 (item 1): pydoll bounds one CDP evaluate call, but the
    # vendor-side response wait can reach ~60s; without a caller-side cap a
    # hung renderer would hold ``return True`` that whole time while the owner
    # window (armed before the click) expired first. The observation must be
    # capped, demoted to its own marker, and leave the submission verdict and
    # owner lifecycle untouched.
    session, tab, submit = prepare_observed_login(monkeypatch)
    submit.side_effect = tab.request
    driver = session._login_driver
    monkeypatch.setattr(
        "rail_waitlist.korail_sidecar.pydoll.login_driver.POST_CLICK_DOM_SNAPSHOT_BUDGET_SECONDS",
        0.05,
    )

    async def hang_forever(*args, **kwargs):
        await asyncio.sleep(30)
        return _snapshot_shell()

    monkeypatch.setattr(driver, "_execute_observation_command", hang_forever)
    closes: list[int] = []
    real_close = driver.close_submission_observer

    async def counting_close():
        closes.append(1)
        return await real_close()

    monkeypatch.setattr(driver, "close_submission_observer", counting_close)
    caplog.set_level("INFO")
    began = asyncio.get_running_loop().time()

    assert await session._submit_login_form(_credential()) is True  # verdict preserved

    elapsed = asyncio.get_running_loop().time() - began
    assert elapsed < 5.0  # bounded: the hung evaluate cannot hold the return
    snapshots = marker_messages(caplog, "post-click DOM snapshot")
    assert len(snapshots) == 1
    assert "result=unavailable reason=timeout" in snapshots[0]
    # Owner lifecycle intact: exactly the pre-open close ran — the demoted
    # observation neither closed the submission window nor re-armed it.
    assert len(closes) == 1
    assert driver._submission is not None


@pytest.mark.asyncio
async def test_post_click_snapshot_cancellation_still_closes_the_submission_observer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Review round 1 (item 1): a cancellation landing during the snapshot
    # observation must ride the SAME cleanup boundary as a failed dispatch —
    # the BaseException handler closes the submission observer before it
    # propagates. Before the fix the observation sat outside that boundary.
    session, tab, submit = prepare_observed_login(monkeypatch)
    submit.side_effect = tab.request
    driver = session._login_driver
    inside = asyncio.Event()

    async def hang_until_cancelled(*args, **kwargs):
        inside.set()
        await asyncio.sleep(30)
        return _snapshot_shell()

    monkeypatch.setattr(driver, "_execute_observation_command", hang_until_cancelled)
    closed_while_observing: list[int] = []
    real_close = driver.close_submission_observer
    phase = {"observing": False}

    async def counting_close():
        if phase["observing"]:
            closed_while_observing.append(1)
        return await real_close()

    monkeypatch.setattr(driver, "close_submission_observer", counting_close)

    task = asyncio.create_task(session._submit_login_form(_credential()))
    await asyncio.wait_for(inside.wait(), timeout=5)
    phase["observing"] = True
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert len(closed_while_observing) == 1


@pytest.mark.asyncio
async def test_pre_click_attestation_error_does_not_overwrite_gate_forensics(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # Review round 1 (item 3): the observation-only re-attestation reads with
    # capture=False, so its evaluation error must NOT repoint the forensic
    # slot the rejecting gate captured — a later unrelated failure observation
    # would otherwise quote an input stage that never gated anything.
    session, tab, submit = prepare_observed_login(monkeypatch)
    driver = session._login_driver
    gate_evidence = {
        "failure_mode": "attestation_false",
        "stage": "login_identity_attestation",
        "selector": "sentinel-selector",
    }
    driver._pending_input_forensics = dict(gate_evidence)
    control = SimpleNamespace(
        clear=AsyncMock(),
        type_text=AsyncMock(),
        execute_script=AsyncMock(
            side_effect=[
                _attestation_shell(True),  # identity clear gate
                _attestation_shell(True),  # password clear gate
                _attestation_shell(True),  # identity attestation
                _attestation_shell(True),  # password attestation
                RuntimeError("reload destroyed the context"),  # re-attestation error
                _attestation_shell(True),  # password re-attestation still runs
            ]
        ),
    )
    monkeypatch.setattr(
        session,
        "_wait_for_login_controls",
        AsyncMock(
            return_value=(control, control, SimpleNamespace(click=lambda **_kwargs: submit()))
        ),
    )
    caplog.set_level("INFO")

    assert await session._submit_login_form(_credential()) is True

    attestations = marker_messages(caplog, "pre-click value attestation")
    assert "KORAIL login pre-click value attestation field=identity result=error" in attestations
    assert driver._pending_input_forensics == gate_evidence  # slot preserved


# --- round 2 (card t_6af54778): evidence screenshot observation wiring ---


def _enable_screenshot_observation(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Switch on + log bind inside tmp_path, mirroring the service convention."""

    from rail_waitlist.korail_sidecar.pydoll import login_screenshot_observability as obs

    monkeypatch.setenv(obs.LOGIN_SCREENSHOT_ENV, "true")
    monkeypatch.setenv("APP_LOG_FILE", str(tmp_path / "current.log"))


@pytest.mark.asyncio
async def test_login_screenshot_wiring_fires_pre_input_and_post_click(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # Round 2 (user-directed active observation): with the switch on, the
    # submit path fires exactly the pre_input and post_click evidence shots
    # through the injected raw CDP command port; every other command keeps
    # passing through to the fixture fake untouched.
    _enable_screenshot_observation(monkeypatch, tmp_path)
    session, tab, submit = prepare_observed_login(monkeypatch)
    driver = session._login_driver
    original_command = driver._execute_observation_command
    png_data = base64.b64encode(b"\x89PNG\r\n\x1a\nfixture").decode("ascii")

    async def recording_command(command: dict[str, object]) -> object:
        if command.get("method") == "Page.captureScreenshot":
            return {"result": {"data": png_data}}
        return await original_command(command)

    monkeypatch.setattr(driver, "_execute_observation_command", recording_command)
    caplog.set_level("INFO")

    assert await session._submit_login_form(_credential()) is True

    names = sorted(path.name for path in tmp_path.glob("login-observation-*.png"))
    assert len(names) == 2
    moments = sorted(name[len("login-observation-") :].split("-")[0] for name in names)
    assert moments == ["post_click", "pre_input"]
    text = caplog.text
    assert "moment=pre_input outcome=saved" in text
    assert "moment=post_click outcome=saved" in text


@pytest.mark.asyncio
async def test_give_up_moment_fires_only_with_terminal_failure_observation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # The give-up shot pairs pixels with the terminal failure observation and
    # stays silent on success paths (which keep pre_input + post_click only).
    _enable_screenshot_observation(monkeypatch, tmp_path)
    session, tab, submit = prepare_observed_login(monkeypatch)
    driver = session._login_driver
    original_command = driver._execute_observation_command
    png_data = base64.b64encode(b"\x89PNG\r\n\x1a\nfixture").decode("ascii")

    async def recording_command(command: dict[str, object]) -> object:
        if command.get("method") == "Page.captureScreenshot":
            return {"result": {"data": png_data}}
        return await original_command(command)

    monkeypatch.setattr(driver, "_execute_observation_command", recording_command)
    caplog.set_level("INFO")

    await driver._observe_terminal_screenshot(True, [{"sequence": 1}])
    assert list(tmp_path.glob("login-observation-*.png")) == []
    assert "screenshot observation" not in caplog.text

    await driver._observe_terminal_screenshot(False, [{"sequence": 1}])
    names = [path.name for path in tmp_path.glob("login-observation-*.png")]
    assert len(names) == 1
    assert names[0].startswith("login-observation-give_up-")
    assert "moment=give_up outcome=saved" in caplog.text


@pytest.mark.asyncio
async def test_gate_off_adds_no_screenshot_command_traffic(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # Switch off is the product default: the submit path issues zero
    # Page.captureScreenshot commands and writes zero observation files.
    monkeypatch.delenv("KORAIL_BROWSER_LOGIN_SCREENSHOT_OBSERVATION", raising=False)
    monkeypatch.setenv("APP_LOG_FILE", str(tmp_path / "current.log"))
    session, tab, submit = prepare_observed_login(monkeypatch)
    driver = session._login_driver
    original_command = driver._execute_observation_command
    screenshots: list[dict[str, object]] = []

    async def recording_command(command: dict[str, object]) -> object:
        if command.get("method") == "Page.captureScreenshot":
            screenshots.append(command)
        return await original_command(command)

    monkeypatch.setattr(driver, "_execute_observation_command", recording_command)
    caplog.set_level("INFO")

    assert await session._submit_login_form(_credential()) is True

    assert screenshots == []
    assert "screenshot observation" not in caplog.text
    assert list(tmp_path.glob("login-observation-*.png")) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("observation", ["dom", "screenshot"])
@pytest.mark.parametrize("termination", ["budget", "cancel", "cancel_during_send"])
async def test_cancelled_observation_removes_only_its_pydoll_pending_command(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    observation: str,
    termination: str,
) -> None:
    from pydoll.browser.tab import Tab

    gate_on = observation == "screenshot"
    if gate_on:
        _enable_screenshot_observation(monkeypatch, tmp_path)
    else:
        monkeypatch.delenv("KORAIL_BROWSER_LOGIN_SCREENSHOT_OBSERVATION", raising=False)
    session, tab, _ = prepare_observed_login(monkeypatch)
    driver = session._login_driver
    monkeypatch.setattr(
        "rail_waitlist.korail_sidecar.pydoll.login_driver.POST_CLICK_DOM_SNAPSHOT_BUDGET_SECONDS",
        0.15 if termination == "budget" else 5,
    )
    monkeypatch.setattr(
        "rail_waitlist.korail_sidecar.pydoll.login_driver.LOGIN_SCREENSHOT_BUDGET_SECONDS",
        0.15 if termination == "budget" else 5,
    )

    manager_handler = ConnectionHandler()
    vendor_tab = Tab(browser=cast(Any, None), target_id="fixture")
    monkeypatch.setattr(vendor_tab, "_routing_session_handler", manager_handler, raising=False)
    monkeypatch.setattr(vendor_tab, "_routing_session_id", "fixture-route", raising=False)
    manager = manager_handler._command_manager
    unrelated = cast(Any, {"method": "Page.getFrameTree"})
    unrelated_future = manager.create_command_future(unrelated)
    sent = asyncio.Event()
    hanging = asyncio.Event()
    wire: list[dict[str, Any]] = []

    async def send(message: str) -> None:
        wire.append(json.loads(message))
        sent.set()
        if termination == "cancel_during_send":
            await hanging.wait()

    monkeypatch.setattr(manager_handler, "_ensure_active_connection", AsyncMock())
    monkeypatch.setattr(manager_handler, "_ws_connection", SimpleNamespace(send=send))
    monkeypatch.setattr(tab, "_execute_command", vendor_tab._execute_command)
    monkeypatch.setattr(tab, "_resolve_routing", vendor_tab._resolve_routing, raising=False)
    caplog.set_level("INFO")
    operation = (
        driver._capture_login_screenshot("post_click")
        if gate_on
        else driver._observe_post_click_dom_snapshot()
    )
    task = asyncio.create_task(operation)
    try:
        await asyncio.wait_for(sent.wait(), timeout=2)
        assert len(wire) == 1
        assert wire[0]["method"] == ("Page.captureScreenshot" if gate_on else "Runtime.evaluate")
        assert wire[0]["sessionId"] == "fixture-route"
        observation_id = wire[0]["id"]
        observation_future = manager._pending_commands[observation_id]
        assert set(manager._pending_commands) == {unrelated["id"], observation_id}
        if termination == "budget":
            await task
            assert "reason=timeout" in caplog.text
        else:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        assert manager._pending_commands == {unrelated["id"]: unrelated_future}
        assert observation_future.cancelled()
        manager.resolve_command(observation_id, "{}")  # Late reply cannot touch the sibling.
        assert not unrelated_future.done()
        assert sorted(tmp_path.glob("login-observation-*.png")) == []
    finally:
        manager.remove_pending_command(unrelated["id"])
        unrelated_future.cancel()
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


# --- card t_e12aa556 (defect ②): the passive pre-click re-attestation gets a
# caller-side budget cap and stops reading CDP error envelopes as ``cleared``
# ---
# Review round 3: pydoll passes error responses through without raising, so an
# error envelope fell into the reader's not-True branch and was recorded as
# ``cleared`` — H-C evidence that never ran a comparison. And with no caller
# cap, two serial field reads inherited the vendor's ~60s response wait each;
# a stalled field evaluation kept the click waiting minutes past the attempt
# budget (no re-attestation return, no second field evaluation). The fixed
# reader owns the compare: strict verdicts (``cleared`` only for an evaluated
# false), a per-field cap, and the cleanup-safe observation boundary.


@pytest.mark.asyncio
async def test_pre_click_attestation_cdp_error_envelope_is_not_cleared(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    error_envelope = {"id": 7, "error": {"code": -32000, "message": "Execution was destroyed"}}
    control = SimpleNamespace(
        clear=AsyncMock(),
        type_text=AsyncMock(),
        execute_script=AsyncMock(
            side_effect=[
                _attestation_shell(True),  # identity clear gate
                _attestation_shell(True),  # password clear gate
                _attestation_shell(True),  # identity attestation
                _attestation_shell(True),  # password attestation
                error_envelope,  # legacy route: pre-click re-attestation identity
                _attestation_shell(True),  # legacy route: password re-attestation
            ]
        ),
        _object_id="fixture-field",
        _resolve_routing=lambda: (None, None),
        _execute_command=AsyncMock(side_effect=[error_envelope, _attestation_shell(True)]),
    )
    monkeypatch.setattr(
        session,
        "_wait_for_login_controls",
        AsyncMock(
            return_value=(control, control, SimpleNamespace(click=lambda **_kwargs: submit()))
        ),
    )
    caplog.set_level("INFO")

    assert await session._submit_login_form(_credential()) is True

    attestations = marker_messages(caplog, "pre-click value attestation")
    # The protocol failure reads as ``error`` — never as the H-C token.
    assert "KORAIL login pre-click value attestation field=identity result=error" in attestations
    assert not any("field=identity result=cleared" in message for message in attestations)
    # The next field still evaluates: one degraded read never skips the other.
    assert (
        "KORAIL login pre-click value attestation field=password result=preserved" in attestations
    )
    submit.assert_awaited_once()


@pytest.mark.asyncio
async def test_pre_click_attestation_budget_caps_hung_renderer_and_submits_once(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    handler = ConnectionHandler()
    manager = handler._command_manager
    handler._ensure_active_connection = AsyncMock()

    async def silent_send(message: str) -> None:
        return None  # the renderer stops answering: nothing ever resolves.

    handler._ws_connection = SimpleNamespace(send=silent_send)
    monkeypatch.setattr(
        "rail_waitlist.korail_sidecar.pydoll.login_driver."
        "PRE_CLICK_VALUE_ATTESTATION_BUDGET_SECONDS",
        0.05,
        raising=False,
    )

    gate_shells = [_attestation_shell(True)] * 4
    script_reads = 0

    async def renderer_goes_silent(*args: object, **kwargs: object) -> object:
        nonlocal script_reads
        script_reads += 1
        if script_reads <= len(gate_shells):
            return gate_shells[script_reads - 1]
        await asyncio.sleep(3600)
        raise AssertionError("unreachable: the renderer never answers again")

    control = SimpleNamespace(
        clear=AsyncMock(), type_text=AsyncMock(), execute_script=renderer_goes_silent
    )
    control._object_id = "hung-field"
    control._resolve_routing = lambda: (handler, None)
    # The real vendor element route: registration + send + 60s response wait,
    # exactly the chain a hung renderer stalls.
    control._execute_command = lambda command: WebElement._execute_command(control, command)
    monkeypatch.setattr(
        session,
        "_wait_for_login_controls",
        AsyncMock(
            return_value=(control, control, SimpleNamespace(click=lambda **_kwargs: submit()))
        ),
    )
    caplog.set_level("INFO")

    async def bounded_submit() -> bool:
        async with asyncio.timeout(5.0):  # safety net: unfixed code hangs here.
            return await session._submit_login_form(_credential())

    assert await bounded_submit() is True

    attestations = marker_messages(caplog, "pre-click value attestation")
    # Both fields degrade to ``error`` inside their caps; neither holds the click.
    assert "KORAIL login pre-click value attestation field=identity result=error" in attestations
    assert "KORAIL login pre-click value attestation field=password result=error" in attestations
    # The cleanup boundary removed each timed-out read's own registration.
    assert manager._pending_commands == {}
    # Observation never refuses the submission: exactly one click dispatches.
    submit.assert_awaited_once()


# --- card t_e12aa556 (review rounds R1/R2): reconnect-window degradation and
# exceptionDetails precedence ---------------------------------------------


async def _stalling_reader_task(stall_seconds: float) -> None:
    try:
        await asyncio.sleep(3600)
    except asyncio.CancelledError:
        # Keep the teardown's ``await self._receive_task`` suspended inside the
        # vendor's suppression window long enough for the budget to expire there.
        await asyncio.sleep(stall_seconds)


async def _reconnecting_world(
    *,
    stall_seconds: float,
    reconnect_delay: float,
    answer: Callable[[dict[str, object]], object],
) -> SimpleNamespace:
    """A real ConnectionHandler that is unhealthy at dispatch time.

    Twin of the humanization suite's fixture: the closed-state socket plus a
    live reader task send the vendor down its real reconnect path; the fake
    connector then takes ``reconnect_delay`` seconds and answers every
    command with ``answer``.
    """
    sent: list[dict[str, object]] = []
    world = SimpleNamespace(sent=sent, reconnected=False)

    async def fake_connector(address: str, **kwargs: object) -> Any:
        await asyncio.sleep(reconnect_delay)
        world.reconnected = True

        class FakeSocket:
            state = State.OPEN

            async def send(self, message: str) -> None:
                payload = json.loads(message)
                sent.append(payload)
                world.handler._command_manager.resolve_command(
                    payload["id"], json.dumps(answer(payload))
                )

            async def recv(self) -> str:
                await asyncio.sleep(3600)  # parks the fresh reader until teardown.
                return ""

            async def close(self) -> None:
                return None

        return FakeSocket()

    world.handler = ConnectionHandler(ws_address="ws://fake-page", ws_connector=fake_connector)
    world.manager = world.handler._command_manager
    world.handler._ws_connection = SimpleNamespace(
        state=State.CLOSED, close=AsyncMock(), send=AsyncMock()
    )
    world.reader = asyncio.create_task(_stalling_reader_task(stall_seconds))
    world.handler._receive_task = world.reader
    # Let the reader reach its own suspension point before any dispatch: a
    # not-yet-started reader would be cancelled without ever opening the
    # teardown window, and the repro geometry depends on that window being
    # open when the budget expires inside it.
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    return world


@pytest.mark.asyncio
async def test_pre_click_attestation_reconnect_window_degrades_inside_budget(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    world = await _reconnecting_world(
        stall_seconds=0.3,
        reconnect_delay=0.15,
        answer=lambda _payload: _attestation_shell(False),
    )
    monkeypatch.setattr(
        "rail_waitlist.korail_sidecar.pydoll.login_driver."
        "PRE_CLICK_VALUE_ATTESTATION_BUDGET_SECONDS",
        0.05,
        raising=False,
    )

    control = SimpleNamespace(
        clear=AsyncMock(),
        type_text=AsyncMock(),
        execute_script=AsyncMock(return_value=_attestation_shell(True)),
    )
    control._object_id = "hung-field"
    control._resolve_routing = lambda: (world.handler, None)
    # The real vendor element route: registration + send + 60s response wait,
    # with the reconnect suppression window the review reproduced inside it.
    control._execute_command = lambda command: WebElement._execute_command(control, command)
    monkeypatch.setattr(
        session,
        "_wait_for_login_controls",
        AsyncMock(
            return_value=(control, control, SimpleNamespace(click=lambda **_kwargs: submit()))
        ),
    )
    caplog.set_level("INFO")

    async def bounded_submit() -> bool:
        async with asyncio.timeout(5.0):  # safety net: unfixed code waits out the reconnect.
            return await session._submit_login_form(_credential())

    loop = asyncio.get_running_loop()
    started = loop.time()
    try:
        assert await bounded_submit() is True
        elapsed = loop.time() - started
    finally:
        world.reader.cancel()
        with suppress(asyncio.CancelledError, Exception):
            await world.reader
        await asyncio.sleep(0.15)

    attestations = marker_messages(caplog, "pre-click value attestation")
    assert "KORAIL login pre-click value attestation field=identity result=error" in attestations
    assert "KORAIL login pre-click value attestation field=password result=error" in attestations
    assert elapsed < 0.25, "the expired deadline waited out the reconnect window"
    # The health gate stopped both issues: nothing reached the wire or registered.
    assert world.sent == []
    assert world.manager._pending_commands == {}
    assert world.reconnected is False


# Review round R2 (defect ② follow-up): V8 reports a thrown evaluation as
# exceptionDetails PLUS the value it had produced when it threw — the review
# probed the pinned protocol schema and reproduced ``thrown false`` arriving
# as value=false beside the details. The passive reader must treat that
# envelope as a protocol failure whatever boolean rides along; the rejecting
# gate keeps its byte-identical reader and is untouched here.

_R2_THROWN_FALSE = {
    "id": 1,
    "result": {
        "result": {"type": "boolean", "value": False},
        "exceptionDetails": {"text": "Uncaught", "line": 3, "executionContextId": 1},
    },
}
_R2_THROWN_TRUE = {
    "id": 1,
    "result": {
        "result": {"type": "boolean", "value": True},
        "exceptionDetails": {"text": "Uncaught", "line": 3},
    },
}
_R2_SUBTYPE_ERROR = {
    "id": 1,
    "result": {
        "result": {"type": "object", "subtype": "error", "className": "Error"},
        "exceptionDetails": {"text": "boom"},
    },
}
_R2_TOP_LEVEL_EXCEPTION = {"id": 1, "exceptionDetails": {"text": "boom"}}
_R2_NORMAL_FALSE = {"id": 1, "result": {"result": {"type": "boolean", "value": False}}}
_R2_NORMAL_TRUE = {"id": 1, "result": {"result": {"type": "boolean", "value": True}}}


@pytest.mark.parametrize(
    ("envelope", "expected_token"),
    [
        pytest.param(_R2_THROWN_FALSE, "error", id="thrown-false-is-not-cleared"),
        pytest.param(_R2_THROWN_TRUE, "error", id="thrown-true-is-not-preserved"),
        pytest.param(_R2_SUBTYPE_ERROR, "error", id="error-subtype-carries-no-value"),
        pytest.param(_R2_TOP_LEVEL_EXCEPTION, "error", id="top-level-details-fail-closed"),
        pytest.param(_R2_NORMAL_FALSE, "cleared", id="normal-false-still-cleared"),
        pytest.param(_R2_NORMAL_TRUE, "preserved", id="normal-true-still-preserved"),
    ],
)
@pytest.mark.asyncio
async def test_pre_click_attestation_exception_details_beat_any_boolean_value(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    envelope: dict[str, object],
    expected_token: str,
) -> None:
    session, tab, submit = prepare_observed_login(monkeypatch)
    control = SimpleNamespace(
        clear=AsyncMock(),
        type_text=AsyncMock(),
        execute_script=AsyncMock(side_effect=[_attestation_shell(True)] * 4),
    )
    control._object_id = "fixture-field"
    control._resolve_routing = lambda: (None, None)
    control._execute_command = AsyncMock(side_effect=[envelope, _attestation_shell(True)])
    monkeypatch.setattr(
        session,
        "_wait_for_login_controls",
        AsyncMock(
            return_value=(control, control, SimpleNamespace(click=lambda **_kwargs: submit()))
        ),
    )
    caplog.set_level("INFO")

    assert await session._submit_login_form(_credential()) is True

    attestations = marker_messages(caplog, "pre-click value attestation")
    assert (
        f"KORAIL login pre-click value attestation field=identity result={expected_token}"
        in attestations
    )
    # One degraded field never skips the other: the password still reads preserved.
    assert (
        "KORAIL login pre-click value attestation field=password result=preserved" in attestations
    )
    submit.assert_awaited_once()


# --- card t_a089ede3 (B3): failure-time modal DOM observation -----------------
# The deployed failures left `requests=[]` + `page_load_failed` as the only
# trace of a rejected submission: the guidance-modal rejection path (해부
# §4.2 beta) and the wire-silent path (alpha) could not be told apart after
# the fact. This marker records the modal-equivalent state right after the
# failure line — booleans and closed tokens only, so one operational failure
# can be classified without raw text and without touching the verdict.


def _modal_shell(**overrides: object) -> dict[str, object]:
    value: dict[str, object] = {
        "modal_present": True,
        "modal_family": "guidance",
        "code_class": "err_8003",
    }
    value.update(overrides)
    return {"result": {"result": {"value": value}}}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error",
    [BrowserProtectionDetected(), BrowserRateLimited()],
    ids=("protected", "rate-limited"),
)
async def test_failure_observation_records_modal_dom_state(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    error: Exception,
) -> None:
    """Card t_a089ede3: the modal marker follows the failure line on the same
    attempt axis, and the provider verdict propagates untouched."""
    session, _go_to, _submit_form, _confirm = _restored_profile_session(
        monkeypatch, probe=AsyncMock(side_effect=error)
    )
    driver = session._login_driver
    evaluate = AsyncMock(return_value=_modal_shell())
    monkeypatch.setattr(driver, "_execute_observation_command", evaluate)
    caplog.set_level("INFO")

    with pytest.raises(type(error)) as raised:
        await session.ensure_authenticated(_credential())

    assert raised.value is error  # observation never replaces the verdict
    messages = [record.getMessage() for record in caplog.records]
    failure_index = next(
        i for i, message in enumerate(messages) if "submission failure observation" in message
    )
    modal = [m for m in messages[failure_index + 1 :] if "KORAIL login modal observation" in m]
    assert len(modal) == 1
    assert "result=observed" in modal[0]
    assert "modal_present=true" in modal[0]
    assert "modal_family=guidance" in modal[0]
    assert "code_class=err_8003" in modal[0]
    # One document-level probe with the cataloged script and bounded timeout.
    evaluate.assert_awaited_once_with(
        {
            "method": "Runtime.evaluate",
            "params": {
                "expression": MODAL_DOM_PROBE_SCRIPT,
                "returnByValue": True,
                "awaitPromise": False,
                "timeout": MODAL_DOM_PROBE_TIMEOUT_MS,
            },
        }
    )
    # Closed vocabulary only: credential material never enters the marker.
    for private in ("fixture-account", "fixture-password"):
        assert private not in modal[0]


@pytest.mark.asyncio
async def test_failure_modal_observation_unavailable_keeps_verdict(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A dead observation seam demotes to its own token — the raise is intact."""
    error = BrowserRateLimited()
    session, _go_to, _submit_form, _confirm = _restored_profile_session(
        monkeypatch, probe=AsyncMock(side_effect=error)
    )
    driver = session._login_driver
    monkeypatch.setattr(
        driver,
        "_execute_observation_command",
        AsyncMock(side_effect=RuntimeError("execution context destroyed")),
    )
    caplog.set_level("INFO")

    with pytest.raises(BrowserRateLimited) as raised:
        await session.ensure_authenticated(_credential())

    assert raised.value is error
    observations = marker_messages(caplog, "KORAIL login modal observation")
    assert len(observations) == 1
    assert "result=unavailable" in observations[0]
    assert "reason=" not in observations[0]


@pytest.mark.asyncio
async def test_failure_modal_observation_unreadable_payload_degrades(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Drifted shells never guess: they demote to ``result=unreadable``."""
    error = BrowserRateLimited()
    session, _go_to, _submit_form, _confirm = _restored_profile_session(
        monkeypatch, probe=AsyncMock(side_effect=error)
    )
    driver = session._login_driver
    monkeypatch.setattr(
        driver,
        "_execute_observation_command",
        AsyncMock(return_value={"result": "not-a-mapping"}),
    )
    caplog.set_level("INFO")

    with pytest.raises(BrowserRateLimited):
        await session.ensure_authenticated(_credential())

    observations = marker_messages(caplog, "KORAIL login modal observation")
    assert len(observations) == 1
    assert "result=unreadable" in observations[0]


@pytest.mark.asyncio
async def test_failure_modal_observation_timeout_is_bounded(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The hung renderer is capped caller-side, same discipline as the snapshot."""
    monkeypatch.setattr(
        "rail_waitlist.korail_sidecar.pydoll.login_driver.MODAL_DOM_PROBE_BUDGET_SECONDS",
        0.05,
    )
    error = BrowserRateLimited()
    session, _go_to, _submit_form, _confirm = _restored_profile_session(
        monkeypatch, probe=AsyncMock(side_effect=error)
    )
    driver = session._login_driver

    async def hang_forever(*args: object, **kwargs: object) -> object:
        await asyncio.sleep(30)
        return _modal_shell()

    monkeypatch.setattr(driver, "_execute_observation_command", hang_forever)
    caplog.set_level("INFO")
    began = asyncio.get_running_loop().time()

    with pytest.raises(BrowserRateLimited):
        await session.ensure_authenticated(_credential())

    assert asyncio.get_running_loop().time() - began < 5.0
    observations = marker_messages(caplog, "KORAIL login modal observation")
    assert len(observations) == 1
    assert "result=unavailable reason=timeout" in observations[0]
