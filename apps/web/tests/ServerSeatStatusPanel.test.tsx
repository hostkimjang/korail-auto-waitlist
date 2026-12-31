import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ServerSeatStatusPanel } from "../src/features/new-wait/ServerSeatStatusPanel";
import { summarizeServerSeatStatus } from "../src/features/new-wait/serverSeatStatusSummary";

describe("server seat status summary", () => {
  it("reports a complete automatic server observation", () => {
    const summary = summarizeServerSeatStatus(
      [train("KORAIL", "available"), train("SRT", "sold_out")],
      ["KORAIL", "SRT"],
      {
        KORAIL: { status: "success" },
        SRT: { status: "success" },
      },
      [],
    );

    expect(summary).toEqual({
      state: "complete",
      observedSeatCount: 4,
      unknownSeatCount: 0,
      retryableProviders: [],
      restrictedProviders: [],
      korailImportContext: null,
    });
  });

  it("accepts standing-only as a complete observed server status", () => {
    expect(summarizeServerSeatStatus(
      [train("KORAIL", "standing_only")],
      ["KORAIL"],
      { KORAIL: { status: "success" } },
      [],
    )).toMatchObject({
      state: "complete",
      observedSeatCount: 2,
      unknownSeatCount: 0,
    });
  });

  it("keeps unknown seats fail-closed and identifies only their provider for retry", () => {
    const summary = summarizeServerSeatStatus(
      [train("KORAIL", "unknown", "not_observed"), train("SRT", "sold_out")],
      ["KORAIL", "SRT"],
      {
        KORAIL: { status: "success" },
        SRT: { status: "success" },
      },
      [],
    );

    expect(summary).toMatchObject({
      state: "partial",
      observedSeatCount: 2,
      unknownSeatCount: 2,
      retryableProviders: ["KORAIL"],
    });
  });

  it("marks a provider protection response as restricted without offering a retry", () => {
    const summary = summarizeServerSeatStatus(
      [train(
        "KORAIL",
        "unknown",
        "not_observed",
        {},
        "provider_access_restricted",
      )],
      ["KORAIL"],
      { KORAIL: { status: "success" } },
      [],
    );

    expect(summary).toMatchObject({
      state: "restricted",
      observedSeatCount: 0,
      unknownSeatCount: 2,
      retryableProviders: [],
      restrictedProviders: ["KORAIL"],
    });
  });

  it("does not overstate a mixed unknown result as a provider restriction", () => {
    const mixedTrain = train(
      "KORAIL",
      "unknown",
      "not_observed",
      {},
      "provider_access_restricted",
    );
    mixedTrain.seat_classes = mixedTrain.seat_classes.map((seatClass, index) => ({
      ...seatClass,
      provenance: {
        ...seatClass.provenance,
        reason: index === 0 ? "provider_access_restricted" : "source_not_configured",
      },
    }));

    const summary = summarizeServerSeatStatus(
      [mixedTrain],
      ["KORAIL"],
      { KORAIL: { status: "success" } },
      [],
    );

    expect(summary.state).toBe("partial");
  });

  it("reports an elapsed departure window without a retryable provider", () => {
    const summary = summarizeServerSeatStatus(
      [train(
        "KORAIL",
        "unknown",
        "not_observed",
        {},
        "departure_window_elapsed",
      )],
      ["KORAIL"],
      { KORAIL: { status: "success" } },
      [],
    );

    expect(summary).toMatchObject({
      state: "elapsed",
      observedSeatCount: 0,
      unknownSeatCount: 2,
      retryableProviders: [],
    });
  });

  it("retries only providers with genuine unknown results when elapsed results are mixed in", () => {
    const summary = summarizeServerSeatStatus(
      [
        train(
          "KORAIL",
          "unknown",
          "not_observed",
          {},
          "departure_window_elapsed",
        ),
        train("SRT", "unknown", "not_observed", {}, "source_not_configured"),
      ],
      ["KORAIL", "SRT"],
      {
        KORAIL: { status: "success" },
        SRT: { status: "success" },
      },
      [],
    );

    expect(summary).toMatchObject({
      state: "partial",
      observedSeatCount: 0,
      unknownSeatCount: 4,
      retryableProviders: ["SRT"],
    });
  });

  it("keeps an observed future result partial when elapsed trains are mixed in", () => {
    const summary = summarizeServerSeatStatus(
      [
        train("KORAIL", "available"),
        train(
          "KORAIL",
          "unknown",
          "not_observed",
          {},
          "departure_window_elapsed",
        ),
      ],
      ["KORAIL"],
      { KORAIL: { status: "success" } },
      [],
    );

    expect(summary).toMatchObject({
      state: "partial",
      observedSeatCount: 2,
      unknownSeatCount: 2,
      retryableProviders: [],
    });
  });

  it("never retries a restricted provider when it is mixed with elapsed results", () => {
    const summary = summarizeServerSeatStatus(
      [
        train(
          "KORAIL",
          "unknown",
          "not_observed",
          {},
          "departure_window_elapsed",
        ),
        train(
          "SRT",
          "unknown",
          "not_observed",
          {},
          "provider_access_restricted",
        ),
      ],
      ["KORAIL", "SRT"],
      { KORAIL: { status: "success" }, SRT: { status: "success" } },
      [],
    );

    expect(summary).toMatchObject({
      state: "partial",
      retryableProviders: [],
    });
  });

  it("retries an errored provider without retrying a restricted provider", () => {
    const summary = summarizeServerSeatStatus(
      [train(
        "SRT",
        "unknown",
        "not_observed",
        {},
        "provider_access_restricted",
      )],
      ["KORAIL", "SRT"],
      { KORAIL: { status: "error" }, SRT: { status: "success" } },
      [],
    );

    expect(summary).toMatchObject({
      state: "error",
      retryableProviders: ["KORAIL"],
      restrictedProviders: ["SRT"],
    });
  });

  it("fails closed when external status or provenance strings are invalid", () => {
    const invalidStatus = train("KORAIL", "invented_status");
    const invalidProvenance = train("SRT", "available", "invented_provenance");
    const summary = summarizeServerSeatStatus(
      [invalidStatus, invalidProvenance],
      ["KORAIL", "SRT"],
      { KORAIL: { status: "success" }, SRT: { status: "success" } },
      [],
    );

    expect(summary).toMatchObject({
      state: "partial",
      observedSeatCount: 0,
      unknownSeatCount: 4,
      retryableProviders: ["KORAIL", "SRT"],
    });
  });

  it("derives one exact KORAIL route and date for a user-triggered browser import", () => {
    const summary = summarizeServerSeatStatus(
      [train("KORAIL", "unknown", "not_observed", {
        origin: "서울",
        destination: "부산",
        departure_at: "2030-07-30T12:00:00+09:00",
      })],
      ["KORAIL"],
      { KORAIL: { status: "success" } },
      [],
    );

    expect(summary.korailImportContext).toEqual({
      origin: "서울",
      destination: "부산",
      travelDate: "2030-07-30",
    });
  });
});

describe("ServerSeatStatusPanel", () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("shows retry only as a fallback for unresolved server results", async () => {
    const user = userEvent.setup();
    const onRetry = vi.fn().mockResolvedValue(undefined);
    render(<ServerSeatStatusPanel
      summary={{
        state: "partial",
        observedSeatCount: 2,
        unknownSeatCount: 2,
        retryableProviders: ["KORAIL"],
        restrictedProviders: [],
        korailImportContext: null,
      }}
      onRetry={onRetry}
    />);

    expect(screen.getByText("일부 좌석 상태를 확인하지 못했습니다")).toBeTruthy();
    const retry = screen.getByRole("button", { name: "서버에서 좌석 상태 다시 조회" });
    await user.click(retry);
    expect(onRetry).toHaveBeenCalledWith(["KORAIL"]);
  });

  it("does not show a manual action after automatic refresh succeeds", () => {
    render(<ServerSeatStatusPanel
      summary={{
        state: "complete",
        observedSeatCount: 4,
        unknownSeatCount: 0,
        retryableProviders: [],
        restrictedProviders: [],
        korailImportContext: null,
      }}
      onRetry={vi.fn()}
    />);

    expect(screen.getByText("좌석 상태 자동 반영 완료")).toBeTruthy();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("shows the shared hold in KST and opens a manual retry only after a fresh ready response", async () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-12-28T07:30:45Z"));
    const fetchStatus = vi.fn()
      .mockResolvedValueOnce(statusResponse(2, "shared"))
      .mockResolvedValueOnce(statusResponse(7, "seat_query"))
      .mockResolvedValueOnce(statusResponse(null));
    vi.stubGlobal("fetch", fetchStatus);
    const onRetry = vi.fn().mockResolvedValue(undefined);
    const panel = render(<ServerSeatStatusPanel summary={restrictedSummary()} onRetry={onRetry} />);
    await act(() => vi.advanceTimersByTimeAsync(0));

    expect(screen.getByText("공식 좌석 조회가 제한되었습니다")).toBeTruthy();
    expect(screen.getByText(/코레일 · 로그인·좌석 조회 공통 대기 · 12월 28일 16:31 종료 예상/))
      .toBeTruthy();
    const official = screen.getByRole("link", { name: "코레일에서 직접 확인" });
    expect(official.getAttribute("href")).toBe("https://www.korail.com/ticket/search/general");
    expect(official.getAttribute("rel")).toBe("noopener noreferrer");
    expect(screen.queryByRole("button")).toBeNull();
    panel.rerender(<ServerSeatStatusPanel summary={restrictedSummary()} onRetry={onRetry} />);
    expect(fetchStatus).toHaveBeenCalledTimes(1);
    await act(() => vi.advanceTimersByTimeAsync(2000));
    expect(screen.getByText(/코레일 · 좌석 조회 대기/)).toBeTruthy();
    expect(screen.queryByRole("button")).toBeNull();
    await act(() => vi.advanceTimersByTimeAsync(7000));
    expect(screen.getByText(/서버 대기가 끝났습니다. 좌석은 아직 미확인입니다./)).toBeTruthy();
    expect(onRetry).not.toHaveBeenCalled();
    expect(fetchStatus).toHaveBeenCalledTimes(3);
    expect(fetchStatus.mock.calls.every(([url]) => url === "/api/v1/seat-status/status")).toBe(true);
    await act(async () => screen.getByRole("button", { name: "서버에서 좌석 상태 다시 조회" }).click());
    expect(onRetry).toHaveBeenCalledExactlyOnceWith(["KORAIL"]);
    panel.unmount();
    await vi.advanceTimersByTimeAsync(60_000);
    expect(fetchStatus).toHaveBeenCalledTimes(3);
  });

  it("drops a stale ready response when the affected provider changes and fails closed on errors", async () => {
    let finish: ((response: Response) => void) | undefined;
    const fetchStatus = vi.fn()
      .mockImplementationOnce(() => new Promise<Response>((resolve) => { finish = resolve; }))
      .mockRejectedValueOnce(new Error("unavailable"));
    vi.stubGlobal("fetch", fetchStatus);
    const panel = render(<ServerSeatStatusPanel summary={restrictedSummary()} onRetry={vi.fn()} />);
    panel.rerender(<ServerSeatStatusPanel summary={restrictedSummary("SRT")} onRetry={vi.fn()} />);
    await act(async () => finish?.(statusResponse(null)));
    expect(fetchStatus.mock.calls[0]?.[1]?.signal.aborted).toBe(true);
    expect(screen.getByText(/SRT · 서버 대기 종료 시각을 확인할 수 없습니다/)).toBeTruthy();
    expect(screen.queryByText(/코레일/)).toBeNull();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("explains an elapsed departure window without offering a retry", () => {
    render(<ServerSeatStatusPanel
      summary={{
        state: "elapsed",
        observedSeatCount: 0,
        unknownSeatCount: 2,
        retryableProviders: [],
        restrictedProviders: [],
        korailImportContext: null,
      }}
      onRetry={vi.fn()}
    />);

    expect(screen.getByText("선택한 출발 시간대가 지났습니다")).toBeTruthy();
    expect(screen.getByText(/이미 운행이 끝난 시간대라 현재 좌석 상태를 다시 조회하지 않습니다/))
      .toBeTruthy();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("disables retry while its request is pending and ignores a second click", async () => {
    const user = userEvent.setup();
    let resolveRetry: (() => void) | undefined;
    const onRetry = vi.fn(() => new Promise<void>((resolve) => {
      resolveRetry = resolve;
    }));
    render(<ServerSeatStatusPanel
      summary={{
        state: "partial",
        observedSeatCount: 2,
        unknownSeatCount: 2,
        retryableProviders: ["KORAIL"],
        restrictedProviders: [],
        korailImportContext: null,
      }}
      onRetry={onRetry}
    />);

    const retry = screen.getByRole("button", { name: "서버에서 좌석 상태 다시 조회" });
    await user.dblClick(retry);

    expect(onRetry).toHaveBeenCalledTimes(1);
    const pendingRetry = screen.getByRole<HTMLButtonElement>(
      "button",
      { name: "좌석 상태 다시 조회 중" },
    );
    expect(pendingRetry.getAttribute("aria-busy")).toBe("true");
    expect(pendingRetry.disabled).toBe(true);

    resolveRetry?.();
    const completedRetry = await screen.findByRole<HTMLButtonElement>(
      "button",
      { name: "서버에서 좌석 상태 다시 조회" },
    );
    expect(completedRetry.disabled).toBe(false);
  });

});

function restrictedSummary(provider = "KORAIL") {
  return summarizeServerSeatStatus(
    [train(provider, "unknown", "not_observed", {}, "provider_access_restricted")],
    [provider], { [provider]: { status: "success" } }, [],
  );
}

function statusResponse(seconds: number | null, scope?: string): Response {
  return new Response(JSON.stringify([{
    provider: "korail", source: "korail_browser",
    state: seconds === null ? "ready" : "cooldown",
    cause: seconds === null ? null : "provider_access_restricted",
    retry_after_seconds: seconds, cooldown_scope: scope,
  }]));
}

function train(
  provider: string,
  status: string,
  provenanceKind = "official_provider",
  identity: Record<string, string> = {},
  unobservedReason?: string,
) {
  return {
    provider,
    ...identity,
    seat_classes: ["standard", "first"].map((seatClass) => ({
      seat_class: seatClass,
      status,
      provenance: { kind: provenanceKind, reason: unobservedReason },
    })),
  };
}
