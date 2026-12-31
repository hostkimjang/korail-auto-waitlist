import { useEffect, useState } from "react";

import type { RailProvider } from "../../api/providerAccounts";
import { fetchSeatStatusSources } from "../../api/seatStatusSources";
import type { SeatStatusSource } from "../../api/seatStatusSourcesContract";

interface SeatQueryHold {
  provider: RailProvider;
  ready: boolean;
  message: string;
}

interface StatusSnapshot {
  key: string;
  signal: AbortSignal;
  receivedAt: number;
  sources: SeatStatusSource[];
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

/** Only read the server's holds. Expiry never starts an operator search. */
export function useSeatQueryHolds(providers: readonly RailProvider[]): SeatQueryHold[] {
  const key = providers.join(",");
  const [snapshot, setSnapshot] = useState<StatusSnapshot | null>(null);
  useEffect(() => {
    if (!key) return;
    const controller = new AbortController();
    const { signal } = controller;
    let timer: ReturnType<typeof setTimeout>;
    const readStatus = async () => {
      const sources = await fetchSeatStatusSources(signal).catch(() => []);
      if (signal.aborted) return;
      setSnapshot({ key, signal, receivedAt: Date.now(), sources });
      const delays = sources.flatMap((source) => (
        key.split(",").includes(source.provider.toUpperCase()) && source.retryAfterSeconds !== null
          ? [source.retryAfterSeconds] : []
      ));
      timer = setTimeout(() => void readStatus(), Math.min(60, ...delays) * 1000);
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
    return {
      provider,
      ready: source?.state === "ready",
      message: current ? holdMessage(source, current.receivedAt) : "서버 대기 상태를 확인하고 있습니다.",
    };
  });
}
