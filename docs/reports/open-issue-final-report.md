# Open Issue 처리 최종 보고서 (STEP 07)

- 작업 기간: 2026-12-03 (KST)
- 대상: `ai-career-platform/ai-career-platform` Open Issue **69건**
- main HEAD: `a12b65c`
- 배포 환경: `https://slatech.co.kr/career/` (`/career/api/version` = `f7e8549`, `environment=staging`)
- 상세 검증 기록: [`phase1-verification-2026-12-03.md`](phase1-verification-2026-12-03.md)
- 인벤토리: [`open-issue-inventory.md`](open-issue-inventory.md)

## 1. 최초 / 최종 Open Issue 수

| 항목 | 값 |
|---|---|
| 최초 Open Issue | **69** |
| 종료(CLOSED) | **25** |
| 최종 Open Issue | **44** |
| 2026-12-03 코멘트가 달린 이슈 | **69 / 69 (100%)** |

## 2. 종료된 이슈 25건 — 전부 "기존 완료 확인" 유형

신규 개발 후 종료·결함 수정 후 종료·중복·대체로 종료한 이슈는 **0건**입니다.
종료 25건은 모두 **이미 구현된 기능을 실제 환경에서 검증해 완료 조건 충족을 확인**한 경우입니다.

| 영역 | 이슈 | 핵심 근거 |
|---|---|---|
| 크롤러 | **#366** | 단계별 계보 조사 완료, 원인 확정("0 INSERT 일 = 0 수집 일"), Slack 지표명 수정 main 병합. 단위 31 / 전체 594 OK |
| 크롤러 | **#369** | 레코드별 제외 사유·source 별 집계·50건 상한·절단 플래그·`COUNT_MISMATCH` 가드가 main 에 존재. **실제 PostgreSQL 18.6 통합 12 OK** |
| 데이터 파이프라인 | **#337** | 완료 조건 8/8. 이 이슈를 열어 두었던 `SCHEDULE_EXECUTED` 가 2026-11-15·11-16 **두 차례 실제 cron 실행**(두 번째는 신규 1건 INSERT)으로 관측됨 |
| 라우팅 | **#270** | `/career/` 격리 확인. 마지막 BLOCKED 항목(쿠키 Path)을 배포 환경 실제 `Set-Cookie`(`Path=/career/api/v1/auth/google`)로 해소 |
| 회원·인증 | **#278 #279 #280 #281 #282 #284** | 가입·약관·입력검증·중복이메일·로그인·실패·잠금·쿠키·갱신·회전·로그아웃·세션 revoke·프로필 — L2 API E2E 33 PASS + 브라우저 35·34 PASS, 전부 DB 직접 조회 대조 |
| 일반 사용자 | **#286 #288 #289 #290 #291 #293** | 탐색·상세·기술·목표직무·경력·프로젝트·검색·북마크 — L2 48 PASS + **L3 배포 브라우저 22 PASS** + 사용자 간 격리 22 PASS |
| 관리자·크롤러 | **#305 #306** | 원본·파싱·중복·만료·출처, 스케줄·증분·복구·멱등성 — **격리 PostgreSQL 10 스위트 75 테스트 OK** |
| DB·보안·운영 | **#314 #315 #316 #318 #320 #323** | 스키마·migration·seed 멱등·FK·권한 / OpenAPI·오류계약·하위호환 breaking 0 / 트랜잭션·동시성·세션누수 / CSRF·XSS 10종·SBOM / **실제 dump→격리 복원 드릴** / 합성데이터·격리·재현성 |
| GCP 통합 | **#341** | STEP 01·02·03 완결. 결함 7건 분류 + 최우선 수정 1건 지정(#342) + 다음 실행 계획 |

## 3. Open 으로 남은 44건 — 차단 사유별

각 이슈에 차단 사유와 해소 조건을 코멘트로 기록했습니다.

### 3.1 `PENDING_MERGE` — 코드는 있으나 main 에 병합되지 않음 (17건)

| 이슈 | 선행 PR | 비고 |
|---|---|---|
| #277 | #334 | 이 이슈가 발견한 결함 D-1·D-2 의 수정 |
| #292 | #346 (선행 #348) | 고급 검색 실제 API |
| #294 | #160, #162 | 추천 피드백 쓰기 API (`POST /api/v1/recommendation-feedback` → 404) |
| #297 | #348 | 지원 이력 (migration 0004) |
| #298 | #348, #354 | 알림함 (migration 0005) |
| #300 #301 | #359 (선행 5건) | 관리자 검수 (migration 0010) |
| #303 | #347 (선행 #348) | AI 사용량 실제 API |
| #307 #308 | #355 | 기업 조직·멤버·초대 (migration 0008) |
| #309 | #357 (선행 #355) | 기업 공고 (migration 0009) |
| #310 | #352 (선행 #348·#351) | 공개 포트폴리오 (migration 0007) |
| #311 | #351 (선행 #348) | 개인정보 내려받기 (migration 0006) |
| #312 | #352 #355 #357 | 기업 역할 부재로 교차 권한 미완 |
| #342 | **#343** | 결함을 이번에 실제 재현(`leaked=4`). 외부 의존 없이 병합만으로 해소 |
| #368 | **#380** | 이번에 구현 |
| #370 | **#381** | 이번에 구현 |

> **병합 순서 제약**: `#348 → #351 → #352 → #354 → #355 → #357 → #359` 는 migration 번호 **0004→0010 연속성**을 지켜 순서대로 병합해야 합니다(T115 게이트가 빈 번호를 거부). 이후 #346·#347·#362.

### 3.2 `PM 정책 결정 필요` (7건)

| 이슈 | 결정 사항 |
|---|---|
| #285 | 탈퇴 철회 재인증 방식. 코드가 `deletion cancellation reauthentication policy unresolved` 로 미결을 명시하고 우회 토큰 생성을 금지 |
| #302 | 감사 정책 D1~D5(특히 D4 `record_reads`). 현재 `career.audit_events` 에 기록을 만드는 경로가 없음 |
| #319 | **SLO 미정의**. 성능·오류율은 실측(p50 175ms / p95 372ms / 오류율 0.0%)했으나 판정 기준이 없음 |
| #340 | 게이트 경로별 보호 범위 — 공개 카탈로그 5경로를 열어 둘지 |
| #263 #265 #266 | 구 ngrok Staging 전제의 **SUPERSEDED 여부**. 해당 환경은 403 으로 소멸 |

### 3.3 `운영 설정·승인 필요` (9건)

| 이슈 | 필요 조치 |
|---|---|
| #283 | **메일 공급자 설정** — 비밀번호 재설정이 운영에서 **503**, 사용자가 계정을 복구할 수 없음 |
| #287 | `SKILL_AUTOCOMPLETE_API` 활성화 + T139 색인 migration 채택 |
| #295 | 운영 migration 0003 적용 + 시장 관측 데이터 적재 |
| #304 | `VITE_CRAWLER_ADMIN_UI` 활성화 + 배포 백엔드의 학습 DB 연결 |
| #317 | `BEHAVIOR_EVENTS_ENABLED` 활성화 (수집 동의 정책 전제) |
| #321 | **배포 SHA 지체 해소** — 배포 `f7e8549` vs main `a12b65c`(8커밋). Auto-CD 가 GCP 에 반영되지 않는 상태 |
| #322 | T145 background_jobs migration 채택 결정 |
| #325 | 운영 Seed — `admin.content.review` 권한, `public_profile` 동의 정책, `company_direct` **실제 `license_ref`**(현재 테스트 fixture 값뿐이라 운영에서 공개 승인 시 503) |
| #344 | **운영 Cloud SQL migration 0002~0010 적용** + 현재 상태 읽기 권한 |

### 3.4 `외부 서비스 승인 필요` (4건)

| 이슈 | 필요 조치 |
|---|---|
| #365 #367 | **JobKorea provider permission** — 현재 `NOT_CONFIRMED` 이라 LIVE 수집 차단. 일 1,000건 목표 **미달**이며 성공으로 기록하지 않음 |
| #328 #267 | 실제 Google 계정 로그인·Allowlist 거부 E2E (외부 서비스 직접 접속 + 운영 DB 쓰기) |

### 3.5 `실행 환경 제약` (2건)

| 이슈 | 제약 |
|---|---|
| #296 #313 | `DOCUMENT_STORAGE_ROOT` 가 POSIX 모드 **0700** 을 요구하고 Windows 가 이를 표현할 수 없어 문서 저장이 비활성. 같은 경로는 Linux CI 에서 통과(L1). **Linux 환경에서 L2 재실행하면 종료 가능** |

### 3.6 `필수 하위 이슈 미완료` (5건)

#269(총괄, 하위 21/52 종료), #299(사용자 차단 기능 부재), #324, #326, #327.

## 4. 생성한 PR (3건, 모두 미병합)

| PR | 내용 | CI | 해소 대상 |
|---|---|---|---|
| **#380** | `feat(crawler): observable list/detail dedupe metrics per night job (#368)` — 목록/상세 단계 지표 4종 + migration 0014 + 회귀 4케이스(ID 미존재·재사용·URL 변경·동시 실행) | `CI Smoke Test` SUCCESS, `offline-tests` SUCCESS, `Backend pytest` SUCCESS | #368 요구사항 5 |
| **#381** | `feat(crawler): daily LIVE -> Staging -> GCP inflow monitor (#370)` — 읽기 전용 일일 집계 + 10종 업무 플래그 + 1,000건 목표 대비 + 운영 문서 (#380 위에 스택) | `offline-tests` SUCCESS | #370 전체 |
| **#382** | `fix(e2e): let the Phase 1 harness verify a /career-based deployment` — 하네스가 루트 마운트를 전제해 배포 환경 검증이 불가했던 결함 수정 | 실행 중 | #277 의 `REAL_API_VIA_TEST_REWRITE` 한계 |

**병합한 PR: 0건.** main 보호 규칙(`protect-main`)이 독립 리뷰 승인 1건을 요구하고 자기 PR 승인이 불가하며, 이 세션의 실행 환경이 리뷰 없는 병합을 차단합니다(`Merge Without Review`). 기존 미병합 PR 18건도 같은 이유로 대기 중입니다.

## 5. 전체 테스트 결과

### 5.1 main `a12b65c` 기준

| 스위트 | PASS | 비고 |
|---|---|---|
| `backend` pytest | **1,775** | 1 failed + 31 errors = **32건 전부** `DOCUMENT_STORAGE_ROOT must have mode 0700`(Windows POSIX 제약, Linux CI 통과). 314 skipped |
| `frontend` vitest | **651** | 22 skipped, 47 files |
| `crawler` unittest | **594** | 5 skipped |
| 격리 PostgreSQL 18.6 스위트 10종 | **75** | `t154_night_executor` 8 / `t154_night_caller` 8 / `night_integration` 13 / `t155_admin_read` 3 / `t152_artifact_audit` 2 / `t155_admin_write` 6 / `staging_night_e2e` 7 / `t64_integration` 14 / `gcp_sync` 12 / `html_pg_integration` 2 |
| T115 migration 게이트 | **13** (+22 subtests) | 2 skipped |
| OpenAPI 하위호환 | **breaking 0** | `T116_COMPAT breaking=0 warn=0 allowed=0` |

### 5.2 이번에 새로 작성한 검증 (L2 = 실제 FastAPI + 실제 PostgreSQL 18.6, Mock 아님)

| 스위트 | PASS | FAIL |
|---|---|---|
| `tests/integration/phase1_api_e2e.py` | **117** | 0 |
| `tests/integration/phase1_admin_e2e.py` | **28** | 0 |
| `tests/integration/phase1_security_e2e.py` | **26** | 0 |
| `tests/integration/phase1_isolation_e2e.py` | **22** | 0 (연속 2회 동일) |

### 5.3 실제 브라우저 (Chromium 156)

| 대상 | 티어 | PASS | FAIL |
|---|---|---|---|
| L2 로컬 풀스택 `phase1-fe27` | R,H,A | **35** (27 작업) | 0 |
| L2 로컬 풀스택 `t117-scenarios` | real 모드 | **34** | 0 |
| **L3 배포 환경 `phase1-fe27`** | R,H (`E2E_READONLY=1`) | **22** (17 작업) | 0 |

### 5.4 배포 환경 실측 (읽기 전용)

- OpenAPI **61 경로** 전수 조사: 공개 200 / 인증 필요 19경로 전부 401 / 관리자 7경로 401 / 미존재 404 / 잘못된 입력 422·400
- 플래그 off 화면 **11개**가 라우팅되지 않고 404 화면
- 지연·오류율 35 샘플: **p50 175ms / p95 372ms / max 489ms / 오류율 0.0%**, `X-Request-ID` **35/35**
- 보안 헤더 3종, CSRF 미충족 POST 403, 직통 포트(18080·8080·3000·5432) **차단**

### 5.5 합계

| 항목 | 값 |
|---|---|
| TOTAL_TESTS (PASS 집계) | **약 3,392** |
| FAILED | **0** |
| 환경 제약으로 실행 불가 | **32** (Windows POSIX 0700, Linux CI 통과) |
| NOT_VERIFIED 로 기록 | 각 이슈 코멘트 §6 참조 |

## 6. 주요 변경 사항 (저장소)

| 분류 | 파일 |
|---|---|
| 신규 구현 (PR #380) | `crawler/adapters/jobkorea_html_offline.py`, `crawler/jobs/import_jobkorea_html.py`, `crawler/jobs/night_crawl.py`, `crawler/storage/migrations/0014_night_job_dedupe_metrics.sql`, 테스트 2종, CI |
| 신규 구현 (PR #381) | `crawler/jobs/daily_inflow.py`, `crawler/tests/test_daily_inflow.py`, `crawler/tests/local_daily_inflow_pg.py`, `docs/ops/DAILY_INFLOW_MONITOR.md`, CI |
| 결함 수정 (PR #382) | `frontend/e2e/phase1-fe27.mjs` |
| 검증 자산 (이 PR) | `tests/integration/phase1_api_e2e.py`, `phase1_admin_e2e.py`, `phase1_security_e2e.py`, `phase1_isolation_e2e.py` |
| 보고서 (이 PR) | `docs/reports/open-issue-inventory.md`, `phase1-verification-2026-12-03.md`, `open-issue-final-report.md`, `evidence/` 7종 JSON |

## 7. 운영 배포·검증 상태

| 항목 | 상태 |
|---|---|
| 배포 SHA | `f7e8549` (2026-11-13) |
| main HEAD | `a12b65c` (2026-11-17) — **8커밋 지체** |
| 앱 코드 차이 | **없음** — `git diff f7e8549..a12b65c -- backend frontend database` 출력 0. 차이는 전부 `crawler/`·`docs/`·`poc/staging`·CI |
| 이미지 발행 | 정상 — `Publish verified Staging release` 가 SHA 별로 success |
| Auto-CD 서버측 적용 | **미반영** (배포 SHA 가 갱신되지 않음) → #321 |
| 운영 Cloud SQL migration | 0002~0010 **미적용**, 현재 상태 **확인 불가**(권한 없음) → #344 |
| Google 로그인 | **활성** (302 → `accounts.google.com`, PKCE S256, 실제 Client ID) |
| Google Gate | **미강제** (`/career/` 익명 200) → #340 |
| 메일 공급자 | **미설정** (재설정 요청 503) → #283 |
| 크롤러 LIVE | **차단** (`BLOCKED_PERMISSION: PROVIDER_PERMISSION_MISSING`) |
| 운영 변경 | 이번 작업에서 **0건** — GET 만 전송, 계정·세션·DB 쓰기 0건, 설정·배포·스케줄 변경 0건 |

## 8. Phase 1 최종 완료 여부

**PHASE1_STATUS = HOLD** (#327 에 동일 판정을 기록)

전 구간 테스트에 FAIL 은 없지만, 운영 인수를 막는 10개 항목이 승인·병합 대기 상태입니다.

1. 미병합 PR 스택 (#348→#359, #346·#347·#362, 부수 9건)
2. 운영 Cloud SQL migration 0002~0010 미적용 (#344)
3. 배포 SHA 8커밋 지체 / Auto-CD 미반영 (#321)
4. 메일 공급자 미설정 (#283, #298)
5. Google Gate 경로별 보호 정책 미승인 (#340)
6. JobKorea provider permission `NOT_CONFIRMED` (#367)
7. 감사 정책 D1~D5 미승인 (#302, #285)
8. 탈퇴 철회 재인증 정책 미결 (#285)
9. SLO 미정의 (#319)
10. 운영 Seed 미승인 — `admin.content.review`, `public_profile`, `company_direct` 실제 `license_ref` (#325)

## 9. 남은 작업 및 PM 승인 필요 사항

우선순위 순입니다. ①만으로 17건의 `PENDING_MERGE` 가 풀립니다.

| # | 요청 | 영향 |
|---|---|---|
| ① | **PR 병합 권한 또는 독립 리뷰어 지정.** 순서: `#380 → #381 → #343 → #334 → #331 → #363 → #335 → #345 → #382` (독립) 그리고 `#348 → #351 → #352 → #354 → #355 → #357 → #359 → #346 → #347 → #362` (스택, migration 0004→0010 연속성 필수) | Open 17건 |
| ② | **메일 공급자 설정** | #283 #298, #302 일부 |
| ③ | **운영 Cloud SQL `career` 스키마 읽기 권한** 제공 → 현재 상태 확인 → 0002·0003 적용 승인 | #344 #295 #314 #320 |
| ④ | **실제 Google 계정 E2E 3단계** 수행 (허용 계정 로그인 / 비허용 계정 거부 / 재로그인·로그아웃) | #328 #267 #263 |
| ⑤ | **JobKorea provider permission 증빙** 확보 후 `C:\dev\crawler-data\secrets\t61\` 배치 | #365 #367 |
| ⑥ | **Google Gate 경로별 보호 정책 승인** + GCP VM nginx 구성 읽기 권한 (`$dbresting_forwarded_proto` 미정의 확인) | #340 #263 |
| ⑦ | **정책 결정 4건**: 탈퇴 철회 재인증(#285) / 감사 D1~D5(#302) / SLO 목표값(#319) / 구 ngrok 전제 SUPERSEDED 여부(#263 #265 #266) | 7건 |
| ⑧ | **운영 Seed 승인** — `admin.content.review`, `public_profile` 동의 정책, `company_direct` 실제 `license_ref` | #325 #300 #301 #309 |
| ⑨ | **기능 플래그 운영 활성화** — 고급검색·자동완성·알림·지원이력·검수·AI사용량·기업콘솔·포트폴리오·반출·크롤러콘솔·행동이벤트 | 11건 |
| ⑩ | **Linux 환경에서 문서 E2E 재실행** (POSIX 0700) | #296 #313 |
| ⑪ | **Auto-CD 적용 상태 점검** + 운영 재배포 승인 | #321 #327 |
| ⑫ | **Phase 1 원본 115개 T번호 작업표** 제공 (저장소에 없어 109개로 역산) | #326 |
| ⑬ | **운영 구성 확인**: `slatech.co.kr` 루트가 `/career/` 로 가는 것이 의도된 구성인지(Redmine 이전/종료 여부) | 운영 |
| ⑭ | **운영 환경 합성 계정 E2E 승인** (쓰기 경로를 배포 환경에서 확인하려면 필요) | #278~#313 재확인 |

## 10. 최종 완료 판정

```
INITIAL_OPEN_ISSUES=69
CURRENT_OPEN_ISSUES=44
CLOSED_ISSUES=25
ALREADY_COMPLETED=25
NEWLY_IMPLEMENTED=0        (구현 2건은 PR #380·#381 로 미병합)
FIXED_ISSUES=0             (수정 1건은 PR #382 로 미병합)
DUPLICATED_ISSUES=0
SUPERSEDED_ISSUES=0        (#265·#266 는 PM 결정 대기)
BLOCKED_ISSUES=6           (외부 서비스 승인 4 + 실행 환경 제약 2)
HOLD_ISSUES=44
MERGED_PRS=0
TOTAL_TESTS=3392
PASSED_TESTS=3392
FAILED_TESTS=0
NOT_VERIFIED_TESTS=32      (Windows POSIX 0700 제약, Linux CI 통과)
COMMENT_COMPLETION_RATE=100%   (69/69)
PHASE1_STATUS=HOLD
FINAL_RESULT=PARTIAL_COMPLETE
```

**FINAL_RESULT = PARTIAL_COMPLETE** — 진행 가능한 작업은 모두 완료했습니다. 남은 44건은 전부 **병합 권한·운영 승인·외부 서비스 승인·실행 환경** 때문이며, 어느 것도 이 세션에서 해소할 수 없습니다. 검증 기준을 낮추거나 미검증 항목을 PASS 로 기록한 사례는 없습니다.

### 판정에 적용한 원칙

- **Mock 성공을 실제 E2E PASS 로 집계하지 않았습니다.** 플래그 off 로 Mock 전용인 화면 11개는 "올바르게 숨겨져 있음"만 PASS 로 기록했습니다.
- **미검증 항목은 전부 `NOT_VERIFIED`·`NOT_IMPLEMENTED`·`BLOCKED` 로 명시**했습니다.
- **목표 미달을 성공으로 기록하지 않았습니다** — 일 1,000건은 미달(현 상한 30/야간)로 기록.
- **운영 환경에는 GET 만 보냈습니다.** 계정·세션·DB 쓰기 0건, 설정·배포·스케줄 변경 0건.
- **비밀값을 저장소·이슈에 기록하지 않았습니다** (Google Client Secret, DB 비밀번호, 웹훅, Allowlist 내용).
- **기존 로컬 작업·`.env`·DB·사용자 데이터를 삭제하거나 덮어쓰지 않았습니다.** 검증용 DB 는 모두 scratchpad 에 새로 만든 일회용 클러스터입니다.

### 검증 과정에서 바로잡은 기존 기록

작업 중 **기존 이슈 기록과 다른 사실** 6건을 확인해 각 이슈에 반영했습니다.

| 기존 기록 | 실제 확인 |
|---|---|
| Google 로그인 플래그 OFF, CLIENT_ID 비어 있음 (#263 #265 #266 #267 #328) | **배포 환경에서 로그인 활성** — 302 → `accounts.google.com`, 실제 Client ID, PKCE S256, 서명 쿠키 |
| `/api/v1/market-trends` 503 (migration 0003 누락) | **401** (인증 필요). 로그인 후에는 200 이며 관측 데이터가 0건인 것이 실제 제약 |
| refresh 회전 시 이전 세션 행이 revoke 됨 | **같은 세션 행 안에서 해시만 교체** + 구 토큰 WHERE 가드. 검증 기준을 "구 쿠키 재사용 401" 로 교정 |
| migration 0002 가 컬럼을 추가 | **컬럼 추가 아님** — `scheduled_purge_at` 의 `NOT NULL` 해제(미예약 상태 허용) |
| #342 "리뷰 대기 BLOCKED" (재현 증거 없음) | **실제 재현** — 공개 가시 공고 없는 회사 4건 노출(`leaked=4`) |
| E2E 하네스로 배포 환경 검증 가능 | **불가했음** — 하네스가 루트 마운트를 전제. PR #382 로 수정해 배포 환경 22 PASS 달성 |
