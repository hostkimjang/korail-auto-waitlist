import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { ReservationPolicyControl } from "../src/features/new-wait/ReservationPolicyControl";
import {
  canReserveAutomatically,
  defaultReservationPolicy,
  registrationPolicyForProtection,
} from "../src/features/new-wait/reservationPolicy";

const configuredKorail = {
  provider: "KORAIL" as const,
  configured: true,
  enabled: true,
  loginMethod: "membership_number" as const,
  maskedLoginId: "ra***er",
  credentialVersion: 1,
  lastAuthStatus: "authenticated" as const,
  lastAuthenticatedAt: null,
  updatedAt: null,
};

const reservationOn = { KORAIL: true, SRT: true } as const;

const protectionHeldRuntime = {
  provider: "KORAIL" as const,
  state: "cold" as const,
  credentialGeneration: null,
  createdAgeSeconds: null,
  lastVerifiedAgeSeconds: null,
  lastUsedAgeSeconds: null,
  localReuseRemainingSeconds: null,
  locallyReusable: false,
  prewarmOutcome: null,
  protectionHalted: true,
  nextLoginAttemptSeconds: 900,
};

// 수요 소멸 fixture: the last pending watch work for this provider ended, so the
// server schedules no automatic login retry (`next_login_attempt_seconds` absent)
// while the hold stays until an explicit confirmation lifts it.
const protectionHeldWithoutDemand = {
  ...protectionHeldRuntime,
  nextLoginAttemptSeconds: null,
};

describe("reservation policy control", () => {
  it("defaults an authenticated selected provider to per-episode automatic reservation", () => {
    expect(canReserveAutomatically(["KORAIL"], [configuredKorail], reservationOn)).toBe(true);
    expect(defaultReservationPolicy(["KORAIL"], [configuredKorail], reservationOn)).toBe(
      "reserve_once_before_payment",
    );
    expect(defaultReservationPolicy(
      ["KORAIL"],
      [{ ...configuredKorail, lastAuthStatus: "auth_required" }],
      reservationOn,
    )).toBe("notify_only");
  });

  it("fails closed to notify-only while a protection hold outranks the stored login success", () => {
    expect(canReserveAutomatically(["KORAIL"], [configuredKorail], reservationOn, [protectionHeldRuntime]))
      .toBe(false);
    expect(defaultReservationPolicy(["KORAIL"], [configuredKorail], reservationOn, [protectionHeldRuntime]))
      .toBe("notify_only");
    // Review #270 (관점2): the server keeps the halt until a login succeeds, so a
    // same-generation READY session must not lift the hold here first — only an
    // explicitly reported `protectionHalted=false` reading releases it.
    expect(canReserveAutomatically(["KORAIL"], [configuredKorail], reservationOn, [
      {
        ...protectionHeldRuntime,
        state: "ready",
        credentialGeneration: "1",
        locallyReusable: true,
        prewarmOutcome: "authenticated" as const,
      },
    ])).toBe(false);
    // Unknown runtime status (never observed) never blocks.
    expect(canReserveAutomatically(["KORAIL"], [configuredKorail], reservationOn, [])).toBe(true);
  });

  it("keeps an observed hold blocking while the release is unconfirmed", () => {
    // A failed poll empties the status list; the ledger keeps the hold until a
    // successful read confirms the release, so the gate must stay closed.
    expect(canReserveAutomatically(["KORAIL"], [configuredKorail], reservationOn, [], ["KORAIL"]))
      .toBe(false);
    expect(defaultReservationPolicy(["KORAIL"], [configuredKorail], reservationOn, [], ["KORAIL"]))
      .toBe("notify_only");
    // A first-time unobserved provider (empty ledger) stays optimistic.
    expect(canReserveAutomatically(["KORAIL"], [configuredKorail], reservationOn, [], [])).toBe(true);
  });

  it("downgrades an in-flight registration to notify-only only while a hold is observed", () => {
    expect(registrationPolicyForProtection(
      "reserve_once_before_payment", ["KORAIL"], [protectionHeldRuntime],
    )).toBe("notify_only");
    // A reusable session of the current generation no longer outranks the hold
    // (server-first release contract, review #270).
    expect(registrationPolicyForProtection(
      "reserve_once_before_payment",
      ["KORAIL"],
      [{ ...protectionHeldRuntime, state: "ready", credentialGeneration: "1", locallyReusable: true }],
    )).toBe("notify_only");
    // A hold on a provider outside the registration's selection leaves the policy alone.
    expect(registrationPolicyForProtection(
      "reserve_once_before_payment",
      ["KORAIL"],
      [{ ...protectionHeldRuntime, provider: "SRT" as const }],
    )).toBe("reserve_once_before_payment");
    // A hold whose release is unconfirmed (failed poll) downgrades resubmissions too.
    expect(registrationPolicyForProtection(
      "reserve_once_before_payment", ["KORAIL"], [], ["KORAIL"],
    )).toBe("notify_only");
    // Unknown runtime status (no observation) never blocks.
    expect(registrationPolicyForProtection(
      "reserve_once_before_payment", ["KORAIL"], [],
    )).toBe("reserve_once_before_payment");
    // The guard only downgrades; notify-only never upgrades back.
    expect(registrationPolicyForProtection("notify_only", ["KORAIL"], [])).toBe(
      "notify_only",
    );
  });

  it("names the protection hold instead of asking to sign in when a hold is active", () => {
    render(<ReservationPolicyControl
      value="notify_only"
      selectedProviders={["KORAIL"]}
      accounts={[configuredKorail]}
      automaticReservation={reservationOn}
      runtimeStatuses={[protectionHeldRuntime]}
      onChange={vi.fn()}
    />);

    const automaticButton = screen.getByRole("button", { name: /자동 예매/ });
    if (!(automaticButton instanceof HTMLButtonElement)) throw new Error("예매 정책 버튼을 찾을 수 없습니다.");
    expect(automaticButton.disabled).toBe(true);
    expect(screen.getByText(/KORAIL 계정은 운영사 보호 대기 중이라 자동 예매를 사용할 수 없습니다/)).toBeTruthy();
    // A scheduled retry exists in this fixture, so the retry note may say so…
    expect(screen.getByText(/예약된 다음 로그인 시도가 있어 자동으로 다시 로그인하려 합니다/)).toBeTruthy();
    // …but the release always comes from explicit confirmation, never a blind retry promise.
    expect(screen.getByText(/명시적으로 확인한 뒤 이 옵션을 다시 고르세요/)).toBeTruthy();
    expect(screen.queryByText(/계정 로그인을 확인/)).toBeNull();
  });

  it("promises no automatic relogin when the hold has no scheduled demand left", () => {
    render(<ReservationPolicyControl
      value="notify_only"
      selectedProviders={["KORAIL"]}
      accounts={[configuredKorail]}
      automaticReservation={reservationOn}
      runtimeStatuses={[protectionHeldWithoutDemand]}
      onChange={vi.fn()}
    />);

    const automaticButton = screen.getByRole("button", { name: /자동 예매/ });
    if (!(automaticButton instanceof HTMLButtonElement)) throw new Error("예매 정책 버튼을 찾을 수 없습니다.");
    expect(automaticButton.disabled).toBe(true);
    expect(screen.getByText(/서버에 예약된 자동 로그인 시도가 없어 자동 재로그인이 예약되지 않았습니다/)).toBeTruthy();
    expect(screen.getByText(/로그인 확인 저장을 마쳐 명시적으로 확인한 뒤/)).toBeTruthy();
    // The unconditional "서버가 잠시 뒤 자동으로 다시 로그인하며" promise is gone.
    expect(screen.queryByText(/잠시 뒤 자동으로 다시 로그인/)).toBeNull();
  });

  it("keeps the option blocked from the unconfirmed-hold ledger while statuses are empty", () => {
    render(<ReservationPolicyControl
      value="notify_only"
      selectedProviders={["KORAIL"]}
      accounts={[configuredKorail]}
      automaticReservation={reservationOn}
      runtimeStatuses={[]}
      unresolvedProtectionHolds={["KORAIL"]}
      onChange={vi.fn()}
    />);

    const automaticButton = screen.getByRole("button", { name: /자동 예매/ });
    if (!(automaticButton instanceof HTMLButtonElement)) throw new Error("예매 정책 버튼을 찾을 수 없습니다.");
    expect(automaticButton.disabled).toBe(true);
    expect(screen.getByText(/KORAIL 계정은 운영사 보호 대기 중이라 자동 예매를 사용할 수 없습니다/)).toBeTruthy();
    // Statuses are gone with the failed poll, so no retry-schedule claim is made.
    expect(screen.getByText(/자동 재로그인이 예약되지 않았습니다/)).toBeTruthy();
  });

  it("defaults to notifications while the installation switch is off or unknown", () => {
    for (const availability of [{ KORAIL: false, SRT: true }, null]) {
      expect(canReserveAutomatically(["KORAIL"], [configuredKorail], availability)).toBe(false);
      expect(defaultReservationPolicy(["KORAIL"], [configuredKorail], availability)).toBe("notify_only");
    }
  });

  it("keeps automatic reservation unavailable until every selected provider is configured", () => {
    render(<ReservationPolicyControl
      value="notify_only"
      selectedProviders={["KORAIL", "SRT"]}
      accounts={[configuredKorail]}
      automaticReservation={reservationOn}
      onChange={vi.fn()}
    />);

    const automaticButton = screen.getByRole("button", { name: /자동 예매/ });
    if (!(automaticButton instanceof HTMLButtonElement)) throw new Error("예매 정책 버튼을 찾을 수 없습니다.");
    expect(automaticButton.disabled).toBe(true);
    expect(screen.getByText(/SRT 계정 로그인을 확인/)).toBeTruthy();
  });

  it("names the installation switch instead of asking to sign in when it is off", () => {
    render(<ReservationPolicyControl
      value="notify_only"
      selectedProviders={["KORAIL"]}
      accounts={[configuredKorail]}
      automaticReservation={{ KORAIL: false, SRT: true }}
      onChange={vi.fn()}
    />);

    const automaticButton = screen.getByRole("button", { name: /자동 예매/ });
    if (!(automaticButton instanceof HTMLButtonElement)) throw new Error("예매 정책 버튼을 찾을 수 없습니다.");
    expect(automaticButton.disabled).toBe(true);
    expect(screen.getByText(/이 설치는 KORAIL 자동 예매가 꺼져 있어 알림만 받을 수 있습니다/)).toBeTruthy();
    expect(screen.getByText(/railwait configure reservation on/)).toBeTruthy();
    expect(screen.queryByText(/계정 로그인을 확인/)).toBeNull();
  });

  it("does not offer automatic reservation before the installation switch is known", () => {
    render(<ReservationPolicyControl
      value="notify_only"
      selectedProviders={["KORAIL"]}
      accounts={[configuredKorail]}
      automaticReservation={null}
      onChange={vi.fn()}
    />);

    const automaticButton = screen.getByRole("button", { name: /자동 예매/ });
    if (!(automaticButton instanceof HTMLButtonElement)) throw new Error("예매 정책 버튼을 찾을 수 없습니다.");
    expect(automaticButton.disabled).toBe(true);
    expect(screen.getByText(/자동 예매 설정을 아직 확인하지 못했습니다/)).toBeTruthy();
  });

  it("selects per-episode automatic reservation while preserving the direct-payment boundary", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(<ReservationPolicyControl
      value="notify_only"
      selectedProviders={["KORAIL"]}
      accounts={[configuredKorail]}
      automaticReservation={reservationOn}
      onChange={onChange}
    />);

    await user.click(screen.getByRole("button", { name: /자동 예매/ }));
    expect(onChange).toHaveBeenCalledWith("reserve_once_before_payment");
    expect(screen.getByText(/새 좌석 가용성 에피소드마다 예매/)).toBeTruthy();
    expect(screen.getByText(/같은 에피소드에서는 중복 요청하지 않습니다/)).toBeTruthy();
    expect(screen.getByText(/공식 플랫폼에서 직접 결제하세요/)).toBeTruthy();
    expect(screen.getByText(/자동 예매 재시도에는 사용자 확인이 필요합니다/)).toBeTruthy();
  });
});
