import { useCallback, useEffect, useRef, useState } from "react";

import { getAuthStatus } from "../../api/auth";
import { DEMO_MODE } from "../../shared/lib/runtimeConfig";

export interface AuthState {
  authMode?: "local" | "oidc";
  loading: boolean;
  configured: boolean;
  authenticated: boolean;
  registrationAllowed: boolean;
  demo: boolean;
  error: string | null;
}

interface AuthStatusPayload {
  authMode: "local" | "oidc";
  configured: boolean;
  authenticated: boolean;
  registrationAllowed: boolean;
}

const demoAuthState: AuthState = {
  loading: false,
  configured: true,
  authenticated: true,
  registrationAllowed: false,
  demo: true,
  error: null,
};

const initialAuthState: AuthState = DEMO_MODE
  ? demoAuthState
  : {
      loading: true,
      configured: false,
      authenticated: false,
      registrationAllowed: false,
      demo: false,
      error: null,
    };

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function normalizeAuthStatus(payload: unknown): AuthStatusPayload {
  if (
    !isRecord(payload)
    || (payload.auth_mode !== undefined && payload.auth_mode !== "local" && payload.auth_mode !== "oidc")
    || typeof payload.configured !== "boolean"
    || typeof payload.authenticated !== "boolean"
    || typeof payload.registration_allowed !== "boolean"
  ) {
    throw new Error("관리자 설정 상태 응답을 확인할 수 없습니다.");
  }

  return {
    authMode: payload.auth_mode ?? "local",
    configured: payload.configured,
    authenticated: payload.authenticated,
    registrationAllowed: payload.registration_allowed,
  };
}

function errorMessage(reason: unknown): string {
  return reason instanceof Error && reason.message
    ? reason.message
    : "관리자 설정 상태를 확인하지 못했습니다.";
}

export function useAuthState() {
  const [auth, setAuth] = useState<AuthState>(initialAuthState);
  const requestSequence = useRef(0);

  const loadAuthStatus = useCallback((staySignedOut = false): Promise<void> => {
    const requestId = ++requestSequence.current;
    return getAuthStatus().then(normalizeAuthStatus).then(
      (status) => {
        if (requestId !== requestSequence.current) return;
        setAuth({
          ...status,
          authenticated: !staySignedOut && status.authenticated,
          loading: false,
          demo: false,
          error: null,
        });
      },
      (reason: unknown) => {
        if (requestId !== requestSequence.current) return;
        setAuth({ ...initialAuthState, loading: false, error: errorMessage(reason) });
      },
    );
  }, []);

  useEffect(() => {
    if (DEMO_MODE) return undefined;
    void loadAuthStatus();
    return () => {
      requestSequence.current += 1;
    };
  }, [loadAuthStatus]);

  const retryAuthStatus = useCallback(async (): Promise<void> => {
    if (DEMO_MODE) return;
    setAuth((current) => ({ ...current, loading: true, error: null }));
    await loadAuthStatus();
  }, [loadAuthStatus]);

  const markAuthenticated = useCallback((): void => {
    setAuth((current) => ({
      ...current,
      loading: false,
      configured: true,
      authenticated: true,
      registrationAllowed: false,
      error: null,
    }));
  }, []);

  const markUnauthenticated = useCallback((): void => {
    setAuth((current) => ({ ...current, authenticated: false, loading: !DEMO_MODE }));
    // A policy switch on another device can revoke this session. Re-read the login
    // method without letting a failed logout sign the user straight back in.
    if (!DEMO_MODE) void loadAuthStatus(true);
  }, [loadAuthStatus]);

  return { auth, markAuthenticated, markUnauthenticated, retryAuthStatus };
}
