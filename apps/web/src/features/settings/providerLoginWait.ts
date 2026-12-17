import type { LoginCooldownReason, ProviderRuntimeStatus } from "../../api/providerRuntime";

// The same code covers provider restrictions and our own automatic login spacing.
export const loginWaitReasons: Record<LoginCooldownReason, string> = {
  provider_access_restricted: "접속 제한 또는 로그인 간격 조정",
  provider_unavailable: "철도사 서비스 일시 이용 불가",
  cooldown_store_unavailable: "로그인 제한 여부 확인 실패",
};

export function waitDuration(seconds: number): string {
  if (seconds < 60) return `${Math.ceil(seconds)}초`;
  const minutes = Math.ceil(seconds / 60);
  if (minutes < 60) return `약 ${minutes}분`;
  const remaining = minutes % 60;
  return `약 ${Math.floor(minutes / 60)}시간${remaining ? ` ${remaining}분` : ""}`;
}

const koreaTime = new Intl.DateTimeFormat("ko-KR", {
  timeZone: "Asia/Seoul", month: "long", day: "numeric", hour: "numeric", minute: "2-digit", hour12: true,
});

function loginRetryTime(seconds: number, now: number): string {
  // Do not suggest a minute before the hold ends, even across midnight.
  const retryAt = Math.ceil((now + seconds * 1000) / 60_000) * 60_000;
  return `다시 시도하기까지 ${waitDuration(seconds)} 남았습니다. 한국 시간으로 ${koreaTime.format(retryAt)} 이후에 다시 시도해 주세요.`;
}

export function accountSaveWaitMessage(
  seconds: number | null,
  now: number,
  backgroundWait: ProviderRuntimeStatus | undefined,
  ageMs: number,
): string {
  const retry = seconds === null ? "다시 시도할 시각을 확인할 수 없습니다." : loginRetryTime(seconds, now);
  const message = `로그인 재시도 대기 중입니다. 로그인을 확인하지 않았고 계정도 저장하지 않았습니다. ${retry}`;
  // PUT has no reason. Even an identical deadline (rounded up to Retry-After's
  // whole seconds) only warrants a separately attributed background hint.
  if (!seconds || !backgroundWait?.loginCooldownReason || !backgroundWait.nextLoginAttemptSeconds
    || Math.ceil(backgroundWait.nextLoginAttemptSeconds - ageMs / 1000) !== seconds) return message;
  return `${message} 참고: 최근 자동 로그인 대기 사유는 ${loginWaitReasons[backgroundWait.loginCooldownReason]}입니다.`;
}
