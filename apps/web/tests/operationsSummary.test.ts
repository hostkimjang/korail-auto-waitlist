import { beforeEach, describe, expect, it, vi } from "vitest";
import { fetchOperationsSummary } from "../src/api/operationsSummary";
import { mapOperationsSummary } from "../src/api/operationsSummaryContract";
import { fetchSeatStatusSources } from "../src/api/seatStatusSources";
import { mapSeatStatusSources } from "../src/api/seatStatusSourcesContract";

export function operationsPayload() {
  return {
    generated_at: "2026-07-29T03:30:00Z",
    window: { from_at: "2026-07-28T03:30:00Z", to_at: "2026-07-29T03:30:00Z", hours: 24 },
    seat_observation_error_rate: {
      numerator: 0,
      denominator: 0,
      rate: null,
      definition: "좌석 관측 오류 / 전체 좌석 관측",
    },
    notification_delivery_failure_rate: {
      numerator: 1,
      denominator: 10,
      rate: 0.1,
      definition: "최종 실패 / (전달 성공 + 최종 실패)",
    },
    window_counts: {
      seat_observations: 0,
      seat_observation_errors: 0,
      reservation_attempts: 3,
      reservation_failures: 1,
      watch_transitions: 8,
      watch_failure_transitions: 1,
      notification_events: 12,
      notification_sent: 9,
      notification_failed: 1,
    },
    current_counts: {
      watches_by_status: [{ status: "watching", count: 2 }],
      notification_outbox_pending: 2,
    },
    source_freshness: [{
      source: "notification_delivery",
      status: "fresh",
      observed_at: "2026-07-29T03:29:00Z",
      age_seconds: 60,
      timestamp_basis: "processed_at",
    }],
    services: [
      { service: "api", status: "healthy", observed_at: "2026-07-29T03:30:00Z", evidence: "summary_request_succeeded" },
      { service: "database", status: "healthy", observed_at: "2026-07-29T03:30:00Z", evidence: "summary_query_succeeded" },
    ],
    provider_circuits: [{
      provider: "korail",
      state: "closed",
      updated_at: "2026-07-29T03:25:00Z",
      manual_resume_required: false,
    }],
    recent_entries: [
      {
        occurred_at: "2026-07-29T03:29:00Z",
        kind: "notification_delivery",
        level: "info",
        status: "sent",
        error_category: null,
        provider: null,
        train_number: null,
        departure_at: null,
        seat_class: null,
        reason_code: null,
      },
      {
        occurred_at: "2026-07-29T03:28:00Z",
        kind: "reservation_attempt",
        level: "info",
        status: "not_available",
        error_category: null,
        provider: "korail",
        train_number: "123",
        departure_at: "2026-08-15T04:57:00Z",
        seat_class: "standard",
        reason_code: "reservation_not_available",
      },
      {
        occurred_at: "2026-07-29T03:27:00Z",
        kind: "watch_transition",
        level: "info",
        status: "completed",
        error_category: null,
        provider: "srt",
        train_number: "307",
        departure_at: "2026-08-15T01:58:00Z",
        seat_class: "first",
        reason_code: "payment_completed",
      },
      {
        occurred_at: "2026-07-29T03:26:00Z",
        kind: "seat_observation",
        level: "error",
        status: "error",
        error_category: "timeout",
        provider: "korail",
        train_number: "382",
        departure_at: "2026-09-04T00:35:00Z",
        seat_class: "first",
        reason_code: null,
      },
      {
        occurred_at: "2026-07-29T03:25:00Z",
        kind: "reservation_attempt",
        level: "warning",
        status: "auth_required",
        error_category: null,
        provider: "srt",
        train_number: "374",
        departure_at: "2026-08-13T13:52:00Z",
        seat_class: "standard",
        reason_code: "reservation_auth_required",
      },
      {
        occurred_at: "2026-07-29T03:24:00Z",
        kind: "reservation_attempt",
        level: "warning",
        status: "unknown",
        error_category: null,
        provider: "korail",
        train_number: "86",
        departure_at: "2026-08-14T00:24:00Z",
        seat_class: "standard",
        reason_code: "delay_consent_required",
        confirmation_diagnostic_code: "official_record_ambiguous",
      },
    ],
    limitations: [
      "http_and_process_errors_are_not_durably_recorded",
      "worker_and_scheduler_health_depend_on_redis_heartbeats",
      "recent_entries_are_sanitized_categories_without_identifiers_or_raw_errors",
    ],
    unresolved_notice: null,
  };
}

describe("operations summary API contract", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("maps the authenticated API shape and preserves explicit rate scope", () => {
    const result = mapOperationsSummary(operationsPayload());

    expect(result.window).toEqual({
      fromAt: "2026-07-28T03:30:00Z",
      toAt: "2026-07-29T03:30:00Z",
      hours: 24,
    });
    expect(result.seatObservationErrorRate).toMatchObject({
      numerator: 0,
      denominator: 0,
      rate: null,
      definition: "좌석 관측 오류 / 전체 좌석 관측",
    });
    expect(result.currentCounts.watchesByStatus).toEqual([{ status: "watching", count: 2 }]);
    expect(result.sourceFreshness[0]).toMatchObject({ source: "notification_delivery", status: "fresh" });
    expect(result.recentEntries[0]).toMatchObject({ kind: "notification_delivery", level: "info" });
    expect(result.recentEntries[1]).toMatchObject({
      trainNumber: "123",
      departureAt: "2026-08-15T04:57:00Z",
      seatClass: "standard",
      reasonCode: "reservation_not_available",
    });
    expect(result.recentEntries[2]).toMatchObject({
      status: "completed",
      trainNumber: "307",
      seatClass: "first",
      reasonCode: "payment_completed",
    });
    expect(result.recentEntries[3]).toMatchObject({
      kind: "seat_observation",
      status: "error",
      errorCategory: "timeout",
    });
    expect(result.recentEntries[4]).toMatchObject({
      status: "auth_required",
      reasonCode: "reservation_auth_required",
    });
    expect(result.recentEntries[5]).toMatchObject({
      status: "unknown",
      reasonCode: "delay_consent_required",
      confirmationDiagnosticCode: "official_record_ambiguous",
    });
  });

  it("fails closed for unknown enums and malformed timestamps", () => {
    const payload = operationsPayload();
    payload.services[0] = {
      service: "api",
      status: "surprising",
      observed_at: "not-a-date",
      evidence: "summary_request_succeeded",
    };
    payload.provider_circuits[0] = {
      provider: "korail",
      state: "bypassed",
      updated_at: "2026-07-29T03:25:00Z",
      manual_resume_required: false,
    };
    payload.recent_entries[0] = {
      occurred_at: "2026-07-29T03:29:00Z",
      kind: "notification_delivery",
      level: "debug",
      status: "sent",
      error_category: null,
      provider: "rogue-provider",
      train_number: "contains\u0000control",
      departure_at: "2026-08-15T04:57:00",
      seat_class: "vip",
      reason_code: "raw_provider_reason",
      confirmation_diagnostic_code: "future_diagnostic_code",
    };

    const result = mapOperationsSummary(payload);

    expect(result.services[0]).toMatchObject({ status: "unknown", observedAt: null });
    expect(result.providerCircuits[0]?.state).toBe("unknown");
    expect(result.recentEntries[0]?.level).toBe("warning");
    expect(result.recentEntries[0]).toMatchObject({
      trainNumber: null,
      departureAt: null,
      seatClass: null,
      reasonCode: null,
      confirmationDiagnosticCode: null,
      provider: null,
    });
    expect(result.isPartial).toBe(true);
  });

  it("maps an unresolved notice shape and keeps its limitation", () => {
    const result = mapOperationsSummary({
      ...operationsPayload(),
      limitations: [...operationsPayload().limitations, "unresolved_notice_shape_captured"],
      unresolved_notice: {
        observed_at: "2026-11-11T02:50:00Z",
        stage: "search_notice_unrecognized",
        close_method: "fallback_escape",
        attempts: 1,
        shape_summary: "div.korailPopup2027 aria-modal=true 1 controls [확인] no risky tags",
      },
    });

    expect(result.unresolvedNotice).toEqual({
      observedAt: "2026-11-11T02:50:00Z",
      stage: "search_notice_unrecognized",
      closeMethod: "fallback_escape",
      attempts: 1,
      shapeSummary: "div.korailPopup2027 aria-modal=true 1 controls [확인] no risky tags",
      reasons: [],
    });
    expect(result.unresolvedNotice?.shapeSummary).toContain("aria-modal=true");
    expect(result.limitations).toContain("unresolved_notice_shape_captured");
    expect(result.isPartial).toBe(false);
  });

  it("keeps only known unresolved notice reasons once each", () => {
    const result = mapOperationsSummary({
      ...operationsPayload(),
      unresolved_notice: {
        observed_at: "2026-11-17T07:14:18Z",
        stage: "search_notice_unrecognized",
        close_method: "fallback_close_button",
        attempts: 0,
        shape_summary: "div aria-modal=true dialog evidence=none 1 controls [close] inputs []",
        reasons: ["no_public_evidence", "brand_new_reason", "no_public_evidence", 7, "input_field"],
      },
    });

    expect(result.unresolvedNotice?.reasons).toEqual(["no_public_evidence", "input_field"]);
    expect(mapOperationsSummary({
      ...operationsPayload(),
      unresolved_notice: {
        stage: "search_notice_unrecognized",
        close_method: "fallback_close_button",
        attempts: 0,
        shape_summary: "x",
        reasons: "input_field",
      },
    }).unresolvedNotice?.reasons).toEqual([]);
  });

  it("drops malformed or absent unresolved notice payloads without failing the summary", () => {
    expect(mapOperationsSummary(operationsPayload()).unresolvedNotice).toBeNull();
    expect(mapOperationsSummary({
      ...operationsPayload(),
      unresolved_notice: { stage: "brand_new_stage", close_method: "none", attempts: 0, shape_summary: "x" },
    }).unresolvedNotice).toBeNull();
    expect(mapOperationsSummary({
      ...operationsPayload(),
      unresolved_notice: { stage: "search_notice_persisted", close_method: "none", attempts: 99, shape_summary: "x" },
    }).unresolvedNotice).toBeNull();
    expect(mapOperationsSummary({
      ...operationsPayload(),
      unresolved_notice: {
        observed_at: null,
        stage: "search_notice_unrecognized",
        close_method: "none",
        attempts: 0,
        shape_summary: `form[0] xy`,
      },
    }).unresolvedNotice?.shapeSummary).toBe("form[0] x y");
  });

  it("uses the operations summary endpoint without sending payload data", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify(operationsPayload()), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    }));
    vi.stubGlobal("fetch", fetchMock);

    await fetchOperationsSummary();

    expect(fetchMock).toHaveBeenCalledWith("/api/v1/operations/summary", expect.objectContaining({
      credentials: "include",
      headers: { Accept: "application/json" },
    }));
    expect(fetchMock.mock.calls[0]?.[1]).not.toHaveProperty("body");
  });

  it("maps only the two recognised seat-status sources and closes malformed items", () => {
    const sources = mapSeatStatusSources([
      {
        provider: "korail",
        source: "korail_browser",
        state: "cooldown",
        cause: "provider_access_restricted",
        retry_after_seconds: 61.1,
        cooldown_scope: "shared",
      },
      {
        provider: "srt",
        source: "srt_live",
        state: "ready",
        cause: null,
        retry_after_seconds: null,
      },
      {
        provider: "korail",
        source: "unexpected_source",
        state: "ready",
        cause: null,
        retry_after_seconds: null,
      },
    ]);

    expect(sources).toEqual([
      {
        provider: "korail",
        source: "korail_browser",
        state: "cooldown",
        cause: "provider_access_restricted",
        retryAfterSeconds: 62,
        cooldownScope: "shared",
      },
      {
        provider: "srt",
        source: "srt_live",
        state: "ready",
        cause: null,
        retryAfterSeconds: null,
      },
    ]);
    expect(mapSeatStatusSources({ sources: [] })).toEqual([
      { provider: "korail", source: "korail_browser", state: "unknown", cause: null, retryAfterSeconds: null },
      { provider: "srt", source: "srt_live", state: "unknown", cause: null, retryAfterSeconds: null },
    ]);
    expect(mapSeatStatusSources([
      {
        provider: "korail",
        source: "korail_browser",
        state: "cooldown",
        cause: "provider_access_restricted",
        retry_after_seconds: null,
      },
    ])[0]).toEqual({
      provider: "korail",
      source: "korail_browser",
      state: "unknown",
      cause: null,
      retryAfterSeconds: null,
    });
  });

  it("offers reset only for one unambiguous, revisioned Korail seat timer", () => {
    const timer = {
      provider: "korail", source: "korail_browser", state: "cooldown",
      cause: "provider_access_restricted", retry_after_seconds: 37,
      cooldown_scope: "seat_query", reset_revision: "a".repeat(32),
    };
    expect(mapSeatStatusSources([timer])[0]?.resetRevision).toBe(timer.reset_revision);
    for (const other of [
      { cooldown_scope: "shared" }, { cooldown_scope: null }, { cause: "source_unavailable" },
      { provider: "srt", source: "srt_live" }, { reset_revision: "short" },
      { reset_revision: 42 }, { reset_revision: "g".repeat(32) },
    ]) {
      expect(mapSeatStatusSources([{ ...timer, ...other }]).every((item) => !item.resetRevision)).toBe(true);
    }
    const ready = { ...timer, state: "ready", cause: null, retry_after_seconds: null, cooldown_scope: null };
    expect(mapSeatStatusSources([ready])[0]?.state).toBe("unknown");
    expect(mapSeatStatusSources([timer, timer])[0]?.state).toBe("unknown");
    expect(mapSeatStatusSources([timer, ready])[0]?.state).toBe("unknown");
  });

  it("does not infer a shared wait or accept a conflicting ready signal", () => {
    const [korail, srt] = mapSeatStatusSources([
      { provider: "korail", source: "korail_browser", state: "ready",
        cause: null, retry_after_seconds: null, cooldown_scope: "shared" },
      { provider: "srt", source: "srt_live", state: "cooldown",
        cause: "provider_access_restricted", retry_after_seconds: 30, cooldown_scope: "shared" },
    ]);
    expect(korail?.state).toBe("unknown");
    expect(srt?.state).toBe("cooldown");
    expect(srt?.cooldownScope).toBeUndefined();
  });

  it("uses the authenticated seat-status source endpoint without sending payload data", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify([
      { provider: "korail", source: "korail_browser", state: "ready", cause: null, retry_after_seconds: null },
      { provider: "srt", source: "srt_live", state: "ready", cause: null, retry_after_seconds: null },
    ]), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    }));
    vi.stubGlobal("fetch", fetchMock);

    await fetchSeatStatusSources();

    expect(fetchMock).toHaveBeenCalledWith("/api/v1/seat-status/status", expect.objectContaining({
      credentials: "include",
      headers: { Accept: "application/json" },
    }));
    expect(fetchMock.mock.calls[0]?.[1]).not.toHaveProperty("body");
  });
});
