import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../src/shared/lib/runtimeConfig", () => ({ DEMO_MODE: false }));

vi.mock("../src/api/events", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../src/api/events")>();
  return { ...actual, subscribeToEvents: vi.fn(() => () => undefined) };
});

import { App } from "../src/App";

type TestUserInstance = ReturnType<typeof userEvent.setup>;

const OLD_EVIDENCE = "10000000-0000-4000-8000-000000000901";
const NEW_EVIDENCE = "20000000-0000-4000-8000-000000000901";

// 가는 날 기본값이 `내일 12:00–18:00`이 되도록 늦은 밤으로 고정한다. 열차 관측 시각과
// 등록 payload의 날짜가 실제 실행 시각에 흔들리지 않게 하는 목적도 있다.
const LATE_NIGHT_IN_SEOUL = new Date("2026-11-03T23:30:00+09:00");
const TRAVEL_DATE = "2026-11-04";

interface CreateRequestBody extends Record<string, unknown> {
  reservation_policy?: unknown;
  candidates?: Array<Record<string, unknown>>;
}

interface Harness {
  protectionHalted: boolean;
  runtimeCalls: number;
  refreshCalls: number;
  failNextCreateWithExpiredEvidence: boolean;
  /** One-shot: the next POST /watches answers the server's protection 409. */
  failNextCreateWithProtectionConflict: boolean;
  /** One-shot: the next runtime-status read fails (transport error). */
  failNextRuntimePoll: boolean;
  watchCreates: CreateRequestBody[];
}

function response(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function requestUrl(input: unknown): URL {
  if (input instanceof Request) return new URL(input.url);
  if (input instanceof URL) return input;
  return new URL(typeof input === "string" ? input : String(input), "https://railwait.local");
}

function stationCatalog(provider: string | null = "korail") {
  return {
    provider,
    source: "TAGO",
    retrieved_at: "2026-07-29T00:00:00Z",
    catalog_scope: "intercity_station_guide_intersection",
    provider_membership: "not_verified_by_source",
    note: "일반·고속열차 여정 선택에 적합한 역 목록입니다.",
    stations: [
      { node_id: "N-SEOUL", name: "서울", city_code: "11", city_name: "서울" },
      { node_id: "N-DAEJEON", name: "대전", city_code: "30", city_name: "대전" },
      { node_id: "N-BUSAN", name: "부산", city_code: "26", city_name: "부산" },
    ],
  };
}

function observedSoldOutTimetable(evidenceId: string) {
  return {
    provider: "korail",
    train_number: "KTX 901",
    train_type: "KTX",
    origin: "서울",
    destination: "부산",
    departure_at: `${TRAVEL_DATE}T14:30:00+09:00`,
    arrival_at: `${TRAVEL_DATE}T17:00:00+09:00`,
    official_booking_url: "https://www.korail.com/ticket/search",
    seat_classes: [{
      seat_class: "standard",
      status: "sold_out",
      provenance: {
        kind: "official_provider",
        source: "authorized-test",
        observed_at: `${TRAVEL_DATE}T12:34:00+09:00`,
      },
      registration_evidence_id: evidenceId,
      actions: [{ kind: "add_to_watch" }],
    }],
  };
}

const KORAIL_ACCOUNT_DTO = {
  provider: "korail",
  configured: true,
  enabled: true,
  login_method: "membership_number",
  masked_login_id: "12***34",
  credential_version: 3,
  last_auth_status: "authenticated",
  last_authenticated_at: "2026-11-29T10:00:00Z",
  updated_at: "2026-11-29T10:00:00Z",
};

const SRT_ACCOUNT_DTO = {
  provider: "srt",
  configured: false,
  enabled: false,
  login_method: null,
  masked_login_id: null,
  credential_version: 0,
  last_auth_status: "not_checked",
  last_authenticated_at: null,
  updated_at: "2026-11-29T10:00:00Z",
};

function korailRuntimeStatus(protectionHalted: boolean) {
  return protectionHalted
    ? {
        provider: "korail",
        state: "blocked",
        credential_generation: "3",
        created_age_seconds: null,
        last_verified_age_seconds: 30,
        last_used_age_seconds: 40,
        local_reuse_remaining_seconds: 0,
        locally_reusable: false,
        prewarm_outcome: "provider_blocked",
        protection_halted: true,
        next_login_attempt_seconds: 300,
      }
    : {
        provider: "korail",
        state: "ready",
        credential_generation: "3",
        created_age_seconds: 120,
        last_verified_age_seconds: 30,
        last_used_age_seconds: 10,
        local_reuse_remaining_seconds: 600,
        locally_reusable: true,
        prewarm_outcome: "authenticated",
        protection_halted: false,
        next_login_attempt_seconds: null,
      };
}

const SRT_RUNTIME_STATUS = {
  provider: "srt",
  state: "cold",
  credential_generation: null,
  created_age_seconds: null,
  last_verified_age_seconds: null,
  last_used_age_seconds: null,
  local_reuse_remaining_seconds: null,
  locally_reusable: false,
  prewarm_outcome: null,
  protection_halted: false,
  next_login_attempt_seconds: null,
};

const PROVIDERS_DTO = [
  { provider: "korail", timetable: true, experimental: false, reservation_once: true },
  { provider: "srt", timetable: true, experimental: false, reservation_once: true },
];

// 서버(create_application.py)는 보호 중 자동 예매 등록을 409 provider_protection_conflict로
// 거절한다. 웹의 자동 재시도 계약(domain/apiErrors.ts)은 근거 만료 409 전용이므로
// 이 응답은 재시도 없이 오류로 surfaced되어야 한다 — 하네스가 서버 동작을 미러링한다.
const PROTECTION_CONFLICT_DETAIL = {
  code: "provider_protection_conflict",
  reason: "protection_halted",
  message: "코레일 계정이 보호 대기 중이라 자동 예매 등록을 진행할 수 없습니다.",
};

function createdWatchDto(body: CreateRequestBody | undefined) {
  return {
    id: "watch-protection-1",
    provider: "korail",
    origin: "서울",
    destination: "부산",
    travel_date: TRAVEL_DATE,
    time_from: "12:00:00",
    time_to: "18:00:00",
    train_numbers: ["KTX 901"],
    seat_class: "standard",
    status: "watching",
    reservation_policy: body?.reservation_policy ?? "notify_only",
    candidates: [{
      id: "candidate-1",
      priority: 1,
      train_number: "KTX 901",
      departure_at: `${TRAVEL_DATE}T14:30:00+09:00`,
      arrival_at: `${TRAVEL_DATE}T17:00:00+09:00`,
      seat_class: "standard",
    }],
  };
}

function installHarness(initialProtectionHalted: boolean): Harness {
  const harness: Harness = {
    protectionHalted: initialProtectionHalted,
    runtimeCalls: 0,
    refreshCalls: 0,
    failNextCreateWithExpiredEvidence: false,
    failNextCreateWithProtectionConflict: false,
    failNextRuntimePoll: false,
    watchCreates: [],
  };
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const parsed = requestUrl(input);
    const path = parsed.pathname;
    const method = (init?.method ?? "GET").toUpperCase();
    if (path.endsWith("/auth/status")) {
      return response({ configured: true, authenticated: true, registration_allowed: true });
    }
    if (path.endsWith("/notifications/channels")) return response([]);
    if (path.endsWith("/preferences/ui")) {
      return response({
        observation_interval_seconds: 5,
        preferences_updated_at: "2026-11-01T00:00:00Z",
      });
    }
    if (path.endsWith("/provider-accounts")) return response([KORAIL_ACCOUNT_DTO, SRT_ACCOUNT_DTO]);
    if (path.endsWith("/provider-runtime-status")) {
      harness.runtimeCalls += 1;
      if (harness.failNextRuntimePoll) {
        harness.failNextRuntimePoll = false;
        return response({ detail: "상주 세션 상태를 조회하지 못했습니다." }, 500);
      }
      return response([korailRuntimeStatus(harness.protectionHalted), SRT_RUNTIME_STATUS]);
    }
    if (path.endsWith("/providers")) return response(PROVIDERS_DTO);
    if (path.endsWith("/stations")) return response(stationCatalog(parsed.searchParams.get("provider")));
    if (path.endsWith("/timetable-snapshots")) return response({ detail: "snapshot cache miss" }, 404);
    if (path.endsWith("/timetables")) return response([observedSoldOutTimetable(OLD_EVIDENCE)]);
    if (path.endsWith("/seat-status/refresh")) {
      harness.refreshCalls += 1;
      return response([observedSoldOutTimetable(NEW_EVIDENCE)]);
    }
    if (path.endsWith("/watches") && method === "POST") {
      const body = JSON.parse(String(init?.body)) as CreateRequestBody;
      harness.watchCreates.push(body);
      if (harness.failNextCreateWithExpiredEvidence) {
        harness.failNextCreateWithExpiredEvidence = false;
        return response({
          detail: {
            code: "registration_evidence_conflict",
            reason: "expired",
            message: "좌석 등록 근거가 만료되었습니다. 좌석 상태를 다시 조회해 주세요.",
          },
        }, 409);
      }
      if (harness.failNextCreateWithProtectionConflict) {
        harness.failNextCreateWithProtectionConflict = false;
        return response({ detail: PROTECTION_CONFLICT_DETAIL }, 409);
      }
      if (harness.protectionHalted && body.reservation_policy === "reserve_once_before_payment") {
        // 서버 계약 미러링: 보호 중 자동 예매 등록은 409, notify_only는 통과한다.
        return response({ detail: PROTECTION_CONFLICT_DETAIL }, 409);
      }
      return response(createdWatchDto(body));
    }
    if (/\/watches\/[^/]+\/start$/.test(path)) {
      return response(createdWatchDto(harness.watchCreates[harness.watchCreates.length - 1]));
    }
    if (path.endsWith("/watches")) return response([]);
    return response([]);
  });
  vi.stubGlobal("fetch", fetchMock);
  return harness;
}

async function selectStation(user: TestUserInstance, label: string, name: string): Promise<void> {
  const input = screen.getByRole("combobox", { name: label });
  if (!(input instanceof HTMLInputElement)) {
    throw new Error(`${label} 입력이 input이 아닙니다.`);
  }
  await waitFor(() => expect(input.disabled).toBe(false));
  await user.clear(input);
  await user.type(input, name);
  const listbox = screen.getByRole("listbox", { name: `${label} 검색 가능한 역` });
  await user.click(within(listbox).getByRole("option", { name: new RegExp(`^${name}`) }));
}

function clickNav(name: string): void {
  const [button] = screen.getAllByRole("button", { name });
  if (!button) throw new Error(`${name} 탐색 버튼을 찾지 못했습니다.`);
  fireEvent.click(button);
}

function automaticOptionButton(): HTMLButtonElement {
  const button = screen.getByRole("button", { name: /좌석 재발견마다 자동 예매/ });
  if (!(button instanceof HTMLButtonElement)) {
    throw new Error("자동 예매 정책 버튼이 button이 아닙니다.");
  }
  return button;
}

function seatWaitButton(trainName: string, seatName: string): HTMLButtonElement {
  const card = screen.getByRole("article", { name: trainName });
  const button = within(card).getByRole("button", { name: seatName });
  if (!(button instanceof HTMLButtonElement)) {
    throw new Error("좌석 대기 행동이 button이 아닙니다.");
  }
  return button;
}

async function openStepTwo(user: TestUserInstance): Promise<void> {
  await selectStation(user, "출발역", "서울");
  await selectStation(user, "도착역", "부산");
  await user.click(screen.getByRole("button", { name: /다음/ }));
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"], shouldAdvanceTime: true });
  vi.setSystemTime(LATE_NIGHT_IN_SEOUL);
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("App protection-hold runtime synchronization (new wait)", () => {
  it("새 대기로 진입하면 상주 세션 상태를 다시 확인하고, 보호 중 등록 요청과 근거 만료 재시도를 notify_only로 보낸다", async () => {
    const user = userEvent.setup();
    // 홈 체류 중(홈에서는 폴링하지 않음)에 보호가 시작되는 상황: 진입 경계의 재조회가 잡아낸다.
    const harness = installHarness(false);
    render(<App />);
    await waitFor(() => expect(harness.runtimeCalls).toBeGreaterThanOrEqual(1));

    harness.protectionHalted = true;
    clickNav("새 대기");
    await screen.findByRole("heading", { name: "어디로 떠나세요?" });
    await waitFor(() => expect(harness.runtimeCalls).toBeGreaterThanOrEqual(2));

    await openStepTwo(user);
    const automatic = automaticOptionButton();
    expect(automatic.disabled).toBe(true);
    expect(automatic.getAttribute("aria-pressed")).toBe("false");
    expect(screen.getByText(/KORAIL 계정은 운영사 보호 대기 중이라 자동 예매를 사용할 수 없습니다/)).toBeTruthy();

    harness.failNextCreateWithExpiredEvidence = true;
    await user.click(screen.getByRole("button", { name: /다음/ }));
    await screen.findByRole("article", { name: "KTX 901" });
    await user.click(seatWaitButton("KTX 901", "일반실 취소표 대기"));
    expect(await screen.findByRole("button", { name: "일반실 대기 취소" })).toBeTruthy();

    expect(harness.refreshCalls).toBe(1);
    expect(harness.watchCreates).toHaveLength(2);
    const [firstCreate, retryCreate] = harness.watchCreates;
    expect(firstCreate?.reservation_policy).toBe("notify_only");
    expect(firstCreate?.candidates?.[0]?.registration_evidence_id).toBe(OLD_EVIDENCE);
    expect(retryCreate?.reservation_policy).toBe("notify_only");
    expect(retryCreate?.candidates?.[0]?.registration_evidence_id).toBe(NEW_EVIDENCE);
  });

  it("보호가 해제되면 새 대기에서 자동 예매 옵션이 다시 선택되고 등록 payload에 reserve_once_before_payment가 담긴다", async () => {
    const user = userEvent.setup();
    const harness = installHarness(true);
    render(<App />);
    await waitFor(() => expect(harness.runtimeCalls).toBeGreaterThanOrEqual(1));

    clickNav("새 대기");
    await screen.findByRole("heading", { name: "어디로 떠나세요?" });
    await waitFor(() => expect(harness.runtimeCalls).toBeGreaterThanOrEqual(2));
    await openStepTwo(user);
    expect(automaticOptionButton().disabled).toBe(true);

    // 서버가 보호를 해제한 뒤 다시 진입하면 경계 재조회가 해제 상태를 반영해 옵션이 돌아온다.
    clickNav("홈");
    harness.protectionHalted = false;
    clickNav("새 대기");
    await screen.findByRole("heading", { name: "어디로 떠나세요?" });
    await waitFor(() => expect(harness.runtimeCalls).toBeGreaterThanOrEqual(3));
    await openStepTwo(user);
    await waitFor(() => expect(automaticOptionButton().disabled).toBe(false));
    const automatic = automaticOptionButton();
    if (automatic.getAttribute("aria-pressed") !== "true") await user.click(automatic);

    await user.click(screen.getByRole("button", { name: /다음/ }));
    await screen.findByRole("article", { name: "KTX 901" });
    await user.click(seatWaitButton("KTX 901", "일반실 취소표 대기"));
    expect(await screen.findByRole("button", { name: "일반실 대기 취소" })).toBeTruthy();

    expect(harness.watchCreates).toHaveLength(1);
    expect(harness.watchCreates[0]?.reservation_policy).toBe("reserve_once_before_payment");
  });

  it("관측한 보호 정지 후 상태 조회가 실패해도 정지를 유지하고 재등록에서 notify_only를 보낸다", async () => {
    const user = userEvent.setup();
    const harness = installHarness(true);
    render(<App />);
    await waitFor(() => expect(harness.runtimeCalls).toBeGreaterThanOrEqual(1));

    clickNav("새 대기");
    await screen.findByRole("heading", { name: "어디로 떠나세요?" });
    await waitFor(() => expect(harness.runtimeCalls).toBeGreaterThanOrEqual(2));
    await openStepTwo(user);
    expect(automaticOptionButton().disabled).toBe(true);

    // 정지를 관측한 뒤 경계 재조회가 실패한다(홈에서는 폴링하지 않으므로 실패 주입이 결정적).
    clickNav("홈");
    harness.failNextRuntimePoll = true;
    clickNav("새 대기");
    await screen.findByRole("heading", { name: "어디로 떠나세요?" });
    await waitFor(() => expect(harness.runtimeCalls).toBeGreaterThanOrEqual(3));

    await openStepTwo(user);
    // 상태목록은 비었지만 관측된 정지의 해제 미확인 대장이 자동 예매를 계속 막는다.
    expect(automaticOptionButton().disabled).toBe(true);
    expect(screen.getByText(/KORAIL 계정은 운영사 보호 대기 중이라 자동 예매를 사용할 수 없습니다/)).toBeTruthy();
    expect(screen.getByText(/자동 로그인 대기 시간을 확인할 수 없습니다/)).toBeTruthy();

    await user.click(screen.getByRole("button", { name: /다음/ }));
    await screen.findByRole("article", { name: "KTX 901" });
    await user.click(seatWaitButton("KTX 901", "일반실 취소표 대기"));
    expect(await screen.findByRole("button", { name: "일반실 대기 취소" })).toBeTruthy();

    // 등록 경계 가드도 같은 대장을 읽어 최초 등록과 근거 회복 재제출 모두 notify_only로 강등한다.
    expect(harness.watchCreates).toHaveLength(1);
    expect(harness.watchCreates[0]?.reservation_policy).toBe("notify_only");
  });

  it("보호 409는 좌석 근거 만료 409와 달리 자동 재조회·재제출 없이 오류로 알려진다", async () => {
    const user = userEvent.setup();
    const harness = installHarness(false);
    render(<App />);
    await waitFor(() => expect(harness.runtimeCalls).toBeGreaterThanOrEqual(1));

    clickNav("새 대기");
    await screen.findByRole("heading", { name: "어디로 떠나세요?" });
    await waitFor(() => expect(harness.runtimeCalls).toBeGreaterThanOrEqual(2));
    await openStepTwo(user);
    const automatic = automaticOptionButton();
    expect(automatic.disabled).toBe(false);
    if (automatic.getAttribute("aria-pressed") !== "true") await user.click(automatic);

    // 정책 선택 후 제출 직전 보호가 시작된 경쟁: 서버는 보호 409로 거절한다.
    harness.failNextCreateWithProtectionConflict = true;
    await user.click(screen.getByRole("button", { name: /다음/ }));
    await screen.findByRole("article", { name: "KTX 901" });
    await user.click(seatWaitButton("KTX 901", "일반실 취소표 대기"));

    // 근거 만료라면 자동으로 좌석 재조회 + 재제출되며 watchCreates가 2개가 되지만,
    // 보호 409는 재시도 계약(domain/apiErrors.ts) 밖이라 POST 1회·재조회 0회로 멈춘다.
    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(screen.getByText(/코레일 계정이 보호 대기 중이라 자동 예매 등록을 진행할 수 없습니다/)).toBeTruthy();
    expect(harness.watchCreates).toHaveLength(1);
    expect(harness.watchCreates[0]?.reservation_policy).toBe("reserve_once_before_payment");
    expect(harness.refreshCalls).toBe(0);
  });
});
