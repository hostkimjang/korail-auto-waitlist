"""Contract tests for the manual research-mode screenshot probe (2026-11-30)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

import rail_waitlist.korail_page_screenshot_probe as probe_module


class FakeLifecycle:
    instances: list["FakeLifecycle"] = []

    def __init__(self, **kwargs: Any) -> None:
        self.kwargs = kwargs
        self.closed = False
        self.start_error: Exception | None = None
        self.tab: FakeTab | None = None
        FakeLifecycle.instances.append(self)

    async def start(self) -> Any:
        if self.start_error is not None:
            raise self.start_error
        self.tab = FakeTab()
        return self.tab

    async def close(self, *, raise_on_failure: bool = True) -> None:
        self.closed = True


class FakeTab:
    def __init__(self) -> None:
        self.visited: list[tuple[str, int]] = []

    async def go_to(self, url: str, timeout: int) -> None:
        self.visited.append((url, timeout))

    async def take_screenshot(self, *, path: str, beyond_viewport: bool) -> None:
        Path(path).write_bytes(b"probe-png")


@pytest.fixture()
def fake_lifecycle(monkeypatch: pytest.MonkeyPatch) -> type[FakeLifecycle]:
    FakeLifecycle.instances = []
    monkeypatch.setattr(probe_module, "PydollChromiumLifecycle", FakeLifecycle)
    return FakeLifecycle


def test_probe_closes_browser_and_writes_png_without_login(
    fake_lifecycle: type[FakeLifecycle],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    output = tmp_path / "probe.png"
    assert probe_module.main(["--output", str(output)]) == 0
    assert output.read_bytes() == b"probe-png"
    lifecycle = fake_lifecycle.instances[0]
    assert lifecycle.tab is not None
    assert lifecycle.tab.visited == [(probe_module.DEFAULT_URL, 30)]
    assert lifecycle.closed
    assert "screenshot written" in capsys.readouterr().out
    # The probe must never attach the network listener or hold the dedicated profile.
    assert lifecycle.kwargs["attach_network_listener"] is False
    assert lifecycle.kwargs["owns_dedicated_profile"] is False
    assert lifecycle.kwargs["on_response"] is None


def test_probe_reports_failure_exit_code_without_traceback_crash(
    fake_lifecycle: type[FakeLifecycle],
    tmp_path: Path,
) -> None:
    def failing_lifecycle(**kwargs: Any) -> FakeLifecycle:
        lifecycle = FakeLifecycle(**kwargs)
        lifecycle.start_error = RuntimeError("fixture-launch-failure")
        return lifecycle

    probe_module.PydollChromiumLifecycle = failing_lifecycle  # type: ignore[misc,assignment]
    try:
        assert probe_module.main(["--output", str(tmp_path / "probe.png")]) == 1
    finally:
        probe_module.PydollChromiumLifecycle = fake_lifecycle  # type: ignore[misc,assignment]


@pytest.mark.parametrize(
    "argv",
    [
        ["--url", "http://example.com", "--output", "/tmp/probe.png"],
        ["--url", "javascript:alert(1)", "--output", "/tmp/probe.png"],
        ["--url", "https://ok.example", "--output", "/tmp/probe.jpg"],
        ["--output", "/tmp/probe.png", "--timeout-seconds", "999"],
    ],
)
def test_probe_arguments_fail_closed(argv: list[str], tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        probe_module.main(argv)
