import { waitDuration } from "./providerLoginWait";
import type { ProviderRuntimeStatus } from "../../api/providerRuntime";

// The reusable/reuse-window verdicts are single-owner in `shared/lib/providerProtection`
// so the settings panel and the new-wait gates can never drift apart again.

export type ProviderRuntimeStatusLoadState =
  | "idle"
  | "loading"
  | "ready"
  | "unavailable";

export interface ProviderRuntimeStatusPresentation {
  label: string;
  tone: "ready" | "pending" | "warning" | "blocked";
}

export const runtimeLoadPresentation: Record<ProviderRuntimeStatusLoadState, ProviderRuntimeStatusPresentation> = {
  idle: { label: "상태 확인 전", tone: "pending" },
  loading: { label: "상태 확인 중", tone: "pending" },
  ready: { label: "상태 정보 없음", tone: "warning" },
  unavailable: { label: "상태 확인 실패", tone: "warning" },
};

export function providerRuntimeStatusPresentation(
  status: ProviderRuntimeStatus,
  currentCredentialVersion: number | null,
): ProviderRuntimeStatusPresentation {
  if (status.protectionHalted) {
    return { label: "운영사 보호 대기", tone: "blocked" };
  }
  if (status.state === "ready" && status.locallyReusable) {
    if (currentCredentialVersion === null) {
      return { label: "계정 연결 후 확인", tone: "warning" };
    }
    if (status.credentialGeneration !== String(currentCredentialVersion)) {
      return { label: "계정 변경 후 재확인", tone: "warning" };
    }
    if (status.prewarmOutcome === "not_checked") {
      return { label: "세션 재확인 필요", tone: "warning" };
    }
    return { label: "재사용 가능", tone: "ready" };
  }
  if (status.state === "authenticating") {
    return { label: "로그인 준비 중", tone: "pending" };
  }
  if (status.state === "auth_required") {
    return { label: "로그인 필요", tone: "warning" };
  }
  if (status.state === "blocked") {
    return { label: "운영사 제한", tone: "blocked" };
  }
  if (status.state === "stale") {
    if (status.credentialGeneration !== null && currentCredentialVersion !== null
      && status.credentialGeneration !== String(currentCredentialVersion)) {
      return { label: "계정 변경 후 재확인", tone: "warning" };
    }
    // A failed snapshot also returns stale, without a clock. Only zero proves expiry.
    if (status.localReuseRemainingSeconds === null) return { label: "상태 확인 불가", tone: "warning" };
    if (status.localReuseRemainingSeconds === 0) return { label: "로그인 유지 시간 만료", tone: "warning" };
  }
  if (status.state === "cold") {
    return { label: "시작 전", tone: "pending" };
  }
  return { label: "재확인 필요", tone: "warning" };
}

function formatRoundedDuration(seconds: number): string {
  if (seconds < 60) return "1분 이내";
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes}분`;
  const hours = Math.round(seconds / 3_600);
  if (hours < 24) return `${hours}시간`;
  return `${Math.round(seconds / 86_400)}일`;
}

export function formatRuntimeVerifiedAge(seconds: number | null): string {
  if (seconds === null) return "확인 기록 없음";
  if (seconds < 60) return "방금";
  return `${formatRoundedDuration(seconds)} 전`;
}

export function formatRuntimeLocalReuseWindow(seconds: number | null, reusable: boolean): string {
  if (seconds === 0) return "서버 로그인 유지 시간: 종료됨";
  if (!reusable || seconds === null) return "서버 로그인 유지 시간: 확인 불가";
  return `서버 로그인 유지 시간: 약 ${formatRoundedDuration(seconds)} 남음`;
}

export function formatNextLoginAttempt(seconds: number | null): string {
  if (!seconds) return "자동 로그인은 필요한 경우에만 시도합니다.";
  return `자동 로그인 대기: ${waitDuration(seconds)} 남음`;
}
