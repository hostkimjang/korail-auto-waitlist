import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { mapProviderRuntimeStatus, type ProviderRuntimeStatus } from "../src/api/providerRuntime";
import { ProviderAccountSettings } from "../src/features/settings/ProviderAccountSettings";

describe("rail provider account settings", () => {
  it.each([
    ["not_checked", true, "로그인 미확인"], ["authenticated", true, "이전 로그인 성공"],
    ["auth_required", true, "로그인 정보 확인 필요"], ["failed", true, "로그인 확인 실패"],
    ["provider_blocked", true, "철도사 로그인 제한"], ["authenticated", false, "계정 사용 중지"],
  ] as const)("labels saved %s (enabled %s) and unlinked cards consistently", (lastAuthStatus, enabled, label) => {
    render(<ProviderAccountSettings accounts={[{
      provider: "KORAIL", configured: true, enabled, lastAuthStatus, loginMethod: "phone",
      maskedLoginId: null, credentialVersion: 1, lastAuthenticatedAt: null, updatedAt: null,
    }]} onSave={vi.fn()} onDelete={vi.fn()} />);
    for (const [provider, text] of [["KORAIL", label], ["SRT", "연결 안 됨"]] as const) {
      const region = screen.getByRole("region", { name: `${provider} 계정` });
      const header = region.querySelector("header");
      expect(header?.textContent?.split(provider)).toHaveLength(2);
      expect(within(region).getByText(text).closest(".status-pill")
        ?.querySelector('.status-dot[aria-hidden="true"]')).toBeTruthy();
      expect(within(region).getByText("서버 로그인")).toBeTruthy();
    }
    const saved = within(screen.getByRole("region", { name: "KORAIL 계정" }));
    expect(saved.queryByText(/비밀번호/)).toBeNull();
    expect(saved.getByRole("button", { name: "저장한 로그인 정보 삭제" })).toBeTruthy();
    expect(within(screen.getByRole("region", { name: "SRT 계정" })).getByText(/저장한 비밀번호는 다시 표시하지 않습니다/)).toBeTruthy();
  });

  it.each(["KORAIL", "SRT"] as const)(
    "%s separates saved login history from expired, missing and reusable sessions",
    (provider) => {
      const account = {
        provider,
        configured: true,
        enabled: true,
        loginMethod: "membership_number" as const,
        maskedLoginId: "ra***er",
        credentialVersion: 1,
        lastAuthStatus: "authenticated" as const,
        lastAuthenticatedAt: "2026-10-01T10:00:00+09:00",
        updatedAt: "2026-10-01T10:00:00+09:00",
      };
      const runtime: ProviderRuntimeStatus = {
        provider,
        state: "stale",
        credentialGeneration: "1",
        createdAgeSeconds: 600,
        lastVerifiedAgeSeconds: null,
        lastUsedAgeSeconds: 600,
        localReuseRemainingSeconds: null,
        locallyReusable: false,
        prewarmOutcome: "failed",
        protectionHalted: false,
        nextLoginAttemptSeconds: null,
      };
      const props = { accounts: [account], onSave: vi.fn(), onDelete: vi.fn() };
      const { rerender } = render(
        <ProviderAccountSettings {...props} runtimeStatuses={[runtime]} />,
      );
      const card = within(screen.getByRole("region", { name: `${provider} 계정` }));
      const history = card.getByText("이전 로그인 성공");
      expect(history.closest(".status-ready")).toBeNull();
      expect(card.queryByText("로그인 확인됨")).toBeNull();
      expect(card.getByText("상태 확인 불가")).toBeTruthy();
      expect(card.getByText("서버 로그인 유지 시간: 확인 불가")).toBeTruthy();

      rerender(<ProviderAccountSettings {...props} runtimeStatuses={[{
        ...runtime, localReuseRemainingSeconds: 0,
      }]} />);
      expect(card.getByText("로그인 유지 시간 만료")).toBeTruthy();
      expect(card.getByText("서버 로그인 유지 시간: 종료됨")).toBeTruthy();

      rerender(<ProviderAccountSettings {...props} runtimeStatuses={[]} />);
      expect(card.getByText("이전 로그인 성공")).toBeTruthy();
      expect(card.queryByText("재사용 가능")).toBeNull();

      rerender(<ProviderAccountSettings {...props} runtimeStatuses={[{
        ...runtime,
        state: "ready",
        locallyReusable: true,
        lastVerifiedAgeSeconds: 5,
        localReuseRemainingSeconds: 120,
        prewarmOutcome: "authenticated",
      }]} />);
      expect(card.getByText("로그인 확인됨").closest(".status-ready")).toBeTruthy();
      expect(card.getByText("재사용 가능")).toBeTruthy();

      rerender(<ProviderAccountSettings {...props} runtimeStatuses={[{
        ...runtime,
        state: "ready",
        credentialGeneration: "2",
        locallyReusable: true,
        lastVerifiedAgeSeconds: 5,
        localReuseRemainingSeconds: 120,
        prewarmOutcome: "authenticated",
      }]} />);
      expect(card.getByText("계정 변경 후 재확인")).toBeTruthy();
      expect(card.queryByText("재사용 가능")).toBeNull();
      expect(card.getByText("서버 로그인 유지 시간: 확인 불가")).toBeTruthy();
      expect(card.queryByText(/최근 로그인 확인|로그인이 없습니다|2분 남음/)).toBeNull();

      rerender(<ProviderAccountSettings {...props} runtimeStatuses={[{
        ...runtime, credentialGeneration: "2", localReuseRemainingSeconds: 0,
      }]} />);
      expect(card.getByText("계정 변경 후 재확인")).toBeTruthy();
      expect(card.queryByText(/만료|종료됨/)).toBeNull();

      rerender(<ProviderAccountSettings {...props} runtimeStatuses={[{
        ...runtime,
        state: "ready",
        locallyReusable: true,
        lastVerifiedAgeSeconds: 310,
        localReuseRemainingSeconds: 1400,
        prewarmOutcome: "not_checked",
      }]} />);
      // 12-01 incident regression: a stale verification verdict keeps the recheck label
      // but the still-open local reuse window must stay truthfully readable.
      expect(card.getByText("세션 재확인 필요")).toBeTruthy();
      expect(card.getByText(/서버 로그인 유지 시간: 약 23분 남음/)).toBeTruthy();
      expect(card.queryByText(/서버에 유지 중인 로그인이 없습니다/)).toBeNull();

      rerender(<ProviderAccountSettings
        {...props}
        runtimeStatuses={[{
          ...runtime,
          state: "ready",
          locallyReusable: true,
        }]}
        runtimeStatusLoadState="unavailable"
      />);
      expect(card.getByText("상태 확인 실패")).toBeTruthy();
      expect(card.queryByText("재사용 가능")).toBeNull();
      expect(card.getByText(/기존 로그인으로 예매할 수 있는지 알 수 없습니다/))
        .toBeTruthy();
    },
  );

  it("treats an unavailable session snapshot in a successful response as unknown, not expired", () => {
    const snapshot = mapProviderRuntimeStatus({
      provider: "korail", state: "stale", credential_generation: null, locally_reusable: false,
      created_age_seconds: null, last_verified_age_seconds: null, last_used_age_seconds: null,
      local_reuse_remaining_seconds: null, prewarm_outcome: "not_checked", protection_halted: false,
    });
    render(<ProviderAccountSettings accounts={[{
      provider: "KORAIL", configured: true, enabled: true, loginMethod: "phone", maskedLoginId: null,
      credentialVersion: 3, lastAuthStatus: "authenticated", lastAuthenticatedAt: null, updatedAt: null,
    }]} runtimeStatuses={[snapshot]} onSave={vi.fn()} onDelete={vi.fn()} />);
    const card = within(screen.getByRole("region", { name: "KORAIL 계정" }));
    expect(card.getByText("상태 확인 불가").closest(".status-warning")).toBeTruthy();
    expect(card.getByText("서버 로그인 유지 시간: 확인 불가")).toBeTruthy();
    expect(card.queryByText(/로그인이 없습니다|만료|재사용 가능|로그인 확인됨|기록 없음/)).toBeNull();
  });

  it("shows a verified login and its own lifetime separately from automatic login backoff", () => {
    const runtime = mapProviderRuntimeStatus({
      provider: "korail", state: "ready", credential_generation: "3", locally_reusable: true,
      created_age_seconds: 120, last_verified_age_seconds: 5, last_used_age_seconds: 10,
      local_reuse_remaining_seconds: 240, prewarm_outcome: "authenticated", protection_halted: false,
      next_login_attempt_seconds: 300, login_gate: { gate: "prewarm_backoff", remaining_seconds: 300 },
    });
    const props = { accounts: [{
      provider: "KORAIL" as const, configured: true, enabled: true, loginMethod: "phone" as const,
      maskedLoginId: null, credentialVersion: 3, lastAuthStatus: "authenticated" as const,
      lastAuthenticatedAt: null, updatedAt: null,
    }], onSave: vi.fn(), onDelete: vi.fn() };
    const { rerender } = render(<ProviderAccountSettings {...props} runtimeStatuses={[runtime]} />);
    const card = within(screen.getByRole("region", { name: "KORAIL 계정" }));
    expect(card.getByText("로그인 확인됨").closest(".status-ready")).toBeTruthy();
    expect(card.getByText("재사용 가능")).toBeTruthy();
    expect(card.getByText("서버 로그인 유지 시간: 약 4분 남음")).toBeTruthy();
    expect(card.getByText("자동 로그인 대기: 약 5분 남음")).toBeTruthy();
    expect(card.queryByText(/일시 중지|접속 제한|재시도 대기/)).toBeNull();

    rerender(<ProviderAccountSettings {...props} runtimeStatuses={[{ ...runtime, prewarmOutcome: "not_checked" }]} />);
    expect(card.getByText("세션 재확인 필요")).toBeTruthy();
    expect(card.getByText("서버 로그인 유지 시간: 약 4분 남음")).toBeTruthy();
    expect(card.getByText("자동 로그인 대기: 약 5분 남음")).toBeTruthy();
    expect(card.queryByText("로그인 확인됨")).toBeNull();

    rerender(<ProviderAccountSettings {...props} runtimeStatuses={[{ ...runtime, protectionHalted: true }]} />);
    expect(card.getByText("운영사 보호 대기")).toBeTruthy();
    expect(card.getByText("로그인 확인 보류")).toBeTruthy();
    expect(card.queryByText(/재사용 가능|로그인 확인됨|4분 남음/)).toBeNull();

    rerender(<ProviderAccountSettings {...props} runtimeStatuses={[runtime]} unresolvedProtectionHolds={["KORAIL"]} />);
    expect(card.getByText("로그인 확인 보류")).toBeTruthy();
    expect(card.getByText("보호 해제 미확인")).toBeTruthy();
    expect(card.getByText(/보호 조치가 풀렸는지 확인하지 못해/)).toBeTruthy();
    expect(card.queryByText(/재사용 가능|로그인 확인됨|4분 남음|5분 남음/)).toBeNull();
  });

  it("saves a new account without retaining the password in the form", async () => {
    const user = userEvent.setup();
    const onSave = vi.fn().mockResolvedValue(undefined);
    render(<ProviderAccountSettings accounts={[]} onSave={onSave} onDelete={vi.fn()} />);

    const korailCard = screen.getByRole("heading", { name: "KORAIL 계정" }).closest("section");
    if (!(korailCard instanceof HTMLElement)) throw new Error("KORAIL 계정 카드를 찾을 수 없습니다.");
    const card = within(korailCard);
    const loginField = card.getByRole("textbox", { name: "회원번호" });
    const passwordField = card.getByLabelText("비밀번호");
    const saveButton = card.getByRole("button", { name: "로그인 확인 후 저장" });
    if (!(loginField instanceof HTMLInputElement)
      || !(passwordField instanceof HTMLInputElement)
      || !(saveButton instanceof HTMLButtonElement)) {
      throw new Error("KORAIL 계정 입력 폼을 찾을 수 없습니다.");
    }
    await user.type(loginField, "rail-user");
    await user.type(passwordField, "temporary-password");
    await user.click(saveButton);

    await waitFor(() => expect(onSave).toHaveBeenCalledWith("KORAIL", {
      loginMethod: "membership_number",
      loginId: "rail-user",
      password: "temporary-password",
      enabled: true,
    }));
    expect(passwordField.value).toBe("");
  });

  it("uses method-specific fields and keeps the identifier when login verification fails", async () => {
    const user = userEvent.setup();
    const onSave = vi.fn().mockRejectedValue(new Error("로그인 정보를 확인해 주세요."));
    render(<ProviderAccountSettings accounts={[]} onSave={onSave} onDelete={vi.fn()} />);

    const korailCard = screen.getByRole("heading", { name: "KORAIL 계정" }).closest("section");
    if (!(korailCard instanceof HTMLElement)) throw new Error("KORAIL 계정 카드를 찾을 수 없습니다.");
    const card = within(korailCard);
    await user.click(card.getByRole("radio", { name: "이메일" }));
    const loginField = card.getByLabelText("이메일 주소");
    const passwordField = card.getByLabelText("비밀번호");
    if (!(loginField instanceof HTMLInputElement) || !(passwordField instanceof HTMLInputElement)) {
      throw new Error("이메일 로그인 입력 폼을 찾을 수 없습니다.");
    }
    await user.click(card.getByRole("button", { name: "로그인 확인 후 저장" }));
    expect(card.getByRole("alert").textContent).toBe("이메일 주소와 비밀번호를 모두 입력해 주세요.");
    expect(onSave).not.toHaveBeenCalled();
    expect(loginField.type).toBe("email");
    expect(loginField.autocomplete).toBe("off");
    expect(loginField.dataset.lpignore).toBe("true");
    expect(loginField.dataset["1pIgnore"]).toBe("true");
    expect(passwordField.autocomplete).toBe("new-password");
    expect(passwordField.dataset.lpignore).toBe("true");
    expect(passwordField.dataset["1pIgnore"]).toBe("true");

    await user.type(loginField, "rail@example.com");
    await user.type(passwordField, "wrong-password");
    await user.click(card.getByRole("button", { name: "로그인 확인 후 저장" }));

    await waitFor(() => expect(onSave).toHaveBeenCalledWith("KORAIL", {
      loginMethod: "email",
      loginId: "rail@example.com",
      password: "wrong-password",
      enabled: true,
    }));
    expect((await card.findByRole("alert")).textContent).toContain("로그인 정보를 확인해 주세요.");
    expect(loginField.value).toBe("rail@example.com");
    expect(passwordField.value).toBe("");
  });

  it("shows only the masked login id for a configured account and can disconnect it", async () => {
    const user = userEvent.setup();
    const onDelete = vi.fn().mockResolvedValue(undefined);
    render(<ProviderAccountSettings accounts={[{
      provider: "KORAIL",
      configured: true,
      enabled: true,
      loginMethod: "phone",
      maskedLoginId: "ra***er",
      credentialVersion: 1,
      lastAuthStatus: "authenticated",
      lastAuthenticatedAt: "2026-08-01T10:00:00+09:00",
      updatedAt: "2026-08-01T10:00:00+09:00",
    }]} onSave={vi.fn()} onDelete={onDelete} />);

    const korailCard = screen.getByRole("heading", { name: "KORAIL 계정" }).closest("section");
    if (!(korailCard instanceof HTMLElement)) throw new Error("KORAIL 계정 카드를 찾을 수 없습니다.");
    expect(within(korailCard).getByText("ra***er")).toBeTruthy();
    expect(within(korailCard).getByText("휴대전화")).toBeTruthy();
    expect(screen.queryByDisplayValue("temporary-password")).toBeNull();
    await user.click(screen.getByRole("button", { name: "저장한 로그인 정보 삭제" }));
    expect(onDelete).toHaveBeenCalledWith("KORAIL");
  });

  it("does not diagnose a connection failure for a maintenance page or an error response", () => {
    const runtime = mapProviderRuntimeStatus({
      provider: "korail", state: "cold", credential_generation: null, locally_reusable: false,
      created_age_seconds: null, last_verified_age_seconds: null, last_used_age_seconds: null,
      local_reuse_remaining_seconds: null, prewarm_outcome: null, protection_halted: false,
      next_login_attempt_seconds: 300,
      login_gate: { gate: "provider_cooldown", reason: "provider_unavailable", remaining_seconds: 300 },
    });
    render(<ProviderAccountSettings accounts={[{
      provider: "KORAIL", configured: true, enabled: true, loginMethod: "phone", maskedLoginId: null,
      credentialVersion: 3, lastAuthStatus: "authenticated", lastAuthenticatedAt: null, updatedAt: null,
    }]} runtimeStatuses={[runtime]} onSave={vi.fn()} onDelete={vi.fn()} />);
    const card = within(screen.getByRole("region", { name: "KORAIL 계정" }));
    expect(card.getByText("자동 로그인 대기: 약 5분 남음")).toBeTruthy();
    expect(card.getByText("대기 사유: 철도사 서비스 일시 이용 불가")).toBeTruthy();
    expect(card.queryByText(/연결 실패|접속 제한/)).toBeNull();
  });

  it("explains a protection hold after a restart instead of a bare not-started session", () => {
    const account = {
      provider: "KORAIL" as const,
      configured: true,
      enabled: true,
      loginMethod: "membership_number" as const,
      maskedLoginId: "ra***er",
      credentialVersion: 1,
      lastAuthStatus: "authenticated" as const,
      lastAuthenticatedAt: "2026-10-01T10:00:00+09:00",
      updatedAt: "2026-10-01T10:00:00+09:00",
    };
    const runtime: ProviderRuntimeStatus = {
      provider: "KORAIL",
      state: "cold",
      credentialGeneration: null,
      createdAgeSeconds: null,
      lastVerifiedAgeSeconds: null,
      lastUsedAgeSeconds: null,
      localReuseRemainingSeconds: null,
      locallyReusable: false,
      prewarmOutcome: null,
      protectionHalted: true,
      nextLoginAttemptSeconds: 1680,
    };
    const props = { accounts: [account], onSave: vi.fn(), onDelete: vi.fn() };
    const { rerender } = render(<ProviderAccountSettings {...props} runtimeStatuses={[runtime]} />);
    const card = within(screen.getByRole("region", { name: "KORAIL 계정" }));
    expect(card.getByText("운영사 보호 대기")).toBeTruthy();
    expect(card.queryByText("시작 전")).toBeNull();
    expect(card.getByText(/KORAIL이 자동 로그인을 제한해 좌석 확인을 잠시 멈췄습니다/)).toBeTruthy();
    expect(card.getByText("자동 로그인 대기: 약 28분 남음")).toBeTruthy();
    rerender(<ProviderAccountSettings {...props} runtimeStatuses={[{ ...runtime, nextLoginAttemptSeconds: null }]} />);
    expect(card.getByText(/자동 로그인은 필요한 경우에만 시도합니다/)).toBeTruthy();
    expect(card.queryByText(/자동으로 다시 시도합니다/)).toBeNull();

    rerender(<ProviderAccountSettings {...props} runtimeStatuses={[{
      ...runtime, protectionHalted: false, nextLoginAttemptSeconds: 1200,
      loginCooldownReason: "provider_access_restricted",
    }]} />);
    expect(card.getByText("재시도 대기").closest(".status-pill")).toBeTruthy();
    expect(card.getByText("시작 전")).toBeTruthy();
    expect(card.getByText("자동 로그인 대기: 약 20분 남음")).toBeTruthy();
    expect(card.getByText("대기 사유: 접속 제한 또는 로그인 간격 조정")).toBeTruthy();
    expect(card.queryByText(/철도사 사이트에서 접속을 제한|운영사 보호 대기/)).toBeNull();
    rerender(<ProviderAccountSettings {...props} runtimeStatuses={[{
      ...runtime, protectionHalted: false, nextLoginAttemptSeconds: null,
    }]} />);
    expect(card.getByText("시작 전").closest(".status-pill")?.querySelector('.status-dot[aria-hidden="true"]')).toBeTruthy();
  });

  it("prioritizes a protection hold over the stored login success in the account header", () => {
    const account = {
      provider: "KORAIL" as const,
      configured: true,
      enabled: true,
      loginMethod: "membership_number" as const,
      maskedLoginId: "ra***er",
      credentialVersion: 1,
      lastAuthStatus: "authenticated" as const,
      lastAuthenticatedAt: "2026-10-01T10:00:00+09:00",
      updatedAt: "2026-10-01T10:00:00+09:00",
    };
    const held: ProviderRuntimeStatus = {
      provider: "KORAIL",
      state: "cold",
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
    const props = { accounts: [account], onSave: vi.fn(), onDelete: vi.fn() };
    const { rerender } = render(<ProviderAccountSettings {...props} runtimeStatuses={[held]} />);
    const card = within(screen.getByRole("region", { name: "KORAIL 계정" }));
    const headerStatus = card.getByText("로그인 확인 보류");
    expect(headerStatus.closest(".status-warning")).toBeTruthy();
    expect(card.queryByText("이전 로그인 성공")).toBeNull();

    // Review #270 (관점2): a same-generation READY session no longer lifts the
    // halt here first — the server keeps it until a login succeeds, so the
    // header keeps the hold pending while the payload still reports the halt.
    rerender(<ProviderAccountSettings {...props} runtimeStatuses={[{
      ...held,
      state: "ready",
      credentialGeneration: "1",
      locallyReusable: true,
      lastVerifiedAgeSeconds: 5,
      localReuseRemainingSeconds: 120,
      prewarmOutcome: "authenticated",
    }]} />);
    expect(card.getByText("로그인 확인 보류")).toBeTruthy();
    expect(card.queryByText("이전 로그인 성공")).toBeNull();

    // An explicit release reading (protectionHalted=false) restores the stored
    // login success exactly like the runtime presentation contract.
    rerender(<ProviderAccountSettings {...props} runtimeStatuses={[{
      ...held,
      state: "ready",
      credentialGeneration: "1",
      locallyReusable: true,
      lastVerifiedAgeSeconds: 5,
      localReuseRemainingSeconds: 120,
      prewarmOutcome: "authenticated",
      protectionHalted: false,
      nextLoginAttemptSeconds: null,
    }]} />);
    const restored = card.getByText("로그인 확인됨");
    expect(restored.closest(".status-ready")).toBeTruthy();
    expect(card.queryByText("로그인 확인 보류")).toBeNull();
  });

  it("keeps an observed hold pending in the header while the status poll is unavailable", () => {
    const account = {
      provider: "KORAIL" as const,
      configured: true,
      enabled: true,
      loginMethod: "membership_number" as const,
      maskedLoginId: "ra***er",
      credentialVersion: 1,
      lastAuthStatus: "authenticated" as const,
      lastAuthenticatedAt: "2026-10-01T10:00:00+09:00",
      updatedAt: "2026-10-01T10:00:00+09:00",
    };
    // Review #270 (관점3a): the poll failed after a halt was observed — the
    // status list is empty, but the unconfirmed release must keep the badge
    // pending and say so in the panel.
    const { rerender } = render(<ProviderAccountSettings
      accounts={[account]}
      runtimeStatuses={[]}
      runtimeStatusLoadState="unavailable"
      unresolvedProtectionHolds={["KORAIL"]}
      onSave={vi.fn()}
      onDelete={vi.fn()}
    />);
    const card = within(screen.getByRole("region", { name: "KORAIL 계정" }));
    expect(card.getByText("로그인 확인 보류")).toBeTruthy();
    expect(card.getByText(/보호 조치가 풀렸는지 확인하지 못해/)).toBeTruthy();
    expect(card.queryByText(/기존 로그인으로 예매할 수 있는지 알 수 없습니다/)).toBeNull();

    // Without an observed hold, show only the failed status check.
    rerender(<ProviderAccountSettings
      accounts={[account]}
      runtimeStatuses={[]}
      runtimeStatusLoadState="unavailable"
      unresolvedProtectionHolds={[]}
      onSave={vi.fn()}
      onDelete={vi.fn()}
    />);
    const plainCard = within(screen.getByRole("region", { name: "KORAIL 계정" }));
    expect(plainCard.getByText(/기존 로그인으로 예매할 수 있는지 알 수 없습니다/)).toBeTruthy();
    expect(plainCard.queryByText("로그인 확인 보류")).toBeNull();
  });
});
