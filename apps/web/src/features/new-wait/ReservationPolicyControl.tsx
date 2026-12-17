import { CheckCircle, CreditCard, Info } from "@phosphor-icons/react";

import type { ProviderAccount, RailProvider } from "../../api/providerAccounts";
import type { AutomaticReservationAvailability } from "../../api/providerCapabilities";
import type { ProviderRuntimeStatus } from "../../api/providerRuntime";
import { protectionRequiresLogin } from "../../shared/lib/providerProtection";
import {
  canReserveAutomatically,
  providersNeedingAccountLogin,
  providersWithoutAutomaticReservation,
  type ReservationPolicy,
} from "./reservationPolicy";

export interface ReservationPolicyControlProps {
  value: ReservationPolicy;
  selectedProviders: ReadonlyArray<RailProvider>;
  accounts: ReadonlyArray<ProviderAccount>;
  automaticReservation: AutomaticReservationAvailability | null;
  /** Live runtime statuses; an empty list alone means "not observed" and never blocks. */
  runtimeStatuses?: ReadonlyArray<ProviderRuntimeStatus>;
  /**
   * Holds observed earlier whose release a failed poll could not confirm. They
   * keep the option blocked even while `runtimeStatuses` is temporarily empty.
   */
  unresolvedProtectionHolds?: ReadonlyArray<RailProvider>;
  onChange: (value: ReservationPolicy) => void;
}

function heldProtectionStatuses(
  selectedProviders: ReadonlyArray<RailProvider>,
  runtimeStatuses: ReadonlyArray<ProviderRuntimeStatus>,
  unresolvedHolds: ReadonlyArray<RailProvider>,
): RailProvider[] {
  return selectedProviders.filter((provider) => protectionRequiresLogin(
    runtimeStatuses.find((item) => item.provider === provider),
    unresolvedHolds.includes(provider),
  ));
}

// Signing in cannot help while the installation switch is off, so that reason comes first.
// A protection hold is the same kind of reason: signing in manually also waits behind
// the hold, so it is named before the generic "confirm login" hint.
function unavailableReason(
  selectedProviders: ReadonlyArray<RailProvider>,
  accounts: ReadonlyArray<ProviderAccount>,
  automaticReservation: AutomaticReservationAvailability | null,
  runtimeStatuses: ReadonlyArray<ProviderRuntimeStatus>,
  unresolvedHolds: ReadonlyArray<RailProvider>,
): string {
  if (automaticReservation === null) {
    return "이 설치의 자동 예매 설정을 아직 확인하지 못했습니다. 확인되면 이 옵션을 고를 수 있습니다.";
  }
  const switchedOff = providersWithoutAutomaticReservation(selectedProviders, automaticReservation);
  if (switchedOff.length > 0) {
    return `이 설치는 ${switchedOff.join(" · ")} 자동 예매가 꺼져 있어 알림만 받을 수 있습니다. 설치한 컴퓨터에서 railwait configure reservation on으로 켤 수 있습니다.`;
  }
  const held = heldProtectionStatuses(selectedProviders, runtimeStatuses, unresolvedHolds);
  if (held.length > 0) {
    // The server only retries automatically while scheduled demand exists: with no
    // pending watch work (수요 소멸) `next_login_attempt_seconds` stays absent, so the
    // promise "곧 자동으로 다시 로그인합니다" would be false. State the recovery route
    // from explicit confirmation instead.
    const heldStatuses = held.map((provider) => runtimeStatuses.find((item) => item.provider === provider));
    const retryNote = heldStatuses.some((item) => item?.nextLoginAttemptSeconds)
      ? "자동 로그인 재시도가 예정돼 있습니다."
      : heldStatuses.includes(undefined)
        ? "자동 로그인 일정을 확인할 수 없습니다."
        : "현재 자동 로그인 일정이 없습니다.";
    return `${held.join(" · ")} 계정은 운영사 보호 대기 중이라 자동 예매를 사용할 수 없습니다. ${retryNote} 설정 > 철도 계정에서 ‘로그인 확인 후 저장’을 누르세요. 보호 조치가 풀리면 이 옵션을 다시 선택하세요.`;
  }
  return `${providersNeedingAccountLogin(selectedProviders, accounts, runtimeStatuses, unresolvedHolds).join(" · ")} 계정 로그인을 확인해야 이 옵션을 사용할 수 있습니다.`;
}

export function ReservationPolicyControl({
  value,
  selectedProviders,
  accounts,
  automaticReservation,
  runtimeStatuses = [],
  unresolvedProtectionHolds = [],
  onChange,
}: ReservationPolicyControlProps) {
  const canReserve = canReserveAutomatically(
    selectedProviders,
    accounts,
    automaticReservation,
    runtimeStatuses,
    unresolvedProtectionHolds,
  );
  const automaticSelected = value === "reserve_once_before_payment";

  return (
    <fieldset className="reservation-policy-control">
      <legend>좌석 발견 후 행동</legend>
      <button
        type="button"
        className={!automaticSelected ? "reservation-policy-option is-selected" : "reservation-policy-option"}
        aria-pressed={!automaticSelected}
        onClick={() => onChange("notify_only")}
      >
        <Info aria-hidden="true" />
        <span><strong>알림만 받기</strong><small>좌석을 찾으면 알리고 계속 감시합니다.</small></span>
        {!automaticSelected ? <CheckCircle weight="fill" aria-hidden="true" /> : null}
      </button>
      <button
        type="button"
        className={automaticSelected ? "reservation-policy-option is-selected" : "reservation-policy-option"}
        aria-pressed={automaticSelected}
        aria-describedby={!canReserve ? "reservation-policy-account-help" : "reservation-policy-payment-help"}
        disabled={!canReserve}
        onClick={() => onChange("reserve_once_before_payment")}
      >
        <CreditCard aria-hidden="true" />
        <span><strong>좌석 재발견마다 자동 예매</strong><small>빈자리가 새로 생길 때마다 한 번만 예매를 시도하고 결제 전에 멈춥니다. 자리가 계속 남아 있어도 중복으로 요청하지 않습니다.</small></span>
        {automaticSelected ? <CheckCircle weight="fill" aria-hidden="true" /> : null}
      </button>
      {canReserve ? (
        <p id="reservation-policy-payment-help">결제 필요 알림을 받은 뒤 공식 플랫폼에서 직접 결제하세요. 결제 없이 임시 예약이 끝나면 좌석 감시를 다시 시작하며, 자동 예매 재시도에는 사용자 확인이 필요합니다.</p>
      ) : (
        <p id="reservation-policy-account-help" className="reservation-policy-warning">
          {unavailableReason(selectedProviders, accounts, automaticReservation, runtimeStatuses, unresolvedProtectionHolds)}
        </p>
      )}
    </fieldset>
  );
}
