> **안내.** 조사 당시의 기록입니다. 이후 확인된 내용과 최종 결론은 [연구 노트](../KORAIL_RESTRICTION_RESEARCH.md)를 따릅니다. 본문의 다른 문서 행 번호는 작성 당시 기준이며, `work/`와 `logs/` 경로는 공개하지 않은 로컬 자료입니다.

# 코레일 열차 조회 페이지: 헤드리스 vs 헤드 표시 비교

- 일시: 2026-12-28 16:05~16:08 KST (헤드리스 16:05:41 UTC, 헤드 표시 16:08:20 UTC)
- 도구: REA 7.2.0 `capture-browser-scenario`, Chrome 159.0.8154.113, 소유 임시 프로필, 로그인 없음
- 시나리오: 두 실행 모두 `https://www.korail.com/ticket/search/general` 진입 후 10초 대기만 수행. 제출 없음, 로그인·예매·좌석 선택 없음. 저장소·운영 환경 변경 없음.
- 수집 제한: `header_values=false`, `request_body=false`, `response_body=false`. 캡처는 at_end url+accessibility, events console/page-errors/network.
- 증거: `headless-entry.evidence.json`, `headed-entry.evidence.json` (보존 전 `bm-collect/detect` 쿼리의 sessionId 값, dynaPath 토큰 경로, blob UUID를 마스킹). 시나리오 JSON은 `headless-entry.json`, `headed-entry.json`.

## 확인된 사실 (각 실행 1회 표본)

1. 진입만으로 조회 폼까지 정상 로드됨. 최종 URL은 두 실행 모두 `/ticket/search/general` 그대로이며, 접근성 트리가 완전히 동일함 (3,698바이트, 서울→부산·당일·1명 기본값, "열차 조회" 버튼 포함). 제출 전 단계에서는 두 모드 모두 화면이 같음.
2. 네트워크 트랜잭션은 59건씩으로, 정규화(일회성 토큰·blob UUID 마스킹)한 방법·경로·리소스 타입 집합이 동일함. 상태 분포도 동일함 (200 ×58, 404 ×1). 도메인 분포: www.korail.com 44, cdn.korail.com 10, static.nid.naver.com 2, cert.mobile-ok.com 2, blob 1.
3. `bm-collect/detect`는 두 실행 모두 진입 약 0.2초 뒤 1회 발생, 404. 쿼리 파라미터 이름 12개 동일. 값은 `sessionId`·`loginId`를 제외하면 다음 한 곳에서만 다름.
   - 탐지 결과로 보이는 항목 하나에서, 헤드리스 쪽에만 표시가 한 가지 더 붙었습니다(값은 공개본에서 생략). 나머지 항목은 두 실행이 같았습니다.
4. `dynaPath` POST는 두 실행 모두 진입 약 0.9초 뒤 1회, 200. 경로의 토큰 값은 실행마다 다름(일회성). `_devtool` POST와 `web_s` POST는 두 실행 모두 미발생.
5. 콘솔은 레벨 분포와 오류 텍스트 집합이 동일함. 오류는 4건으로, `bm-collect/detect` 404에 대한 리소스 로드 실패와 `Error sending detect info: Request failed`, 그리고 `cssVars()` CSS 파싱 오류 2건. 페이지 오류는 두 실행 모두 1건으로 동일함 (네이버 로그인 SDK의 babel-polyfill 중복 인스턴스).
6. 헤드 표시 실행은 macOS에서 정상 기동됨. 표시 실패 사유 없음. 헤더 이름 집합도 전 트랜잭션에서 동일함 (값은 수집하지 않음).

## 미확인 사항

- 각 조건 1회 표본이라, 해당 항목 차이의 재현성이나 다른 실행 간 변동(예: 이미지 로딩 순서의 우연한 순서 차이)은 확정할 수 없음. 이미지 등 일부 트랜잭션의 수신 순서는 두 실행 간에 달랐으나 집합과 상태는 동일함.
- 진입만으로 확인했으므로, 이전 분석에서 관찰된 제출 후 `-4003` 안내가 헤드 표시 모드에서 달라지는지는 이번 실행으로 알 수 없음. 제출은 지시에 따라 하지 않음.
- 응답 본문·요청 본문·헤더 값을 수집하지 않았으므로, 서버가 본문이나 헤더를 보고 다르게 응답하는지는 확인 범위 밖임.
- 해당 항목 값의 의미와 그 값 자체가 어떤 판정에 쓰이는지는 이 증거만으로 알 수 없음.

## 정리

- 브라우저 프로세스는 두 실행 모두 소유 프로세스 종료 확인됨. 임시 파일은 `work/native-vs-headless-20261228/`에만 생성했고, 마스킹된 증거 2개와 시나리오 JSON 2개만 보존함. 요약·stderr 임시 파일은 삭제함.
- 저장소 작업 트리는 변경하지 않음 (기존 미커밋 변경 53개 등 인계 시점과 동일).
