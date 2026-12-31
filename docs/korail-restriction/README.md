# 코레일 조회·로그인 제한 상세 조사 자료

12월 23일부터 이어진 제한과 1월 1일 후속 조사를 담은 기록과 측정값입니다. 결론부터 보려면
[연구 노트](../KORAIL_RESTRICTION_RESEARCH.md)를, 운영에서 일어난 일은 [장애 기록](../INCIDENTS.md)을 읽으세요.

현재 채택한 구성은 [운영 브라우저 환경](../KORAIL_RESTRICTION_RESEARCH.md#현재-운영에서-채택한-브라우저-환경)에,
복구 뒤의 조회·로그인 결과는 [자동 대기 검증](production-verification-2026-12-31.md)에 정리했습니다.
12월 28~30일의 실험 기록에는 이후 수정한 가설도 있습니다. 해석이 다르면 연구 노트를 기준으로 봅니다.
별도 표기가 없는 시각은 한국 시간입니다.

## 상세 문서

| 문서 | 내용 |
| --- | --- |
| [자동 대기와 로그인 유지 검증](production-verification-2026-12-31.md) | 1.5.33의 두 차례 제한과 마지막 381건 연속 성공, 1.5.34의 조회 제한 중 로그인 확인 네 번, 1.5.35 교체 후 관측 |
| [브라우저·JavaScript 조사](browser-js-debug-2026-12-29.md) | 가장 긴 기록입니다. 브라우저별 결과, 전송값 비교, 페이지 JavaScript의 조회 순서, 동적 스크립트의 관측 범위, 레일웨잇 내부 경로, 가설별 판정 |
| [30일 흐름 기록](flow-record-2026-12-30.md) | 맥과 컨테이너의 같은 조회를 요청 순서, 헤더 이름, 본문 필드 이름, 화면 변화까지 비교한 원본 기록. WebGL 설정을 바꾼 시험 포함 (영어) |
| [REA 진입 비교](rea-entry-comparison-2026-12-28.md) | REA 7.2.0으로 조회 화면에만 진입한 두 실행에서 요청·응답·전송 완료를 맞춘 방법과 소요 시간 |
| [여섯 번의 제출에서 화면이 갈린 시점](browser-js-debug-2026-12-29.md#여섯-번의-제출에서-화면이-갈린-시점) | 클릭 전후 화면 22개와 응답 449건의 대조 결과. 응답 상태와 화면 판정이 다른 사례 |
| [실행 경로 비교](launch-path-diff-2026-12-30.md) | 맥과 컨테이너의 Chrome 시작 옵션과 입력 경로 차이 (영어) |
| [제출 뒤 흐름](static-submit-flow-2026-12-30.md) | 조회 버튼을 누른 뒤 페이지와 레일웨잇이 하는 일 (영어) |
| [부족한 근거](evidence-gap-2026-12-30.md) | 30일 비교에서 기록하지 못한 항목 (영어) |
| [전송 경계 교차 검토](browser-edge-crosscheck-2026-12-31.md) | 저장된 요청 기록으로 말할 수 있는 범위를 따로 검토한 결과 |
| [조사 계획](investigation-plan-2026-12-29.md) | 가설, 시험 조건, 완료 기준 |

## 측정 데이터

| 파일 | 내용 |
| --- | --- |
| [production-watch-minutes-2026-12-31.csv](data/production-watch-minutes-2026-12-31.csv) | 15:35~16:25, 자동 대기 1분별 조회 시작·완료·실패, 좌석 관측 시각과 행 수, WebGL 진단 수, 처리 시간 |
| [production-watch-followup-2026-12-31.csv](data/production-watch-followup-2026-12-31.csv) | 16:25~18:00, 1분별 조회 결과와 고유 좌석 관측 시각 수, 세션 확인·예약 목록 읽기·로그인 제출 건수. 조회를 쉰 분도 포함 |
| [production-watch-end-2026-12-31.csv](data/production-watch-end-2026-12-31.csv) | 18:00~19:17, 대기 종료까지의 분별 조회·인증 기록. 접근 제한과 일반 조회 실패, 정상 좌석 행과 오류 행을 구분 |
| [production-query-minutes-2027-01-01.csv](data/production-query-minutes-2027-01-01.csv) | 00:00~01:35, 자동 대기와 새 대기를 합친 분별 조회 결과와 로그인 확인 시각. 01:12:04에 교체한 두 버전을 나눠 기록 |
| [production-session-checks-2026-12-31.csv](data/production-session-checks-2026-12-31.csv) | 최초 로그인 제출, 세션 확인, 재로그인 필요 여부, 인증된 공식 예약 목록 읽기의 시각과 결과 |
| [submit-polls-2026-12-29.csv](data/submit-polls-2026-12-29.csv) | 여섯 조건에서 조회를 누른 뒤 화면의 행 수, 안내 번호, 대화상자 변화 |
| [submit-responses-2026-12-29.csv](data/submit-responses-2026-12-29.csv) | 같은 여섯 조회에서 받은 응답의 순서, 시각, 상태, 종류. 동적 스크립트 내려받기 포함 |
| [entry-signals-2026-12-29.csv](data/entry-signals-2026-12-29.csv) | 조회 전 화면에서 읽은 브라우저 값과 보호 스크립트 설치 상태 |
| [rea-entry-network-2026-12-28.csv](data/rea-entry-network-2026-12-28.csv) | 진입 요청 118건의 순서, 상대 시각, 응답 상태, 전송 완료 순서, 소요 시간과 요청 헤더 이름 |
| [engine-results-2026-12-28.csv](data/engine-results-2026-12-28.csv) | 브라우저 엔진별 자동 조회의 마지막 화면. 다시 검색 화면으로 돌아간 실행도 있어 행이 0개라고 모두 거절은 아님 |
| [production-search-outcomes-2026-12.csv](data/production-search-outcomes-2026-12.csv) | 운영 조회 결과를 Chrome 표시와 WebGL 옵션별로 센 값 |
| [webgl-launch-options-2026-12-31.csv](data/webgl-launch-options-2026-12-31.csv) | 네트워크를 끊은 컨테이너에서 시작 옵션별로 확인한 WebGL 상태 |

주소에 들어 있던 일회용 값은 `{token}`으로 바꿨고, 주소의 질의 항목은 이름만 남겼습니다.

## 공개하지 않은 자료

- 코레일 페이지에서 받은 스크립트 원본과 이를 풀어 쓴 분석물입니다. 코레일의 저작물이고, 공개하면 보호 기능을
  우회하는 데 쓰일 수 있습니다.
- 코레일에 실제로 조회를 제출하는 시험 프로그램입니다.
- 세션 값, 진단 ID, 일회용 주소가 들어 있는 원본 로그와 화면 캡처입니다.
