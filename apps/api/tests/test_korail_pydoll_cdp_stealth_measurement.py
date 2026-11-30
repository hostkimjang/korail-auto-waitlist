"""Measure which login-driver CDP work fires a page-side Error.prepareStackTrace trap.

Diagnostic harness for the CDP stealth card (t_58223c04): real isolated Chromium
in the API test container plus a loopback mock page only (no railway contact).
It records (a) every CDP method pydoll actually sends during the login-driver
connection sequence and (b) prepareStackTrace invocations the page itself did
not cause, attributed to the phase that was active when they happened.
"""

from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from rail_waitlist.korail_sidecar.pydoll.cdp_stealth import (
    STACK_TRACE_STEALTH_SOURCE as STEALTH_SOURCE,
)
from rail_waitlist.korail_sidecar.pydoll.chromium_lifecycle import (
    PydollChromiumLifecycle,
    configure_chromium_options,
)
from rail_waitlist.korail_sidecar.pydoll.login_submission_context import (
    observe_login_submission,
)

FIXTURE = Path(__file__).parent / "fixtures" / "dynapath_trap_mock.html"
NOISE_CADENCE_MS = 150
PHASE_SECONDS = 1.5


@contextmanager
def serve_trap_page() -> Iterator[str]:
    body = FIXTURE.read_bytes()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 - http.server naming
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:  # noqa: N802 - http.server naming
            length = int(self.headers.get("Content-Length", "0"))
            if length:
                self.rfile.read(length)
            payload = b'{"result":"ok"}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format: str, *args: object) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/"
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()


class CdpSendLog:
    """Records every CDP method pydoll sends, tagged with its connection scope."""

    def __init__(self) -> None:
        self.entries: list[dict[str, Any]] = []
        self._phase = "pre"

    def set_phase(self, phase: str) -> None:
        self._phase = phase

    def install(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from pydoll.connection.connection_handler import ConnectionHandler

        original = ConnectionHandler.execute_command
        log = self

        async def spy(self: Any, command: dict[str, Any], timeout: int = 60) -> Any:
            log.entries.append(
                {
                    "phase": log._phase,
                    "conn": id(self),
                    "method": command.get("method"),
                }
            )
            return await original(self, command, timeout=timeout)

        monkeypatch.setattr(ConnectionHandler, "execute_command", spy)

    def inventory(self) -> list[dict[str, Any]]:
        seen: dict[tuple[str, str], int] = {}
        for entry in self.entries:
            key = (str(entry["phase"]), str(entry["method"]))
            seen[key] = seen.get(key, 0) + 1
        return [
            {"phase": phase, "method": method, "count": count}
            for (phase, method), count in seen.items()
        ]


async def _counts(tab: Any) -> dict[str, int]:
    response = await tab.execute_script("return window.__dp.counts();", return_by_value=True)
    return dict(response["result"]["result"]["value"])


async def _set_phase(tab: Any, phase: str, send_log: CdpSendLog) -> None:
    send_log.set_phase(phase)
    await tab.execute_script(
        f"window.__dp.phase = {json.dumps(phase)}; return 1;",
        return_by_value=True,
    )


@asynccontextmanager
async def _raw_debugger(tab: Any, *, depth: int | None) -> AsyncIterator[None]:
    await tab._execute_command({"method": "Debugger.enable"})
    if depth is not None:
        await tab._execute_command(
            {"method": "Debugger.setAsyncCallStackDepth", "params": {"maxDepth": depth}}
        )
    try:
        yield
    finally:
        if depth is not None:
            await tab._execute_command(
                {"method": "Debugger.setAsyncCallStackDepth", "params": {"maxDepth": 0}}
            )
        await tab._execute_command({"method": "Debugger.disable"})


@pytest.mark.asyncio
async def test_cdp_login_phase_measurement(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pytest.importorskip("pydoll.browser")
    send_log = CdpSendLog()
    send_log.install(monkeypatch)

    # This harness measures the PRE-FIX connection: the production lifecycle now
    # installs the sanitizer on start(), so neutralize it here and re-install the
    # production script explicitly in phase I for the before/after comparison.
    import rail_waitlist.korail_sidecar.pydoll.chromium_lifecycle as lifecycle_module

    async def _no_stealth(tab: Any, *, event_logger: Any = None) -> None:
        return None

    monkeypatch.setattr(lifecycle_module, "install_stack_trace_stealth", _no_stealth)

    report: dict[str, Any] = {"phases": {}}

    def record(name: str, before: dict[str, int], after: dict[str, int]) -> None:
        report["phases"][name] = {
            key: after[key] - before[key] for key in ("self", "console", "async", "eval", "other")
        }

    with serve_trap_page() as base_url:
        responses: list[dict[str, Any]] = []
        lifecycle = PydollChromiumLifecycle(
            headless=True,
            on_response=lambda event: responses.append(event),
            attach_network_listener=False,
            options_configurer=lambda options, *, headless: configure_chromium_options(
                options,
                headless=headless,
                allow_dedicated_profile=False,
            ),
            owns_dedicated_profile=False,
        )
        tab = await lifecycle.start()
        try:
            send_log.set_phase("navigate")
            await tab.go_to(base_url, timeout=20)

            send_log.set_phase("noise-start")
            await tab.execute_script(
                f"return window.__dp.startNoise({NOISE_CADENCE_MS}, 400);",
                return_by_value=True,
            )

            # Phase A: session attached, navigation finished, no domain enabled.
            await _set_phase(tab, "phase-a-attach-only", send_log)
            a0 = await _counts(tab)
            await asyncio.sleep(PHASE_SECONDS)
            a1 = await _counts(tab)
            record("a_attach_only", a0, a1)

            # Phase B: production start-time Network listener (Network.enable).
            await _set_phase(tab, "phase-b-network-enable", send_log)
            await lifecycle.attach_network_listener(tab)
            b0 = await _counts(tab)
            await asyncio.sleep(PHASE_SECONDS)
            b1 = await _counts(tab)
            record("b_network_enable", b0, b1)

            # Phase C: login-driver style Runtime.evaluate polling, including a
            # script that throws so the evaluate response carries an exception.
            await _set_phase(tab, "phase-c-evaluate-poll", send_log)
            c0 = await _counts(tab)
            for index in range(6):
                await tab.execute_script(
                    "return document.body.innerText.slice(0, 40);",
                    return_by_value=True,
                )
                if index % 2:
                    await tab.execute_script(
                        f"throw new Error('dp-eval-thrown-{index}');",
                        return_by_value=True,
                    )
            await asyncio.sleep(PHASE_SECONDS)
            c1 = await _counts(tab)
            record("c_evaluate_poll", c0, c1)

            # Phase D: bare Debugger.enable (the observer's first command).
            await _set_phase(tab, "phase-d-debugger-enable", send_log)
            d0 = await _counts(tab)
            async with _raw_debugger(tab, depth=None):
                await asyncio.sleep(PHASE_SECONDS)
                d1 = await _counts(tab)
            record("d_debugger_enable", d0, d1)

            # Phase E: Debugger.enable + setAsyncCallStackDepth(16) together.
            await _set_phase(tab, "phase-e-debugger-async", send_log)
            e0 = await _counts(tab)
            async with _raw_debugger(tab, depth=16):
                await asyncio.sleep(PHASE_SECONDS)
                await tab.execute_script("return window.__dp.submitXhr();", await_promise=True)
                await asyncio.sleep(0.5)
                e1 = await _counts(tab)
            record("e_debugger_async_depth", e0, e1)

            # Phase F: everything disabled again (sticky-state check).
            await _set_phase(tab, "phase-f-after-disable", send_log)
            f0 = await _counts(tab)
            await asyncio.sleep(PHASE_SECONDS)
            f1 = await _counts(tab)
            record("f_after_disable", f0, f1)

            # Phase G: the production observer wrapper around a real submission.
            await _set_phase(tab, "phase-g-production-observe", send_log)
            g0 = await _counts(tab)
            async with observe_login_submission(tab, 20):
                await tab.execute_script("return window.__dp.submitXhr();", await_promise=True)
                await asyncio.sleep(1.0)
            g1 = await _counts(tab)
            record("g_production_observe", g0, g1)

            await tab.execute_script("return window.__dp.stopNoise();", return_by_value=True)
            cycles = await tab.execute_script("return window.__dp.cycles;", return_by_value=True)
            report["cycles"] = cycles["result"]["result"]["value"]

            # Phase H: page-owned function serializing INSIDE an evaluate window
            # (what happens when driver clicks/submits and page handlers run sync).
            send_log.set_phase("phase-h-inside-probe")
            h_before = await tab.execute_script(
                "return window.__dp.calls.length;",
                return_by_value=True,
            )
            inside = await tab.execute_script(
                "window.__dp.scriptSerial('dp-inside-1');"
                " return JSON.stringify(window.__dp.calls[window.__dp.calls.length - 1]);",
                return_by_value=True,
            )
            report["inside_call_frames"] = json.loads(inside["result"]["result"]["value"])
            h_after = await tab.execute_script(
                "return window.__dp.calls.length;",
                return_by_value=True,
            )
            report["h_inside_delta"] = (
                h_after["result"]["result"]["value"] - h_before["result"]["result"]["value"]
            )

            # Phase I: Document-start stealth (addScriptToEvaluateOnNewDocument) +
            # the same evaluate pattern again; measure sanitized frames.
            send_log.set_phase("phase-i-stealth")
            add = await tab._execute_command(
                {
                    "method": "Page.addScriptToEvaluateOnNewDocument",
                    "params": {"source": STEALTH_SOURCE},
                }
            )
            report["stealth_identifier"] = add.get("result", {}).get("identifier")
            await tab.go_to(base_url, timeout=20)
            await tab.execute_script(
                "window.__dp.scriptSerial('dp-inside-2');"
                " return JSON.stringify(window.__dp.calls[window.__dp.calls.length - 1]);",
                return_by_value=True,
            )
            inside2 = await tab.execute_script(
                "return JSON.stringify(window.__dp.calls[window.__dp.calls.length - 1]);",
                return_by_value=True,
            )
            report["inside_stealthed_frames"] = json.loads(inside2["result"]["result"]["value"])
            eval2 = await tab.execute_script(
                "return JSON.stringify(window.__dp.calls.filter(function (c) {"
                " return c.msg.indexOf('dp-eval-') === 0; }));",
                return_by_value=True,
            )
            report["eval_calls_after_stealth"] = json.loads(eval2["result"]["result"]["value"])
            await tab.execute_script(
                "throw new Error('dp-eval-post-stealth');",
                return_by_value=True,
            )
            eval3 = await tab.execute_script(
                "return JSON.stringify(window.__dp.calls.filter(function (c) {"
                " return c.msg.indexOf('dp-eval-') === 0; }).map(function (c) {"
                " return { msg: c.msg,"
                " files: c.frames.map(function (f) { return f.file; }) }; }));",
                return_by_value=True,
            )
            report["eval_frames_after_stealth"] = json.loads(eval3["result"]["result"]["value"])
            trap_state = await tab.execute_script(
                "return JSON.stringify({ wrapped: !!Error.prepareStackTrace"
                " && !!Error.prepareStackTrace.__railwaitWrapped,"
                " descriptorKind: Object.getOwnPropertyDescriptor(Error,"
                " 'prepareStackTrace').get ? 'accessor' : 'value' });",
                return_by_value=True,
            )
            report["trap_state_after_stealth"] = json.loads(trap_state["result"]["result"]["value"])
            report["total"] = await _counts(tab)
            first_async = await tab.execute_script(
                "return JSON.stringify(window.__dp.firstOf('dp-async-'));",
                return_by_value=True,
            )
            report["first_async_call"] = json.loads(first_async["result"]["result"]["value"])
            first_console = await tab.execute_script(
                "return JSON.stringify(window.__dp.firstOf('dp-console-'));",
                return_by_value=True,
            )
            report["first_console_call"] = json.loads(first_console["result"]["result"]["value"])
            first_eval = await tab.execute_script(
                "return JSON.stringify(window.__dp.firstOf('dp-eval-'));",
                return_by_value=True,
            )
            report["first_eval_call"] = json.loads(first_eval["result"]["result"]["value"])
        finally:
            await lifecycle.close(raise_on_failure=False)

    report["cdp_inventory"] = send_log.inventory()
    print("MEASURE_REPORT " + json.dumps(report, ensure_ascii=False))

    # Positive control: the trap itself works (self-probes serialized at least once).
    assert any(entry["self"] > 0 for entry in report["phases"].values())
    # CDP fingerprint without stealth: a page-script serializer called through
    # Runtime.evaluate shows its own real URL but CDP frames with an empty URL.
    before_files = [f["file"] for f in report["inside_call_frames"]["frames"]]
    assert before_files[0].startswith("http://127.0.0.1:"), before_files
    assert "" in before_files[1:], before_files
    # After the Document-start stealth the same probe sees only real URLs.
    after_files = [f["file"] for f in report["inside_stealthed_frames"]["frames"]]
    assert after_files and all(f.startswith("http://127.0.0.1:") for f in after_files), after_files
    assert report["trap_state_after_stealth"] == {"wrapped": True, "descriptorKind": "accessor"}
    assert report["eval_frames_after_stealth"], report["eval_frames_after_stealth"]
    for entry in report["eval_frames_after_stealth"]:
        assert entry["files"] == [], entry
