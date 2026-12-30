"""Login preparation preserves fresh official controls and guards submission."""

from __future__ import annotations

import asyncio
import json
import subprocess
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from rail_waitlist.korail_pydoll_browser import KorailCredentialInput, _PydollSession
from rail_waitlist.korail_sidecar.browser_contracts import BrowserSourceUnavailable
from rail_waitlist.korail_sidecar.provider_cooldown import (
    MemoryProviderCooldown,
    ProviderCooldownDeferred,
    RedisProviderCooldown,
)
from rail_waitlist.korail_sidecar.pydoll.auth_contracts import KorailLoginMethod
from rail_waitlist.korail_sidecar.pydoll.login_submission_pacing import (
    LoginSubmissionPurpose,
    login_submission_pacing,
    observe_login_submission,
)


def input_control(results: list[bool]) -> SimpleNamespace:
    return SimpleNamespace(
        clear=AsyncMock(),
        type_text=AsyncMock(),
        execute_script=AsyncMock(
            side_effect=[{"result": {"result": {"value": value}}} for value in results]
        ),
    )


def prepare(monkeypatch, *, selected: bool, identity: list[bool], password: list[bool]):
    # This file pins the vendor-humanize login form contract (the switch-off mode);
    # the humanized raw-CDP input contract lives in
    # tests/test_korail_pydoll_login_input_humanization.py.
    session = _PydollSession(
        "https://www.korail.com/ticket/login",
        1000,
        True,
        humanized_login_input=False,
    )
    # The activation seam (t_f1dcf1fe/t_c49fbbe9) must be confirmed-activated for
    # these input-path tests to walk past the gate; no _execute_command means the
    # visibility re-reads report "no reading", which is deliberately not failure
    # evidence.
    session._tab = SimpleNamespace(bring_to_front=AsyncMock(return_value=None))
    method = SimpleNamespace(click=AsyncMock())
    controls = input_control(identity), input_control(password), SimpleNamespace(click=AsyncMock())
    monkeypatch.setattr(
        session, "_wait_for_unique_login_method_tab", AsyncMock(return_value=method)
    )
    monkeypatch.setattr(session, "_wait_for_login_controls", AsyncMock(return_value=controls))
    monkeypatch.setattr(
        session._login_driver,
        "_find_login_controls",
        AsyncMock(return_value=controls if selected else None),
    )
    submission = SimpleNamespace(arm=lambda: None)

    @asynccontextmanager
    async def observe():
        yield submission

    monkeypatch.setattr(session._login_driver, "_observe_submission", observe)
    return session, method, controls


@pytest.mark.asyncio
@pytest.mark.parametrize("login_method", list(KorailLoginMethod))
@pytest.mark.parametrize("selected", [True, False])
async def test_fresh_form_preserves_inputs_and_submits_once(monkeypatch, login_method, selected):
    session, method, controls = prepare(
        monkeypatch, selected=selected, identity=[True, True], password=[True, True]
    )
    credential = KorailCredentialInput("fixture-id", "fixture-password", "v4", login_method)
    try:
        assert await session._submit_login_form(credential) is True
        assert method.click.await_count == (0 if selected else 1)
        controls[0].clear.assert_not_awaited()
        controls[1].clear.assert_not_awaited()
        controls[0].type_text.assert_awaited_once_with(credential.login_id, humanize=True)
        controls[1].type_text.assert_awaited_once_with(credential.password, humanize=True)
        controls[2].click.assert_awaited_once_with(humanize=True)
    finally:
        await session._login_driver.close_submission_observer()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("identity", "password", "stage"),
    [
        ([False], [True], "login_identity_clear"),
        ([True], [False], "login_password_clear"),
    ],
)
async def test_changed_or_mismatched_input_stops_before_credential_post(
    monkeypatch, identity, password, stage
):
    session, _, controls = prepare(monkeypatch, selected=True, identity=identity, password=password)
    with pytest.raises(BrowserSourceUnavailable) as error:
        await session._submit_login_form(
            KorailCredentialInput("fixture-id", "fixture-password", "v4")
        )
    assert error.value.stage == stage
    controls[2].click.assert_not_awaited()
    controls[0].clear.assert_not_awaited()
    controls[1].clear.assert_not_awaited()
    assert session._login_driver._submission is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("identity", "password", "failing_field"),
    [
        # The value attestation fails and the clear never verifies empty.
        ([True, False, False, False], [True], 0),
        # The field is cleared and re-typed, and the SECOND value still fails:
        # exactly one retype, then the pre-existing fail-closed rejection
        # (card t_f7be51dd). Calls: clear✓, value✗, probe, clear-verify✓, recheck✗.
        ([True, False, True, False, False], [True], 0),
        ([True, True], [True, False, False, False], 1),
    ],
)
async def test_mismatched_value_retypes_the_field_once_then_fails_closed(
    monkeypatch, identity, password, failing_field
):
    # Card t_f7be51dd: a wrong value behind the value gate gets one clear +
    # retype of that field only — never a resubmit, never a second retry.
    session, _, controls = prepare(monkeypatch, selected=True, identity=identity, password=password)
    with pytest.raises(BrowserSourceUnavailable) as error:
        await session._submit_login_form(
            KorailCredentialInput("fixture-id", "fixture-password", "v4")
        )
    assert error.value.stage == "login_input_mismatch"
    controls[2].click.assert_not_awaited()
    assert controls[failing_field].clear.await_count == 1
    healthy_field = 1 - failing_field
    assert controls[healthy_field].clear.await_count == 0
    assert session._login_driver._submission is None


@pytest.mark.asyncio
@pytest.mark.parametrize("raw", [None, {}, {"result": None}, {"result": {"value": "true"}}])
async def test_input_attestation_requires_boolean_true(monkeypatch, raw):
    session, _, controls = prepare(monkeypatch, selected=True, identity=[True], password=[True])
    controls[0].execute_script.side_effect = None
    controls[0].execute_script.return_value = raw
    with pytest.raises(BrowserSourceUnavailable):
        await session._submit_login_form(
            KorailCredentialInput("fixture-id", "fixture-password", "v4")
        )
    controls[2].click.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({}, True),
        ({"value": "unexpected"}, False),
        ({"connected": False}, False),
        ({"disabled": True}, False),
        ({"readonly": True}, False),
        ({"hidden": True}, False),
        ({"other_target": True}, False),
        ({"duplicate_input": True}, False),
        ({"duplicate_panel": True}, False),
    ],
)
async def test_live_input_script_rejects_changed_or_inactive_controls(changes, expected):
    from playwright._impl._driver import compute_driver_executable

    node, _ = compute_driver_executable()
    assert Path(node).is_file()
    harness = """
      const fs = require('node:fs'), vm = require('node:vm');
      const f = JSON.parse(fs.readFileSync(0, 'utf8'));
      const control = {value:f.value ?? '', isConnected:f.connected ?? true,
        disabled:f.disabled ?? false, readOnly:f.readonly ?? false,
        getBoundingClientRect:()=>({width:f.hidden ? 0 : 100,height:44})};
      const panel = {getBoundingClientRect:()=>({width:100,height:100}),
        querySelectorAll:()=>f.duplicate_input ? [control,control]
          : [f.other_target ? {...control} : control]};
      const context = {document:{querySelectorAll:()=>f.duplicate_panel ? [panel,panel] : [panel]},
        getComputedStyle:()=>({display:'block',visibility:'visible'})};
      const fn = vm.runInNewContext('(' + f.script + ')', context);
      process.stdout.write(JSON.stringify(fn.call(control, 'input', '')));
    """
    captured = []

    async def execute(script, **kwargs):
        # Both the attestation and the input-state probe now carry
        # [selector, expected] (card t_f7be51dd) — the assert below pins that
        # shared argument shape for BOTH scripts. Only the attestation result is
        # captured; the probe is Node-pinned in tests/test_korail_login_page_forensics.py.
        assert kwargs == {"arguments": [{"value": "input"}, {"value": ""}], "return_by_value": True}
        if "this.value === expected" not in script:
            return {"result": {"result": {"value": {"handleConnected": True}}}}
        completed = subprocess.run(
            [node, "-e", harness],
            input=json.dumps({"script": script, **changes}),
            text=True,
            capture_output=True,
            # 30s cap for node harness cold start under suite load (t_01fb7a75, cf. t_e60b0849).
            timeout=30,
            check=True,
        )
        value = json.loads(completed.stdout)
        captured.append(value)
        return {"result": {"result": {"value": value}}}

    session = _PydollSession("https://www.korail.com/ticket/login", 1000, True)
    control = SimpleNamespace(execute_script=execute)
    if expected:
        await session._login_driver._require_input_value(
            control, "input", "", "login_identity_clear"
        )
    else:
        with pytest.raises(BrowserSourceUnavailable):
            await session._login_driver._require_input_value(
                control, "input", "", "login_identity_clear"
            )
    assert captured == [expected]


@pytest.mark.asyncio
@pytest.mark.parametrize("purpose", list(LoginSubmissionPurpose))
async def test_shared_protection_during_form_preparation_stops_dispatch(monkeypatch, purpose):
    session, _, controls = prepare(
        monkeypatch, selected=True, identity=[True, True], password=[True, True]
    )
    hold = MemoryProviderCooldown(clock=lambda: 100.0, login_submission_min_interval_seconds=300)
    await hold.check()

    async def concurrent_query_restricted(*_args):
        await hold.protection_detected(60)

    monkeypatch.setattr(
        session._login_driver, "_reattest_input_before_click", concurrent_query_restricted
    )
    with (
        login_submission_pacing(hold, purpose),
        observe_login_submission() as observation,
        pytest.raises(ProviderCooldownDeferred) as deferred,
    ):
        await session._submit_login_form(
            KorailCredentialInput("fixture-id", "fixture-password", "v4")
        )
    assert deferred.value.reason == "provider_access_restricted"
    assert deferred.value.retry_after_seconds == 21_600
    assert hold.login_submission_remaining() == 0
    assert not observation.submission_dispatched
    assert not observation.background_submission_started
    controls[2].click.assert_not_awaited()
    assert session._login_driver._submission is None
    assert session._login_driver._submission_context is None


@pytest.mark.asyncio
@pytest.mark.parametrize("purpose", list(LoginSubmissionPurpose))
@pytest.mark.parametrize(
    ("reason", "seconds"),
    [("provider_access_restricted", 21_600), ("cooldown_store_unavailable", 60)],
)
async def test_hold_during_submission_record_stops_dispatch(monkeypatch, purpose, reason, seconds):
    session, _, controls = prepare(
        monkeypatch, selected=True, identity=[True, True], password=[True, True]
    )
    recording = asyncio.Event()
    release = asyncio.Event()
    operations = []
    admission = ["provider_unavailable", 0, 0]

    async def command(_eval, _script, _count, _key, operation, *_args):
        operations.append(operation)
        if operation == "record":
            recording.set()
            await release.wait()
            return 0
        if admission[0] == "cooldown_store_unavailable":
            raise ConnectionError("fixture unavailable")
        return admission.copy()

    redis = AsyncMock()
    redis.execute_command.side_effect = command
    hold = RedisProviderCooldown(redis, login_submission_min_interval_seconds=300)
    with login_submission_pacing(hold, purpose), observe_login_submission() as observation:
        async with asyncio.timeout(5):
            task = asyncio.create_task(
                session._submit_login_form(
                    KorailCredentialInput("fixture-id", "fixture-password", "v4")
                )
            )
            try:
                await recording.wait()
                # A second owner publishes a hold (or the shared store goes down)
                # while this process is still awaiting the pacing write.
                admission[:] = [reason, seconds, 0]
            finally:
                release.set()
            with pytest.raises(ProviderCooldownDeferred) as deferred:
                await task
    assert (deferred.value.reason, deferred.value.retry_after_seconds) == (reason, seconds)
    # Each admission read probes the login key and then the legacy shared
    # key, then the deferred re-read probes the login key alone: the second
    # check already saw the injected hold and does not fall back.
    assert operations == ["read", "read", "record", "read"]
    assert hold._fallback.login_submission_remaining() > 0
    assert not observation.submission_dispatched
    assert not observation.background_submission_started
    controls[2].click.assert_not_awaited()
    assert session._login_driver._submission is None
    assert session._login_driver._submission_context is None


class _RecordingPacer:
    def __init__(self, events: list[str]) -> None:
        self.events = events

    async def check(self) -> None:
        self.events.append("check")

    async def admit_login_submission(self) -> None:
        self.events.append("admit")

    async def record_login_submission(self) -> None:
        self.events.append("record")


@pytest.mark.asyncio
@pytest.mark.parametrize("purpose", list(LoginSubmissionPurpose))
async def test_every_official_submission_is_recorded_before_the_click(monkeypatch, purpose):
    events: list[str] = []
    session, _, controls = prepare(
        monkeypatch, selected=True, identity=[True, True], password=[True, True]
    )
    controls[2].click.side_effect = lambda **_kwargs: events.append("click")
    try:
        with login_submission_pacing(_RecordingPacer(events), purpose):
            assert await session._submit_login_form(
                KorailCredentialInput("fixture-id", "fixture-password", "v4")
            )
    finally:
        await session._login_driver.close_submission_observer()
    # The interval admission belongs to the caller before navigation, not to the form.
    assert events == ["check", "record", "check", "click"]


@pytest.mark.asyncio
async def test_form_stopped_before_the_post_records_no_submission(monkeypatch):
    events: list[str] = []
    session, _, controls = prepare(
        monkeypatch, selected=True, identity=[True, False], password=[True]
    )
    with (
        login_submission_pacing(_RecordingPacer(events), LoginSubmissionPurpose.BACKGROUND),
        pytest.raises(BrowserSourceUnavailable),
    ):
        await session._submit_login_form(
            KorailCredentialInput("fixture-id", "fixture-password", "v4")
        )
    controls[2].click.assert_not_awaited()
    assert events == []
