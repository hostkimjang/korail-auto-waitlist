> **안내.** 원문은 영어로 작성했습니다. 조사 당시의 기록입니다. 이후 확인된 내용과 최종 결론은 [연구 노트](../KORAIL_RESTRICTION_RESEARCH.md)를 따릅니다. 본문의 다른 문서 행 번호는 작성 당시 기준이며, `work/`와 `logs/` 경로는 공개하지 않은 로컬 자료입니다.

# Evidence gap for the 12/31 A-B-A pair

Scope: local files only. No new live KORAIL queries.

## Recorded in each 12/31 run

- Form readback: departure Daejeon, arrival Seoul, schedule
  2026-12-31 11:00, passenger total 1. Recorded via the accessibility
  tree readback in `pair_probe.py`.
- One submit through `WebElement.click()` on the search button.
- Final DOM summary only: URL path, row count, first-row identity
  prefix, `CODE` regex, unauthorized/macro/empty-text flags,
  protection texts, marker visibility, and sanitized network
  response categories (`pair_probe.py:summarize`).
- Host runs 1 and 3: rows 10, code null, net_count 0.
- Container run 2: rows 0, `CODE:-2000`, empty text true,
  net_categories `business_macro_err1`, net_count 1,
  `FINAL_BLOCK PydollProtectionBlock`.

## Superseded by the 12/30 22:17 flow run

The 22:17 KST flow run (`work/pair-20261229/flow_probe.py`, one host
and one container run, both exit 0) records the submit-phase Network
lifecycle with header names, query keys, status and MIME class, the
pre-submit entry state, short-interval DOM polls, CDP method counts,
and the production errCode classification. Summary in
`flow-record-20261230.md`. Still not recorded: header values, request
body values or field names (postData was absent from the events),
cookies, session history, and the web_s body beyond the errCode
class. JS console errors were not captured.

## What would be needed to separate flow difference from server difference

- A second paired run after the probe enables postData capture and
  records header values only for the web_s request, so body-field and
  header-value differences can be checked without storing raw bodies.
- A local fixture page that reproduces the submit sequence offline to
  verify that the instrumentation itself does not change the flow.
- A one-variable-at-a-time container run (UA, build, window size,
  CPU allocation) to separate which entry difference, if any, moves
  the web_s body class. This is not done; the current pair varies
  several at once.

## Bottom line

The 22:17 flow pair shows the divergence first appears in the
`web_s` response body class. Request construction (order, method,
path, query keys, header names, extra-info header sets) and entry
DP state matched. What remains unseparated is which entry difference
(UA, platform, Chrome build patch, CPU count, window size, network
path, timing) drives the server decision. `-2000` is reproduced in
the container and is not resolved.
