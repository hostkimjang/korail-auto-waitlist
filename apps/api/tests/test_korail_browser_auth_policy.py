from __future__ import annotations

import ast
import hashlib
from pathlib import Path

import pytest

import rail_waitlist.korail_browser_seat_source as legacy_source
from rail_waitlist.korail_sidecar.contracts import (
    KorailLoginVerifyRequest,
    KorailLoginVerifyResult,
)
from rail_waitlist.korail_sidecar.provider_cooldown import MemoryProviderCooldown
from rail_waitlist.provider_account_management.contracts import ProviderCredentials
from rail_waitlist.provider_account_management.login_verification import (
    ProviderLoginVerification,
    ProviderLoginVerificationOutcome,
)
from rail_waitlist.provider_adapters import korail_browser_auth_policy as policy
from rail_waitlist.seat_status_cooldown import KORAIL_BROWSER_COOLDOWN_KEY, MemoryCooldownStore

API_ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = API_ROOT / "src" / "rail_waitlist"
OWNER_PATH = SOURCE_ROOT / "provider_adapters" / "korail_browser_auth_policy.py"
LEGACY_PATH = SOURCE_ROOT / "korail_browser_seat_source.py"
OWNER_MODULE = "rail_waitlist.provider_adapters.korail_browser_auth_policy"
OWNER_DEFINITIONS = {
    "build_login_verify_request",
    "project_login_verification_failure",
    "project_login_verification_result",
}
EXPECTED_ALL = (
    "build_login_verify_request",
    "project_login_verification_failure",
    "project_login_verification_result",
)


def _credentials(
    *,
    login_id: str = "fixture-login-identifier",
    credential_version: int = 7,
) -> ProviderCredentials:
    return ProviderCredentials(
        login_method="phone",
        login_id=login_id,
        password="fixture-login-password",
        credential_version=credential_version,
    )


def _digest(value: str) -> bytes:
    return hashlib.sha256(value.encode()).digest()


class _ReplacementAdapterFailure(RuntimeError):
    def __init__(self, *, protection: bool = False, rate_limited: bool = False) -> None:
        super().__init__("fixture_adapter_failure")
        self.protection = protection
        self.rate_limited = rate_limited


class _LoginTransport:
    def __init__(
        self,
        *,
        error: Exception | None = None,
        outcome: str = "authenticated",
    ) -> None:
        self.error = error
        self.outcome = outcome
        self.calls: list[tuple[str, KorailLoginVerifyRequest]] = []

    async def verify_login(self, request: KorailLoginVerifyRequest) -> KorailLoginVerifyResult:
        return await self._run("verify_login", request)

    async def prewarm_login(self, request: KorailLoginVerifyRequest) -> KorailLoginVerifyResult:
        return await self._run("prewarm_login", request)

    async def _run(
        self,
        operation: str,
        request: KorailLoginVerifyRequest,
    ) -> KorailLoginVerifyResult:
        self.calls.append((operation, request))
        if self.error is not None:
            raise self.error
        return KorailLoginVerifyResult(outcome=self.outcome)

    async def close(self) -> None:
        return None


def _source(
    transport: _LoginTransport,
    *,
    enabled: bool = True,
    provider_cooldown=None,
) -> legacy_source.KorailBrowserSeatSource:
    return legacy_source.KorailBrowserSeatSource(
        enabled=enabled,
        adapter_url="http://adapter.invalid",
        cache_ttl_seconds=30,
        timeout_seconds=5,
        rate_limit_cooldown_seconds=60,
        protection_cooldown_seconds=60,
        transport=transport,
        monotonic=lambda: 100.0,
        provider_cooldown=provider_cooldown,
    )


def test_auth_policy_has_exact_pure_owner_boundary() -> None:
    tree = ast.parse(OWNER_PATH.read_text(encoding="utf-8"), filename=str(OWNER_PATH))
    definitions = {
        node.name
        for node in tree.body
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
    }
    imports = {
        (node.level, node.module)
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module is not None
    }

    assert definitions == OWNER_DEFINITIONS
    assert policy.__all__ == EXPECTED_ALL
    assert imports == {
        (0, "__future__"),
        (0, "typing"),
        (0, "pydantic"),
        (2, "korail_sidecar.contracts"),
        (2, "provider_account_management.contracts"),
        (2, "provider_account_management.login_verification"),
    }
    assert not any(isinstance(node, ast.Import) for node in ast.walk(tree))
    assert not any(isinstance(node, (ast.AsyncFunctionDef, ast.Await)) for node in ast.walk(tree))
    assert not any(
        isinstance(node, ast.Name)
        and node.id.casefold() in {"logger", "transport", "cooldown", "http"}
        for node in ast.walk(tree)
    )
    for name in OWNER_DEFINITIONS:
        assert getattr(policy, name).__module__ == OWNER_MODULE


def test_source_keeps_auth_owner_identity_and_exact_legacy_surface() -> None:
    assert (
        legacy_source.KorailBrowserSeatSource._build_login_verify_request
        is policy.build_login_verify_request
    )
    assert (
        legacy_source.KorailBrowserSeatSource._project_login_verification_failure
        is policy.project_login_verification_failure
    )
    assert (
        legacy_source.KorailBrowserSeatSource._project_login_verification_result
        is policy.project_login_verification_result
    )
    assert len({name for name in vars(legacy_source) if not name.startswith("_")}) == 57
    assert (
        len(
            {
                name
                for name in vars(legacy_source)
                if name.startswith("_") and not name.startswith("__")
            }
        )
        == 10
    )
    assert not hasattr(legacy_source, "__all__")
    assert not hasattr(legacy_source, "_auth_policy_owner")

    tree = ast.parse(LEGACY_PATH.read_text(encoding="utf-8"), filename=str(LEGACY_PATH))
    deleted_names = {
        target.id
        for node in tree.body
        if isinstance(node, ast.Delete)
        for target in node.targets
        if isinstance(target, ast.Name)
    }
    assert deleted_names == {
        "_auth_policy_owner",
        "_observation_policy_owner",
        "_reservation_policy_owner",
        "_window_policy_owner",
    }


def test_login_request_preserves_method_version_and_secret_redaction() -> None:
    credentials = _credentials()

    request = policy.build_login_verify_request(credentials)

    assert request.credential.login_method == "phone"
    assert request.credential.version == "7"
    assert _digest(request.credential.login_id.get_secret_value()) == _digest(credentials.login_id)
    assert _digest(request.credential.password.get_secret_value()) == _digest(credentials.password)
    assert repr(request.credential.login_id) == "SecretStr('**********')"
    assert repr(request.credential.password) == "SecretStr('**********')"


def test_invalid_login_request_stays_a_validation_error() -> None:
    with pytest.raises(ValueError):
        policy.build_login_verify_request(_credentials(login_id=""))


@pytest.mark.parametrize(
    "outcome",
    ["authenticated", "auth_required", "provider_blocked", "failed"],
)
def test_wire_login_result_maps_to_exact_provider_outcome(outcome: str) -> None:
    result = KorailLoginVerifyResult(outcome=outcome)

    projected = policy.project_login_verification_result(result)

    assert projected.outcome is ProviderLoginVerificationOutcome(outcome)


@pytest.mark.parametrize(
    "outcome",
    ["invalid_identifier", "provider_blocked", "failed"],
)
def test_code_owned_login_failure_maps_without_backend_detail(outcome: str) -> None:
    projected = policy.project_login_verification_failure(outcome)

    assert projected.outcome is ProviderLoginVerificationOutcome(outcome)
    assert projected.failure_kind is None
    assert projected.retry_after_seconds is None


def test_official_submission_failure_metadata_survives_projection() -> None:
    result = KorailLoginVerifyResult(
        outcome="failed", failure_kind="provider_submission_failed", retry_after_seconds=300
    )

    projected = policy.project_login_verification_result(result)

    assert projected.outcome is ProviderLoginVerificationOutcome.FAILED
    assert projected.failure_kind == "provider_submission_failed"
    assert projected.retry_after_seconds == 300


@pytest.mark.parametrize("retry", [1, 900, 86400])
def test_provider_cooldown_metadata_survives_projection_without_submission_verdict(retry) -> None:
    result = KorailLoginVerifyResult(
        outcome="failed",
        failure_kind="provider_cooldown",
        retry_after_seconds=retry,
        cooldown_reason="cooldown_store_unavailable",
    )
    projected = policy.project_login_verification_result(result)
    assert projected.failure_kind == "provider_cooldown"
    assert projected.retry_after_seconds == retry
    assert projected.cooldown_reason == "cooldown_store_unavailable"


@pytest.mark.parametrize(
    "reason", ["provider_unavailable", "provider_access_restricted", "cooldown_store_unavailable"]
)
def test_domain_cooldown_keeps_a_closed_reason_and_failed_outcome(reason) -> None:
    result = ProviderLoginVerification(
        outcome=ProviderLoginVerificationOutcome.FAILED,
        failure_kind="provider_cooldown",
        retry_after_seconds=1,
        cooldown_reason=reason,
    )
    assert not result.authenticated
    assert result.cooldown_reason == reason


@pytest.mark.parametrize(
    "changes",
    [
        {"retry_after_seconds": True},
        {"retry_after_seconds": "300"},
        {"retry_after_seconds": 0},
        {"retry_after_seconds": 86401},
        {"retry_after_seconds": None},
        {"cooldown_reason": None},
        {"cooldown_reason": "unclassified"},
        {"outcome": ProviderLoginVerificationOutcome.AUTHENTICATED},
        {"failure_kind": None},
        {"failure_kind": "provider_submission_failed", "retry_after_seconds": 300},
    ],
)
def test_domain_cooldown_rejects_untyped_or_misclassified_metadata(changes) -> None:
    values = {
        "outcome": ProviderLoginVerificationOutcome.FAILED,
        "failure_kind": "provider_cooldown",
        "retry_after_seconds": 300,
        "cooldown_reason": "provider_unavailable",
    }
    values.update(changes)
    with pytest.raises(ValueError):
        ProviderLoginVerification(**values)


@pytest.mark.parametrize("method", ["verify_login", "prewarm_login"])
async def test_main_login_skips_transport_under_shared_query_hold(method) -> None:
    transport = _LoginTransport()
    hold = MemoryProviderCooldown(clock=lambda: 1000)
    await hold.login_failed(500, "http_error")
    result = await getattr(_source(transport, provider_cooldown=hold), method)(_credentials())
    assert result.failure_kind == "provider_cooldown"
    assert result.retry_after_seconds == 300
    assert result.cooldown_reason == "provider_unavailable"
    assert transport.calls == []


async def test_session_check_continues_during_a_seat_pause_without_a_new_login() -> None:
    now = 1000.0
    transport = _LoginTransport()
    admission = MemoryProviderCooldown(clock=lambda: now)
    source = _source(transport, provider_cooldown=admission)
    seat_hold = MemoryCooldownStore(lambda: now)
    source._cooldown_store = seat_hold
    await seat_hold.set(KORAIL_BROWSER_COOLDOWN_KEY, "provider_access_restricted", 6000)
    now += 2180

    # The check itself runs. The adapter is told how long a new login must wait.
    assert (await source.prewarm_login(_credentials())).authenticated
    assert [(op, sent.submission_hold_seconds) for op, sent in transport.calls] == [
        ("prewarm_login", 3820)
    ]
    assert admission.remaining() == 0
    assert admission._protection_steps["login"] == 0
    # Query protection is not a credential verdict or a common account hold.
    assert (await source.verify_login(_credentials())).authenticated
    now += 3820
    assert (await source.prewarm_login(_credentials())).authenticated
    assert [(op, sent.submission_hold_seconds) for op, sent in transport.calls[1:]] == [
        ("verify_login", None),
        ("prewarm_login", None),
    ]


@pytest.mark.parametrize("seat_seconds", [600, 90_000])
async def test_login_hold_stops_the_whole_check_regardless_of_the_seat_pause(
    seat_seconds: int,
) -> None:
    transport = _LoginTransport()
    admission = MemoryProviderCooldown(clock=lambda: 100.0)
    await admission.protection_detected()
    source = _source(transport, provider_cooldown=admission)
    source._cooldown_store = MemoryCooldownStore(lambda: 100.0)
    await source._cooldown_store.set(
        KORAIL_BROWSER_COOLDOWN_KEY, "provider_access_restricted", seat_seconds
    )

    deferred = await source.prewarm_login(_credentials())
    assert deferred.failure_kind == "provider_cooldown"
    assert deferred.retry_after_seconds == 21_600
    assert admission.remaining() == 21_600
    assert transport.calls == []


async def test_seat_pause_passed_to_the_adapter_stays_within_the_login_contract() -> None:
    transport = _LoginTransport()
    source = _source(transport, provider_cooldown=MemoryProviderCooldown(clock=lambda: 100.0))
    source._cooldown_store = MemoryCooldownStore(lambda: 100.0)
    await source._cooldown_store.set(
        KORAIL_BROWSER_COOLDOWN_KEY, "provider_access_restricted", 90_000
    )

    assert (await source.prewarm_login(_credentials())).authenticated
    assert transport.calls[0][1].submission_hold_seconds == 86_400


@pytest.mark.parametrize(
    ("operation", "error"),
    [
        ("verify_login", _ReplacementAdapterFailure(protection=True)),
        ("prewarm_login", _ReplacementAdapterFailure(rate_limited=True)),
    ],
)
async def test_source_resolves_transport_and_adapter_failure_at_call_time(
    monkeypatch: pytest.MonkeyPatch,
    operation: str,
    error: _ReplacementAdapterFailure,
) -> None:
    transport = _LoginTransport(error=error)
    source = _source(transport)
    monkeypatch.setattr(legacy_source, "_AdapterFailure", _ReplacementAdapterFailure)

    result = await getattr(source, operation)(_credentials())

    assert result.outcome is ProviderLoginVerificationOutcome.PROVIDER_BLOCKED
    assert [name for name, _request in transport.calls] == [operation]


@pytest.mark.parametrize(
    ("enabled", "transport_error", "expected"),
    [
        (False, None, ProviderLoginVerificationOutcome.FAILED),
        (
            True,
            ValueError("fixture_validation_error"),
            ProviderLoginVerificationOutcome.INVALID_IDENTIFIER,
        ),
    ],
)
async def test_source_fails_closed_without_retry_or_extra_transport_call(
    enabled: bool,
    transport_error: Exception | None,
    expected: ProviderLoginVerificationOutcome,
) -> None:
    transport = _LoginTransport(error=transport_error)
    source = _source(transport, enabled=enabled)

    result = await source.verify_login(_credentials())

    assert result.outcome is expected
    assert len(transport.calls) == int(enabled)


async def test_success_projection_remains_outside_the_transport_try(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = _source(_LoginTransport())

    def reject_result(_result: KorailLoginVerifyResult, *, prewarm: bool = False) -> None:
        assert prewarm is True
        raise ValueError("fixture_projection_error")

    monkeypatch.setattr(source, "_project_login_verification_result", reject_result)

    with pytest.raises(ValueError, match="fixture_projection_error"):
        await source.prewarm_login(_credentials())
