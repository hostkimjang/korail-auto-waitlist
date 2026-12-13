import { useId } from "react";

export interface LocalCredentials {
  username: string;
  password: string;
  confirmation: string;
}

export const EMPTY_LOCAL: LocalCredentials = { username: "", password: "", confirmation: "" };
const USERNAME = /^[a-zA-Z0-9][a-zA-Z0-9._-]{2,63}$/;

export function validLocalCredentials(draft: LocalCredentials, initial: boolean): boolean {
  return draft.password.length >= 12 && draft.password.length <= 128
    && (!initial || (USERNAME.test(draft.username) && draft.password === draft.confirmation));
}

interface AdminSsoLocalCredentialsProps {
  initial: boolean;
  draft: LocalCredentials;
  onChange: (next: LocalCredentials) => void;
}

export function AdminSsoLocalCredentials({ initial, draft, onChange }: AdminSsoLocalCredentialsProps) {
  const id = useId();
  const mismatch = draft.confirmation !== "" && draft.confirmation !== draft.password;
  return (
    <>
      {initial && (
        <>
          <label className="field server-settings-input">
            <span>새 로컬 관리자 ID</span>
            <input
              type="text" required autoComplete="username" autoCapitalize="off" spellCheck={false}
              minLength={3} maxLength={64} value={draft.username}
              aria-invalid={!!draft.username && !USERNAME.test(draft.username)}
              aria-describedby={id + "-username"}
              onChange={(event) => onChange({ ...draft, username: event.target.value })}
            />
          </label>
          <p id={id + "-username"} className="server-settings-help">
            영문자나 숫자로 시작하는 3~64자입니다. 점, 밑줄, 하이픈도 사용할 수 있습니다.
          </p>
        </>
      )}
      <label className="field server-settings-input">
        <span>{initial ? "새 로컬 비밀번호" : "로컬 관리자 비밀번호 확인"}</span>
        <input
          type="password" required minLength={12} maxLength={128}
          autoComplete={initial ? "new-password" : "current-password"}
          aria-describedby={initial ? id + "-password" : undefined}
          value={draft.password} onChange={(event) => onChange({ ...draft, password: event.target.value })}
        />
      </label>
      {initial && (
        <>
          <p id={id + "-password"} className="server-settings-help">다른 곳에서 사용하지 않는 12~128자의 비밀번호를 입력하세요.</p>
          <label className="field server-settings-input">
            <span>새 로컬 비밀번호 확인</span>
            <input
              type="password" required minLength={12} maxLength={128} autoComplete="new-password"
              aria-invalid={mismatch} aria-describedby={mismatch ? id + "-mismatch" : undefined}
              value={draft.confirmation} onChange={(event) => onChange({ ...draft, confirmation: event.target.value })}
            />
          </label>
          {mismatch && <p id={id + "-mismatch"} className="server-settings-error">입력한 두 비밀번호가 다릅니다.</p>}
        </>
      )}
    </>
  );
}
