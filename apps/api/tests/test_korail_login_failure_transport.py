from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from pydantic import ValidationError

from rail_waitlist.korail_browser_adapter_service import create_adapter_app
from rail_waitlist.korail_pydoll_browser import _PydollSession
from rail_waitlist.korail_sidecar.browser_contracts import (
    BrowserProtectionDetected,
    BrowserSourceUnavailable,
)
from rail_waitlist.korail_sidecar.contracts import KorailLoginVerifyResult
from rail_waitlist.korail_sidecar.http import _ReservationClient
from rail_waitlist.korail_sidecar.provider_cooldown import (
    MemoryProviderCooldown,
    ProviderCooldownDeferred,
)
from rail_waitlist.korail_sidecar.pydoll import login_submission_pacing as pacing
from rail_waitlist.korail_sidecar.pydoll.login_submission import (
    LoginSubmissionSnapshot,
    PydollLoginResponseUnavailable,
)
from rail_waitlist.provider_adapters.korail_browser_auth_policy import (
    project_login_verification_result,
)

TOKEN = "k" * 32


@pytest.fixture(autouse=True)
def isolated_provider_hold(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "rail_waitlist.korail_browser_adapter_service._build_provider_cooldown",
        MemoryProviderCooldown,
    )


class FailedLogin:
    def __init__(self, submitted: bool, snapshot: LoginSubmissionSnapshot | None = None) -> None:
        self.submitted = submitted
        self.snapshot = snapshot

    async def verify_credentials(self, _credential: object) -> bool:
        if self.submitted:
            raise PydollLoginResponseUnavailable(self.snapshot)
        raise BrowserSourceUnavailable("login_response")

    async def prewarm_credentials(self, credential: object) -> bool:
        return await self.verify_credentials(credential)


class _LoginOnlyClient:
    async def reserve_once(self, request: object, *, on_progress: object = None) -> object:
        raise AssertionError("login must not attempt a reservation")

    async def read_reservation_detail(self, target: object) -> object:
        raise AssertionError("login must not read reservations")

    def session_snapshot(self) -> object:
        raise AssertionError("no separate session inspection expected")


class BlockedLogin(_LoginOnlyClient):
    def __init__(self, submit: bool) -> None:
        self.submit = submit

    async def verify_credentials(self, _credential: object) -> bool:
        with pacing.login_submission_pacing(
            MemoryProviderCooldown(), pacing.LoginSubmissionPurpose.REQUIRED
        ):
            pacing.note_observed_submission()
        raise BrowserProtectionDetected(stage="login_response")

    async def prewarm_credentials(self, credential: object) -> bool:
        with pacing.login_submission_pacing(
            MemoryProviderCooldown(), pacing.LoginSubmissionPurpose.BACKGROUND
        ):
            await pacing.record_login_submission()  # Not evidence that a request left the browser.
            if self.submit:
                pacing.note_observed_submission()
        raise BrowserProtectionDetected(stage="login_response")


@pytest.mark.parametrize(
    ("path", "submit", "classified"),
    [
        ("/v1/prewarm-login", False, False),
        ("/v1/prewarm-login", True, True),
        ("/v1/verify-login", True, False),
    ],
)
def test_only_observed_background_submission_is_classified(path, submit, classified):
    _assert_blocked_login_response(path, BlockedLogin(submit), classified)


@pytest.mark.parametrize("status", [403, 429])
@pytest.mark.parametrize("path", ["/v1/prewarm-login", "/v1/verify-login"])
@pytest.mark.parametrize("classified", [False, True], ids=["unknown", "login"])
def test_protected_click_error_reaches_background_wait_policy(
    monkeypatch: pytest.MonkeyPatch, path: str, status: int, classified: bool
) -> None:
    from test_korail_pydoll_login_driver import prepare_protected_click

    session, tab, submit, probe = prepare_protected_click(
        monkeypatch, status=status, classified=classified, click_error=True
    )

    _assert_blocked_login_response(
        path, _DriverLogin(session), classified and path == "/v1/prewarm-login"
    )
    submit.assert_awaited_once()
    probe.assert_not_awaited()
    assert not tab.callbacks


class _DriverLogin(_LoginOnlyClient):
    def __init__(self, session: _PydollSession) -> None:
        self.session = session

    async def verify_credentials(self, _: object) -> bool:
        return await self._login(pacing.LoginSubmissionPurpose.REQUIRED)

    async def prewarm_credentials(self, credential: object) -> bool:
        return await self._login(pacing.LoginSubmissionPurpose.BACKGROUND)

    async def _login(self, purpose: pacing.LoginSubmissionPurpose) -> bool:
        from test_korail_pydoll_login_driver import _credential

        with pacing.login_submission_pacing(MemoryProviderCooldown(), purpose):
            return await self.session.ensure_authenticated(_credential())


@pytest.mark.parametrize("path", ["/v1/prewarm-login", "/v1/verify-login"])
@pytest.mark.parametrize("timeout", [5, 25])
@pytest.mark.parametrize(
    "boundary",
    ["immediate", "delayed", "timeout", "late_probe", "close", "rearm", "new_group", "403", "429"],
)
@pytest.mark.parametrize("recovered", [False, True], ids=["normal", "recovered"])
def test_negative_probe_deadline_transport(
    monkeypatch: pytest.MonkeyPatch, path: str, timeout: int, boundary: str, recovered: bool
) -> None:
    from test_korail_pydoll_login_driver import prepare_negative_probe_deadline

    session, tab, submit, probe = prepare_negative_probe_deadline(
        monkeypatch, timeout=timeout, boundary=boundary, recovered=recovered
    )
    response = _post_login(path, _DriverLogin(session))
    submit.assert_awaited_once()
    probe.assert_awaited_once()
    assert sum(c.get("method") == "Network.getResponseBody" for c in tab.command_calls) == (
        0 if boundary == "late_probe" else 1
    )
    assert not tab.callbacks
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    if boundary in {"immediate", "delayed", "timeout"}:
        expected: dict[str, object] = {"outcome": "auth_required"}
        if path == "/v1/prewarm-login":
            expected["submission_dispatched"] = True
    elif boundary in {"403", "429"}:
        expected = {"outcome": "provider_blocked"}
        if path == "/v1/prewarm-login":
            expected["background_submission_blocked"] = True
    else:
        expected = {
            "outcome": "failed",
            "failure_kind": "provider_submission_failed",
            "retry_after_seconds": 300,
        }
    assert response.json() == expected
    assert response.headers.get("retry-after") == (
        "300" if expected["outcome"] == "failed" else None
    )


@pytest.mark.parametrize("path", ["/v1/prewarm-login", "/v1/verify-login"])
@pytest.mark.parametrize("timeout", [5, 25])
@pytest.mark.parametrize("recovered", [False, True], ids=["normal", "recovered"])
@pytest.mark.parametrize("boundary", ["group_check", "diagnostic_entry", "after_entry"])
def test_negative_probe_diagnostic_entry_transport(
    monkeypatch: pytest.MonkeyPatch, path: str, timeout: int, boundary: str, recovered: bool
) -> None:
    from test_korail_pydoll_login_driver import prepare_negative_probe_deadline

    session, tab, submit, probe = prepare_negative_probe_deadline(
        monkeypatch, timeout=timeout, boundary=boundary, recovered=recovered
    )
    response = _post_login(path, _DriverLogin(session))
    submit.assert_awaited_once()
    probe.assert_awaited_once()
    body_reads = sum(c.get("method") == "Network.getResponseBody" for c in tab.command_calls)
    assert body_reads == int(boundary == "after_entry")
    assert not tab.callbacks
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    if boundary == "group_check":
        assert response.json() == {
            "outcome": "failed",
            "failure_kind": "provider_submission_failed",
            "retry_after_seconds": 300,
        }
        assert response.headers.get("retry-after") == "300"
    else:
        assert response.json() == (
            {"outcome": "auth_required", "submission_dispatched": True}
            if path == "/v1/prewarm-login"
            else {"outcome": "auth_required"}
        )
        assert "retry-after" not in response.headers


@pytest.mark.parametrize("path", ["/v1/prewarm-login", "/v1/verify-login"])
@pytest.mark.parametrize("timeout", [5, 25])
@pytest.mark.parametrize("recovered", [False, True], ids=["normal", "recovered"])
@pytest.mark.parametrize("expiry", ["before_read", "during_read", "after_read"])
def test_negative_probe_poll_expiry_transport(
    monkeypatch: pytest.MonkeyPatch, path: str, timeout: int, recovered: bool, expiry: str
) -> None:
    from test_korail_pydoll_login_driver import prepare_negative_probe_poll

    session, verify = prepare_negative_probe_poll(
        monkeypatch, timeout=timeout, recovered=recovered, expiry=expiry
    )
    response = _post_login(path, _DriverLogin(session))
    verify()
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == (
        {"outcome": "auth_required", "submission_dispatched": True}
        if path == "/v1/prewarm-login"
        else {"outcome": "auth_required"}
    )
    assert "retry-after" not in response.headers


def _post_login(path: str, login: _ReservationClient) -> Response:
    app = create_adapter_app(token=TOKEN, readiness_probe=ready, reservation_client=login)
    with TestClient(app) as client:
        response = client.post(
            path,
            headers={"Authorization": f"Bearer {TOKEN}"},
            json={
                "credential": {
                    "login_id": "fixture-account",
                    "password": "fixture-password",
                    "version": "1",
                }
            },
        )
    return response


def _assert_blocked_login_response(path: str, login: _ReservationClient, classified: bool) -> None:
    response = _post_login(path, login)
    assert response.status_code == 200
    assert response.json() == (
        {"outcome": "provider_blocked", "background_submission_blocked": True}
        if classified
        else {"outcome": "provider_blocked"}
    )
    result = project_login_verification_result(
        KorailLoginVerifyResult.model_validate(response.json())
    )
    assert result.background_submission_blocked is classified


class ManualLoginRequired:
    async def verify_credentials(self, _credential: object) -> bool:
        raise BrowserSourceUnavailable("manual_login_required")

    async def prewarm_credentials(self, credential: object) -> bool:
        return await self.verify_credentials(credential)


class StagedUnavailable:
    def __init__(self, stage: str) -> None:
        self.stage = stage

    async def verify_credentials(self, _credential: object) -> bool:
        raise BrowserSourceUnavailable(self.stage)

    async def prewarm_credentials(self, credential: object) -> bool:
        return await self.verify_credentials(credential)


@pytest.mark.parametrize("path", ["/v1/prewarm-login", "/v1/verify-login"])
@pytest.mark.parametrize("stage", ["browser_launch", "load_page"])
def test_browser_launch_stage_is_the_only_local_launch_marker(path: str, stage: str) -> None:
    expected: dict[str, object] = {"outcome": "failed"}
    if path == "/v1/prewarm-login":
        expected["submission_dispatched"] = False
    if stage == "browser_launch":
        expected["browser_launch_failed"] = True
    response = _post_login(path, StagedUnavailable(stage))  # type: ignore[arg-type]

    assert response.status_code == 200
    assert response.json() == expected
    result = project_login_verification_result(
        KorailLoginVerifyResult.model_validate(response.json())
    )
    assert result.browser_launch_failed is (stage == "browser_launch")
    if path == "/v1/prewarm-login":
        assert result.submission_state == "not_dispatched"


async def ready() -> None:
    return


@pytest.mark.parametrize("path", ["/v1/verify-login", "/v1/prewarm-login"])
@pytest.mark.parametrize("submitted", [False, True])
def test_login_failure_keeps_submission_retry_metadata(path: str, submitted: bool) -> None:
    app = create_adapter_app(
        token=TOKEN, readiness_probe=ready, reservation_client=FailedLogin(submitted)
    )
    with TestClient(app) as client:
        response = client.post(
            path,
            headers={"Authorization": f"Bearer {TOKEN}"},
            json={
                "credential": {
                    "login_id": "fixture-account",
                    "password": "fixture-password",
                    "version": "fixture-v1",
                }
            },
        )
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    if submitted:
        assert response.json() == {
            "outcome": "failed",
            "failure_kind": "provider_submission_failed",
            "retry_after_seconds": 300,
        }
        assert response.headers["retry-after"] == "300"
    else:
        expected: dict[str, str | bool] = {"outcome": "failed"}
        if path == "/v1/prewarm-login":
            expected["submission_dispatched"] = False
        assert response.json() == expected
        assert "retry-after" not in response.headers
    assert "fixture-account" not in response.text
    assert "fixture-password" not in response.text


@pytest.mark.parametrize("path", ["/v1/verify-login", "/v1/prewarm-login"])
def test_manual_profile_without_session_reports_auth_required(path: str) -> None:
    app = create_adapter_app(
        token=TOKEN,
        readiness_probe=ready,
        reservation_client=ManualLoginRequired(),
    )
    with TestClient(app) as client:
        response = client.post(
            path,
            headers={"Authorization": f"Bearer {TOKEN}"},
            json={
                "credential": {
                    "login_id": "fixture-account",
                    "password": "fixture-password",
                    "version": "fixture-v1",
                }
            },
        )

    assert response.status_code == 200
    expected: dict[str, str | bool] = {"outcome": "auth_required"}
    if path == "/v1/prewarm-login":
        expected["submission_dispatched"] = False
    assert response.json() == expected
    assert "fixture-account" not in response.text
    assert "fixture-password" not in response.text


@pytest.mark.parametrize("path", ["/v1/verify-login", "/v1/prewarm-login"])
@pytest.mark.parametrize(
    ("snapshot", "diagnostic"),
    [
        (None, "state=not_observed failure=none status=none"),
        (
            LoginSubmissionSnapshot("failed", 500, "http_error"),
            "state=failed failure=http_error status=500",
        ),
        (
            LoginSubmissionSnapshot("ambiguous", failure="ambiguous"),
            "state=ambiguous failure=ambiguous status=none",
        ),
        (
            LoginSubmissionSnapshot("failed", failure="timeout"),
            "state=failed failure=timeout status=none",
        ),
        (
            LoginSubmissionSnapshot("failed", 200, "network_error"),
            "state=failed failure=network_error status=200",
        ),
    ],
)
def test_submission_failure_logs_closed_diagnostics_without_credentials(
    path: str,
    snapshot: LoginSubmissionSnapshot | None,
    diagnostic: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    app = create_adapter_app(
        token=TOKEN, readiness_probe=ready, reservation_client=FailedLogin(True, snapshot)
    )
    with caplog.at_level("WARNING"), TestClient(app) as client:
        response = client.post(
            path,
            headers={"Authorization": f"Bearer {TOKEN}"},
            json={
                "credential": {
                    "login_id": "fixture-account",
                    "password": "fixture-password",
                    "version": "fixture-v1",
                }
            },
        )
    assert response.json() == {
        "outcome": "failed",
        "failure_kind": "provider_submission_failed",
        "retry_after_seconds": 300,
    }
    assert response.headers["retry-after"] == "300"
    assert f"stage=login_response {diagnostic}" in caplog.text
    for secret in ("fixture-account", "fixture-password", "fixture-v1", TOKEN):
        assert secret not in caplog.text
        assert secret not in response.text
    assert "state=" not in response.text


@pytest.mark.parametrize(
    "payload",
    [
        {"outcome": "failed", "retry_after_seconds": 300},
        {"outcome": "failed", "failure_kind": "provider_submission_failed"},
        {
            "outcome": "authenticated",
            "failure_kind": "provider_submission_failed",
            "retry_after_seconds": 300,
        },
    ]
    + [
        {
            "outcome": "failed",
            "failure_kind": "provider_submission_failed",
            "retry_after_seconds": value,
        }
        for value in [True, "300", 299, 901]
    ],
)
def test_incomplete_submission_failure_contract_is_rejected(payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        KorailLoginVerifyResult.model_validate(payload)


@pytest.mark.parametrize("path", ["/v1/verify-login", "/v1/prewarm-login"])
@pytest.mark.parametrize("retry", [1, 900, 86400])
@pytest.mark.parametrize(
    "reason", ["provider_unavailable", "provider_access_restricted", "cooldown_store_unavailable"]
)
def test_login_admission_deferral_is_not_a_submission_failure(path, retry, reason) -> None:
    class DeferredLogin:
        async def verify_credentials(self, _credential: object) -> bool:
            raise ProviderCooldownDeferred(reason, retry)

        async def prewarm_credentials(self, credential: object) -> bool:
            return await self.verify_credentials(credential)

    app = create_adapter_app(token=TOKEN, readiness_probe=ready, reservation_client=DeferredLogin())
    with TestClient(app) as client:
        response = client.post(
            path,
            headers={"Authorization": f"Bearer {TOKEN}"},
            json={
                "credential": {
                    "login_id": "fixture-account",
                    "password": "fixture-password",
                    "version": "fixture-v1",
                }
            },
        )
    assert response.status_code == 200
    assert response.headers["retry-after"] == str(retry)
    assert response.json() == {
        "outcome": "failed",
        "failure_kind": "provider_cooldown",
        "retry_after_seconds": retry,
        "cooldown_reason": reason,
    }
    assert "fixture-account" not in response.text
    assert "fixture-password" not in response.text


@pytest.mark.parametrize(
    "updates",
    [
        {"retry_after_seconds": True},
        {"retry_after_seconds": "1"},
        {"retry_after_seconds": 0},
        {"retry_after_seconds": 86401},
        {"cooldown_reason": None},
        {"cooldown_reason": "untrusted"},
        {"outcome": "authenticated"},
        {"failure_kind": "unknown"},
        {"cookie": "fixture-secret"},
    ],
)
def test_invalid_login_deferral_contract_is_rejected(updates) -> None:
    payload = {
        "outcome": "failed",
        "failure_kind": "provider_cooldown",
        "retry_after_seconds": 1,
        "cooldown_reason": "provider_unavailable",
        **updates,
    }
    with pytest.raises(ValidationError):
        KorailLoginVerifyResult.model_validate(payload)


@pytest.mark.parametrize("browser_error", [True, False])
def test_prewarm_failed_after_dispatch_keeps_the_budget_fact(browser_error: bool) -> None:
    class FailedAfterDispatch:
        async def prewarm_credentials(self, _credential: object) -> bool:
            pacing.note_login_dispatch()
            if browser_error:
                raise BrowserSourceUnavailable("login_return_search")
            raise RuntimeError("fixture click failure")

    app = create_adapter_app(
        token=TOKEN, readiness_probe=ready, reservation_client=FailedAfterDispatch()
    )
    with TestClient(app) as client:
        response = client.post(
            "/v1/prewarm-login",
            headers={"Authorization": f"Bearer {TOKEN}"},
            json={"credential": {"login_id": "fixture", "password": "fixture", "version": "1"}},
        )
    assert response.status_code == 200
    assert response.json() == {"outcome": "failed", "submission_dispatched": True}
