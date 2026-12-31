import { useEffect, useState } from "react";

import type { RailProvider } from "../../api/providerAccounts";
import { fetchSeatStatusSources, resetKorailQueryTimer } from "../../api/seatStatusSources";
import type { SeatStatusSource } from "../../api/seatStatusSourcesContract";

interface SeatQueryHold {
  provider: RailProvider;
  ready: boolean;
  message: string;
  reset?: { pending: boolean; onReset: () => void };
}

interface StatusSnapshot {
  key: string;
  signal: AbortSignal;
  receivedAt: number;
  sources: SeatStatusSource[];
  resetState: "idle" | "pending" | "unconfirmed";
  onReset: (revision: string) => void;
}

const koreaTime = new Intl.DateTimeFormat("ko-KR", {
  timeZone: "Asia/Seoul",
  month: "long",
  day: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});

function holdMessage(source: SeatStatusSource | undefined, receivedAt: number): string {
  if (source?.state === "ready") return "서버 대기가 끝났습니다. 좌석은 아직 미확인입니다.";
  if (source?.state !== "cooldown" || source.retryAfterSeconds === null) {
    return "서버 대기 종료 시각을 확인할 수 없습니다.";
  }
  const until = Math.ceil((receivedAt + source.retryAfterSeconds * 1000) / 60_000) * 60_000;
  if (!Number.isFinite(new Date(until).getTime())) return "서버에서 조회를 보류하고 있습니다.";
  const scope = source.cooldownScope === "shared" ? "로그인·좌석 조회 공통 대기"
    : source.cooldownScope === "seat_query" ? "좌석 조회 대기" : "서버 대기";
  return `${scope} · ${koreaTime.format(until)} 종료 예상 (한국 시간)`;
}

// One stalled response must not leave the reset button busy or stop status polling.
async function withDeadline<T>(parent: AbortSignal, send: (signal: AbortSignal) => Promise<T>): Promise<T> {
  const controller = new AbortController();
  const abort = () => controller.abort();
  parent.addEventListener("abort", abort, { once: true });
  const timeout = setTimeout(abort, 10_000);
  try {
    return await send(controller.signal);
  } finally {
    clearTimeout(timeout);
    parent.removeEventListener("abort", abort);
  }
}

/** Poll and reset only the app timer. A separate user action starts a seat search. */
export function useSeatQueryHolds(providers: readonly RailProvider[]): SeatQueryHold[] {
  const key = providers.join(",");
  const [snapshot, setSnapshot] = useState<StatusSnapshot | null>(null);
  useEffect(() => {
    if (!key) return;
    const controller = new AbortController();
    const { signal } = controller;
    let timer: ReturnType<typeof setTimeout>;
    let generation = 0;
    let resetting = false;
    const readStatus = async (afterReset = false) => {
      const attempt = ++generation;
      const sources = await withDeadline(signal, fetchSeatStatusSources).catch(() => []);
      if (signal.aborted || attempt !== generation) return;
      resetting = false;
      const korail = sources.find((item) => item.provider === "korail");
      setSnapshot({
        key, signal, receivedAt: Date.now(), sources, onReset,
        resetState: afterReset && korail?.state !== "ready" ? "unconfirmed" : "idle",
      });
      const delays = sources.flatMap((source) => (
        key.split(",").includes(source.provider.toUpperCase()) && source.retryAfterSeconds !== null
          ? [source.retryAfterSeconds] : []
      ));
      timer = setTimeout(() => void readStatus(), Math.min(60, ...delays) * 1000);
    };
    const onReset = async (revision: string) => {
      if (signal.aborted || resetting) return;
      resetting = true;
      // An earlier poll may finish after the POST and must not restore the old button.
      ++generation;
      clearTimeout(timer);
      setSnapshot((previous) => previous?.signal === signal
        ? { ...previous, resetState: "pending" } : previous);
      // Even a lost response may have applied. Never repeat the mutation automatically.
      await withDeadline(signal, (requestSignal) => resetKorailQueryTimer(revision, requestSignal))
        .catch(() => undefined);
      if (!signal.aborted) await readStatus(true);
    };
    void readStatus();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [key]);

  const current = snapshot?.key === key && !snapshot.signal.aborted ? snapshot : null;
  return providers.map((provider) => {
    const source = current?.sources.find((item) => item.provider.toUpperCase() === provider);
    const revision = source?.resetRevision;
    const message = current ? holdMessage(source, current.receivedAt) : "서버 대기 상태를 확인하고 있습니다.";
    return {
      provider,
      ready: source?.state === "ready",
      message: provider === "KORAIL" && current?.resetState === "unconfirmed"
        ? "타이머 종료를 확인하지 못했습니다. " + message : message,
      ...(current && revision ? {
        reset: {
          pending: current.resetState === "pending",
          onReset: () => current.onReset(revision),
        },
      } : {}),
    };
  });
}
