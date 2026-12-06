import { afterEach, describe, expect, it, vi } from "vitest";

import {
  connectBrowserPush,
  disconnectBrowserPush,
  readBrowserPushState,
  waitForServiceWorkerRegistration,
} from "../src/api/notifications";

function jsonResponse(body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  });
}

function browserPushChannel(name: string): Record<string, unknown> {
  return {
    id: "web-push-1",
    kind: "web_push",
    name,
    enabled: true,
    configured: true,
    device_key: "A".repeat(43),
    active_device_count: 1,
    created_at: "2026-08-05T00:00:00Z",
    updated_at: "2026-08-05T00:00:00Z",
  };
}

const VALID_PUBLIC_KEY = "BAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA";

function base64UrlToBytes(value: string): Uint8Array {
  const base64 = value
    .replace(/-/g, "+")
    .replace(/_/g, "/")
    .padEnd(Math.ceil(value.length / 4) * 4, "=");
  return Uint8Array.from(atob(base64), (character) => character.charCodeAt(0));
}

function staleVapidKeyBuffer(): ArrayBufferLike {
  const staleKey = base64UrlToBytes(VALID_PUBLIC_KEY);
  staleKey[1] = 1; // 서버 현재 키와 다른 두 번째 바이트: 낡은 키 시뮬레이션
  return staleKey.buffer;
}

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("browser push connection", () => {
  it("fails with a clear error instead of waiting forever for service worker readiness", async () => {
    vi.useFakeTimers();
    vi.stubGlobal("navigator", {
      serviceWorker: { ready: new Promise(() => undefined) },
    });

    const pending = waitForServiceWorkerRegistration(100);
    const assertion = expect(pending).rejects.toThrow(
      "알림 서비스를 준비하지 못했습니다. 페이지를 새로고침한 뒤 다시 시도해 주세요.",
    );
    await vi.advanceTimersByTimeAsync(100);
    await assertion;
  });

  it("registers the service worker when local development has not registered it yet", async () => {
    const subscription = {
      endpoint: "https://push.example/subscription",
      toJSON: () => ({ endpoint: "https://push.example/subscription" }),
    };
    const registration = {
      pushManager: {
        getSubscription: vi.fn().mockResolvedValue(null),
        subscribe: vi.fn().mockResolvedValue(subscription),
      },
    };
    const serviceWorker = {
      getRegistration: vi.fn().mockResolvedValue(undefined),
      register: vi.fn().mockResolvedValue(registration),
      ready: Promise.resolve(registration),
    };
    const requestPermission = vi.fn().mockResolvedValue("granted");
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse({ public_key: VALID_PUBLIC_KEY }))
      .mockResolvedValueOnce(jsonResponse(browserPushChannel("이 브라우저")));
    vi.stubGlobal("navigator", { serviceWorker });
    vi.stubGlobal("PushManager", class PushManager {});
    vi.stubGlobal("Notification", { requestPermission });
    vi.stubGlobal("fetch", fetchMock);

    const result = await connectBrowserPush();

    expect(serviceWorker.register).toHaveBeenCalledWith("/sw.js");
    expect(requestPermission).toHaveBeenCalledOnce();
    expect(registration.pushManager.subscribe).toHaveBeenCalledWith(expect.objectContaining({
      userVisibleOnly: true,
      applicationServerKey: expect.any(Uint8Array),
    }));
    expect(result).toMatchObject({ id: "web-push-1", enabled: true });
  });

  it("reuses the current OS subscription and upserts it without replacing another device", async () => {
    const subscription = {
      endpoint: "https://push.example/existing",
      toJSON: () => ({ endpoint: "https://push.example/existing" }),
    };
    const registration = {
      pushManager: {
        getSubscription: vi.fn().mockResolvedValue(subscription),
        subscribe: vi.fn(),
      },
    };
    const serviceWorker = {
      getRegistration: vi.fn().mockResolvedValue(registration),
      register: vi.fn(),
      ready: Promise.resolve(registration),
    };
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse({ public_key: VALID_PUBLIC_KEY }))
      .mockResolvedValueOnce(jsonResponse(browserPushChannel("내 PC")));
    vi.stubGlobal("navigator", { serviceWorker });
    vi.stubGlobal("PushManager", class PushManager {});
    vi.stubGlobal("Notification", { permission: "granted", requestPermission: vi.fn().mockResolvedValue("granted") });
    vi.stubGlobal("fetch", fetchMock);

    await connectBrowserPush("내 PC");

    expect(registration.pushManager.subscribe).not.toHaveBeenCalled();
    expect(fetchMock.mock.calls[1]?.[0]).toBe("/api/v1/notifications/channels");
    expect(fetchMock.mock.calls[1]?.[1]).toMatchObject({ method: "POST" });
  });

  it("unsubscribes a stale-key subscription and re-subscribes with the server key", async () => {
    const callOrder: string[] = [];
    const staleSubscription = {
      endpoint: "https://push.example/stale",
      options: { applicationServerKey: staleVapidKeyBuffer() },
      unsubscribe: vi.fn(async () => {
        callOrder.push("unsubscribe");
        return true;
      }),
      toJSON: () => ({ endpoint: "https://push.example/stale" }),
    };
    const freshSubscription = {
      endpoint: "https://push.example/fresh",
      toJSON: () => ({ endpoint: "https://push.example/fresh" }),
    };
    const registration = {
      pushManager: {
        getSubscription: vi.fn(async () => {
          callOrder.push("getSubscription");
          return staleSubscription;
        }),
        subscribe: vi.fn(async () => {
          callOrder.push("subscribe");
          return freshSubscription;
        }),
      },
    };
    const serviceWorker = {
      getRegistration: vi.fn().mockResolvedValue(registration),
      register: vi.fn(),
      ready: Promise.resolve(registration),
    };
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse({ public_key: VALID_PUBLIC_KEY }))
      .mockResolvedValueOnce(jsonResponse(browserPushChannel("업무 PC")));
    vi.stubGlobal("navigator", { serviceWorker });
    vi.stubGlobal("PushManager", class PushManager {});
    vi.stubGlobal("Notification", { permission: "granted", requestPermission: vi.fn().mockResolvedValue("granted") });
    vi.stubGlobal("fetch", fetchMock);

    await connectBrowserPush("업무 PC");

    expect(callOrder).toEqual(["getSubscription", "unsubscribe", "subscribe"]);
    expect(staleSubscription.unsubscribe).toHaveBeenCalledOnce();
    expect(registration.pushManager.subscribe).toHaveBeenCalledWith({
      userVisibleOnly: true,
      applicationServerKey: base64UrlToBytes(VALID_PUBLIC_KEY),
    });
    const channelOptions = fetchMock.mock.calls[1]?.[1];
    expect(JSON.parse(String(channelOptions?.body))).toMatchObject({
      kind: "web_push",
      name: "업무 PC",
      config: {
        subscription_info: JSON.stringify({ endpoint: "https://push.example/fresh" }),
      },
      enabled: true,
    });
  });

  it("reuses the stored subscription when its VAPID key already matches the server key", async () => {
    const subscription = {
      endpoint: "https://push.example/matching",
      options: { applicationServerKey: base64UrlToBytes(VALID_PUBLIC_KEY).buffer },
      unsubscribe: vi.fn(),
      toJSON: () => ({ endpoint: "https://push.example/matching" }),
    };
    const registration = {
      pushManager: {
        getSubscription: vi.fn().mockResolvedValue(subscription),
        subscribe: vi.fn(),
      },
    };
    const serviceWorker = {
      getRegistration: vi.fn().mockResolvedValue(registration),
      register: vi.fn(),
      ready: Promise.resolve(registration),
    };
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse({ public_key: VALID_PUBLIC_KEY }))
      .mockResolvedValueOnce(jsonResponse(browserPushChannel("이 브라우저")));
    vi.stubGlobal("navigator", { serviceWorker });
    vi.stubGlobal("PushManager", class PushManager {});
    vi.stubGlobal("Notification", { permission: "granted", requestPermission: vi.fn().mockResolvedValue("granted") });
    vi.stubGlobal("fetch", fetchMock);

    await connectBrowserPush("이 브라우저");

    expect(subscription.unsubscribe).not.toHaveBeenCalled();
    expect(registration.pushManager.subscribe).not.toHaveBeenCalled();
    const channelOptions = fetchMock.mock.calls[1]?.[1];
    expect(JSON.parse(String(channelOptions?.body))).toMatchObject({
      config: {
        subscription_info: JSON.stringify({ endpoint: "https://push.example/matching" }),
      },
    });
  });

  it("keeps the current subscription when its VAPID key value cannot be compared", async () => {
    const subscription = {
      endpoint: "https://push.example/legacy",
      options: { applicationServerKey: null },
      unsubscribe: vi.fn(),
      toJSON: () => ({ endpoint: "https://push.example/legacy" }),
    };
    const registration = {
      pushManager: {
        getSubscription: vi.fn().mockResolvedValue(subscription),
        subscribe: vi.fn(),
      },
    };
    const serviceWorker = {
      getRegistration: vi.fn().mockResolvedValue(registration),
      register: vi.fn(),
      ready: Promise.resolve(registration),
    };
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse({ public_key: VALID_PUBLIC_KEY }))
      .mockResolvedValueOnce(jsonResponse(browserPushChannel("이 기기")));
    vi.stubGlobal("navigator", { serviceWorker });
    vi.stubGlobal("PushManager", class PushManager {});
    vi.stubGlobal("Notification", { permission: "granted", requestPermission: vi.fn().mockResolvedValue("granted") });
    vi.stubGlobal("fetch", fetchMock);

    await connectBrowserPush("이 기기");

    expect(subscription.unsubscribe).not.toHaveBeenCalled();
    expect(registration.pushManager.subscribe).not.toHaveBeenCalled();
    const channelOptions = fetchMock.mock.calls[1]?.[1];
    expect(JSON.parse(String(channelOptions?.body))).toMatchObject({
      config: {
        subscription_info: JSON.stringify({ endpoint: "https://push.example/legacy" }),
      },
    });
  });

  it("keeps the current subscription untouched when the server public-key response is unusable", async () => {
    const subscription = {
      endpoint: "https://push.example/existing-key",
      options: { applicationServerKey: base64UrlToBytes(VALID_PUBLIC_KEY).buffer },
      unsubscribe: vi.fn(),
      toJSON: () => ({ endpoint: "https://push.example/existing-key" }),
    };
    const registration = {
      pushManager: {
        getSubscription: vi.fn().mockResolvedValue(subscription),
        subscribe: vi.fn(),
      },
    };
    const serviceWorker = {
      getRegistration: vi.fn().mockResolvedValue(registration),
      register: vi.fn(),
      ready: Promise.resolve(registration),
    };
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({}));
    vi.stubGlobal("navigator", { serviceWorker });
    vi.stubGlobal("PushManager", class PushManager {});
    vi.stubGlobal("Notification", { permission: "granted", requestPermission: vi.fn().mockResolvedValue("granted") });
    vi.stubGlobal("fetch", fetchMock);

    await expect(connectBrowserPush()).rejects.toThrow(
      "Web Push 공개키 응답을 확인할 수 없습니다.",
    );

    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(subscription.unsubscribe).not.toHaveBeenCalled();
    expect(registration.pushManager.subscribe).not.toHaveBeenCalled();
  });

  it("unsubscribes this device without requesting notification permission again", async () => {
    const unsubscribe = vi.fn().mockResolvedValue(true);
    const registration = {
      pushManager: {
        getSubscription: vi.fn()
          .mockResolvedValueOnce({ unsubscribe })
          .mockResolvedValueOnce(null),
      },
    };
    vi.stubGlobal("navigator", {
      serviceWorker: { getRegistration: vi.fn().mockResolvedValue(registration) },
    });
    vi.stubGlobal("PushManager", class PushManager {});
    vi.stubGlobal("Notification", { permission: "granted", requestPermission: vi.fn() });

    const state = await disconnectBrowserPush();

    expect(unsubscribe).toHaveBeenCalledOnce();
    expect(Notification.requestPermission).not.toHaveBeenCalled();
    expect(state).toEqual({
      support: "supported",
      permission: "granted",
      subscribed: false,
      deviceKey: null,
    });
  });

  it("reports a denied OS permission separately from a missing subscription", async () => {
    vi.stubGlobal("navigator", {
      serviceWorker: { getRegistration: vi.fn().mockResolvedValue(undefined) },
    });
    vi.stubGlobal("PushManager", class PushManager {});
    vi.stubGlobal("Notification", { permission: "denied" });

    await expect(readBrowserPushState()).resolves.toEqual({
      support: "supported",
      permission: "denied",
      subscribed: false,
      deviceKey: null,
    });
  });

  it("derives the stable current-device key from the local endpoint", async () => {
    const subscription = { endpoint: "https://push.example/current-device" };
    vi.stubGlobal("navigator", {
      serviceWorker: {
        getRegistration: vi.fn().mockResolvedValue({
          pushManager: { getSubscription: vi.fn().mockResolvedValue(subscription) },
        }),
      },
    });
    vi.stubGlobal("PushManager", class PushManager {});
    vi.stubGlobal("Notification", { permission: "granted" });

    const state = await readBrowserPushState();

    expect(state).toMatchObject({
      support: "supported",
      permission: "granted",
      subscribed: true,
    });
    expect(state.deviceKey).toBe("5cQ_9aZZdP0Q1tDlMIyg-R4lca3Akm2IWJ4CQGdML6M");
  });
});
