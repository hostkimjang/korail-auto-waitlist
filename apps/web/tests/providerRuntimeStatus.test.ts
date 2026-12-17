import { describe, expect, it } from "vitest";

import type { ProviderRuntimeStatus } from "../src/api/providerRuntime";
import {
  formatNextLoginAttempt,
  formatRuntimeLocalReuseWindow,
  formatRuntimeVerifiedAge,
  providerRuntimeStatusPresentation,
} from "../src/features/settings/providerRuntimeStatus";
// The reuse verdicts are single-owner in the neutral guard module now; these
// tests keep exercising them through the settings-facing scenario fixtures.
import {
  isRuntimeLocalReuseWindowOpen,
  isRuntimeReusableForCredential,
} from "../src/shared/lib/providerProtection";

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
      .toBe("재확인 필요");
    expect(providerRuntimeStatusPresentation({ ...readyRuntime, state: "auth_required" }, 1).label)
      .toBe("로그인 필요");
    expect(providerRuntimeStatusPresentation({ ...readyRuntime, state: "blocked" }, 1).label)
      .toBe("운영사 제한");
    expect(providerRuntimeStatusPresentation({ ...readyRuntime, state: "cold" }, 1).label)
      .toBe("시작 전");
    expect(providerRuntimeStatusPresentation({ ...readyRuntime, locallyReusable: false }, 1).label)
      .toBe("재확인 필요");
    expect(providerRuntimeStatusPresentation({
      ...readyRuntime, state: "stale", locallyReusable: false, localReuseRemainingSeconds: 0,
    }, 1).label).toBe("로그인 유지 시간 만료");
    expect(providerRuntimeStatusPresentation(readyRuntime, 2)).toEqual({
      label: "계정 변경 후 재확인",
      tone: "warning",
    });
    expect(providerRuntimeStatusPresentation(readyRuntime, null)).toEqual({
      label: "계정 연결 후 확인",
      tone: "warning",
    });
  });

  it("keeps the open local reuse window readable when only the verification verdict is stale", () => {
    // 12-01 incident: demand-gated keepalive lets the official-evidence age pass the
    // keepalive interval while the same adapter session stays READY and reusable. The
    // card must not claim the open reuse window as unusable in that state.
    const staleVerdict: ProviderRuntimeStatus = {
      ...readyRuntime,
      lastVerifiedAgeSeconds: 310,
      localReuseRemainingSeconds: 1400,
      prewarmOutcome: "not_checked",
    };
    expect(providerRuntimeStatusPresentation(staleVerdict, 1))
      .toEqual({ label: "세션 재확인 필요", tone: "warning" });
    expect(isRuntimeReusableForCredential(staleVerdict, 1)).toBe(false);
    expect(isRuntimeLocalReuseWindowOpen(staleVerdict, 1)).toBe(true);
    expect(formatRuntimeLocalReuseWindow(staleVerdict.localReuseRemainingSeconds, true))
      .toBe("서버 로그인 유지 시간: 약 23분 남음");
    expect(isRuntimeLocalReuseWindowOpen({ ...staleVerdict, protectionHalted: true }, 1))
      .toBe(false);
    expect(isRuntimeLocalReuseWindowOpen({ ...staleVerdict, credentialGeneration: "2" }, 1))
      .toBe(false);
    expect(isRuntimeLocalReuseWindowOpen(staleVerdict, null)).toBe(false);
  });

  it("rounds verification age and the local reuse window for people", () => {
    expect(formatRuntimeVerifiedAge(20)).toBe("방금");
    expect(formatRuntimeVerifiedAge(90)).toBe("2분 전");
    expect(formatRuntimeVerifiedAge(null)).toBe("확인 기록 없음");
    expect(formatRuntimeLocalReuseWindow(130, true)).toBe("서버 로그인 유지 시간: 약 2분 남음");
    expect(formatRuntimeLocalReuseWindow(0, true)).toBe("서버 로그인 유지 시간: 종료됨");
    expect(formatRuntimeLocalReuseWindow(0, false)).toBe("서버 로그인 유지 시간: 종료됨");
    expect(formatRuntimeLocalReuseWindow(null, false)).toBe("서버 로그인 유지 시간: 확인 불가");
    expect(formatRuntimeLocalReuseWindow(240, false)).toBe("서버 로그인 유지 시간: 확인 불가");
  });

  it("shows the wait separately without promising a login", () => {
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
    expect(formatNextLoginAttempt(null)).toBe("자동 로그인은 필요한 경우에만 시도합니다.");
    expect(formatNextLoginAttempt(30)).toBe("자동 로그인 대기: 30초 남음");
    expect(formatNextLoginAttempt(1500)).toBe("자동 로그인 대기: 약 25분 남음");
    expect(formatNextLoginAttempt(5400)).toBe("자동 로그인 대기: 약 1시간 30분 남음");
  });
});
