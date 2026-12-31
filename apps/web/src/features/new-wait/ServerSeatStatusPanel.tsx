import { useEffect, useId, useRef, useState } from "react";

import { ArrowsClockwise, CheckCircle, WarningCircle } from "@phosphor-icons/react";

import type { RailProvider } from "../../api/providerAccounts";
import {
  KORAIL_OFFICIAL_ENTRY_URL,
  resolveOfficialOpenTarget,
  SRT_OFFICIAL_ENTRY_URL,
} from "../../shared/lib/officialAppIntentUrl";
import type { ServerSeatStatusSummary } from "./serverSeatStatusSummary";
import { useSeatQueryHolds } from "./useSeatQueryHolds";

interface ServerSeatStatusPanelProps {
  summary: ServerSeatStatusSummary;
  onRetry: (providers: RailProvider[]) => Promise<unknown>;
}

const providerLabels = { KORAIL: "코레일", SRT: "SRT" };

export function ServerSeatStatusPanel({ summary, onRetry }: ServerSeatStatusPanelProps) {
  const [retrying, setRetrying] = useState(false);
  const resetHintId = useId();
  const retryButton = useRef<HTMLButtonElement>(null);
  const returnFocus = useRef(false);
  const content = panelContent(summary);
  const holds = useSeatQueryHolds(summary.restrictedProviders);
  const released = holds.filter((item) => item.ready).map((item) => item.provider);
  const retryableProviders = [...summary.retryableProviders, ...released];
  const retryable = retryableProviders.length > 0;
  const allReleased = summary.state === "restricted" && holds.length > 0
    && released.length === holds.length;
  const resetting = holds.some((item) => item.reset?.pending);
  const korailReady = released.includes("KORAIL");

  useEffect(() => {
    if (resetting || !returnFocus.current) return;
    returnFocus.current = false;
    if (korailReady && document.activeElement === document.body) retryButton.current?.focus();
  }, [korailReady, resetting]);

  const retry = async () => {
    if (retrying || !retryable) return;
    setRetrying(true);
    try {
      await onRetry(retryableProviders);
    } finally {
      setRetrying(false);
    }
  };

  return (
    <section className={`server-seat-status-panel is-${summary.state}`} aria-live="polite">
      <span className="server-seat-status-icon" aria-hidden="true">
        {summary.state === "loading"
          ? <ArrowsClockwise className="is-spinning" />
          : summary.state === "complete" || summary.state === "empty"
            ? <CheckCircle weight="fill" />
            : <WarningCircle weight="fill" />}
      </span>
      <div className="server-seat-status-copy">
        <strong>{allReleased ? "좌석 상태를 다시 조회할 수 있습니다" : content.title}</strong>
        {holds.map(({ provider, message, reset }) => (
          <div key={provider} className="seat-query-timer">
            <span className="seat-query-hold">{providerLabels[provider]} · {message}</span>
            {reset && (
              <>
                <button
                  type="button"
                  className="button button-outline compact"
                  disabled={reset.pending || retrying}
                  aria-busy={reset.pending}
                  aria-describedby={resetHintId}
                  onClick={(event) => {
                    returnFocus.current = event.currentTarget === document.activeElement;
                    reset.onReset();
                  }}
                >
                  {reset.pending ? "종료 확인 중" : "조회 타이머 리셋"}
                </button>
                <span id={resetHintId}>앱의 대기만 끝납니다. 좌석은 직접 다시 조회해 주세요.</span>
              </>
            )}
          </div>
        ))}
        <span>{content.description}</span>
      </div>
      {(retryable || holds.length > 0) && (
        <div className="server-seat-status-actions">
          {holds.map(({ provider }) => {
            const url = provider === "KORAIL" ? KORAIL_OFFICIAL_ENTRY_URL : SRT_OFFICIAL_ENTRY_URL;
            const target = resolveOfficialOpenTarget(provider, url);
            return target && (
              <a key={provider} className="button button-outline compact"
                href={target.url} target="_blank" rel="noopener noreferrer">
                {providerLabels[provider]}에서 직접 확인
              </a>
            );
          })}
          {retryable && (
            <button
              ref={retryButton}
              type="button"
              className="button button-outline compact"
              disabled={retrying || resetting}
              aria-busy={retrying}
              onClick={() => void retry()}
            >
              {retrying ? "좌석 상태 다시 조회 중" : "서버에서 좌석 상태 다시 조회"}
            </button>
          )}
        </div>
      )}
    </section>
  );
}

function panelContent(summary: ServerSeatStatusSummary): { title: string; description: string } {
  if (summary.state === "loading") {
    return {
      title: "좌석 상태 자동 조회 중",
      description: "서버가 선택한 날짜·시간대의 시간표와 일반실·특실 상태를 함께 확인하고 있습니다.",
    };
  }
  if (summary.state === "complete") {
    return {
      title: "좌석 상태 자동 반영 완료",
      description: `${summary.observedSeatCount}개 좌석 등급을 확인했습니다. 현재 실행 가능한 공식 예매·예약대기·취소표 감시 행동만 표시합니다.`,
    };
  }
  if (summary.state === "empty") {
    return {
      title: "좌석 상태 자동 조회 완료",
      description: "선택한 날짜·시간대에 서버가 확인한 열차가 없습니다. 공식 앱이나 홈페이지에서는 열차가 보일 수 있습니다.",
    };
  }
  if (summary.state === "restricted") {
    return {
      title: "공식 좌석 조회가 제한되었습니다",
      description: "시간표는 볼 수 있지만 좌석이 확인될 때까지 예매와 대기 등록은 할 수 없습니다.",
    };
  }
  if (summary.state === "elapsed") {
    return {
      title: "선택한 출발 시간대가 지났습니다",
      description: "이미 운행이 끝난 시간대라 현재 좌석 상태를 다시 조회하지 않습니다. 날짜나 출발 시간을 변경해 주세요.",
    };
  }
  if (summary.state === "error") {
    return {
      title: "좌석 상태를 가져오지 못했습니다",
      description: "확인되지 않은 좌석은 예매 가능이나 매진으로 추정하지 않으며 대기에도 등록하지 않습니다.",
    };
  }
  return {
    title: "일부 좌석 상태를 확인하지 못했습니다",
    description: `${summary.unknownSeatCount}개 좌석 등급은 확인 전 상태입니다. 확인된 열차만 상태에 맞는 행동을 제공합니다.`,
  };
}
