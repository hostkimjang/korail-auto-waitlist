"""Generic browser telemetry on an isolated, empty Chromium page only."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from unittest.mock import AsyncMock

import pytest

logger = logging.getLogger(__name__)


_MEASURE_BLANK_PAGE = """
async () => {
  const started = performance.now();
  let count = 0, previous = null, sum = 0, maximum = 0, frame;
  const tick = () => {
    const elapsed = performance.now() - started;
    if (elapsed >= 2000) return;
    count += 1;
    if (previous !== null) {
      const gap = elapsed - previous;
      sum += gap;
      maximum = Math.max(maximum, gap);
    }
    previous = elapsed;
    frame = requestAnimationFrame(tick);
  };
  const hasFocus = Number(document.hasFocus());
  const visible = Number(document.visibilityState === 'visible');
  if (visible) frame = requestAnimationFrame(tick);
  const frameWindow = new Promise(resolve => setTimeout(() => {
    if (frame !== undefined) cancelAnimationFrame(frame);
    resolve();
  }, 2000));
  const timerDeltas = (async () => {
    const deltas = [];
    for (let i = 0; i < 4; i += 1) {
      const before = performance.now();
      await new Promise(resolve => setTimeout(resolve, 500));
      deltas.push(performance.now() - before);
    }
    return deltas;
  })();
  const [, deltas] = await Promise.all([frameWindow, timerDeltas]);
  return {
    has_focus: hasFocus,
    visible,
    raf_count: visible ? count : null,
    raf_mean_ms: count > 1 ? sum / (count - 1) : null,
    raf_max_ms: count > 1 ? maximum : null,
    timer_deltas_ms: deltas,
  };
}
"""


async def _sample(evaluate: Callable[[str], Awaitable[object]]) -> dict[str, object] | None:
    try:
        async with asyncio.timeout(10):
            value = await evaluate(_MEASURE_BLANK_PAGE)
    except Exception:  # noqa: BLE001 -- unavailable diagnostics have no result.
        return None
    return value if isinstance(value, dict) else None


async def test_browser_environment_on_blank_page() -> None:
    playwright = pytest.importorskip("playwright.async_api")
    async with playwright.async_playwright() as driver:
        browser = await driver.chromium.launch(headless=True)
        try:
            page = await browser.new_page()
            await page.route("**/*", lambda route: route.abort())
            assert page.url == "about:blank"
            sample = await _sample(page.evaluate)
        finally:
            await browser.close()

    assert sample is not None
    assert set(sample) == {
        "has_focus",
        "visible",
        "raf_count",
        "raf_mean_ms",
        "raf_max_ms",
        "timer_deltas_ms",
    }
    assert type(sample["has_focus"]) is int and sample["has_focus"] in (0, 1)
    assert sample["visible"] == 1
    frames = sample["raf_count"]
    assert type(frames) is int and frames >= 2
    mean, maximum = sample["raf_mean_ms"], sample["raf_max_ms"]
    assert isinstance(mean, (int, float)) and isinstance(maximum, (int, float))
    assert 0 < mean <= maximum <= 2000
    deltas = sample["timer_deltas_ms"]
    assert isinstance(deltas, list) and len(deltas) == 4
    assert all(type(delta) in (int, float) and delta >= 500 for delta in deltas)
    logger.info("Blank-page Chromium timing: %s", sample)


@pytest.mark.parametrize("error", [TimeoutError, RuntimeError])
async def test_browser_environment_returns_null_when_unavailable(
    error: type[Exception],
) -> None:
    assert await _sample(AsyncMock(side_effect=error("fixture error"))) is None
