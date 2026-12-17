import { Key, Trash } from "@phosphor-icons/react";
import { useState } from "react";

import type { ProviderRuntimeStatus } from "../../api/providerRuntime";
import type {
  ProviderAccount,
  ProviderAccountCredentialInput,
  ProviderLoginMethod,
  RailProvider,
} from "../../api/providerAccounts";
import {
  formatNextLoginAttempt,
  formatRuntimeLocalReuseWindow,
  formatRuntimeVerifiedAge,
  providerRuntimeStatusPresentation,
  runtimeLoadPresentation,
  type ProviderRuntimeStatusLoadState,
} from "./providerRuntimeStatus";
import {
  currentCredentialVersionOf,
  isRuntimeLocalReuseWindowOpen,
  isRuntimeReusableForCredential,
  protectionRequiresLogin,
} from "../../shared/lib/providerProtection";
import { StatusPill } from "../../shared/ui/StatusPill";
import { loginWaitReasons } from "./providerLoginWait";
import "./providerRuntimeStatus.css";

export interface ProviderAccountSettingsProps {
  accounts: ReadonlyArray<ProviderAccount>;
  runtimeStatuses?: ReadonlyArray<ProviderRuntimeStatus>;
  runtimeStatusLoadState?: ProviderRuntimeStatusLoadState;
  /**
   * Holds observed earlier whose release a failed runtime-status poll could not
   * confirm. The badge keeps "보류" while holds are unresolved even though the
   * status list is temporarily empty; only a re-confirmed release clears it.
   */
  unresolvedProtectionHolds?: ReadonlyArray<RailProvider>;
  loading?: boolean;
  pendingProvider?: RailProvider | null;
  onSave: (provider: RailProvider, input: ProviderAccountCredentialInput) => Promise<void>;
  onDelete: (provider: RailProvider) => Promise<void>;
}

const providerLabels: Record<RailProvider, string> = {
  KORAIL: "KORAIL",
  SRT: "SRT",
};

// Subject particles follow how each name is read aloud (코레일, 에스알티).
const providerSubjects: Record<RailProvider, string> = {
  KORAIL: "KORAIL이",
  SRT: "SRT가",
};

const statusLabels: Record<ProviderAccount["lastAuthStatus"], string> = {
  not_checked: "로그인 미확인",
  authenticated: "이전 로그인 성공",
  auth_required: "로그인 정보 확인 필요",
  provider_blocked: "철도사 로그인 제한",
  failed: "로그인 확인 실패",
};

function accountStatus(
  account: ProviderAccount,
  runtime: ProviderRuntimeStatus | null,
  holdReleaseUnconfirmed: boolean,
) {
  if (!account.configured) return { label: "연결 안 됨", tone: "neutral" };
  if (protectionRequiresLogin(runtime, holdReleaseUnconfirmed)) {
    return { label: "로그인 확인 보류", tone: "warning" };
  }
  if (!account.enabled) return { label: "계정 사용 중지", tone: "neutral" };
  // Stored success alone says nothing about the current server login.
  if (account.lastAuthStatus === "authenticated" && runtime
    && isRuntimeReusableForCredential(runtime, currentCredentialVersionOf(account))) {
    return { label: "로그인 확인됨", tone: "ready" };
  }
  if (runtime?.nextLoginAttemptSeconds) return { label: "재시도 대기", tone: "warning" };
  return {
    label: statusLabels[account.lastAuthStatus],
    tone: account.lastAuthStatus === "authenticated" ? "neutral" : "warning",
  };
}

const loginMethodLabels: Record<ProviderLoginMethod, string> = {
  membership_number: "회원번호",
  email: "이메일",
  phone: "휴대전화",
};

const loginMethods = Object.keys(loginMethodLabels) as ProviderLoginMethod[];

interface CredentialDraft {
  loginMethod: ProviderLoginMethod;
  loginId: string;
  password: string;
}

const emptyDraft = (loginMethod: ProviderLoginMethod = "membership_number"): CredentialDraft => ({
  loginMethod,
  loginId: "",
  password: "",
});

function loginFieldContract(loginMethod: ProviderLoginMethod): {
  inputMode: "email" | "numeric" | "tel";
  label: string;
  placeholder: string;
  type: "email" | "tel" | "text";
} {
  if (loginMethod === "email") {
    return {
      inputMode: "email",
      label: "이메일 주소",
      placeholder: "name@example.com",
      type: "email",
    };
  }
  if (loginMethod === "phone") {
    return {
      inputMode: "tel",
      label: "휴대전화 번호",
      placeholder: "010-1234-5678",
      type: "tel",
    };
  }
  return {
    inputMode: "numeric",
    label: "회원번호",
    placeholder: "회원번호를 입력하세요",
    type: "text",
  };
}

function validateDraft(draft: CredentialDraft): string | null {
  const loginId = draft.loginId.trim();
  if (!loginId || !draft.password) {
    const field = loginFieldContract(draft.loginMethod).label;
    return `${field}와 비밀번호를 모두 입력해 주세요.`;
  }
  if (draft.loginMethod === "email" && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(loginId)) {
    return "올바른 이메일 주소를 입력해 주세요.";
  }
  if (draft.loginMethod === "phone") {
    const digits = loginId.replace(/\D/g, "");
    if (digits.length < 10 || digits.length > 11) {
      return "휴대전화 번호를 확인해 주세요.";
    }
  }
  return null;
}

function emptyAccount(provider: RailProvider): ProviderAccount {
  return {
    provider,
    configured: false,
    enabled: false,
    loginMethod: null,
    maskedLoginId: null,
    credentialVersion: 0,
    lastAuthStatus: "not_checked",
    lastAuthenticatedAt: null,
    updatedAt: null,
  };
}

export function ProviderAccountSettings({
  accounts,
  runtimeStatuses = [],
  runtimeStatusLoadState,
  unresolvedProtectionHolds = [],
  loading = false,
  pendingProvider = null,
  onSave,
  onDelete,
}: ProviderAccountSettingsProps) {
  const effectiveRuntimeLoadState = runtimeStatusLoadState
    ?? (runtimeStatuses.length > 0 ? "ready" : "idle");
  const [editing, setEditing] = useState<RailProvider | null>(null);
  const [drafts, setDrafts] = useState<Record<RailProvider, CredentialDraft>>({
    KORAIL: emptyDraft(),
    SRT: emptyDraft(),
  });
  const [errors, setErrors] = useState<Partial<Record<RailProvider, string>>>({});

  const updateDraft = (provider: RailProvider, update: Partial<CredentialDraft>): void => {
    setDrafts((current) => ({
      ...current,
      [provider]: { ...current[provider], ...update },
    }));
  };

  const beginEdit = (provider: RailProvider): void => {
    const account = accounts.find((item) => item.provider === provider);
    setEditing(provider);
    setDrafts((current) => ({
      ...current,
      [provider]: emptyDraft(account?.loginMethod ?? "membership_number"),
    }));
    setErrors((current) => ({ ...current, [provider]: undefined }));
  };

  const save = async (provider: RailProvider): Promise<void> => {
    const draft = drafts[provider];
    const validationError = validateDraft(draft);
    if (validationError) {
      setErrors((current) => ({ ...current, [provider]: validationError }));
      return;
    }
    setErrors((current) => ({ ...current, [provider]: undefined }));
    try {
      await onSave(provider, {
        loginMethod: draft.loginMethod,
        loginId: draft.loginId.trim(),
        password: draft.password,
        enabled: true,
      });
      setDrafts((current) => ({ ...current, [provider]: emptyDraft(draft.loginMethod) }));
      setEditing(null);
    } catch (reason) {
      updateDraft(provider, { password: "" });
      setErrors((current) => ({
        ...current,
        [provider]: reason instanceof Error
          ? reason.message
          : "로그인 정보를 확인하지 못해 저장하지 않았습니다.",
      }));
    }
  };

  const remove = async (provider: RailProvider): Promise<void> => {
    setErrors((current) => ({ ...current, [provider]: undefined }));
    try {
      await onDelete(provider);
      if (editing === provider) setEditing(null);
    } catch (reason) {
      setErrors((current) => ({
        ...current,
        [provider]: reason instanceof Error
          ? reason.message
          : "저장한 로그인 정보를 삭제하지 못했습니다.",
      }));
    }
  };

  return (
    <div
      className="provider-account-settings"
      aria-busy={loading || effectiveRuntimeLoadState === "loading" || undefined}
    >
      {loading ? <p role="status">철도 계정 상태를 불러오는 중…</p> : null}
      {(["KORAIL", "SRT"] as const).map((provider) => {
        const account = accounts.find((item) => item.provider === provider) ?? emptyAccount(provider);
        const runtimeStatus = runtimeStatuses.find((item) => item.provider === provider) ?? null;
        const currentCredentialVersion = currentCredentialVersionOf(account);
        const verifiedRuntimeStatus = effectiveRuntimeLoadState === "ready"
          ? runtimeStatus
          : null;
        const holdReleaseUnconfirmed = unresolvedProtectionHolds.includes(provider);
        const releaseUnknown = holdReleaseUnconfirmed && !verifiedRuntimeStatus?.protectionHalted;
        const runtimePresentation = releaseUnknown
          ? { label: "보호 해제 미확인", tone: "warning" as const }
          : verifiedRuntimeStatus
            ? providerRuntimeStatusPresentation(verifiedRuntimeStatus, currentCredentialVersion)
            : runtimeLoadPresentation[effectiveRuntimeLoadState];
        const sameCredential = currentCredentialVersion !== null
          && verifiedRuntimeStatus?.credentialGeneration === String(currentCredentialVersion);
        const status = accountStatus(account, verifiedRuntimeStatus, holdReleaseUnconfirmed);
        // The window row reports adapter-local telemetry only. A stale manager verification
        // verdict must not render an open reuse window as unusable.
        const runtimeLocalWindowOpen = verifiedRuntimeStatus !== null
          && isRuntimeLocalReuseWindowOpen(verifiedRuntimeStatus, currentCredentialVersion);
        const isPending = pendingProvider === provider;
        const isEditing = editing === provider || !account.configured;
        const draft = drafts[provider];
        const loginField = loginFieldContract(draft.loginMethod);
        return (
          <section className="provider-account-card" key={provider} aria-labelledby={`provider-account-${provider}`}>
            <header>
              <h3 id={`provider-account-${provider}`}>
                <span className={`provider-chip ${provider === "SRT" ? "provider-srt" : "provider-korail"}`}>
                  {providerLabels[provider]}
                </span> 계정
              </h3>
              <StatusPill status={status.tone}>{status.label}</StatusPill>
            </header>
            <div
              className="provider-runtime-status"
              aria-live="polite"
            >
              <div className="provider-runtime-status-heading">
                <span>서버 로그인</span>
                <StatusPill status={runtimePresentation.tone}>{runtimePresentation.label}</StatusPill>
              </div>
              <p className="provider-runtime-status-details">
                {releaseUnknown ? (
                  "운영사의 보호 조치가 풀렸는지 확인하지 못해 로그인 확인을 보류했습니다."
                ) : effectiveRuntimeLoadState === "unavailable" ? (
                  "서버의 로그인 상태를 확인하지 못했습니다. 기존 로그인으로 예매할 수 있는지 알 수 없습니다."
                ) : verifiedRuntimeStatus?.protectionHalted ? (
                  <>
                    <span>{providerSubjects[provider]} 자동 로그인을 제한해 좌석 확인을 잠시 멈췄습니다. 로그인에 성공하면 좌석 확인을 재개합니다.</span>
                    <span>{formatNextLoginAttempt(verifiedRuntimeStatus.nextLoginAttemptSeconds)}</span>
                  </>
                ) : verifiedRuntimeStatus ? (
                  <>
                    {sameCredential && (
                      <span>최근 로그인 확인: {formatRuntimeVerifiedAge(verifiedRuntimeStatus.lastVerifiedAgeSeconds)}</span>
                    )}
                    <span>{formatRuntimeLocalReuseWindow(
                      sameCredential || verifiedRuntimeStatus.credentialGeneration === null
                        ? verifiedRuntimeStatus.localReuseRemainingSeconds : null,
                      runtimeLocalWindowOpen,
                    )}</span>
                    {verifiedRuntimeStatus.nextLoginAttemptSeconds ? (
                      <>
                        <span>{formatNextLoginAttempt(verifiedRuntimeStatus.nextLoginAttemptSeconds)}</span>
                        {verifiedRuntimeStatus.loginCooldownReason && (
                          <span>대기 사유: {loginWaitReasons[verifiedRuntimeStatus.loginCooldownReason]}</span>
                        )}
                      </>
                    ) : null}
                  </>
                ) : effectiveRuntimeLoadState === "loading" ? (
                  "서버의 로그인 상태를 확인하고 있습니다."
                ) : effectiveRuntimeLoadState === "ready" ? (
                  "이 철도사의 로그인 상태를 알 수 없습니다."
                ) : (
                  "서버의 로그인 상태를 아직 확인하지 않았습니다."
                )}
              </p>
            </div>
            {account.configured && !isEditing ? (
              <div className="provider-account-summary">
                <div className="provider-account-summary-grid">
                  <div><span>로그인 방식</span><strong>{loginMethodLabels[account.loginMethod ?? "membership_number"]}</strong></div>
                  <div><span>저장된 계정</span><strong>{account.maskedLoginId ?? "아이디 표시 불가"}</strong></div>
                </div>
                <div className="provider-account-actions">
                  <button className="button button-outline" type="button" disabled={isPending} onClick={() => beginEdit(provider)}><Key aria-hidden="true" />로그인 정보 변경</button>
                  <button className="button button-ghost provider-account-delete" type="button" disabled={isPending} onClick={() => remove(provider)}><Trash aria-hidden="true" />저장한 로그인 정보 삭제</button>
                </div>
              </div>
            ) : (
              <div
                className="provider-account-editor"
                data-form-type="other"
                data-lpignore="true"
                data-1p-ignore="true"
              >
                <fieldset className="provider-login-methods">
                  <legend>로그인 방식</legend>
                  <div>
                    {loginMethods.map((loginMethod) => (
                      <label key={loginMethod} className={draft.loginMethod === loginMethod ? "is-selected" : ""}>
                        <input
                          type="radio"
                          name={`provider-login-method-${provider}`}
                          value={loginMethod}
                          checked={draft.loginMethod === loginMethod}
                          disabled={isPending}
                          onChange={() => updateDraft(provider, { loginMethod, loginId: "" })}
                        />
                        <span>{loginMethodLabels[loginMethod]}</span>
                      </label>
                    ))}
                  </div>
                </fieldset>
                <label>
                  <span>{loginField.label}</span>
                  <input
                    type={loginField.type}
                    inputMode={loginField.inputMode}
                    name={`provider-login-id-${provider.toLowerCase()}`}
                    value={draft.loginId}
                    placeholder={loginField.placeholder}
                    onChange={(event) => updateDraft(provider, { loginId: event.target.value })}
                    autoComplete="off"
                    data-lpignore="true"
                    data-1p-ignore="true"
                    disabled={isPending}
                  />
                </label>
                <label>
                  <span>비밀번호</span>
                  <input
                    type="password"
                    name={`provider-password-${provider.toLowerCase()}`}
                    value={draft.password}
                    onChange={(event) => updateDraft(provider, { password: event.target.value })}
                    autoComplete="new-password"
                    data-lpignore="true"
                    data-1p-ignore="true"
                    disabled={isPending}
                  />
                </label>
                <p>로그인에 성공하면 비밀번호를 암호화해 저장합니다. 저장한 비밀번호는 다시 표시하지 않습니다. 카카오·애플·비회원 로그인은 지원하지 않습니다.</p>
                {errors[provider] ? <p className="provider-account-error" role="alert">{errors[provider]}</p> : null}
                <div className="provider-account-actions">
                  {account.configured ? <button className="button button-ghost" type="button" disabled={isPending} onClick={() => setEditing(null)}>취소</button> : null}
                  <button className="button button-primary" type="button" disabled={isPending} onClick={() => save(provider)}>{isPending ? "로그인 확인 중…" : "로그인 확인 후 저장"}</button>
                </div>
              </div>
            )}
          </section>
        );
      })}
    </div>
  );
}
