"""코레일 경로 머리글 형식 계약 — 조회·예약 파서가 구/신 페이지 형식을 함께 수용한다.

코레일이 2026-12부터 목록 머리글의 시각을 각 역에 첨부하는 형식("대전(18:06) → 서울(19:13)")으로
바꾸면서, 기존 "대전 → 서울(18:06 ~ 19:13)" 형식은 read_result를 전부 source_unavailable로
실패시켰다(2026-12-08 조사, t_47183e11). pydoll 페이지 계약(page_contracts.KORAIL_ROUTE_HEADING)과
playwright 리더(result_reader.ROUTE_HEADING)의 두 사본이 동일하게 파싱하고,
알 수 없는 형식은 계속 실패해야 한다는 계약을 여기서 고정한다.
"""

from __future__ import annotations

import re

import pytest

from rail_waitlist.korail_sidecar.playwright.result_reader import (
    ROUTE_HEADING as PLAYWRIGHT_ROUTE_HEADING,
)
from rail_waitlist.korail_sidecar.pydoll.page_contracts import KORAIL_ROUTE_HEADING

# 2026-12-08 실패 시점 페이지에서 CDP로 캡처한 원문 — 신 형식의 근거 데이터.
PRODUCTION_NEW_FORMAT = "대전(18:06) → 서울(19:13) 소요시간: 1시간 7분"
LEGACY_FORMAT = "대전 → 서울(18:06 ~ 19:13) 소요시간: 1시간 7분"

PATTERNS = (KORAIL_ROUTE_HEADING, PLAYWRIGHT_ROUTE_HEADING)


def _normalized_times(match: re.Match[str]) -> tuple[str, str, str, str]:
    # 소비자의 정규화와 동일한 규칙: 구 형식은 도착역 뒤 한 쌍, 신 형식은 역별 첨부를 읽는다.
    origin = match.group("origin")
    destination = match.group("destination")
    departure = match.group("origin_time") or match.group("first_time")
    arrival = match.group("second_time") or match.group("first_time")
    return origin, destination, departure, arrival


@pytest.mark.parametrize("pattern", PATTERNS, ids=["pydoll", "playwright"])
@pytest.mark.parametrize(
    ("route_text", "expected"),
    [
        (PRODUCTION_NEW_FORMAT, ("대전", "서울", "18:06", "19:13")),
        ("대전(18:06) → 서울(19:13)", ("대전", "서울", "18:06", "19:13")),
        (LEGACY_FORMAT, ("대전", "서울", "18:06", "19:13")),
        ("대전 → 서울(18:06 ~ 19:13)", ("대전", "서울", "18:06", "19:13")),
        ("대전 → 서울 (18:06 ~ 19:13) 소요시간: 1시간 7분", ("대전", "서울", "18:06", "19:13")),
    ],
)
def test_route_heading_parses_legacy_and_per_station_formats(
    pattern: re.Pattern[str],
    route_text: str,
    expected: tuple[str, str, str, str],
) -> None:
    match = pattern.fullmatch(" ".join(route_text.split()))

    assert match is not None
    assert _normalized_times(match) == expected


@pytest.mark.parametrize("pattern", PATTERNS, ids=["pydoll", "playwright"])
@pytest.mark.parametrize(
    "route_text",
    ["대전 서울", "대전 → 서울", "대전(18:06) → 서울", "대전(18시) → 서울(19시)", ""],
)
def test_route_heading_rejects_unknown_formats(pattern: re.Pattern[str], route_text: str) -> None:
    assert pattern.fullmatch(" ".join(route_text.split())) is None


def test_both_readers_share_one_heading_pattern() -> None:
    # 두 사본이 갈라지지 않는다 — 형식을 바꿀 때는 두 패턴과 이 계약을 함께 갱신한다.
    assert KORAIL_ROUTE_HEADING.pattern == PLAYWRIGHT_ROUTE_HEADING.pattern
