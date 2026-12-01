import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const liveApi = vi.hoisted(() => ({
  fetchWatches: vi.fn(),
  fetchNotificationChannels: vi.fn(),
  getAuthStatus: vi.fn(),
  subscribeToEvents: vi.fn(),
}));

const providerAccountsApi = vi.hoisted(() => ({
  fetchProviderAccounts: vi.fn(),
  saveProviderAccount: vi.fn(),
  deleteProviderAccount: vi.fn(),
}));

const runtimeApi = vi.hoisted(() => ({
  fetchProviderRuntimeStatuses: vi.fn(),
}));

vi.mock("../src/shared/lib/runtimeConfig", () => ({ DEMO_MODE: false }));

vi.mock("../src/api/watches", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../src/api/watches")>();
  return { ...actual, fetchWatches: liveApi.fetchWatches };
});

vi.mock("../src/api/auth", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../src/api/auth")>();
  return { ...actual, getAuthStatus: liveApi.getAuthStatus };
});

vi.mock("../src/api/notifications", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../src/api/notifications")>();
  return { ...actual, fetchNotificationChannels: liveApi.fetchNotificationChannels };
});

vi.mock("../src/api/events", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../src/api/events")>();
  return { ...actual, subscribeToEvents: liveApi.subscribeToEvents };
});

vi.mock("../src/api/uiPreferences", () => ({
  DEFAULT_SEAT_OBSERVATION_INTERVAL_SECONDS: 5,
  MIN_SEAT_OBSERVATION_INTERVAL_SECONDS: 1,
  MAX_SEAT_OBSERVATION_INTERVAL_SECONDS: 600,
  fetchUiPreferences: vi.fn().mockResolvedValue({
    seatObservationIntervalSeconds: 5,
    updatedAt: "2026-07-31T00:00:00Z",
  }),
  updateUiPreferences: vi.fn(),
}));

vi.mock("../src/api/providerAccounts", () => ({
  fetchProviderAccounts: providerAccountsApi.fetchProviderAccounts,
  saveProviderAccount: providerAccountsApi.saveProviderAccount,
  deleteProviderAccount: providerAccountsApi.deleteProviderAccount,
}));

vi.mock("../src/api/providerRuntime", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../src/api/providerRuntime")>();
  return { ...actual, fetchProviderRuntimeStatuses: runtimeApi.fetchProviderRuntimeStatuses };
});

import { App } from "../src/App";

const originalVisibilityDescriptor = Object.getOwnPropertyDescriptor(document, "visibilityState");

function setVisibility(value: "hidden" | "visible"): void {
  Object.defineProperty(document, "visibilityState", {
    configurable: true,
    value,
  });
  document.dispatchEvent(new Event("visibilitychange"));
}

function navigateTo(name: string): void {
  const button = screen.getAllByRole("button", { name }).at(0);
  if (!button) throw new Error(`${name} 탐색 버튼을 찾지 못했습니다.`);
  fireEvent.click(button);
}

describe("App provider runtime polling scope", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.localStorage.clear();
    liveApi.getAuthStatus.mockResolvedValue({
      configured: true,
      authenticated: true,
      registration_allowed: false,
    });
    liveApi.fetchWatches.mockResolvedValue([]);
    liveApi.fetchNotificationChannels.mockResolvedValue([]);
    liveApi.subscribeToEvents.mockReturnValue(() => undefined);
    providerAccountsApi.fetchProviderAccounts.mockResolvedValue([]);
    runtimeApi.fetchProviderRuntimeStatuses.mockResolvedValue([]);
  });

  afterEach(() => {
    if (originalVisibilityDescriptor) {
      Object.defineProperty(document, "visibilityState", originalVisibilityDescriptor);
    } else {
      delete (document as unknown as Record<string, unknown>).visibilityState;
    }
  });

  it("keeps the new-wait protection state fresh without visiting settings and re-checks on tab return", async () => {
    render(<App />);
    // Home keeps the historical single load: the new-wait fail-closed decision
    // must not turn every screen into a poller.
    await waitFor(() => expect(runtimeApi.fetchProviderRuntimeStatuses).toHaveBeenCalledOnce());
    runtimeApi.fetchProviderRuntimeStatuses.mockClear();

    await act(async () => {
      await Promise.resolve();
    });
    expect(runtimeApi.fetchProviderRuntimeStatuses).not.toHaveBeenCalled();

    navigateTo("새 대기");
    await screen.findByRole("heading", { name: "어디로 떠나세요?" });
    await waitFor(() => expect(runtimeApi.fetchProviderRuntimeStatuses).toHaveBeenCalledOnce());
    runtimeApi.fetchProviderRuntimeStatuses.mockClear();

    act(() => setVisibility("hidden"));
    await act(async () => {
      await Promise.resolve();
    });
    expect(runtimeApi.fetchProviderRuntimeStatuses).not.toHaveBeenCalled();

    await act(async () => {
      setVisibility("visible");
      await Promise.resolve();
    });
    await waitFor(() => expect(runtimeApi.fetchProviderRuntimeStatuses).toHaveBeenCalledOnce());
  });

  it("stops polling the runtime status again after leaving the new-wait screen", async () => {
    render(<App />);
    await waitFor(() => expect(runtimeApi.fetchProviderRuntimeStatuses).toHaveBeenCalledOnce());

    navigateTo("새 대기");
    await screen.findByRole("heading", { name: "어디로 떠나세요?" });
    await waitFor(() => expect(runtimeApi.fetchProviderRuntimeStatuses).toHaveBeenCalledTimes(2));

    navigateTo("홈");
    await screen.findByText("활동 중인 대기");
    runtimeApi.fetchProviderRuntimeStatuses.mockClear();

    navigateTo("내 예약");
    await screen.findByRole("heading", { name: "내 예약", level: 1 });
    navigateTo("홈");
    await screen.findByText("활동 중인 대기");
    await act(async () => {
      await Promise.resolve();
    });
    expect(runtimeApi.fetchProviderRuntimeStatuses).not.toHaveBeenCalled();
  });
});
