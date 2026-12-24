"""조회 단계 보호(거부) 쿨다운 백오프 램프 정책 — 카드 t_935016a2.

2026-12-22/23 조회 제한 에피소드 포렌식: 코레일이 조회에 HTTP 200 +
``{"errCode":"macro_err1"}``(외인 비즈니스 오류 코드)로 응답하는 동안 어댑터는
고정 60초 쿨다운으로 재시도해 시간당 약 56건이 제한 창을 계속 유지했다. 이는
POLICY_AND_SAFETY가 금지하는 '과잉 반복·거부 후 강제 재시도' 패턴이다. 연속
거부 관측 수에 비례해 쿨다운을 점진적으로 확장해 제한 창을 스스로 좁힌다.

- 사다리는 ``base × (1, 2, 5, 10)``: 기본값 60초면 60 → 120 → 300 → 600초(상한).
- 리셋은 소유자가 맡는다: 어댑터 코디네이터와 API 쿼리 런타임은 성공 관측에서
  연속 거부 카운터를 0으로 되돌려 다음 거부를 base부터 다시 시작한다. 관측
  루프의 빠른 복구 경로를 보존한다 — 성공 뒤 첫 거부는 기존과 동일하게 60초급이다.
- API 쿼리 런타임의 카운터는 영속 스토어에 둔다(t_a7df7e15): 워커는 셀러리 스윕마다
  새 런타임을 만들어 프로세스 메모리 카운터면 매 스윕이 base로 리셋된다. 영속 키는
  거부마다 갱신되는 TTL 창(protection_streak_ttl_seconds)을 갖는다.
- 이 모듈은 순수 정책이다. 카운터·저장소·로그는 호출자(소유자)가 갖고, 여기서는
  연속 거부 횟수를 받아 대기 초수만 계산한다.
"""

from __future__ import annotations

#: 연속 거부 1..N회째에 적용할 배수. 마지막 값이 상한(기본 60초면 600초에서 고정).
PROTECTION_BACKOFF_MULTIPLIERS: tuple[int, ...] = (1, 2, 5, 10)


def protection_backoff_seconds(base_seconds: int, consecutive_rejections: int) -> int:
    """연속 거부 관측 수에 대응하는 보호 쿨다운 초수를 반환한다.

    1회째(및 카운터 미기록)는 base 그대로, 2회째부터 배수를 타고, 배수 끝에서
    상한에 고정된다. 0·음수 카운터는 방어적으로 base를 돌려준다.
    """
    if consecutive_rejections <= 1:
        return base_seconds
    index = min(consecutive_rejections, len(PROTECTION_BACKOFF_MULTIPLIERS)) - 1
    return base_seconds * PROTECTION_BACKOFF_MULTIPLIERS[index]


#: 영속 카운터 키의 수명 배수 — 상한 홀드(기본 600초)의 2배로 잡아 정상 에피소드
#: 중 카운터가 중간에 만료되지 않는다.
PROTECTION_STREAK_TTL_MULTIPLIER = 2


def protection_streak_ttl_seconds(base_seconds: int) -> int:
    """연속 거부 카운터 영속 키의 TTL(초) — 거부마다 갱신되는 슬라이딩 창.

    마지막 거부 후 이 창을 넘게 조용하면 에피소드가 끝난 것으로 보고, 다음
    거부는 베이스 램프부터 다시 시작한다(성공 리셋과 함께 빠른 복구 경로 보존).
    """
    return base_seconds * PROTECTION_BACKOFF_MULTIPLIERS[-1] * PROTECTION_STREAK_TTL_MULTIPLIER
