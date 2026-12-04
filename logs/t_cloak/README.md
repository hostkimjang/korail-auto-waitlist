# t_cf69fafb — CloakBrowser KORAIL 로그인 A/B 하네스

격리 실험. 제품 코드·Compose·운영 배포 무변경. 철도 계정 로그인 예산 최대 2회.

## 구성

| 파일 | 실행 위치 | 역할 |
|---|---|---|
| `run_cloak_login.sh` | 호스트 | 1회 실행 = mitm 채증 컨테이너 + CloakBrowser 컨테이너(Xvfb headful) 기동. `--direct`면 옵서버 없이 브라우저 내장 채증만 |
| `cloak_login_harness.py` | cloakhq/cloakbrowser 컨테이너 | `/ticket/login` → 회원번호 탭(`button#memberNo`) → `input#id`/`input#password` 입력 → 정확히 `로그인` 텍스트 버튼 클릭. 선택자·성공 신호(`a.btnGoLogout,button.logoutBtn` 노출 + URL 이탈)는 운영 pydoll 드라이버 계약(`wt/t_4b23d091` 계보 login_driver.py:1558-1574, auth_contracts.py)과 동일 |
| `mitm/addon.py` | mitmproxy/mitmproxy 컨테이너 | *.korail.com 요청/응답 헤더를 JSONL로 적층. `x-dynapath-deferred` 실값은 out/ 파일에만 존재(커밋물에는 마스킹). cookie/authorization 마스킹. 응답 본문에서 macro_err1/-8002 스캔 |
| `prep_credentials.sh` + `work_prep_decrypt.py` | 호스트 | 운영 postgres 컨테이너에서 `rail_provider_accounts`(provider=KORAIL)의 Fernet 암호문을 읽어 `SECRET_ENCRYPTION_KEY`(sha256→urlsafe_b64 파생, config.Settings.encryption_key 동일)로 복호화 → `work/creds.json`(0600, gitignore). 읽기 전용 SELECT, 원문 출력 없음 |
| `claim_poll.py` | 호스트 | 무료 키 claim(`https://cloakbrowser.dev/#claim=<code>`) 이메일 확인 후 `cloakhome/license.key`(0600) 저장 |

## 실행 순서

```bash
bash logs/t_cloak/prep_credentials.sh        # 크리덴셜 준비 (읽기 전용)
# 무료 키: claim 링크 이메일 확인 → cloakhome/license.key 자동 생성
bash logs/t_cloak/run_cloak_login.sh r1      # 로그인 1회 (mitm 경유 채증)
bash logs/t_cloak/run_cloak_login.sh r2 --direct  # (예비) 옵서버 없이 재시도 시
```

## 격리 경계

- 전용 브리지 `cloak-net`(기본 NAT)만 사용. release 스택 네트워크에 참여/수정 없음.
- mitm 기동 시 `--entrypoint mitmdump`(root) — 이미지 기본 entrypoint는 mitmproxy uid로 강등되는데, Lima virtiofs 바인드 마운트가 컨테이너 안에서 root 소유로 보여 그 uid가 out/에 쓸 수 없다. 실측: 기본 entrypoint면 addon 쓰기가 조용히 죽는다.
- mitmproxy 사용 고지: 카드 문구의 "squid"는 저장소·운영 스택 어디에도 존재하지 않아(grep 0건) 동일 목적(브라우저 밖 독립 옵서버)의 mitmproxy로 대체. TLS MITM으로 기원지 관측 TLS 지문은 mitmproxy 것이 됨(REPORT.md 한계 섹션).
- 브라우저 내장 채증(playwright response 이벤트)은 보조 증거 — CDP 왕복 자체가 발생하므로 주 증거는 mitm JSONL.

## 산출물 (gitignore: work/, cloakhome/, out/)

- `out/mitm_<label>.jsonl` — 로그인 POST 포함 전체 korail 트래픽 헤더 원문(마스크 규칙 적용)
- `out/harness_<label>.json` — 브라우저 관측(내장 채증), env probe, 매크로 코드 스캔, 로그
- `out/<label>_pre_submit.png` 등 스크린샷 — 첨부 전 vision으로 개인정보 노출 확인 필요
- `REPORT.md` — 비교표·판정 (실행 후 작성)
