import type { ProviderRuntimeStatus } from "../../api/providerRuntime";

export type ProviderRuntimeStatusLoadState =
  | "idle"
  | "loading"
  | "ready"
  | "unavailable";

export interface ProviderRuntimeStatusPresentation {
  label: string;
  tone: "ready" | "pending" | "warning" | "blocked";
}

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
  if (status.state === "cold") {
    return { label: "시작 전", tone: "pending" };
  }
  return { label: "재검증 예정", tone: "warning" };
}

export function isRuntimeReusableForCredential(
  status: ProviderRuntimeStatus,
  currentCredentialVersion: number | null,
): boolean {
  return status.state === "ready"
    && status.locallyReusable
    && status.prewarmOutcome !== "not_checked"
    && !status.protectionHalted
    && currentCredentialVersion !== null
    && status.credentialGeneration === String(currentCredentialVersion);
}

// The local reuse window is adapter telemetry: it is open while the live credential
// generation reports a READY, locally reusable session. The manager's verification
// freshness verdict (prewarmOutcome=not_checked only means no official confirmation was
// seen within the keepalive interval) must gate the "reusable" label, not claim an
// open window as unusable while the same payload carries remaining seconds.
export function isRuntimeLocalReuseWindowOpen(
  status: ProviderRuntimeStatus,
  currentCredentialVersion: number | null,
): boolean {
  return status.state === "ready"
    && status.locallyReusable
    && !status.protectionHalted
    && currentCredentialVersion !== null
    && status.credentialGeneration === String(currentCredentialVersion);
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
  if (!reusable) return "사용 불가";
  if (seconds === null) return "남은 시간 확인 불가";
  if (seconds === 0) return "종료됨";
  return `약 ${formatRoundedDuration(seconds)} 남음`;
}

export function formatNextLoginAttempt(seconds: number | null): string {
  if (seconds === null) return "다음 로그인 시도 시각을 정하는 중입니다.";
  if (seconds < 60) return "1분 안에 다시 로그인을 시도합니다.";
  return `약 ${formatRoundedDuration(seconds)} 뒤 다시 로그인을 시도합니다.`;
}