import { parseKorailSnapshot } from "./parser";
import type { KorailRenderedResultInput, KorailSnapshotPayload } from "./types";

const PROTECTION_MARKER = /(?:code\s*-?\s*800[23]|macro_err1|captcha|netfunnel|비정상\s*접근)/i;
// 코레일이 2026-12부터 목록 머리글의 시각을 각 역에 첨부하는 형식으로 바꾸었다.
// 구 형식 "대전 → 서울(18:06 ~ 19:13)"과 신 형식 "대전(18:06) → 서울(19:13)"을 모두
// 파싱하고 소요시간 접미사는 허용하며, 시각이 없는 형식은 계속 거부한다(fail-closed).
// 계약 원본: apps/api의 rail_waitlist.korail_sidecar.pydoll.page_contracts의
// KORAIL_ROUTE_HEADING(커밋 7c218dd) — 이 정규식은 그 미러다. 형식을 바꿀 때는 계약
// 원본과 계약 테스트(apps/api/tests/test_korail_route_heading_contract.py)를 함께 갱신할 것.
const ROUTE_HEADING =
  /^(?<origin>.+?)\s*(?:\((?<origin_time>\d{2}:\d{2})\))?\s*→\s*(?<destination>.+?)\s*\(\s*(?<first_time>\d{2}:\d{2})\s*(?:~\s*(?<second_time>\d{2}:\d{2}))?\s*\)(?:\s*소요시간\s*:\s*.+)?$/;

function visibleText(element: Element): string {
  return element.textContent?.replace(/\s+/g, " ").trim() ?? "";
}

function isVisible(element: Element, document: Document): boolean {
  if (element.hasAttribute("hidden") || element.getAttribute("aria-hidden") === "true") {
    return false;
  }
  const style = document.defaultView?.getComputedStyle(element);
  if (style?.display === "none" || style?.visibility === "hidden") {
    return false;
  }
  return element.getClientRects().length > 0;
}

function visibleElements(root: ParentNode, selector: string, document: Document): Element[] {
  return Array.from(root.querySelectorAll(selector)).filter((element) => isVisible(element, document));
}

function seatBoxClassNames(element: Element, document: Document): string[] {
  return [
    ...Array.from(element.classList),
    ...visibleElements(element, ".sold_out, .sold_out_soon", document).flatMap((item) =>
      Array.from(item.classList),
    ),
  ];
}

function isSoldOutBox(element: Element, document: Document): boolean {
  const text = visibleText(element);
  const classes = seatBoxClassNames(element, document);
  return classes.includes("sold_out") || /^\s*매진\s*$/.test(text);
}

function identifySeatBoxes(
  priceBoxes: readonly Element[],
  document: Document,
): { standard: Element; first: Element } | null {
  if (priceBoxes.length !== 2) {
    return null;
  }

  const standardByClass = priceBoxes.find((box) => box.matches(".price_box.gen"));
  const firstByClass = priceBoxes.find((box) => box.matches(".price_box.spe"));
  if (standardByClass !== undefined && firstByClass !== undefined) {
    return { standard: standardByClass, first: firstByClass };
  }

  const standardByText = priceBoxes.find((box) => /일반실/.test(visibleText(box)));
  const firstByText = priceBoxes.find((box) => /특실/.test(visibleText(box)));
  if (standardByText !== undefined && firstByText !== undefined) {
    return { standard: standardByText, first: firstByText };
  }

  if (standardByClass !== undefined || firstByClass !== undefined) {
    const identified = standardByClass ?? firstByClass;
    const remaining = priceBoxes.find((box) => box !== identified);
    if (remaining === undefined) {
      return null;
    }
    if (standardByClass !== undefined) {
      return { standard: standardByClass, first: remaining };
    }
    if (firstByClass !== undefined) {
      return { standard: remaining, first: firstByClass };
    }
  }

  if (priceBoxes.every((box) => isSoldOutBox(box, document))) {
    const standard = priceBoxes[0];
    const first = priceBoxes[1];
    return standard !== undefined && first !== undefined ? { standard, first } : null;
  }
  return null;
}

function extractTravelDate(document: Document, visiblePageText: string): string | null {
  const dateInput = document.querySelector<HTMLInputElement>("#startDate");
  const inputMatch = dateInput?.value.match(/\b(20\d{2})-(\d{2})-(\d{2})\b/);
  if (dateInput !== null && isVisible(dateInput, document) && inputMatch != null) {
    return `${inputMatch[1]}-${inputMatch[2]}-${inputMatch[3]}`;
  }
  const matches = [
    ...visiblePageText.matchAll(/\b(20\d{2})[.\-/](\d{1,2})[.\-/](\d{1,2})\b/g),
    ...visiblePageText.matchAll(/(20\d{2})년\s*(\d{1,2})월\s*(\d{1,2})일/g),
  ];
  const dates = new Set<string>();
  for (const match of matches) {
    const year = Number(match[1]);
    const month = Number(match[2]);
    const day = Number(match[3]);
    if (month < 1 || month > 12 || day < 1 || day > 31) {
      return null;
    }
    dates.add(`${year}-${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}`);
  }
  if (dates.size !== 1) {
    return null;
  }
  return Array.from(dates)[0] ?? null;
}

function hasConfirmedSinglePassenger(visiblePageText: string): boolean {
  const singular = /(?:어른|성인|승객(?:\s*수)?)\s*[:：]?\s*1\s*명?/.test(visiblePageText);
  const conflicting = /(?:어른|성인|승객(?:\s*수)?)\s*[:：]?\s*(?:0|[2-9]\d*)\s*명?/.test(
    visiblePageText,
  );
  return singular && !conflicting;
}

function readRow(element: Element, document: Document): KorailRenderedResultInput | null {
  const inner = visibleElements(element, ".tck_inner", document)[0];
  const trainNumber = inner === undefined ? undefined : visibleElements(inner, ".tit_box .num", document)[0];
  const routeBox = inner === undefined ? undefined : visibleElements(inner, ".data_box.right", document)[0];
  const priceBoxes = inner === undefined ? [] : visibleElements(inner, ".price_box", document);
  if (
    trainNumber === null ||
    trainNumber === undefined ||
    routeBox === null ||
    routeBox === undefined ||
    priceBoxes.length !== 2
  ) {
    return null;
  }
  const routeCandidate = [
    routeBox,
    ...visibleElements(routeBox, "h1, h2, h3, h4, h5, h6, strong", document),
  ].find((candidate) => ROUTE_HEADING.test(visibleText(candidate)));
  const route = routeCandidate === undefined ? null : ROUTE_HEADING.exec(visibleText(routeCandidate));
  const seatBoxes = identifySeatBoxes(priceBoxes, document);
  if (route === null || seatBoxes === null) {
    return null;
  }
  const { standard: standardBox, first: firstBox } = seatBoxes;
  return {
    trainNumber: visibleText(trainNumber),
    origin: route.groups?.origin ?? "",
    destination: route.groups?.destination ?? "",
    // 출발시각: 신 형식은 출발역 첨부 시각(origin_time), 구 형식은 도착역 뒤 첫 시각(first_time).
    // 계약 테스트의 정규화 규칙(origin_time 또는 first_time)과 동일하다.
    departureTime: route.groups?.origin_time ?? route.groups?.first_time ?? "",
    standardText: visibleText(standardBox),
    firstText: visibleText(firstBox),
    standardClassNames: seatBoxClassNames(standardBox, document),
    firstClassNames: seatBoxClassNames(firstBox, document),
  };
}

export type DocumentReadResult =
  | { ok: true; payload: KorailSnapshotPayload }
  | { ok: false; code: "blocked" | "passenger_unverified" | "parse_failed" };

export function readCurrentKorailResults(document: Document): DocumentReadResult {
  const body = document.body;
  if (body === null || !isVisible(body, document)) {
    return { ok: false, code: "parse_failed" };
  }
  const pageText = body.innerText;
  if (PROTECTION_MARKER.test(pageText)) {
    return { ok: false, code: "blocked" };
  }
  if (!hasConfirmedSinglePassenger(pageText)) {
    return { ok: false, code: "passenger_unverified" };
  }
  const travelDate = extractTravelDate(document, pageText);
  const rows = visibleElements(document, "li.tckList", document).map((row) => readRow(row, document));
  if (travelDate === null || rows.some((row) => row === null)) {
    return { ok: false, code: "parse_failed" };
  }
  const payload = parseKorailSnapshot({
    travelDate,
    passengerCount: 1,
    rows: rows.filter((row): row is KorailRenderedResultInput => row !== null),
  });
  return payload === null ? { ok: false, code: "parse_failed" } : { ok: true, payload };
}
