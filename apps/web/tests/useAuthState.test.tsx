import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

const authApi = vi.hoisted(() => ({
  getAuthStatus: vi.fn(),
}));

vi.mock("../src/shared/lib/runtimeConfig", () => ({ DEMO_MODE: false }));
vi.mock("../src/api/auth", () => authApi);

import { useAuthState } from "../src/features/auth/useAuthState";

afterEach(() => {
  vi.clearAllMocks();
});

describe("useAuthState", () => {
  it("does not disguise a status failure as configured and recovers on retry", async () => {
    authApi.getAuthStatus
      .mockRejectedValueOnce(new Error("상태 조회 실패"))
      .mockResolvedValueOnce({ configured: false, authenticated: false, registration_allowed: true });

    const { result } = renderHook(() => useAuthState());

    await waitFor(() => expect(result.current.auth.error).toBe("상태 조회 실패"));
    expect(result.current.auth.configured).toBe(false);
    expect(result.current.auth.registrationAllowed).toBe(false);

    await act(async () => {
      await result.current.retryAuthStatus();
    });

    expect(result.current.auth).toMatchObject({
      loading: false,
      configured: false,
      authenticated: false,
      registrationAllowed: true,
      error: null,
    });
  });
});

it("recognizes the OIDC policy and rejects unknown authentication modes", async () => {
  const status = { configured: true, authenticated: false, registration_allowed: false };
  authApi.getAuthStatus
    .mockResolvedValueOnce({ ...status, auth_mode: "oidc" })
    .mockResolvedValueOnce({ ...status, auth_mode: "unknown" });
  const { result } = renderHook(() => useAuthState());
  await waitFor(() => expect(result.current.auth.authMode).toBe("oidc"));
  await act(async () => { await result.current.retryAuthStatus(); });
  expect(result.current.auth.error).toBeTruthy();
  expect(result.current.auth.authenticated).toBe(false);
});

it("refreshes the login method after a different device changes the policy", async () => {
  const status = { configured: true, authenticated: true, registration_allowed: false };
  authApi.getAuthStatus
    .mockResolvedValueOnce({ ...status, auth_mode: "local" })
    .mockResolvedValueOnce({ ...status, authenticated: false, auth_mode: "oidc" });
  const { result } = renderHook(() => useAuthState());
  await waitFor(() => expect(result.current.auth.authenticated).toBe(true));
  act(() => { result.current.markUnauthenticated(); });
  expect(result.current.auth.authenticated).toBe(false);
  await waitFor(() => expect(result.current.auth.authMode).toBe("oidc"));
});
