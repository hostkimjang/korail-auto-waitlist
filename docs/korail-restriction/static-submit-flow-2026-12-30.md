> **안내.** 원문은 영어로 작성했습니다. 조사 당시의 기록입니다. 이후 확인된 내용과 최종 결론은 [연구 노트](../KORAIL_RESTRICTION_RESEARCH.md)를 따릅니다. 본문의 다른 문서 행 번호는 작성 당시 기준이며, `work/`와 `logs/` 경로는 공개하지 않은 로컬 자료입니다.

# Submit flow after the official search button (static REA)

Scope: code and saved local evidence only. No new live KORAIL queries.

## What the client does after the click (measured, from code)

- `submit_once` latches `_submitted` before clicking, then clicks the
  `button` whose exact text is `열차 조회` through `WebElement.click()`
  (search_driver.py:833-839; dom_interaction.py:150-155). The same
  primitive is used on host and container.
- `wait_for_result` polls the DOM only (`DOM.getDocument` plus
  `Page.getNavigationHistory`); it sends no `Runtime.*` command on the
  polling path (search_driver.py:843-921). It first refreshes network
  evidence via `_drain_search_response_protection`.
- Network evidence is retained only as sanitized `(status, resource)`
  tuples. `_on_response_received` feeds `Network.responseReceived`
  events into `pydoll_network_response_evidence` and into
  `SearchResponseProtection.observe` (korail_pydoll_browser.py:1657-1663).
- `SearchResponseProtection` only tracks 2xx `xhr`/`fetch` responses on
  the official host. It calls `Network.getResponseBody` on a bounded
  number of pending candidates and classifies a body as
  `macro_protection` only when the JSON payload has
  `errCode == macro_err1` (search_response_protection.py:291-317). The
  body is never returned or logged. A hit becomes the single evidence
  tuple `(status, "business_macro_err1")`.
- `classify_pydoll_page_block` returns `PydollProtectionBlock`
  (`marker_macro_err1`) when that evidence tuple is present, even if the
  page rendered an ordinary empty schedule (page_safety.py:60-64).

## What the page does after the click (measured, from saved evidence)

- Saved POC logs show the same response order in every condition:
  `clearRunDt` once, then `runDt`, `ts.wseq`, `/web_s/`, `ts.wseq`,
  `loginCheck`, all HTTP 200, within about 0.1-0.4s of each other
  (docs/KORAIL_QUERY_BROWSER_JS_DEBUG_2026-12-29.md, submit-flow section;
  work/poc-compare-20261228/run*.log).
- The saved bundle defines the schedule list as a POST to
  `/classes/com.korail.mobile.seatMovie.ScheduleView` and passes an
  `nfKey` obtained from `nfStart` into the search parameters. The
  definitions of `nfStart` and `nfKey` are not in the saved bundle.
- `dp.helper.js` wraps `XMLHttpRequest` and `fetch` and adds the constant
  header `x-dynapath-deferred: 1` only to requests whose URL matches a
  `dpCnf.x` pattern. `web_s` is one of the pattern classes. Whether the
  search POST actually passed through that wrapper is not recorded.

## Inferred

- The container `business_macro_err1` evidence in the 12/31 pair means a
  2xx business JSON body was read locally and contained `errCode`
  `macro_err1`. That is a client-side classification of a server body,
  not a separate server code. The host runs recorded `net_count=0`, so
  no such body was classified there; that does not prove the host
  received a different body, only that no evidence tuple was retained.

## Unknown

- Request start order, request headers, request bodies, query strings,
  and response bodies for the 12/31 runs. The probe deliberately does
  not record them.
- Whether `dp.helper`, the 41P module, `dp.serial`/`dp.submit`, or
  NetFunnel produced or modified any value in the 12/31 runs.
- Whether the server treated the two runs differently because of
  browser runtime, network path, session history, or timing. The
  saved evidence does not separate those.
