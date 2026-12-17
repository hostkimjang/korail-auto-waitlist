import type { LoginCooldownReason, ProviderRuntimeStatus } from "../../api/providerRuntime";

const cooldownExplanations: Record<LoginCooldownReason, string> = {
  provider_access_restricted: "철도사 사이트에서 접속을 제한했습니다.",
  provider_unavailable: "철도사 사이트에 연결할 수 없어 잠시 기다려야 합니다.",
  cooldown_store_unavailable: "서버에서 로그인 제한 여부를 확인할 수 없어 잠시 기다려야 합니다.",
};

export function loginWaitReason(reason: LoginCooldownReason | null | undefined): string {
  return reason ? cooldownExplanations[reason] : "로그인 재시도를 기다리고 있습니다.";
}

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
  return `대기 시간은 ${waitDuration(seconds)}입니다. 한국 시간으로 ${koreaTime.format(retryAt)} 이후에 다시 시도해 주세요.`;
}

export function accountSaveWaitMessage(
  seconds: number | null,
  runtime: ProviderRuntimeStatus | undefined,
  now: number,
): string {
  // The PUT supplies the wait, not its cause. Ignore unrelated or outdated
  // cooldowns (runtime polling is every 15 seconds).
  const matches = seconds !== null && runtime?.nextLoginAttemptSeconds != null
    && Math.abs(runtime.nextLoginAttemptSeconds - seconds) <= 30;
  const reason = loginWaitReason(matches ? runtime?.loginCooldownReason : null);
  const retry = seconds === null ? "다시 시도할 시각을 확인할 수 없습니다." : loginRetryTime(seconds, now);
  return `${reason} 로그인을 확인하지 않았고 계정도 저장하지 않았습니다. ${retry}`;
}
