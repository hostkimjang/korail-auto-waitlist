"""End-to-end local trace of a dynamically loaded script and its result UI."""

from __future__ import annotations

import json
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Iterator
from urllib.parse import parse_qs, urlsplit

import pytest

from rail_waitlist.korail_sidecar.browser_contracts import (
    BrowserProtectionDetected,
    BrowserSourceUnavailable,
)
from rail_waitlist.korail_sidecar.playwright.client import PlaywrightKorailBrowserClient


@contextmanager
def serve_dynamic_page(result: str) -> Iterator[str]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            path = urlsplit(self.path).path
            if path == "/preload-only":
                body = (
                    '<!doctype html><html><head><meta charset="utf-8">'
                    '<link rel="preload" as="script" '
                    f'href="/dynamic.js?attempt=fixture-{result}"></head><body>'
                    '<div id="result"><span class="train-row">이전 열차 행</span></div>'
                    "</body></html>"
                ).encode()
                content_type = "text/html; charset=utf-8"
            elif path == "/":
                body = (
                    '<!doctype html><html><head><meta charset="utf-8"></head><body>'
                    f'<button id="run" data-attempt="fixture-{result}">조회</button>'
                    '<div id="result"><span class="train-row">이전 열차 행</span></div>'
                    '<script>document.getElementById("run").addEventListener("click", () => {'
                    'const button = document.getElementById("run");'
                    'const script = document.createElement("script");'
                    'script.src = "/dynamic.js?attempt=" + '
                    "encodeURIComponent(button.dataset.attempt);"
                    "document.head.appendChild(script);"
                    "});</script></body></html>"
                ).encode()
                content_type = "text/html; charset=utf-8"
            elif path == "/dynamic.js":
                body = (
                    "const attempt = new URL(document.currentScript.src)"
                    ".searchParams.get('attempt');"
                    "window.fixtureRuntime = {attempt, loaded: true};"
                    "fetch('/business?attempt=' + encodeURIComponent(attempt))"
                    ".then(response => response.json()).then(data => {"
                    "const result = document.getElementById('result');"
                    "const notice = document.createElement('div');"
                    "notice.textContent = data.kind === 'ok' ? '새 열차 1행' : "
                    "'CODE : ' + data.code;"
                    "result.appendChild(notice);"
                    "result.dataset.done = 'true';"
                    "});"
                ).encode()
                content_type = "application/javascript; charset=utf-8"
            elif path == "/business":
                code = {"denied_2000": "-2000", "denied_8003": "-8003"}.get(result)
                body = json.dumps(
                    {"kind": "denied", "code": code} if code else {"kind": "ok"}
                ).encode()
                content_type = "application/json; charset=utf-8"
            else:
                self.send_error(404)
                return

            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()
        assert not thread.is_alive()


@pytest.mark.asyncio
@pytest.mark.parametrize("result", ["ok", "denied_2000", "denied_8003"])
async def test_local_attempt_traces_script_response_and_dom(result: str) -> None:
    playwright = pytest.importorskip("playwright.async_api")
    with serve_dynamic_page(result) as base_url:
        async with playwright.async_playwright() as driver:
            browser = await driver.chromium.launch(headless=True)
            try:
                page = await browser.new_page()
                seen: list[tuple[str, str, int]] = []

                def record_response(response: object) -> None:
                    url = urlsplit(response.url)
                    if url.path in {"/dynamic.js", "/business"}:
                        attempt = parse_qs(url.query).get("attempt", [""])[0]
                        seen.append((url.path, attempt, response.status))

                page.on("response", record_response)
                await page.goto(base_url, wait_until="load")
                await page.locator("#run").click()
                await page.locator("#result[data-done='true']").wait_for(timeout=5_000)

                attempt_id = f"fixture-{result}"
                assert seen == [
                    ("/dynamic.js", attempt_id, 200),
                    ("/business", attempt_id, 200),
                ]
                assert await page.evaluate("window.fixtureRuntime") == {
                    "attempt": attempt_id,
                    "loaded": True,
                }
                assert await page.locator(".train-row").count() == 1

                client = PlaywrightKorailBrowserClient()
                if result == "denied_2000":
                    with pytest.raises(BrowserSourceUnavailable):
                        await client._assert_not_protected(page, [], "wait_result")
                elif result == "denied_8003":
                    with pytest.raises(BrowserProtectionDetected):
                        await client._assert_not_protected(page, [], "wait_result")
                else:
                    await client._assert_not_protected(page, [], "wait_result")
            finally:
                await browser.close()


@pytest.mark.asyncio
async def test_downloaded_script_is_not_execution_evidence() -> None:
    playwright = pytest.importorskip("playwright.async_api")
    with serve_dynamic_page("ok") as base_url:
        async with playwright.async_playwright() as driver:
            browser = await driver.chromium.launch(headless=True)
            try:
                page = await browser.new_page()
                seen: list[tuple[str, int]] = []

                def record_response(response: object) -> None:
                    path = urlsplit(response.url).path
                    if path in {"/dynamic.js", "/business"}:
                        seen.append((path, response.status))

                page.on("response", record_response)
                await page.goto(f"{base_url}/preload-only", wait_until="networkidle")

                assert seen == [("/dynamic.js", 200)]
                assert await page.evaluate("window.fixtureRuntime") is None
                assert await page.locator("#result[data-done='true']").count() == 0
                assert await page.locator(".train-row").count() == 1
            finally:
                await browser.close()
