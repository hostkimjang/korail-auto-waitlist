import { useId, useState } from "react";
import { ShieldCheck } from "@phosphor-icons/react";

import {
  CALLBACK_PATH,
  LOGOUT_PATH,
  validIssuer,
  type AdminSsoChange,
  type AdminSsoSettings as Snapshot,
} from "../../api/adminSso";
import { StatusPill } from "../../shared/ui/StatusPill";
import { AdminSsoLocalCredentials, EMPTY_LOCAL, validLocalCredentials } from "./AdminSsoLocalCredentials";
import { useAdminSso } from "./useAdminSso";
import "./serverSettings.css";
import "./adminSso.css";

interface SsoFormProps {
  settings: Snapshot;
  busy: boolean;
  onSubmit: (change: AdminSsoChange) => Promise<void>;
}

function SsoForm({ settings, busy, onSubmit }: SsoFormProps) {
  const id = useId();
  const [enabled, setEnabled] = useState(settings.enabled);
  const [editing, setEditing] = useState(false);
  const [issuer, setIssuer] = useState(settings.issuerUrl);
  const [client, setClient] = useState(settings.clientId);
  const [secret, setSecret] = useState("");
  const [subject, setSubject] = useState("");
  const [local, setLocal] = useState(EMPTY_LOCAL);
  const origin = window.location.origin;
  const allowed = settings.allowedOrigins.includes(origin)
    && (!settings.enabled || origin + CALLBACK_PATH === settings.redirectUri);
  const disabling = settings.enabled && !enabled;
  const showConnection = enabled || (!settings.enabled && editing);
  const changedClient = issuer !== settings.issuerUrl || client !== settings.clientId;
  const needsSecret = changedClient || !settings.clientSecretConfigured;
  const needsSubject = changedClient || !settings.adminSubjectConfigured;
  const needsPassword = !settings.enabled || disabling;
  const firstPassword = disabling && !settings.localPasswordConfigured;
  const changed = enabled !== settings.enabled || (showConnection && (changedClient || !!secret || !!subject));
  const invalidIssuer = !!issuer && !validIssuer(issuer);
  const invalidClient = !!client && !/^[a-zA-Z0-9_.-]{1,255}$/.test(client);
  const invalidSubject = !!subject && !/^[!-~]{1,255}$/.test(subject);
  const validConnection = !!issuer && !!client && !invalidIssuer && !invalidClient && !invalidSubject
    && (!needsSecret || secret.trim() !== "") && (!needsSubject || subject !== "");
  const canSubmit = allowed && !busy && changed && (disabling || validConnection)
    && (!needsPassword || validLocalCredentials(local, firstPassword));

  function clearCredentials(): void {
    setSubject("");
    setSecret("");
    setLocal(EMPTY_LOCAL);
  }

  function reset(): void {
    clearCredentials();
    setEnabled(settings.enabled);
    setIssuer(settings.issuerUrl);
    setClient(settings.clientId);
    setEditing(false);
  }

  function submit(): void {
    if (!canSubmit) return;
    void onSubmit({
      enabled,
      localPassword: needsPassword ? local.password : "",
      ...(firstPassword ? { initialUsername: local.username } : {}),
      provider: disabling ? null : {
        issuerUrl: issuer, clientId: client, clientSecret: secret, adminSubject: subject,
      },
    });
    setLocal(EMPTY_LOCAL);
  }

  return (
    <form
      className="admin-sso"
      aria-label="관리자 SSO 설정"
      onSubmit={(event) => { event.preventDefault(); submit(); }}
    >
      <fieldset className="server-settings-group" disabled={!allowed || busy}>
        <legend>OpenID Connect (OIDC)</legend>
        <label className="server-settings-switch">
          <span className="server-settings-switch-label">SSO 사용</span>
          <span className="switch">
            <input
              type="checkbox"
              role="switch"
              checked={enabled}
              aria-describedby={id + "-mode"}
              onChange={(event) => {
                if (settings.enabled || !event.target.checked) clearCredentials();
                setEnabled(event.target.checked);
              }}
            />
            <span aria-hidden="true" />
          </span>
        </label>
        <p className="server-settings-help" id={id + "-mode"}>
          {settings.enabled && !settings.localPasswordConfigured
            ? "SSO를 끌 때 로컬 관리자 ID와 비밀번호를 처음 설정합니다."
            : "켜면 지정한 관리자 한 명만 SSO로 로그인할 수 있습니다. 끄면 연결 정보는 그대로 두고 로컬 비밀번호로 로그인합니다."}
        </p>
        {!allowed && (
          <p className="server-settings-warning">
            {settings.enabled
              ? <>SSO 설정은 <code>{settings.redirectUri.slice(0, -CALLBACK_PATH.length)}</code>에서 변경할 수 있습니다.</>
              : "SSO를 설정하려면 허용된 HTTPS 주소로 접속하세요. 서버의 보안 쿠키와 암호화 키도 설정해야 합니다."}
          </p>
        )}
        {allowed && !enabled && !settings.enabled && !editing && (
          <button className="button button-outline compact" type="button" onClick={() => setEditing(true)}>
            OIDC 연결 설정
          </button>
        )}
        {allowed && showConnection && (
          <>
            <div className="admin-sso-addresses">
              <strong>OIDC 공급자에 등록할 주소</strong>
              <span>로그인 콜백</span><code>{origin}<wbr />{CALLBACK_PATH}</code>
              <span>백채널 로그아웃</span><code>{origin}<wbr />{LOGOUT_PATH}</code>
            </div>
            <p className="server-settings-help">
              서명은 ES512, PKCE는 S256으로 설정하세요. ID 토큰의 groups 배열에 <strong>/railwait_admin</strong>을 포함하세요.
            </p>
            <label className="field server-settings-input">
              <span>발급자 URL (Issuer)</span>
              <input
                type="url" required maxLength={2048} spellCheck={false} autoComplete="off" autoCapitalize="off"
                placeholder="https://sso.example.org" value={issuer}
                aria-invalid={invalidIssuer} aria-describedby={id + "-issuer"}
                onChange={(event) => { clearCredentials(); setIssuer(event.target.value); }}
              />
            </label>
            <p id={id + "-issuer"} className={invalidIssuer ? "server-settings-error" : "server-settings-help"}>
              {invalidIssuer
                ? "공급자가 안내한 HTTPS 발급자 주소를 입력하세요. 쿼리와 #은 넣을 수 없습니다."
                : "사설망이나 443 이외 포트에서는 서버의 OIDC_ISSUER_URL에 같은 주소를 먼저 등록하세요."}
            </p>
            <label className="field server-settings-input">
              <span>클라이언트 ID</span>
              <input
                type="text" required maxLength={255} autoComplete="off" spellCheck={false} autoCapitalize="off"
                value={client} aria-invalid={invalidClient} aria-describedby={invalidClient ? id + "-client" : undefined}
                onChange={(event) => { clearCredentials(); setClient(event.target.value); }}
              />
            </label>
            {invalidClient && <p id={id + "-client"} className="server-settings-error">영문자, 숫자, 점, 밑줄, 하이픈만 입력하세요.</p>}
            {changedClient && settings.clientSecretConfigured && (
              <p className="server-settings-warning">발급자나 클라이언트 ID를 바꾸면 비밀값과 관리자 식별자를 다시 입력해야 합니다.</p>
            )}
            <div className="admin-sso-credentials">
              <label className="field server-settings-input">
                <span>클라이언트 비밀값</span>
                <input
                  type="password" required={needsSecret} maxLength={1024} value={secret} autoComplete="new-password"
                  placeholder={needsSecret ? "새 비밀값 입력" : "저장됨 · 비우면 유지"}
                  onChange={(event) => setSecret(event.target.value)}
                />
              </label>
              <label className="field server-settings-input">
                <span>관리자 식별자 (sub)</span>
                <input
                  type="password" required={needsSubject} maxLength={255} value={subject} autoComplete="new-password"
                  placeholder={needsSubject ? "ID 토큰의 sub 입력" : "저장됨 · 비우면 유지"}
                  aria-invalid={invalidSubject} aria-describedby={id + "-subject"}
                  onChange={(event) => setSubject(event.target.value)}
                />
              </label>
            </div>
            <p id={id + "-subject"} className={invalidSubject ? "server-settings-error" : "server-settings-help"}>
              {invalidSubject
                ? "공백 없이 인쇄 가능한 ASCII 문자만 입력하세요."
                : "관리자 ID 토큰의 sub를 입력하세요. 관리자를 바꾸면 기존 데이터 접근 권한도 넘어갑니다."}
            </p>
          </>
        )}
        {changed && needsPassword && (
          <AdminSsoLocalCredentials initial={firstPassword} draft={local} onChange={setLocal} />
        )}
        {changed && (
          <p className="server-settings-warning" id={id + "-review"}>
            {settings.enabled || enabled
              ? "SSO로 본인 확인을 마치면 모든 기기에서 로그아웃됩니다. 확인에 실패하면 기존 설정을 유지합니다."
              : "SSO는 꺼진 상태로 연결 정보만 저장합니다. 로그인은 SSO를 켤 때 확인합니다."}
          </p>
        )}
        {allowed && (showConnection || disabling) && (
          <div className="admin-sso-actions">
            <button type="button" className="button button-outline compact" onClick={reset} disabled={!changed && !editing}>
              취소
            </button>
            <button
              type="submit" className="button button-primary compact" disabled={!canSubmit}
              aria-describedby={changed ? id + "-review" : undefined}
            >
              {busy ? "처리 중…" : disabling ? "인증 후 SSO 끄기" : enabled ? "인증 후 적용" : "연결 정보 저장"}
            </button>
          </div>
        )}
      </fieldset>
    </form>
  );
}

export function AdminSsoSettings() {
  const { state, busy, error, saved, reload, submit } = useAdminSso();
  if (state.status === "loading") return <p role="status">관리자 로그인 설정을 불러오는 중…</p>;
  const settings = state.status === "ready" ? state.settings : null;
  const message = state.status === "error" ? state.message : error;
  return (
    <>
      {settings && (
        <>
          <div className="security-card admin-login-status">
            <ShieldCheck size={34} weight="fill" />
            <div>
              <strong>{settings.enabled ? "OpenID Connect 로그인" : "로컬 관리자 로그인"}</strong>
              <span>{settings.enabled ? "로컬 비밀번호 로그인은 꺼져 있습니다." : "비밀번호는 Argon2id 단방향 해시로 저장됩니다."}</span>
              <span>{settings.source === "web" ? "웹에서 저장한 설정이 우선합니다." : "서버 환경 설정을 사용합니다."}</span>
            </div>
            <StatusPill status="watching">보호됨</StatusPill>
          </div>
          {!saved && new URLSearchParams(window.location.search).get("sso") === "failed" && (
            <p role="alert" className="server-settings-error">본인 확인을 마치지 못했습니다. 연결 정보와 계정 권한을 확인해 주세요.</p>
          )}
          <SsoForm key={settings.revision} settings={settings} busy={busy} onSubmit={submit} />
          {saved && <p role="status">연결 정보를 저장했습니다. SSO는 꺼져 있습니다.</p>}
        </>
      )}
      {message !== null && (
        <div className="server-settings-reload">
          <p role="alert">{message}</p>
          <button type="button" className="button button-outline compact" onClick={reload} disabled={busy}>다시 불러오기</button>
        </div>
      )}
    </>
  );
}
