import { describe, expect, it } from "vitest";

import type { ProviderRuntimeStatus } from "../src/api/providerRuntime";
import {
  formatNextLoginAttempt,
  formatRuntimeLocalReuseWindow,
  formatRuntimeVerifiedAge,
  providerRuntimeStatusPresentation,
} from "../src/features/settings/providerRuntimeStatus";

const readyRuntime: ProviderRuntimeStatus = {
  provider: "KORAIL",
  state: "ready",
  credentialGeneration: "1",
  createdAgeSeconds: 120,
  lastVerifiedAgeSeconds: 90,
  lastUsedAgeSeconds: 30,
  localReuseRemainingSeconds: 130,
  locallyReusable: true,
  prewarmOutcome: "authenticated",
  protectionHalted: false,
  nextLoginAttemptSeconds: null,
};

describe("provider runtime status presentation", () => {
  it("uses explicit, readable labels for every runtime state", () => {
    expect(providerRuntimeStatusPresentation(readyRuntime, 1)).toMatchObject({
      label: "재사용 가능",
      tone: "ready",
    });
    expect(providerRuntimeStatusPresentation({ ...readyRuntime, prewarmOutcome: "not_checked" }, 1))
      .toEqual({ label: "세션 재확인 필요", tone: "warning" });
    expect(providerRuntimeStatusPresentation({
      ...readyRuntime, prewarmOutcome: "not_checked", protectionHalted: true,
    }, 1)).toEqual({ label: "운영사 보호 대기", tone: "blocked" });
    expect(providerRuntimeStatusPresentation({ ...readyRuntime, state: "authenticating" }, 1).label)
      .toBe("로그인 준비 중");
    expect(providerRuntimeStatusPresentation({ ...readyRuntime, state: "stale" }, 1).label)
      .toBe("재검증 예정");
    expect(providerRuntimeStatusPresentation({ ...readyRuntime, state: "auth_required" }, 1).label)
      .toBe("로그인 필요");
    expect(providerRuntimeStatusPresentation({ ...readyRuntime, state: "blocked" }, 1).label)
      .toBe("운영사 제한");
    expect(providerRuntimeStatusPresentation({ ...readyRuntime, state: "cold" }, 1).label)
      .toBe("시작 전");
    expect(providerRuntimeStatusPresentation({ ...readyRuntime, locallyReusable: false }, 1).label)
      .toBe("재검증 예정");
    expect(providerRuntimeStatusPresentation(readyRuntime, 2)).toEqual({
      label: "계정 변경 후 재확인",
      tone: "warning",
    });
    expect(providerRuntimeStatusPresentation(readyRuntime, null)).toEqual({
      label: "계정 연결 후 확인",
      tone: "warning",
    });
  });

  it("rounds verification age and the local reuse window for people", () => {
    expect(formatRuntimeVerifiedAge(20)).toBe("방금");
    expect(formatRuntimeVerifiedAge(90)).toBe("2분 전");
    expect(formatRuntimeVerifiedAge(null)).toBe("확인 기록 없음");
    expect(formatRuntimeLocalReuseWindow(130, true)).toBe("약 2분 남음");
    expect(formatRuntimeLocalReuseWindow(0, true)).toBe("종료됨");
    expect(formatRuntimeLocalReuseWindow(240, false)).toBe("사용 불가");
  });

  it("names a protection hold instead of a cold session and says when the next login comes", () => {
    const held: ProviderRuntimeStatus = {
      ...readyRuntime,
      state: "cold",
      locallyReusable: false,
      protectionHalted: true,
      nextLoginAttemptSeconds: 1500,
    };
    expect(providerRuntimeStatusPresentation(held, 1)).toEqual({ label: "운영사 보호 대기", tone: "blocked" });
    // Local reuse cannot override a protection fence the manager has not cleared.
    expect(providerRuntimeStatusPresentation({ ...readyRuntime, protectionHalted: true }, 1))
      .toEqual({ label: "운영사 보호 대기", tone: "blocked" });
    expect(formatNextLoginAttempt(null)).toBe("다음 로그인 시도 시각을 정하는 중입니다.");
    expect(formatNextLoginAttempt(30)).toBe("1분 안에 다시 로그인을 시도합니다.");
    expect(formatNextLoginAttempt(1500)).toBe("약 25분 뒤 다시 로그인을 시도합니다.");
    expect(formatNextLoginAttempt(5400)).toBe("약 2시간 뒤 다시 로그인을 시도합니다.");
  });
});
