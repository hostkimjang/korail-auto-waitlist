"""Integration contract for passive submission evidence, with no browser or network."""

import logging
from unittest.mock import AsyncMock, Mock

import pytest
from test_korail_pydoll_login_submission_context import Tab, invoke

from rail_waitlist.korail_sidecar.pydoll import login_submission_context as context
from rail_waitlist.korail_sidecar.pydoll.login_submission_raw_capture import RawCaptureSummary

_MARKER = "KORAIL login submission emission evidence "
_PIN = "https://cdn.korail.com/bundle/bundle.fcfd32491c1f6e0b2541.js"


@pytest.mark.parametrize(
    ("sender", "source", "column", "wire", "handler", "callsite", "classified"),
    [
        (None, None, 0, 0, "unknown", 0, 0),
        (None, None, 0, 2, "unknown", 0, 0),
        (None, None, 0, None, "unknown", 0, 0),
        ("handleLogin", _PIN, 30620, 1, "observed_in_request_stack", 1, 1),
        ("handleLogin", _PIN, 30054, 1, "observed_in_request_stack", 1, 0),
        ("handleLogin", "https://example.invalid/private", 30620, None, "unknown", 0, 0),
        ("anonymous", _PIN, 30620, 1, "unknown", 1, 1),
    ],
)
async def test_submission_emission_separates_handler_from_request_observations(
    sender: str | None,
    source: str | None,
    column: int,
    wire: int | None,
    handler: str,
    callsite: int,
    classified: int,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tab = Tab()
    caplog.set_level(logging.INFO)
    capture = (
        None
        if wire is None
        else Mock(
            open=AsyncMock(return_value="armed"),
            close=AsyncMock(return_value=RawCaptureSummary("armed", requests=wire)),
        )
    )
    monkeypatch.setattr(context, "open_raw_capture", lambda _tab: capture)
    async with context.observe_login_submission(tab, 10) as owner:
        owner.arm()
        if source is not None:
            await invoke(
                tab.callbacks[1],
                {
                    "params": {
                        "requestId": "fixture-private-id",
                        "type": "XHR",
                        "request": {
                            "method": "POST",
                            "url": "https://www.korail.com/fixture-private",
                        },
                        "initiator": {
                            "type": "script",
                            "stack": {
                                "callFrames": [
                                    {
                                        "functionName": sender,
                                        "url": source,
                                        "lineNumber": 2,
                                        "columnNumber": column,
                                    }
                                ]
                            },
                        },
                    },
                },
            )
    (line,) = [r.getMessage() for r in caplog.records if r.getMessage().startswith(_MARKER)]
    assert f"handler={handler} " in line
    assert f"pinned_callsite_requests={callsite} " in line
    assert f"classified_submission_requests={classified} " in line
    assert f"capture_requests={wire if wire is not None else '-'}" in line
    assert "fixture-private" not in line
    assert tab.callbacks == {}


async def test_unarmed_observer_does_not_emit_submission_evidence(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    async with context.observe_login_submission(Tab(), 10):
        pass
    assert _MARKER not in caplog.text
