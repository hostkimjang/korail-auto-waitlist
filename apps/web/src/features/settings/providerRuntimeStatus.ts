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

export function providerRuntimeStatusPresentation(
  status: ProviderRuntimeStatus,
  currentCredentialVersion: number | null,
): ProviderRuntimeStatusPresentation {
  if (status.protectionHalted) {
    return { label: "운영사 보호 대기", tone: "blocked" };
  }
  if (status.nextLoginAttemptSeconds) {
    return { label: "로그인 일시 중지", tone: "warning" };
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
  if (status.state === "stale" && status.localReuseRemainingSeconds === 0) {
    return { label: "로그인 유지 시간 만료", tone: "warning" };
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
  if (!reusable) return "서버에 유지 중인 로그인이 없습니다.";
  if (seconds === null) return "서버 로그인 유지 시간: 확인 불가";
  if (seconds === 0) return "서버 로그인 유지 시간: 종료됨";
  return `서버 로그인 유지 시간: 약 ${formatRoundedDuration(seconds)} 남음`;
}

export function formatNextLoginAttempt(seconds: number | null): string {
  if (!seconds) return "현재 자동 로그인 일정이 없습니다.";
  return `${waitDuration(seconds)} 뒤에 다시 로그인을 시도할 수 있습니다.`;
}
