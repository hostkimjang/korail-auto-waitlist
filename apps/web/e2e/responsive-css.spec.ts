import { expect, test, type Locator, type Page, type Route } from "@playwright/test";

import { SETTINGS_FIELD_CONTRACT } from "../src/api/systemSettings";
import { selectStation } from "./support/stationSelection";

interface ViewportCase {
  name: string;
  width: number;
  height: number;
}

interface BrowserTelemetry {
  handledApiPaths: Set<string>;
  unhandledApiRequests: string[];
  consoleErrors: string[];
  pageErrors: string[];
}

const viewportCases: readonly ViewportCase[] = [
  { name: "desktop", width: 1440, height: 1000 },
  { name: "768px portrait tablet", width: 768, height: 1024 },
  { name: "320px mobile", width: 320, height: 844 },
  { name: "200% zoom equivalent", width: 720, height: 500 },
];

function usesCompactShell(viewport: ViewportCase): boolean {
  return viewport.width <= 980;
}

const expectedResponsiveApiPaths = [
  "/api/v1/auth/status",
  "/api/v1/events",
  "/api/v1/notifications/channels",
  "/api/v1/preferences/ui",
  "/api/v1/provider-accounts",
  "/api/v1/provider-runtime-status",
  "/api/v1/providers",
  "/api/v1/stations",
  "/api/v1/watches",
] as const;

function timestamp(offsetMilliseconds = 0): string {
  return new Date(Date.now() + offsetMilliseconds).toISOString();
}

function activeWatch(): Record<string, unknown> {
  const observedAt = timestamp(-5_000);
  const evidenceCreatedAt = timestamp(-10_000);
  return {
    id: "responsive-watch",
    provider: "korail",
    origin: "서울",
    destination: "부산",
    travel_date: "2026-08-08",
    time_from: "12:00:00",
    time_to: "15:00:00",
    train_numbers: ["KTX 101"],
    seat_class: "standard",
    status: "seat_found",
    reservation_policy: "reserve_once_before_payment",
    last_checked_at: observedAt,
    created_at: timestamp(-60_000),
    updated_at: observedAt,
    official_booking_url: "https://www.korail.com/ticket/search/general",
    candidates: [
      {
        id: "responsive-candidate",
        train_number: "KTX 101",
        departure_at: "2026-08-08T12:00:00+09:00",
        arrival_at: "2026-08-08T14:30:00+09:00",
        seat_class: "standard",
        priority: 1,
        registration_evidence: {
          id: "10000000-0000-4000-8000-000000000101",
          status: "sold_out",
          provenance: {
            kind: "official_provider",
            source: "responsive-e2e",
            observed_at: observedAt,
          },
          created_at: evidenceCreatedAt,
          registration_valid_until: timestamp(5 * 60_000),
        },
        latest_observation: {
          status: "available",
          source: "korail-browser",
          observed_at: observedAt,
          fresh_until: timestamp(5 * 60_000),
        },
      },
    ],
  };
}

function elapsedPaymentWatch(): Record<string, unknown> {
  return {
    id: "responsive-payment-watch",
    provider: "korail",
    origin: "서울",
    destination: "부산",
    travel_date: "2026-08-08",
    time_from: "10:00:00",
    time_to: "13:00:00",
    train_numbers: ["KTX 099"],
    seat_class: "standard",
    status: "payment_required",
    reservation_policy: "reserve_once_before_payment",
    payment_deadline: timestamp(-60_000),
    created_at: timestamp(-120_000),
    updated_at: timestamp(-60_000),
    official_booking_url: "https://www.korail.com/ticket/search/general",
    candidates: [
      {
        id: "responsive-payment-candidate",
        train_number: "KTX 099",
        departure_at: "2026-08-08T10:00:00+09:00",
        arrival_at: "2026-08-08T12:30:00+09:00",
        seat_class: "standard",
        priority: 1,
        state: "payment_required",
      },
    ],
  };
}

function json(route: Route, body: unknown, status = 200): Promise<void> {
  return route.fulfill({
    status,
    contentType: "application/json",
    body: JSON.stringify(body),
  });
}

function observeBrowser(page: Page): BrowserTelemetry {
  const telemetry: BrowserTelemetry = {
    handledApiPaths: new Set<string>(),
    unhandledApiRequests: [],
    consoleErrors: [],
    pageErrors: [],
  };
  page.on("console", (message) => {
    if (message.type() === "error") telemetry.consoleErrors.push(message.text());
  });
  page.on("pageerror", (error) => telemetry.pageErrors.push(error.message));
  return telemetry;
}

async function installMockApi(page: Page, telemetry: BrowserTelemetry, loginWaitSeconds?: number): Promise<void> {
  await page.route("**/api/v1/**", async (route) => {
    const request = route.request();
    const requestUrl = new URL(request.url());
    const path = requestUrl.pathname;

    if (path.endsWith("/events")) {
      telemetry.handledApiPaths.add(path);
      await route.fulfill({ status: 204, body: "" });
      return;
    }
    if (path.endsWith("/auth/status")) {
      telemetry.handledApiPaths.add(path);
      await json(route, {
        configured: true,
        authenticated: true,
        registration_allowed: false,
      });
      return;
    }
    if (path.endsWith("/notifications/channels")) {
      telemetry.handledApiPaths.add(path);
      await json(route, []);
      return;
    }
    if (path.endsWith("/provider-accounts")) {
      telemetry.handledApiPaths.add(path);
      await json(route, [{
        provider: "KORAIL",
        configured: true,
        enabled: true,
        login_method: "membership_number",
        masked_login_id: "12******90",
        credential_version: 3,
        last_auth_status: "authenticated",
        last_authenticated_at: timestamp(-60_000),
        updated_at: timestamp(-60_000),
      }]);
      return;
    }
    if (path.endsWith("/provider-runtime-status")) {
      telemetry.handledApiPaths.add(path);
      await json(route, [
        {
          provider: "KORAIL",
          state: loginWaitSeconds ? "cold" : "ready",
          credential_generation: loginWaitSeconds ? null : "3",
          created_age_seconds: loginWaitSeconds ? null : 120,
          last_verified_age_seconds: loginWaitSeconds ? null : 60,
          last_used_age_seconds: loginWaitSeconds ? null : 10,
          local_reuse_remaining_seconds: loginWaitSeconds ? null : 240,
          locally_reusable: !loginWaitSeconds,
          prewarm_outcome: loginWaitSeconds ? "not_checked" : "authenticated",
          next_login_attempt_seconds: loginWaitSeconds ?? 300,
          login_gate: loginWaitSeconds ? {
            gate: "provider_cooldown", reason: "provider_access_restricted", remaining_seconds: loginWaitSeconds,
          } : { gate: "prewarm_backoff", reason: null, remaining_seconds: 300 },
        },
        {
          provider: "SRT",
          state: "cold",
          credential_generation: null,
          created_age_seconds: null,
          last_verified_age_seconds: null,
          last_used_age_seconds: null,
          local_reuse_remaining_seconds: null,
          locally_reusable: false,
          prewarm_outcome: null,
        },
      ]);
      return;
    }
    if (path.endsWith("/preferences/ui")) {
      telemetry.handledApiPaths.add(path);
      await json(route, {
        timetable_refresh_interval_seconds: 30,
        observation_interval_seconds: 5,
        preferences_updated_at: timestamp(-60_000),
      });
      return;
    }
    if (path.endsWith("/providers")) {
      telemetry.handledApiPaths.add(path);
      // The installation switch is on, so only the account state limits automatic reservation.
      await json(route, ["korail", "srt"].map((provider) => ({
        provider,
        timetable: true,
        official_booking_link: true,
        official_waitlist_link: false,
        seat_monitoring: true,
        reservation_once: true,
        experimental: false,
        enabled: true,
        note: null,
      })));
      return;
    }
    if (path.endsWith("/stations")) {
      telemetry.handledApiPaths.add(path);
      const provider = requestUrl.searchParams.get("provider") === "srt" ? "SRT" : "KORAIL";
      await json(route, {
        provider,
        source: "TAGO",
        retrieved_at: timestamp(-60_000),
        catalog_scope: "intercity_station_guide_intersection",
        provider_membership: "not_verified_by_source",
        note: "반응형 E2E 고정 역 카탈로그",
        stations: [
          { node_id: "N-SEOUL", name: "서울", city_code: "11", city_name: "서울" },
          { node_id: "N-BUSAN", name: "부산", city_code: "26", city_name: "부산" },
        ],
      });
      return;
    }
    if (path.endsWith("/watches") && request.method() === "GET") {
      telemetry.handledApiPaths.add(path);
      await json(route, [activeWatch(), elapsedPaymentWatch()]);
      return;
    }

    telemetry.unhandledApiRequests.push(`${request.method()} ${path}`);
    await json(route, { detail: `unhandled responsive E2E route: ${path}` }, 500);
  });
}

async function expectWithinViewport(
  locator: Locator,
  viewportWidth: number,
  regionLabel = "layout region",
): Promise<void> {
  await expect(locator).toBeVisible();
  const metrics = await locator.evaluate((element) => {
    const rect = element.getBoundingClientRect();
    return {
      clientWidth: element.clientWidth,
      scrollWidth: element.scrollWidth,
      left: rect.left,
      right: rect.right,
    };
  });
  expect(metrics.clientWidth, `${regionLabel} must have a usable width`).toBeGreaterThan(0);
  expect(
    metrics.scrollWidth,
    `${regionLabel} must not contain clipped horizontal overflow`,
  ).toBeLessThanOrEqual(metrics.clientWidth + 1);
  expect(metrics.left, `${regionLabel} must not extend past the left viewport edge`)
    .toBeGreaterThanOrEqual(-0.5);
  expect(
    metrics.right,
    `${regionLabel} must not extend past the right viewport edge`,
  ).toBeLessThanOrEqual(viewportWidth + 0.5);
}

async function expectVisibleActionTarget(locator: Locator, label: string): Promise<void> {
  await expect(locator, `${label} must be visible`).toBeVisible();
  const box = await locator.boundingBox();
  expect(box, `${label} must have a bounding box`).not.toBeNull();
  if (box === null) return;

  expect(box.width, `${label} width must be at least 44px`).toBeGreaterThanOrEqual(44);
  expect(box.height, `${label} height must be at least 44px`).toBeGreaterThanOrEqual(44);
}

async function expectCoreActionTargets(page: Page): Promise<void> {
  const actions = page.locator([
    ".active-refresh-status .icon-button",
    ".active-history-link",
    ".button-new-wide",
    ".watch-policy-switch",
    ".watch-booking-button",
    ".watch-control-actions .icon-button",
    ".bottom-item",
  ].join(", "));
  const count = await actions.count();
  const visibleBoxes = [];

  for (let index = 0; index < count; index += 1) {
    const action = actions.nth(index);
    if (!(await action.isVisible())) continue;
    const box = await action.boundingBox();
    expect(box, "visible core action must have a bounding box").not.toBeNull();
    if (box !== null) visibleBoxes.push(box);
  }

  expect(visibleBoxes.length, "all six core home actions must be present and visible").toBeGreaterThanOrEqual(6);
  for (const box of visibleBoxes) {
    expect(box.width, "core action width must be at least 44px").toBeGreaterThanOrEqual(44);
    expect(box.height, "core action height must be at least 44px").toBeGreaterThanOrEqual(44);
  }
}

async function expectOfficialHandoffWithinBounds(
  page: Page,
  viewport: ViewportCase,
): Promise<void> {
  const trigger = page.locator(".watch-booking-button");
  await trigger.click();

  const dialog = page.getByRole("dialog", { name: /공식 예매 안내/ });
  const panel = page.locator(".official-handoff-panel");
  await expect(dialog).toBeVisible();
  await expectWithinViewport(panel, viewport.width);

  const panelBox = await panel.boundingBox();
  expect(panelBox, "official handoff panel must have a bounding box").not.toBeNull();
  if (panelBox !== null) {
    expect(panelBox.y).toBeGreaterThanOrEqual(-0.5);
    expect(panelBox.y + panelBox.height).toBeLessThanOrEqual(viewport.height + 0.5);
  }

  await expectVisibleActionTarget(
    dialog.getByRole("button", { name: /^공식 (?:예매 안내|좌석 확인 안내) 닫기$/ }),
    "official handoff close action",
  );
  await expectVisibleActionTarget(
    dialog.getByRole("button", { name: "여정 복사" }),
    "official handoff copy action",
  );
  await expectVisibleActionTarget(
    dialog
      .getByRole("button", { name: /공식 페이지 열기/ })
      .or(dialog.getByRole("link", { name: /공식 앱 또는 홈페이지 열기/ })),
    "official handoff provider action",
  );

  const appShell = page.locator(".app-shell");
  await expect(appShell).toHaveJSProperty("inert", true);
  const rootWidths = await page.evaluate(() => ({
    documentClient: document.documentElement.clientWidth,
    documentScroll: document.documentElement.scrollWidth,
    bodyClient: document.body.clientWidth,
    bodyScroll: document.body.scrollWidth,
  }));
  expect(rootWidths.documentScroll).toBeLessThanOrEqual(rootWidths.documentClient);
  expect(rootWidths.bodyScroll).toBeLessThanOrEqual(rootWidths.bodyClient);

  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await expect(trigger).toBeFocused();
  await expect(appShell).toHaveJSProperty("inert", false);
}

async function expectReservationsWithinBounds(
  page: Page,
  viewport: ViewportCase,
): Promise<void> {
  const navigation = page.locator(
    usesCompactShell(viewport) ? ".bottom-nav .bottom-item" : ".side-nav .nav-item",
  ).filter({ hasText: "내 예약" });
  await navigation.click();

  await expect(page.getByRole("heading", { name: "내 예약" })).toBeVisible();
  for (const selector of [
    ".page",
    ".reservation-summary",
    ".reservation-list",
  ]) {
    await expectWithinViewport(page.locator(selector), viewport.width, selector);
  }
  const reservationItems = page.locator(".reservation-item");
  await expect(reservationItems).toHaveCount(2);
  for (let index = 0; index < await reservationItems.count(); index += 1) {
    await expectWithinViewport(reservationItems.nth(index), viewport.width);
  }
  await expectWithinViewport(page.locator(".reservation-payment-deadline"), viewport.width);
  await expectVisibleActionTarget(
    page.locator(".reservation-item > .button").filter({ hasText: "공식 확인 열기" }),
    "elapsed payment official action",
  );
  const createAction = usesCompactShell(viewport)
    ? page.locator(".bottom-nav .bottom-item").filter({ hasText: "새 대기" })
    : page.getByRole("main").getByRole("button", { name: "새 대기" });
  await expectVisibleActionTarget(createAction, "reservation create action");

  const summaryCards = page.locator(".reservation-summary > div");
  expect(await summaryCards.count()).toBeGreaterThanOrEqual(3);
  for (let index = 0; index < await summaryCards.count(); index += 1) {
    await expectWithinViewport(summaryCards.nth(index), viewport.width);
  }

  const rootWidths = await page.evaluate(() => ({
    documentClient: document.documentElement.clientWidth,
    documentScroll: document.documentElement.scrollWidth,
    bodyClient: document.body.clientWidth,
    bodyScroll: document.body.scrollWidth,
  }));
  expect(rootWidths.documentScroll).toBeLessThanOrEqual(rootWidths.documentClient);
  expect(rootWidths.bodyScroll).toBeLessThanOrEqual(rootWidths.bodyClient);
}

async function expectRefreshPreferencesWithinBounds(
  page: Page,
  viewport: ViewportCase,
): Promise<void> {
  const settingsNavigation = page.locator(
    usesCompactShell(viewport) ? ".bottom-nav .bottom-item" : ".side-nav .nav-item",
  ).filter({ hasText: "설정" });
  await settingsNavigation.click();
  await page.getByRole("navigation", { name: "설정 메뉴" })
    .getByRole("button", { name: "화면 동작" })
    .click();

  await expect(page.getByRole("heading", { name: "화면 동작" })).toBeVisible();
  for (const selector of [
    ".settings-panel",
    ".refresh-preference-card",
    ".refresh-preference-fields",
    ".refresh-preference-actions",
  ]) {
    await expectWithinViewport(page.locator(selector), viewport.width, selector);
  }

  const inputs = page.locator(".refresh-preference-input");
  const inputControls = page.locator(".refresh-preference-input input");
  await expect(page.locator(".refresh-preference-live")).toContainText("실시간");
  await expect(inputs).toHaveCount(1);
  await expect(inputControls).toHaveCount(1);
  for (let index = 0; index < 1; index += 1) {
    await expectWithinViewport(inputs.nth(index), viewport.width);
    await expectWithinViewport(inputControls.nth(index), viewport.width);
    await expectVisibleActionTarget(inputs.nth(index), `refresh preference input ${index + 1}`);
  }
  const saveAction = page.getByRole("button", { name: "관측 간격 저장" });
  await expectWithinViewport(saveAction, viewport.width);
  await expectVisibleActionTarget(
    saveAction,
    "refresh preference save action",
  );
}

async function expectProviderAccountWithinBounds(page: Page, viewport: ViewportCase): Promise<void> {
  await page.getByRole("navigation", { name: "설정 메뉴" })
    .getByRole("button", { name: "철도 계정" })
    .click();
  const card = page.getByRole("region", { name: "KORAIL 계정" });
  const badge = card.getByText("로그인 확인됨", { exact: true });
  await expect(badge).toBeVisible();
  await expectWithinViewport(badge, viewport.width, "verified account badge");
  const remove = card.getByRole("button", { name: "저장한 로그인 정보 삭제" });
  await expectVisibleActionTarget(remove, "delete saved login");
  await expectWithinViewport(remove, viewport.width, "delete saved login");
  await expectWithinViewport(card, viewport.width, "provider account card");
  await expect(card.getByText("재사용 가능", { exact: true })).toBeVisible();
  await expect(card.getByText("서버 로그인 유지 시간: 약 4분 남음")).toBeVisible();
  await expect(card.getByText("자동 로그인 대기: 약 5분 남음")).toBeVisible();
  const edit = card.getByRole("button", { name: "로그인 정보 변경" });
  await expectVisibleActionTarget(edit, "provider account edit action");
  await edit.focus();
  await page.keyboard.press("Enter");
  await expect(card.getByRole("textbox", { name: "회원번호", exact: true })).toBeVisible();
  await expect(card.getByLabel("비밀번호", { exact: true })).toBeVisible();
  const rootWidths = await page.evaluate(() => ({
    client: document.documentElement.clientWidth,
    scroll: document.documentElement.scrollWidth,
  }));
  expect(rootWidths.scroll).toBeLessThanOrEqual(rootWidths.client);
}

async function expectStepperCenteredOnWizard(page: Page, viewport: ViewportCase): Promise<void> {
  await expectWithinViewport(page.locator(".stepper"), viewport.width, "new wait stepper");
  const layout = await page.evaluate(() => {
    const panel = document.querySelector(".wizard-panel")?.getBoundingClientRect();
    const markerCenters = [...document.querySelectorAll(".stepper li > span")].map((marker) => {
      const rect = marker.getBoundingClientRect();
      return rect.left + rect.width / 2;
    });
    return {
      panelCenter: panel === undefined ? Number.NaN : panel.left + panel.width / 2,
      markerCenters,
    };
  });
  expect(layout.markerCenters).toHaveLength(3);
  const [first = Number.NaN, middle = Number.NaN, last = Number.NaN] = layout.markerCenters;
  expect(
    Math.abs(middle - layout.panelCenter),
    "the middle step must sit on the wizard panel center",
  ).toBeLessThanOrEqual(1);
  expect(
    Math.abs((first + last) / 2 - layout.panelCenter),
    "the first and last steps must be symmetric around the wizard panel center",
  ).toBeLessThanOrEqual(1);
}

async function expectReservationPolicyWithinBounds(
  page: Page,
  viewport: ViewportCase,
): Promise<void> {
  const newWaitNavigation = page.locator(
    usesCompactShell(viewport) ? ".bottom-nav .bottom-item" : ".side-nav .nav-item",
  ).filter({ hasText: "새 대기" });
  await newWaitNavigation.click();
  await expect(page.getByRole("heading", { name: "어디로 떠나세요?" })).toBeVisible();
  await expectStepperCenteredOnWizard(page, viewport);

  if (viewport.width > 760 && usesCompactShell(viewport)) {
    await expect(page.locator(".sidebar")).toBeHidden();
    await expect(page.locator(".mobile-header")).toBeVisible();
    await expect(page.locator(".bottom-nav")).toBeVisible();
    const scheduleLayout = await page.locator(".journey-schedule-grid").evaluate((element) => {
      const date = element.querySelector(".date-field")?.getBoundingClientRect();
      const time = element.querySelector(".time-range-field")?.getBoundingClientRect();
      return {
        dateBottom: date?.bottom ?? 0,
        timeTop: time?.top ?? 0,
        documentClient: document.documentElement.clientWidth,
        documentScroll: document.documentElement.scrollWidth,
        bodyClient: document.body.clientWidth,
        bodyScroll: document.body.scrollWidth,
      };
    });
    expect(scheduleLayout.timeTop).toBeGreaterThanOrEqual(scheduleLayout.dateBottom);
    expect(scheduleLayout.documentScroll).toBeLessThanOrEqual(scheduleLayout.documentClient);
    expect(scheduleLayout.bodyScroll).toBeLessThanOrEqual(scheduleLayout.bodyClient);
  }

  await page.getByRole("checkbox", { name: /^SRT/ }).click();
  const inspectDialog = async (dialog: Locator): Promise<void> => {
    const layer = page.locator(".station-route-dialog-layer");
    await expectWithinViewport(layer, viewport.width, "station route dialog");
    const bounds = await layer.evaluate((element) => {
      const rect = element.getBoundingClientRect();
      return {
        top: rect.top,
        bottom: rect.bottom,
        viewportHeight: window.visualViewport?.height ?? window.innerHeight,
        viewportTop: window.visualViewport?.offsetTop ?? 0,
        documentClient: document.documentElement.clientWidth,
        documentScroll: document.documentElement.scrollWidth,
        bodyClient: document.body.clientWidth,
        bodyScroll: document.body.scrollWidth,
        rootOverflow: document.documentElement.style.overflow,
        rootOverscrollBehavior: document.documentElement.style.overscrollBehavior,
        bodyOverflow: document.body.style.overflow,
        bodyPosition: document.body.style.position,
      };
    });
    expect(bounds.top).toBeGreaterThanOrEqual(bounds.viewportTop - 0.5);
    expect(bounds.bottom).toBeLessThanOrEqual(bounds.viewportTop + bounds.viewportHeight + 0.5);
    expect(bounds.documentScroll).toBeLessThanOrEqual(bounds.documentClient);
    expect(bounds.bodyScroll).toBeLessThanOrEqual(bounds.bodyClient);
    expect(bounds.rootOverflow).toBe("hidden");
    expect(bounds.rootOverscrollBehavior).toBe("none");
    expect(bounds.bodyOverflow).toBe("hidden");
    expect(bounds.bodyPosition).toBe("fixed");
    await expect(dialog.locator(".station-route-dialog-header")).toBeVisible();
    await expect(dialog.locator(".station-route-dialog-route")).toBeVisible();
    await expect(dialog.locator(".station-route-dialog-search")).toBeVisible();
    await expect(dialog.locator(".station-route-results")).toBeVisible();
  };
  await selectStation(page, "출발역", "서울", { onDialogReady: inspectDialog });
  await selectStation(page, "도착역", "부산", { onDialogReady: inspectDialog });
  if (usesCompactShell(viewport)) {
    const restoredScrollStyles = await page.evaluate(() => ({
      rootOverflow: document.documentElement.style.overflow,
      rootOverscrollBehavior: document.documentElement.style.overscrollBehavior,
      bodyOverflow: document.body.style.overflow,
      bodyPosition: document.body.style.position,
    }));
    expect(restoredScrollStyles).toEqual({
      rootOverflow: "",
      rootOverscrollBehavior: "",
      bodyOverflow: "",
      bodyPosition: "",
    });
  }
  await page.getByRole("button", { name: /다음/ }).click();
  await expect(page.getByRole("heading", { name: "어떤 좌석을 찾을까요?" })).toBeVisible();

  const control = page.locator(".reservation-policy-control");
  const options = control.locator(".reservation-policy-option");
  const warning = control.locator(".reservation-policy-warning");
  await expectWithinViewport(control, viewport.width, "reservation policy control");
  await expect(options).toHaveCount(2);
  await expect(warning).toContainText("SRT");
  await expect(warning).toHaveAttribute("id", "reservation-policy-account-help");
  await expect(options.nth(1)).toBeDisabled();
  await expect(options.nth(1)).toHaveAttribute("aria-describedby", "reservation-policy-account-help");
  await expectWithinViewport(warning, viewport.width, "reservation policy warning");
  for (let index = 0; index < 2; index += 1) {
    await expectWithinViewport(options.nth(index), viewport.width, `reservation policy option ${index + 1}`);
    await expectVisibleActionTarget(options.nth(index), `reservation policy option ${index + 1}`);
  }
}

async function expectWatchRegionsDoNotOverlap(page: Page): Promise<void> {
  const regionSelectors = [
    ".watch-provider",
    ".watch-time",
    ".watch-state",
    ".row-actions",
  ] as const;
  const regions = [];

  for (const selector of regionSelectors) {
    const locator = page.locator(selector);
    await expect(locator).toBeVisible();
    const box = await locator.boundingBox();
    expect(box, `${selector} must have a bounding box`).not.toBeNull();
    if (box !== null) regions.push({ selector, box });
  }

  for (let leftIndex = 0; leftIndex < regions.length; leftIndex += 1) {
    for (let rightIndex = leftIndex + 1; rightIndex < regions.length; rightIndex += 1) {
      const left = regions[leftIndex];
      const right = regions[rightIndex];
      if (left === undefined || right === undefined) continue;

      const horizontalIntersection = Math.min(
        left.box.x + left.box.width,
        right.box.x + right.box.width,
      ) - Math.max(left.box.x, right.box.x);
      const verticalIntersection = Math.min(
        left.box.y + left.box.height,
        right.box.y + right.box.height,
      ) - Math.max(left.box.y, right.box.y);
      expect(
        horizontalIntersection <= 0.5 || verticalIntersection <= 0.5,
        `${left.selector} and ${right.selector} must not overlap`,
      ).toBe(true);
    }
  }
}

async function expectHomeApiAndBrowserClean(telemetry: BrowserTelemetry): Promise<void> {
  await expect.poll(() => expectedResponsiveApiPaths.every((path) => (
    telemetry.handledApiPaths.has(path)
  ))).toBe(true);
  expect([...telemetry.handledApiPaths].sort()).toEqual([...expectedResponsiveApiPaths].sort());
  expect(telemetry.unhandledApiRequests).toEqual([]);
  expect(telemetry.consoleErrors).toEqual([]);
  expect(telemetry.pageErrors).toEqual([]);
}

async function expectMobileReadingOrder(page: Page, viewportHeight: number): Promise<void> {
  const regions = await page.evaluate(() => {
    const rect = (selector: string): DOMRect => {
      const element = document.querySelector(selector);
      if (!(element instanceof HTMLElement)) throw new Error(`missing layout region: ${selector}`);
      return element.getBoundingClientRect();
    };
    const mobileHeader = rect(".mobile-header");
    const pageHeader = rect(".page-header");
    const hero = rect(".watch-management-hero");
    const activeSection = rect(".active-section");
    const sectionHeading = rect(".active-section .section-heading");
    const watchRow = rect(".watch-row");
    const bottomNav = rect(".bottom-nav");
    return {
      mobileHeader: { top: mobileHeader.top, bottom: mobileHeader.bottom },
      pageHeader: { top: pageHeader.top, bottom: pageHeader.bottom },
      hero: { top: hero.top, bottom: hero.bottom },
      activeSection: { top: activeSection.top, bottom: activeSection.bottom },
      sectionHeading: { top: sectionHeading.top, bottom: sectionHeading.bottom },
      watchRow: { top: watchRow.top, bottom: watchRow.bottom },
      bottomNav: { top: bottomNav.top, bottom: bottomNav.bottom },
    };
  });

  expect(regions.mobileHeader.top).toBeGreaterThanOrEqual(0);
  expect(regions.mobileHeader.bottom).toBeLessThanOrEqual(regions.pageHeader.top + 0.5);
  expect(regions.pageHeader.bottom).toBeLessThanOrEqual(regions.hero.top + 0.5);
  expect(regions.hero.bottom).toBeLessThanOrEqual(regions.activeSection.top + 0.5);
  expect(regions.sectionHeading.bottom).toBeLessThanOrEqual(regions.watchRow.top + 0.5);
  expect(regions.bottomNav.top).toBeGreaterThan(regions.mobileHeader.bottom);
  expect(regions.bottomNav.bottom).toBeLessThanOrEqual(viewportHeight + 0.5);

  const lastAction = page.locator(".button-new-wide");
  await lastAction.scrollIntoViewIfNeeded();
  const actionBox = await lastAction.boundingBox();
  const bottomNavBox = await page.locator(".bottom-nav").boundingBox();
  expect(actionBox).not.toBeNull();
  expect(bottomNavBox).not.toBeNull();
  if (actionBox === null || bottomNavBox === null) return;
  expect(actionBox.y).toBeGreaterThanOrEqual(-0.5);
  expect(actionBox.y + actionBox.height).toBeLessThanOrEqual(bottomNavBox.y + 0.5);
  expect(actionBox.y + actionBox.height).toBeLessThanOrEqual(viewportHeight + 0.5);

  const enrollment = page.locator(".web-push-enrollment");
  if (await enrollment.isVisible()) {
    const enrollmentBox = await enrollment.boundingBox();
    expect(enrollmentBox).not.toBeNull();
    if (enrollmentBox !== null) {
      expect(enrollmentBox.y + enrollmentBox.height).toBeLessThanOrEqual(bottomNavBox.y + 0.5);
    }
  }
}

// The calendar is a real modal dialog and the document scroll locks while it
// is open, so every viewport — including short desktop windows — must keep the
// whole month grid reachable inside the popover itself (GitHub issue #4).
const shortDesktopViewport = { name: "short desktop", width: 981, height: 380 };

for (const viewport of [...viewportCases, shortDesktopViewport]) {
  test(`${viewport.name} can select the last departure calendar row`, async ({ page }) => {
    await page.setViewportSize({ width: viewport.width, height: viewport.height });
    await installMockApi(page, observeBrowser(page));
    await page.goto("/");
    const navigation = page.locator(usesCompactShell(viewport) ? ".bottom-nav" : ".side-nav");
    await navigation.getByRole("button", { name: /새 대기/ }).click();

    const trigger = page.getByRole("button", { name: /^가는 날:/ });
    await trigger.focus();
    await page.keyboard.press("Enter");
    const calendar = page.getByRole("dialog", { name: "가는 날 선택" });
    await expect(calendar).toHaveCSS("position", "fixed");
    await expect(calendar).toBeInViewport({ ratio: 1 });
    await expectWithinViewport(calendar, viewport.width, "departure calendar");
    await page.keyboard.press("Escape");
    await expect(calendar).toBeHidden();
    await expect(trigger).toBeFocused();

    await trigger.click();
    await calendar.getByRole("button", { name: "다음 달" }).click();
    const lastDate = calendar.locator(".calendar-grid button").last();
    const dateLabel = await lastDate.getAttribute("aria-label");
    expect(dateLabel).toBeTruthy();
    if (viewport === shortDesktopViewport) {
      await calendar.hover();
      await page.mouse.wheel(0, viewport.height);
      await expect.poll(() => calendar.evaluate((element) => element.scrollTop)).toBeGreaterThan(0);
    } else {
      await lastDate.scrollIntoViewIfNeeded();
    }
    await expect(lastDate).toBeInViewport({ ratio: 1 });
    await expectVisibleActionTarget(lastDate, "last calendar date");
    await lastDate.click();
    await expect(calendar).toBeHidden();
    await expect(trigger).toHaveAccessibleName(`가는 날: ${dateLabel}`);
    await expect(trigger).toBeFocused();
  });
}

test("320px account save explains the wait separately from background login and gives the Korean retry time without resubmitting", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 844 });
  await page.clock.setFixedTime(new Date("2026-12-17T10:14:00Z"));
  const telemetry = observeBrowser(page);
  await installMockApi(page, telemetry, 43_200);
  let submissions = 0;
  await page.route("**/api/v1/provider-accounts/korail", async (route) => {
    expect(route.request().method()).toBe("PUT");
    submissions += 1;
    await route.fulfill({
      status: 503,
      headers: { "Retry-After": "43200", "Cache-Control": "no-store" },
      json: { detail: "철도사 재시도 대기 중입니다. 로그인 확인과 계정 저장을 실행하지 않았습니다." },
    });
  });
  await page.goto("/");
  await page.locator(".bottom-nav .bottom-item").filter({ hasText: "설정" }).click();
  await page.getByRole("navigation", { name: "설정 메뉴" }).getByRole("button", { name: "철도 계정" }).click();
  const card = page.getByRole("region", { name: "KORAIL 계정" });
  await expect(card.getByText("재시도 대기", { exact: true })).toBeVisible();
  await card.getByRole("button", { name: "로그인 정보 변경" }).press("Enter");
  const id = card.getByRole("textbox", { name: "회원번호" });
  const password = card.getByLabel("비밀번호", { exact: true });
  await id.fill("1234567890");
  await password.fill("fixture");
  await card.getByRole("button", { name: "로그인 확인 후 저장" }).press("Enter");
  const alert = card.getByRole("alert");
  await expect(alert).toContainText("로그인을 확인하지 않았고 계정도 저장하지 않았습니다.");
  await expect(alert).toContainText("참고: 최근 자동 로그인 대기 사유는 접속 제한 또는 로그인 간격 조정입니다.");
  await expect(alert).not.toContainText("철도사 사이트에서 접속을 제한했습니다.");
  await expect(alert).toContainText("약 12시간");
  await expect(alert).toContainText("12월 18일 오전 7:14");
  await expect(alert).toContainText("한국 시간");
  await expectWithinViewport(alert, 320, "login wait alert");
  await expectWithinViewport(card, 320, "account editor");
  await expect(id).toHaveValue("1234567890");
  await expect(password).toHaveValue("");
  expect(submissions).toBe(1);
  expect(telemetry.unhandledApiRequests).toEqual([]);
  expect(telemetry.pageErrors).toEqual([]);
});

for (const viewport of viewportCases) {
  test(`${viewport.name} keeps the active-watch home layout within bounds`, async ({ page }) => {
    await page.setViewportSize({ width: viewport.width, height: viewport.height });
    const telemetry = observeBrowser(page);
    await installMockApi(page, telemetry);
    await page.goto("/");

    await expect(page.getByRole("heading", { name: "활동 중인 대기" })).toBeVisible();
    await expect(page.locator(".watch-row")).toHaveCount(1);

    const rootWidths = await page.evaluate(() => ({
      documentClient: document.documentElement.clientWidth,
      documentScroll: document.documentElement.scrollWidth,
      bodyClient: document.body.clientWidth,
      bodyScroll: document.body.scrollWidth,
    }));
    expect(rootWidths.documentScroll).toBeLessThanOrEqual(rootWidths.documentClient);
    expect(rootWidths.bodyScroll).toBeLessThanOrEqual(rootWidths.bodyClient);

    for (const selector of [
      ".app-shell",
      ".main-content",
      ".page",
      ".watch-list",
      ".watch-row",
      ".row-actions",
      ".watch-provider",
      ".watch-provider > div",
      ".watch-time",
      ".watch-state",
      ".watch-operational",
      ".watch-seat-evidence",
      ".watch-policy-control",
      ".watch-policy-label",
      ".watch-policy-switch",
      ".watch-booking-action",
      ".watch-booking-button",
      ".watch-control-actions",
    ]) {
      await expectWithinViewport(page.locator(selector), viewport.width);
    }

    await expect(page.locator(".watch-policy-label")).toHaveText("좌석 재발견마다 자동 예매");
    const operationalLayout = await page.locator(".watch-operational").evaluate((element) => ({
      clientWidth: element.clientWidth,
      scrollWidth: element.scrollWidth,
      whiteSpace: getComputedStyle(element).whiteSpace,
    }));
    expect(operationalLayout.whiteSpace).toBe("normal");
    expect(operationalLayout.scrollWidth).toBeLessThanOrEqual(operationalLayout.clientWidth);
    await expectVisibleActionTarget(page.locator(".watch-booking-button"), "official booking action");
    await expectCoreActionTargets(page);
    await expectWatchRegionsDoNotOverlap(page);
    if (usesCompactShell(viewport)) {
      const bottomItems = page.locator(".bottom-item");
      await expect(bottomItems).toHaveCount(4);
      for (let index = 0; index < 4; index += 1) {
        await expectVisibleActionTarget(bottomItems.nth(index), `bottom navigation item ${index + 1}`);
      }
      await expectMobileReadingOrder(page, viewport.height);
    }
    await expectOfficialHandoffWithinBounds(page, viewport);
    await expectReservationsWithinBounds(page, viewport);
    await expectRefreshPreferencesWithinBounds(page, viewport);
    await expectProviderAccountWithinBounds(page, viewport);
    await expectReservationPolicyWithinBounds(page, viewport);
    await expectHomeApiAndBrowserClean(telemetry);
  });
}

for (const viewport of viewportCases) {
  test(`${viewport.name} keeps update confirmation keyboard accessible`, async ({ page }) => {
    await page.setViewportSize({ width: viewport.width, height: viewport.height });
    const telemetry = observeBrowser(page);
    await installMockApi(page, telemetry);
    await page.route("**/api/v1/system/update", (route) => json(route, {
      schema: 1, managed: true, manager_available: true, checked_at: timestamp(),
      current_version: "1.3.3", latest_version: "1.4.0", plan_id: "a".repeat(64),
      available: true, reason: "update_available", message: "새 버전을 설치할 수 있습니다.",
    }));
    // Other status cards are outside this interaction; malformed safe fixtures
    // exercise their existing unavailable state without contacting a server.
    await page.route("**/api/v1/operations/summary", (route) => json(route, {}));
    await page.route("**/api/v1/seat-status-sources", (route) => json(route, []));
    await page.goto("/");
    await page.locator(usesCompactShell(viewport) ? ".bottom-nav .bottom-item" : ".side-nav .nav-item")
      .filter({ hasText: "설정" }).click();
    await page.getByRole("navigation", { name: "설정 메뉴" })
      .getByRole("button", { name: "로그·진행 상태" }).click();
    const region = page.getByRole("region", { name: "앱 업데이트" });
    const apply = region.getByRole("button", { name: "v1.4.0 업데이트" });
    await expect(apply).toBeDisabled();
    await expectWithinViewport(region, viewport.width);
    await expectWithinViewport(page.locator(".system-update-consent"), viewport.width);
    await expectVisibleActionTarget(apply, "update application action");
    await expectVisibleActionTarget(region.getByRole("button", { name: "업데이트 확인" }), "update check action");
    const consent = region.getByRole("checkbox", { name: /업데이트 중 잠시 접속이 끊깁니다/ });
    await consent.focus();
    await page.keyboard.press("Space");
    await expect(consent).toBeChecked();
    await expect(apply).toBeEnabled();
    await page.keyboard.press("Tab");
    await expect(region.getByRole("button", { name: "업데이트 확인" })).toBeFocused();
    const widths = await page.evaluate(() => ({ client: document.documentElement.clientWidth, scroll: document.documentElement.scrollWidth }));
    expect(widths.scroll).toBeLessThanOrEqual(widths.client);
  });
}

const LONG_INSTALL_PATH =
  "/Users/someone/Library/Application Support/MacMiniHomeServer/services/railwait-with-a-long-install-folder-name";

function serverSettingsSnapshot(): Record<string, unknown> {
  const longValue = "x".repeat(180);
  return {
    schema: 1, managed: true, manager_available: true, available: true, reason: "ready",
    revision: "a".repeat(64),
    fields: SETTINGS_FIELD_CONTRACT.map(({ key, kind, scope }) => (kind === "secret"
      ? { key, kind, scope, value: null, configured: true }
      : { key, kind, scope, value: kind === "boolean" ? "false" : "", configured: kind === "boolean" })),
    raw: `COMPOSE_PROJECT_NAME=railwait\nPOSTGRES_PASSWORD=••••••\nLONG_VALUE=${longValue}\n`,
    secret_keys: ["POSTGRES_PASSWORD", "TAGO_SERVICE_KEY"],
    locked_keys: ["COMPOSE_PROJECT_NAME", "RAILWAIT_INSTALL_PROFILE_WITH_A_LONG_NAME"],
    restart_available: true,
    install_location: {
      install_path: LONG_INSTALL_PATH,
      env_path: `${LONG_INSTALL_PATH}/.env`,
      host_os: "darwin",
    },
  };
}

for (const viewport of viewportCases) {
  test(`${viewport.name} keeps server settings within bounds and keyboard operable`, async ({ page }) => {
    await page.setViewportSize({ width: viewport.width, height: viewport.height });
    const telemetry = observeBrowser(page);
    await installMockApi(page, telemetry);
    await page.route("**/api/v1/system/settings", (route) => json(route, serverSettingsSnapshot()));
    await page.goto("/");
    await page.locator(usesCompactShell(viewport) ? ".bottom-nav .bottom-item" : ".side-nav .nav-item")
      .filter({ hasText: "설정" }).click();
    await page.getByRole("navigation", { name: "설정 메뉴" })
      .getByRole("button", { name: "서버 설정" }).click();
    const region = page.getByRole("region", { name: "서버 설정" });
    const form = region.getByRole("form", { name: "서버 설정 항목" });
    await expect(form).toBeVisible();

    await expectWithinViewport(page.locator(".settings-panel"), viewport.width, "settings panel");
    const groups = form.locator(".server-settings-group");
    await expect(groups).toHaveCount(4);
    for (let index = 0; index < 4; index += 1) {
      await expectWithinViewport(groups.nth(index), viewport.width, `server settings group ${index + 1}`);
    }
    const switchRows = region.locator(".server-settings-switch");
    await expect(switchRows).toHaveCount(6);
    for (let index = 0; index < 6; index += 1) {
      await expectVisibleActionTarget(switchRows.nth(index), `server settings switch ${index + 1}`);
    }
    await expectVisibleActionTarget(
      region.getByRole("button", { name: "개발자 확인 값 채우기" }),
      "developer app link values action",
    );

    const linkSwitch = region.getByRole("switch", { name: "SRT 예매 홈 앱 연결" });
    await linkSwitch.focus();
    await page.keyboard.press("Space");
    await expect(linkSwitch).toBeChecked();
    await expect(region.getByText("버전을 입력하기 전까지 이 연결은 꺼진 상태로 동작합니다.")).toBeVisible();
    await region.getByRole("textbox", { name: "SRT 예매 홈 검증한 앱 버전" }).fill("2.0.41");
    await expect(region.getByText("웹 화면만 다시 시작합니다(몇 초). 진행 중인 대기에는 영향이 없습니다.")).toBeVisible();
    const apply = region.getByRole("button", { name: "변경 적용" });
    await expect(apply).toBeEnabled();
    await expectWithinViewport(region.locator(".server-settings-review"), viewport.width, "server settings review");
    await expectVisibleActionTarget(apply, "server settings apply action");
    await expectVisibleActionTarget(region.getByRole("button", { name: "변경 취소" }), "server settings reset action");

    await region.getByText("고급: .env 직접 편집").click();
    const editor = region.getByRole("textbox", { name: ".env 원문" });
    await expect(editor).toBeVisible();
    await expectVisibleActionTarget(region.locator(".server-settings-advanced > summary"), "advanced editor summary");
    await expectWithinViewport(region.locator(".server-settings-advanced"), viewport.width, "advanced editor");
    await expectVisibleActionTarget(region.getByRole("button", { name: "원문 적용" }), "raw apply action");

    const location = region.getByRole("region", { name: "설정 파일 위치" });
    await expectWithinViewport(location, viewport.width, "install location card");
    for (const name of [
      ".env 위치 복사",
      "Finder에서 .env 보기 명령 복사",
      "railwait CLI(1.5.0 이상)로 열기 명령 복사",
    ]) {
      await expectVisibleActionTarget(location.getByRole("button", { name }), name);
    }

    const restartPanel = region.getByRole("region", { name: "서비스 다시 시작" });
    await expectWithinViewport(restartPanel, viewport.width, "service restart panel");
    const restart = restartPanel.getByRole("button", { name: "앱 서비스 다시 시작" });
    await expect(restart).toBeDisabled();
    const restartConsent = restartPanel.locator(".server-settings-consent");
    await expectVisibleActionTarget(restartConsent, "service restart consent");
    await restartPanel.getByRole("checkbox").check();
    await expect(restart).toBeEnabled();
    await expectVisibleActionTarget(restart, "service restart action");

    const widths = await page.evaluate(() => ({
      client: document.documentElement.clientWidth,
      scroll: document.documentElement.scrollWidth,
    }));
    expect(widths.scroll).toBeLessThanOrEqual(widths.client);
    expect(telemetry.pageErrors).toEqual([]);
  });
}

for (const viewport of viewportCases) {
  test(`${viewport.name} keeps the manager upgrade guidance within bounds`, async ({ page }) => {
    await page.setViewportSize({ width: viewport.width, height: viewport.height });
    const telemetry = observeBrowser(page);
    await installMockApi(page, telemetry);
    await page.route("**/api/v1/system/settings", (route) => json(route, {
      schema: 1, managed: true, manager_available: true, available: false, reason: "manager_upgrade_required",
      revision: null, fields: [], raw: null, secret_keys: [], locked_keys: [],
    }));
    await page.goto("/");
    await page.locator(usesCompactShell(viewport) ? ".bottom-nav .bottom-item" : ".side-nav .nav-item")
      .filter({ hasText: "설정" }).click();
    await page.getByRole("navigation", { name: "설정 메뉴" })
      .getByRole("button", { name: "서버 설정" }).click();
    const region = page.getByRole("region", { name: "서버 설정" });
    await expect(region.getByText("서버 설정을 바꾸려면 설치한 컴퓨터의 관리 서비스를 한 번 교체해야 합니다.")).toBeVisible();

    await expectWithinViewport(region, viewport.width, "manager upgrade guidance");
    for (const label of ["macOS·Linux", "Windows PowerShell"]) {
      await expectVisibleActionTarget(region.getByRole("button", { name: `${label} 명령 복사` }), `${label} copy action`);
    }
    const widths = await page.evaluate(() => ({
      client: document.documentElement.clientWidth,
      scroll: document.documentElement.scrollWidth,
    }));
    expect(widths.scroll).toBeLessThanOrEqual(widths.client);
    expect(telemetry.pageErrors).toEqual([]);
  });
}

for (const viewport of viewportCases) {
  test(`${viewport.name} keeps the administrator SSO status readable on a local HTTP origin`, async ({ page }) => {
    await page.setViewportSize({ width: viewport.width, height: viewport.height });
    const telemetry = observeBrowser(page);
    await installMockApi(page, telemetry);
    await page.route("**/api/v1/auth/sso/settings", (route) => json(route, {
      enabled: true,
      source: "web",
      revision: "a".repeat(64),
      issuer_url: "https://sso.example.org/realms/rail",
      client_id: "railwait",
      redirect_uri: "https://rail.example.org/api/v1/auth/oidc/callback",
      client_secret_configured: true,
      admin_subject_configured: true,
      local_password_configured: true,
      allowed_origins: ["https://rail.example.org"],
    }));
    await page.goto("/");
    await page.getByRole("button", { name: "설정", exact: true }).click();
    await page.getByRole("button", { name: "보안", exact: true }).click();
    const form = page.getByRole("form", { name: "관리자 SSO 설정" });
    const toggle = form.getByRole("switch", { name: "SSO 사용" });
    await expect(toggle).toBeChecked();
    await expect(toggle).toBeDisabled();
    await expect(form.getByText("https://rail.example.org", { exact: true })).toBeVisible();
    await expectWithinViewport(form, viewport.width, "administrator SSO settings");
    await expectVisibleActionTarget(form.locator(".server-settings-switch"), "administrator SSO switch");
    await expect(page.getByRole("region", { name: "OS 알림 연결" })).toHaveCount(0);
    await expect(form.locator("input[type=password]")).toHaveCount(0);
    expect(telemetry.unhandledApiRequests).toEqual([]);
  });
}
