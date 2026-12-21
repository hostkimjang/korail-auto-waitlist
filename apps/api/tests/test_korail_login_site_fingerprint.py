"""The existing install probe publishes only closed public asset hints."""

import json
import logging
from unittest.mock import AsyncMock

import pytest

from rail_waitlist.korail_sidecar.pydoll import dynpath_install_forensics as dynpath


def _envelope(value: object) -> dict[str, object]:
    return {"result": {"result": {"type": "object", "value": value}}}


@pytest.mark.parametrize(
    ("assets", "expected"),
    [
        (
            {"main": ["abcdef01", "aabbccdd", "abcdef01"], "agent": ["41p", "other"]},
            {"main_hash_prefixes": ["aabbccdd", "abcdef01"], "agent_hints": ["41p", "other"]},
        ),
        (
            {
                "main": ["feedface\n", "fixture-private", "AABBCCDD"],
                "agent": ["Y1BB", "fixture-private", "y1bb"],
                "truncated": True,
            },
            {"main_hash_prefixes": [], "agent_hints": ["y1bb"], "truncated": True},
        ),
        ({"main": [], "agent": []}, {"main_hash_prefixes": [], "agent_hints": []}),
        ({"main": "fixture-private", "agent": 1}, None),
    ],
)
async def test_install_capture_reuses_evaluate_for_site_fingerprint(
    assets: dict[str, object],
    expected: dict[str, object] | None,
    caplog: pytest.LogCaptureFixture,
) -> None:
    log = logging.getLogger(__name__)
    caplog.set_level(logging.INFO, logger=log.name)
    execute = AsyncMock(
        side_effect=[
            _envelope({"dpType": "object", "siteAssets": assets}),
            _envelope({"visible": True}),
        ]
    )

    payload = await dynpath.capture_dynpath_install_forensics(execute, event_logger=log)

    assert [c.args[0]["method"] for c in execute.await_args_list] == [
        "Runtime.evaluate",
        "Runtime.evaluate",
    ]
    assert payload["site_fingerprint"] == expected
    (line,) = [r.getMessage() for r in caplog.records if "dynapath install probe" in r.getMessage()]
    assert json.loads(line.partition("payload=")[2])["site_fingerprint"] == expected
    assert "fixture-private" not in line
    assert payload["install"] == {"dp_typeof": "object"}


async def test_probe_failure_is_not_an_empty_resource_sample() -> None:
    execute = AsyncMock(side_effect=[RuntimeError("fixture-private"), _envelope({"visible": True})])
    payload = await dynpath.capture_dynpath_install_forensics(
        execute,
        event_logger=logging.getLogger(__name__),
    )
    assert payload["site_fingerprint"] is None
    assert payload["capture_errors"] == ["install_probe_unreadable"]


@pytest.mark.parametrize("failed_envelope", ["error", "exceptionDetails"])
async def test_faulty_envelope_does_not_echo_asset_tokens(failed_envelope: str) -> None:
    inner: dict[str, object] = {
        "result": {
            "type": "object",
            "value": {"siteAssets": {"main": ["aabbccdd"], "agent": ["41p"]}},
        },
    }
    response: dict[str, object] = {"result": inner}
    (response if failed_envelope == "error" else inner)[failed_envelope] = {}
    execute = AsyncMock(side_effect=[response, _envelope({"visible": True})])
    payload = await dynpath.capture_dynpath_install_forensics(
        execute,
        event_logger=logging.getLogger(__name__),
    )
    assert payload["site_fingerprint"] is None


@pytest.mark.parametrize(
    "response",
    [
        # Review round 1 F2 variant A: the flattened shape the tolerant legacy
        # unwrap accepts via its ``outer.get("result", outer)`` fallback.
        {
            "result": {
                "value": {
                    "dpType": "object",
                    "siteAssets": {"main": ["aabbccdd"], "agent": ["41p"]},
                }
            }
        },
        # Review round 1 F2 variant B: a nested reply whose declared remote
        # type contradicts the returned by-value mapping.
        {
            "result": {
                "result": {
                    "type": "string",
                    "value": {
                        "dpType": "object",
                        "siteAssets": {"main": ["aabbccdd"], "agent": ["41p"]},
                    },
                }
            }
        },
        {
            "result": {
                "result": {
                    "value": {
                        "dpType": "object",
                        "siteAssets": {"main": ["aabbccdd"], "agent": ["41p"]},
                    }
                }
            }
        },
        {
            "result": {
                "result": {
                    "type": None,
                    "value": {
                        "dpType": "object",
                        "siteAssets": {"main": ["aabbccdd"], "agent": ["41p"]},
                    },
                }
            }
        },
    ],
    ids=["flattened-fallback", "contradicting-remote-type", "type-omitted", "type-null"],
)
async def test_variant_envelope_is_not_a_measured_fingerprint(
    response: dict[str, object],
    caplog: pytest.LogCaptureFixture,
) -> None:
    # A malformed envelope must fail closed to "not measured" (null), never a
    # non-null fingerprint built from a flattened shape or a contradicting
    # type. The legacy install parser keeps its own tolerant unwrap.
    log = logging.getLogger(__name__)
    caplog.set_level(logging.INFO, logger=log.name)
    execute = AsyncMock(side_effect=[response, _envelope({"visible": True})])
    payload = await dynpath.capture_dynpath_install_forensics(execute, event_logger=log)
    assert payload["site_fingerprint"] is None
    assert payload["install"] == {"dp_typeof": "object"}
    (line,) = [r.getMessage() for r in caplog.records if "dynapath install probe" in r.getMessage()]
    assert "aabbccdd" not in line
    assert "41p" not in line


async def test_strict_validation_still_measures_a_canonical_typed_reply(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Control for the strict envelope above: a well-formed typed by-value
    # reply is still measured, proving the harness observes attribution.
    log = logging.getLogger(__name__)
    caplog.set_level(logging.INFO, logger=log.name)
    response: dict[str, object] = {
        "result": {
            "result": {
                "type": "object",
                "value": {
                    "dpType": "object",
                    "siteAssets": {
                        "main": ["aabbccdd"],
                        "agent": ["41p"],
                        "truncated": False,
                    },
                },
            }
        }
    }
    execute = AsyncMock(side_effect=[response, _envelope({"visible": True})])
    payload = await dynpath.capture_dynpath_install_forensics(execute, event_logger=log)
    assert payload["site_fingerprint"] == {
        "main_hash_prefixes": ["aabbccdd"],
        "agent_hints": ["41p"],
    }


async def test_install_source_projects_only_public_hints_in_chromium() -> None:
    playwright = pytest.importorskip("playwright.async_api")
    async with playwright.async_playwright() as driver:
        browser = await driver.chromium.launch(headless=True)
        try:
            page = await browser.new_page()
            requests: list[str] = []

            document_url = "https://cdn.korail.com/fixture-document"

            async def fulfill(route: playwright.Route) -> None:
                if route.request.url == document_url:
                    await route.fulfill(
                        content_type="text/html",
                        body="""
                        <script src="/bundle/bundle.aabbccdd1234.js?q=fixture"></script>
                        <script src="/dyna/FixtureY1BB.js"></script>
                        <script src="/dyna/Fixture41P.js"></script>
                        <script src="/dyna/PrivateLoader.js"></script>
                        <script src="https://example.invalid/bundle/bundle.feedface.js"></script>
                        <script src="/other/bundle.feedface.js"></script>
                    """,
                    )
                elif route.request.resource_type == "script":
                    requests.append(route.request.url)
                    await route.fulfill(content_type="text/javascript", body="void 0;")
                else:
                    await route.abort()

            await page.route("**/*", fulfill)
            await page.goto(document_url)
            # The main asset now exists only in resource timing, not the DOM.
            await page.locator("script").first.evaluate("node => node.remove()")
            assert len(requests) == 6
            value = await page.evaluate(dynpath.DYNAPATH_INSTALL_PROBE_SOURCE)
            assert len(requests) == 6
            # Resource-timing entries surface in completion order, which the
            # concurrently fulfilled fixture leaves non-deterministic, so the
            # agent list order is not part of the probe contract; the parser
            # sorts hints downstream. Assert membership and multiplicity only.
            assets = value["siteAssets"]
            assert assets["truncated"] is False
            assert assets["main"] == ["aabbccdd"]
            assert sorted(assets["agent"]) == ["41p", "other", "y1bb"]
        finally:
            await browser.close()
