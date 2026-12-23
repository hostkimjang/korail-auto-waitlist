"""조회 단계 보호 백오프 램프 순수 정책 단위 테스트 (카드 t_935016a2).

에피소드 포렌식(2026-12-22/23): 코레일이 조회를 HTTP 200 + macro_err1로 거부하는
동안 어댑터의 고정 60초 쿨다운 재시도가 시간당 약 56건으로 제한 창을 유지했다.
람프는 연속 거부 수에 비례해 대기 시간을 넓히고(상한 10배), 성공 관측 시 소유자
가 카운터를 리셋해 다음 거부는 다시 base부터 시작한다. 이 파일은 계산 계약만
고정하고, 소유자(코디네이터·쿼리 런타임)와의 배선은 행위 테스트가 담당한다.
"""

from __future__ import annotations

import pytest

from rail_waitlist.korail_sidecar.protection_backoff import (
    PROTECTION_BACKOFF_MULTIPLIERS,
    protection_backoff_seconds,
)


def test_ladder_shape_matches_the_card_example() -> None:
    # 카드 예시: 60초 → 2분 → 5분 → 10분(상한). 배수는 기본값 60초와 곱해진다.
    assert PROTECTION_BACKOFF_MULTIPLIERS == (1, 2, 5, 10)
    assert [protection_backoff_seconds(60, rejection) for rejection in range(1, 5)] == [
        60,
        120,
        300,
        600,
    ]


def test_hold_stays_at_the_cap_after_the_ladder_ends() -> None:
    # 상한 도달 동작: 배수를 모두 타도 대기 시간은 base×10에서 고정된다.
    assert protection_backoff_seconds(60, 5) == 600
    assert protection_backoff_seconds(60, 100) == 600


def test_ladder_scales_with_a_configured_base() -> None:
    # 사이드카 환경변수로 base를 바꾸면 사다리도 비례한다(최대 대기 = base×10).
    assert [protection_backoff_seconds(300, rejection) for rejection in range(1, 6)] == [
        300,
        600,
        1500,
        3000,
        3000,
    ]


@pytest.mark.parametrize("rejections", [0, -1, -100])
def test_missing_or_invalid_counter_falls_back_to_base(rejections: int) -> None:
    # 카운터 미기록(0)·비정상 값은 방어적으로 base — 첫 거부 행동은 기존과 동일하다.
    assert protection_backoff_seconds(60, rejections) == 60
