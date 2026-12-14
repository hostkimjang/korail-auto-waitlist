import { useEffect, useRef, useState } from "react";

import {
  changeAdminSso,
  fetchAdminSsoSettings,
  type AdminSsoChange,
  type AdminSsoSettings,
} from "../../api/adminSso";
import { ApiError } from "../../api/client";
import { managementAuthorizationError, serverDetail } from "./managementRequestErrors";

type LoadState =
  | { status: "loading" }
  | { status: "error"; message: string }
  | { status: "ready"; settings: AdminSsoSettings };

function failure(cause: unknown): string {
  if (cause instanceof ApiError) {
    switch (serverDetail(cause.detail)) {
      case "local_password_invalid": return "로컬 관리자 비밀번호를 확인해 주세요.";
      case "local_password_required": return "로컬 관리자 ID와 비밀번호를 먼저 설정해 주세요.";
      case "invalid_initial_password": return "새 로컬 관리자 ID와 비밀번호를 확인해 주세요.";
      case "sso_https_required": return "서버에 등록한 HTTPS 주소에서 다시 시도해 주세요.";
      case "sso_verification_unavailable": return "OIDC 공급자 정보를 확인할 수 없습니다. 발급자 URL과 공급자의 지원 기능을 확인해 주세요.";
      case "sso_issuer_rejected": return "발급자 주소를 확인해 주세요. 사설망 또는 443 이외 포트에서는 서버의 OIDC_ISSUER_URL과 일치해야 합니다.";
      case "sso_settings_changed": return "다른 화면에서 설정이 바뀌었습니다. 다시 불러온 뒤 확인해 주세요.";
    }
    if (cause.status === 422) return "발급자 URL과 클라이언트 정보, 관리자 식별자를 확인해 주세요.";
    if (cause.status === 429) return "요청이 많습니다. 1분 뒤 다시 시도해 주세요.";
    const message = managementAuthorizationError(cause, {
      request: "SSO 설정 변경", retryAfterLogin: "다시 시도해 주세요.",
    });
    if (message) return message;
  }
  return "요청 결과를 확인할 수 없습니다. 설정을 다시 불러와 주세요.";
}

export function useAdminSso() {
  const [state, setState] = useState<LoadState>({ status: "loading" });
  const [attempt, setAttempt] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const sending = useRef(false);

  useEffect(() => {
    const controller = new AbortController();
    void fetchAdminSsoSettings(controller.signal).then(
      (settings) => {
        if (!controller.signal.aborted) setState({ status: "ready", settings });
      },
      (cause: unknown) => {
        if (!controller.signal.aborted) setState({ status: "error", message: failure(cause) });
      },
    );
    return () => controller.abort();
  }, [attempt]);

  function reload(): void {
    setState({ status: "loading" });
    setError(null);
    setAttempt((value) => value + 1);
  }

  async function submit(change: AdminSsoChange): Promise<void> {
    if (state.status !== "ready" || sending.current) return;
    sending.current = true;
    setBusy(true);
    setSaved(false);
    setError(null);
    try {
      const result = await changeAdminSso(state.settings, change);
      if (result.action === "verify") {
        window.location.assign(result.authorizationUrl);
        return;
      }
      setSaved(true);
      reload();
    } catch (cause) {
      setError(failure(cause));
    }
    setBusy(false);
    sending.current = false;
  }

  return { state, busy, error, saved, reload, submit };
}
