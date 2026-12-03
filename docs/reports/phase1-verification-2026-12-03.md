# Phase 1 검증 실행 기록 (2026-12-03)

STEP 02~06 의 모든 이슈 판정이 참조하는 **실제 실행 증거**입니다. 각 이슈 코멘트는 이 문서의 절을 인용합니다.

- main HEAD: `a12b65c`
- 배포 환경: `https://slatech.co.kr/career/` — `/career/api/version` = `f7e8549`, `environment=staging`
- `git diff --stat f7e8549..a12b65c -- backend frontend database` → **출력 없음** (앱 코드 동일)

## 0. 증거 계층

| 계층 | 표기 | 환경 |
|---|---|---|
| L1 | `CI_PASS` / `LOCAL_UNIT` | 단위·통합 테스트 |
| L2 | `LOCAL_FULL_STACK` | 로컬 실제 FastAPI + 실제 PostgreSQL 18.6 + 실제 Chromium. **Mock 아님** |
| L3 | `DEPLOYED_READ_ONLY` / `DEPLOYED_E2E` | 배포 환경. 앱 코드가 main 과 동일함이 확인된 환경 |

**Mock 결과는 어떤 이슈에서도 PASS 로 집계하지 않았습니다.**

## 1. 로컬 풀스택 구성 (L2)

| 요소 | 구성 |
|---|---|
| DB | 일회용 PostgreSQL **18.6** 클러스터를 `initdb` 로 새로 생성 (127.0.0.1:55433, trust, scratchpad). 기존 로컬 PostgreSQL 서비스·데이터는 건드리지 않음 |
| 스키마 | `career` 스키마 + `database/migrations/0001`·`0002`·`0003` + `database/seeds/0001_initial_seed.sql` |
| 참고 | `career.consent_policies` 는 0001 seed 에 없어, 배포 환경이 서비스하는 3건(`terms`·`privacy`·`llm_processing`, version `2026-11`)과 동일한 값을 로컬 테스트 fixture 로 넣었습니다 |
| Backend | `app.main:app` (main 코드 그대로), uvicorn 127.0.0.1:18099. 플래그는 **전부 기본값(off)** — 운영과 동일 |
| 경로 정합 | 배포는 `/career/api/health`·`/version`·`/health/db` 를 서비스하고 `app.main` 은 `/health`·`/version`·`/health/db` 를 서비스하므로, 그 3개만 매핑하는 로컬 전용 ASGI 래퍼를 사용했습니다. 애플리케이션 동작은 변경하지 않습니다 |
| Frontend | `vite` 실제 빌드, 127.0.0.1:5173, `/api` → 18099 프록시. **`VITE_API_MOCK` 미설정 = 실제 API 모드** |
| Browser | Chromium 156 (playwright-core 1.64.1) |
| 계정 | 합성 계정만 (`*.example.com` 예약 도메인), 일회용 DB 안에서만 생성 |

## 2. main 기준 테스트 결과 (L1)

| 스위트 | 결과 | 비고 |
|---|---|---|
| `backend` pytest | **1775 passed / 1 failed / 314 skipped / 31 errors** | 실패·오류 **32건 전부** `DOCUMENT_STORAGE_ROOT must have mode 0700` (`app/services/document_storage.py:44`). Windows 가 POSIX 0700 을 표현하지 못하는 **실행 환경 제약**이며, 동일 테스트가 Linux CI 에서는 PASS |
| `frontend` vitest | **651 passed / 22 skipped (47 files)** | |
| `crawler` unittest | **594 OK (5 skipped)** | main 기준 |
| `crawler` PG 통합 — `local_gcp_sync_pg` | **12 OK** | 실제 PostgreSQL 18.6, migration 0001–0003 + 운영 grants |
| `crawler` PG 통합 — `local_night_integration` | **13 OK (1 skipped)** (main) / **20 OK** (PR #380) | |
| `crawler` PG 통합 — `local_t64_integration` | **14 OK** | |

## 3. 로컬 풀스택 API E2E (L2) — `tests/integration/phase1_api_e2e.py`

**117 PASS / 0 FAIL**, 추가로 `INFO` 7 · `NOT_IMPLEMENTED` 9 · `NOT_VERIFIED` 2 · `BLOCKED` 1.

모든 호출은 실제 backend 로 가고, 이슈가 DB 사실을 요구하는 항목은 **DB 를 직접 조회해 대조**했습니다.

| 이슈 | PASS | 비-PASS |
|---|---|---|
| #278 회원가입·약관·입력검증 | 5 | — |
| #279 회원 DB 생성·중복 이메일 | 6 | — |
| #280 로그인 성공·실패·잠금 | 5 | INFO 1 (실패 카운터는 in-process) |
| #281 쿠키·토큰 갱신·세션 | 7 | INFO 1 |
| #282 로그아웃·토큰 무효화 | 4 | INFO 1 |
| #283 계정 복구·비밀번호 재설정 | 3 | **BLOCKED 1** (메일 공급자 미설정), NOT_VERIFIED 1 |
| #284 프로필 조회·수정 | 6 | — |
| #285 동의·철회·탈퇴·보존 | 11 | **NOT_IMPLEMENTED 1** (탈퇴 철회 정책 미결), INFO 1 |
| #286 직무·기술 탐색 | 3 | — |
| #287 기술 검색 | 3 | **NOT_IMPLEMENTED 1** (T139 자동완성 플래그 off) |
| #288 나의 기술 CRUD | 6 | — |
| #289 목표 직무 | 3 | — |
| #290 경력·프로젝트 CRUD | 7 | — |
| #291 기업·공고 검색·상세 | 5 | — |
| #292 고급 검색 | — | **INFO 1** (`JOB_SEARCH_ADVANCED` off) |
| #293 북마크 | 6 | — |
| #294 추천 | 3 | — |
| #295 시장 추세 | 6 | **NOT_VERIFIED 1** (로컬 seed 에 관측치 0건) |
| #296 문서 | 1 | — |
| #297 #298 #300 #307 #309 #310 #311 | — | **NOT_IMPLEMENTED 각 1** (main 에 엔드포인트 없음, 404) |
| #299 관리자 권한 | 5 | — |
| #312 교차 권한·IDOR | 2 | — |
| #314 DB 스키마·FK·인덱스·Migration | 7 | — |
| #315 오류 계약 | 9 | — |
| #317 행동 이벤트 | — | INFO 1 (`BEHAVIOR_EVENTS_ENABLED` off) |
| #318 CSRF | 1 | — |
| #319 Trace ID | 1 | — |
| #342 공개 노출 차단 | 2 | INFO 1 |

### 3.1 특기 사항 (오탐이 아닌 실제 설계 확인)

1. **비밀번호 저장**: `career.auth_identities.password_hash` 가 `$argon2id$...`. 평문 미포함.
2. **열거 방지**: 미존재 계정과 잘못된 비밀번호가 **같은** `401 INVALID_CREDENTIALS`.
3. **refresh 회전**: `repositories/auth.py rotate_refresh` 가 **같은 세션 행 안에서 해시를 교체**하고 `WHERE refresh_token_hash = old` 로 가드합니다. 따라서 "이전 세션 행이 revoke 된다"가 아니라 **구 쿠키 재사용이 401** 이 되는 것이 올바른 검증이며, 그것을 확인했습니다.
4. **로그인 잠금**: 5회 실패 후 `429 RATE_LIMITED`. 카운터는 `career.users` 가 아니라 프로세스 내부에 있어 **재시작 시 초기화**됩니다 — 설계 사실로 기록.
5. **공개 공고 범위**: 공개 목록 = `status='published' AND (expires_at IS NULL OR expires_at >= now())`. 로컬 데이터에서 published 80 중 만료 56 → 노출 24, draft/closed 20건 **유출 0건**. T63 "만료는 파생 상태" 계약과 일치.
6. **비밀번호 재설정**: 메일 공급자가 없으면 `services/account_recovery.py request_reset` 이 계정 조회 **전에** 모두에게 같은 `503 DEPENDENCY_UNAVAILABLE` 를 반환하고 토큰을 만들지 않습니다. 로컬 503, **배포 환경도 503** (아래 4.3) → #283 은 운영에서도 동작하지 않습니다.
7. **탈퇴 철회**: `services/privacy.py cancel_deletion` 이 `DEPENDENCY_UNAVAILABLE` 를 던지며 주석에 `deletion cancellation reauthentication policy unresolved` 라고 명시되어 있습니다. 탈퇴 요청이 계정을 `disabled` 로 바꾸고 전 세션을 revoke 하므로 재인증 경로가 없고, 코드가 **우회 토큰을 만들지 말라고 금지**합니다. → PM 정책 결정 필요.
8. **Migration 0002/0003 의 실제 내용**: 0002 는 컬럼 추가가 아니라 `account_deletion_requests.scheduled_purge_at` 의 `NOT NULL` 해제(= "미예약" 상태 허용), 0003 은 `market_observations`·`market_forecasts` 에 `skill_id` 추가. 둘 다 적용 확인.
9. **엄격한 질의 계약**: `/api/v1/me?user_id=<타인>` 은 무시가 아니라 **422 로 거부**됩니다(미정의 파라미터). 신원 전환 불가.

## 4. 브라우저 E2E

### 4.1 로컬 풀스택 (L2) — `frontend/e2e/phase1-fe27.mjs`

- 티어 `R,H,A`, Chromium 156, 실제 API 모드
- **35 PASS / 0 FAIL**, Phase 1 프론트엔드 **27개 작업** 커버
- 합성 계정 2개(`P1 seeker`, `P1 admin`), admin 은 `career.user_roles` 로 `admin` 역할 부여

### 4.2 로컬 풀스택 (L2) — `frontend/e2e/t117-scenarios.mjs`

- `E2E_MODE=real`
- **34 PASS / 0 FAIL** — 익명/구직자/관리자 시나리오, 네트워크 지연·실패 주입 포함

### 4.3 배포 환경 (L3) — `frontend/e2e/phase1-fe27.mjs`, 읽기 전용

- 대상 `https://slatech.co.kr/career`, 티어 `R,H`, `E2E_READONLY=1` (GET 외 모든 메서드 **중단**)
- **22 PASS / 0 FAIL**, **17개 작업** 커버
- 계정 생성·세션·DB 쓰기 **0건**, 외부 요청 0건

| 작업 | 티어 | 확인 내용 |
|---|---|---|
| T19 | R | 앱 부팅, `/system-status` 가 `/api/version` 의 백엔드 버전 표시 |
| T20 | R | 랜드마크 존재, 320px·1280px 에서 가로 넘침 없음 |
| T21 | R | 로그인 화면 렌더(제출 없음) |
| T23 | R | 직무 화면 목록 = API 첫 페이지 |
| T24 | R | 공고 목록 = API, 상세 제목 일치 / 검색이 API 로 필터되고 새로고침 후 URL 상태 유지 |
| T94 | R | 비밀번호 재설정 화면 렌더(제출 없음) |
| T146 | R | 브라우저 TZ 가 America/Los_Angeles 여도 날짜가 KST, `html lang=ko` |
| T82 T85 T97 T103 T124 T127 T130 T143 T156 T100 | H | 플래그 off 화면 **11개**가 실제로 라우팅되지 않고 404 화면 표시 |

> 이 실행은 PR #382 의 하네스 수정이 있어야 가능합니다. 수정 전에는 하네스가 루트 마운트를 전제해 20건이 실패했습니다.

### 4.4 배포 환경 API 조사 (L3, GET 전용)

61개 경로를 조사했습니다. 요약:

| 그룹 | 결과 |
|---|---|
| 공개 | `/api/health` 200, `/api/health/db` 200, `/api/version` 200, `job-roles`·`skills?q=`·`companies`·`job-postings`·`consent-policies` 200 |
| 인증 필요 | `/api/v1/me*` 19개 경로 전부 **401 `UNAUTHENTICATED`** + `WWW-Authenticate: Bearer` |
| 관리자 | `/api/v1/admin/*` 7개 전부 401 |
| 미존재 ID | 404 `NOT_FOUND` ×3 |
| 잘못된 입력 | 422 `VALIDATION_FAILED`, 400 `INVALID_CURSOR` |
| main 에 없는 기능 | 11개 경로 전부 404 (알림·지원이력·조직·기업공고·포트폴리오·반출·검수) |
| 학습 DB | `/api/jobs`, `/api/jobs/collected` → **503 `Training database unavailable`** (크롤러 DB 는 배포 백엔드에 연결되어 있지 않음) |
| 보안 헤더 | 모든 응답에 `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin` |
| Trace | 모든 JSON 응답에 `X-Request-ID` |
| CSRF | `POST /api/v1/auth/logout` — 헤더 없으면 **403**, `X-CSRF-TOKEN: 1` 있고 세션 없으면 401 |
| 비밀번호 재설정 | `POST /api/v1/auth/password-reset-requests` → **503** (예약 도메인 주소로 1회, 메일 공급자 미설정 확인) |

### 4.5 배포 환경 라우팅·격리 (L3)

| 항목 | 결과 |
|---|---|
| `http://slatech.co.kr/career/` | 301 → `https://` |
| `https://slatech.co.kr/career/` | 200, 자산 `/career/assets/index-sl4dEFCm.js` 200 `application/javascript`, `index-CG9PQPrx.css` 200 `text/css` (중복 접두사 없음) |
| `/career/api/*` | **JSON** (구 Staging 의 `INTERNAL_API_PROXY=FAIL` 증상 없음) |
| `https://slatech.co.kr/` | **302 → `/career/`** — 이 호스트에 Redmine 없음 (`/redmine/`·`/church/`·`/projects`·`/login`·`/my/page` 모두 404) |
| 직통 포트 우회 | VM `34.64.45.17` 에서 80·443 만 열려 있고 **18080·8080·3000·5432 는 차단** |
| 쿠키 | `career_g_tx`: `HttpOnly; Max-Age=600; Path=/career/api/v1/auth/google; SameSite=lax; Secure` → `PUBLIC_PATH_PREFIX=/career` 가 실제로 적용됨 |

### 4.6 Google 인증 실제 상태 (L3) — 기존 기록과 다름

이전 이슈 기록(#263 #265 #266 #267 #328 #340)은 "Google 플래그 OFF, CLIENT_ID 비어 있음"이었습니다. **현재 배포 환경은 다릅니다.**

| 항목 | 관측 |
|---|---|
| `GET /career/api/v1/auth/google/start` | **302** → `https://accounts.google.com/o/oauth2/v2/auth?...` |
| Client ID | 실제 값이 설정되어 있음 (저장소·이슈에 기록하지 않음) |
| redirect_uri | `https://slatech.co.kr/career/api/v1/auth/google/callback` |
| 보안 파라미터 | `response_type=code`, `scope=openid email profile`, `state`, `nonce`, `code_challenge_method=S256` (PKCE) |
| 트랜잭션 쿠키 | 위 4.5 의 `career_g_tx` (서명 JWT, 10분) |
| → 결론 | **`GOOGLE_LOGIN_ENABLED=true`** |
| `GET /career/api/v1/auth/gate` | 401 `EDGE_AUTH_REQUIRED` — 단, 이는 nginx `auth_request` 용 하위 엔드포인트의 정상 익명 응답 |
| `/career/` 와 `/career/api/v1/job-postings` | 익명 **200** |
| → 결론 | **`GOOGLE_GATE_ENFORCED=false`** (게이트 미들웨어 미설치). #340 의 기준선과 일치 |

> 주의: 4.4 의 초기 조사에서 리다이렉트를 따라가 `accounts.google.com` 으로 **1회** GET 이 발생했습니다. 자격증명·데이터는 전송되지 않았고 이후 반복하지 않았습니다. Google 설정 변경은 하지 않았습니다.

## 5. #340 STEP 01 — Google Gate 적용 범위 READ ONLY 분석

### 5.1 경로 분류 제안

| 구분 | 경로 | 근거 |
|---|---|---|
| **익명 유지 필수** | `/career/api/health`, `/career/api/health/db`, `/career/api/version` | `/api/v1` 밖이라 게이트 미들웨어 범위에 들지 않음. Auto-CD·컨테이너 헬스체크가 사용 |
| **익명 유지 필수** | `/career/api/v1/auth/google/start`·`/callback`·`/signout`·`/signed-out`·`/auth/gate` | `routers/google_auth.py GATE_EXEMPT_PATHS`. 인증 수행 자체에 필요 |
| **익명 유지 필수** | `/career/assets/*` (SPA 번들·CSS) | 게이트 실패 시 리다이렉트 화면도 렌더되어야 함 |
| **게이트 적용** | `/career/api/v1/**` 나머지 전부 | `GoogleGateMiddleware._protected` 가 `/api/v1` 접두사 전체를 보호하고 예외는 **정확 일치**만 허용 |
| **게이트 적용** | `/career/` SPA 화면·정적 파일 | `ai-career-route.gate.conf` 의 `auth_request /career/_gate` + `error_page 401 = @career_google_start` |
| **PM 결정 필요** | `/career/api/v1/consent-policies`, `job-roles`, `skills`, `companies`, `job-postings` | 현재 익명 공개. 게이트를 켜면 **공개 카탈로그가 닫힙니다**. 공개를 유지할지가 정책 결정 사항 |

### 5.2 우회 경로 점검 결과

| 우회 경로 | 결과 |
|---|---|
| 직통 포트 (`18080`, `8080`, `3000`) | **차단** (VM 에서 80·443 만 개방) |
| DB 직통 (`5432`) | **차단** (VM 경유 불가. Cloud SQL 은 별도 호스트) |
| IP 직접 접근 (`http://34.64.45.17/career/`, `https://.../career/`) | **200** — Host 헤더 불일치에서도 응답. 게이트를 켠 뒤에는 이 경로도 동일하게 게이트를 통과해야 함(같은 server 블록이면 자동 적용, default_server 가 다르면 별도 확인 필요) → **점검 항목** |
| 쿠키 Path | `Path=/career/api/v1/auth/google` 로 좁게 설정. 게이트 쿠키(`career_gate`)는 `/career/` 범위여야 SPA 와 API 모두에 전달됨 → **적용 시 확인 항목** |
| 경로 변형 (`//api/v1/me`, `/api/v1/me/`) | 미들웨어 `_normalized()` 가 연속 `/` 축약 + 끝 `/` 제거 후 비교 → **우회 불가** |
| Bearer 토큰만 보유 | 미들웨어가 게이트 쿠키를 **별도로** 요구 → 통과 불가 |

### 5.3 `ai-career-route.gate.conf` 대조 결과 — **적용 전 수정 필요**

| 항목 | 내용 |
|---|---|
| **D-1 (차단)** | 스니펫이 `proxy_set_header X-Forwarded-Proto $dbresting_forwarded_proto;` 를 3곳에서 사용하지만, **이 변수는 저장소 어디에도 정의되어 있지 않습니다** (`docs/ops/STAGING_CAREER_BASEPATH.md`·`docs/security/GOOGLE_SSO_AUTO_SIGNUP_DESIGN.md` 에도 같은 토큰만 존재). 서버의 다른 파일에 `map` 정의가 없으면 `nginx -t` 가 "unknown variable" 로 실패합니다. 적용 전 서버에서 정의 여부를 확인하고, 없으면 `$scheme` 또는 명시적 `map` 으로 교체해야 합니다 |
| **D-2** | 스니펫은 구 Staging(Redmine 공유 호스트) 기준입니다. 현 GCP 호스트는 `/` 가 `/career/` 로 302 되고 Redmine 이 없으므로, `Redmine '/'·'/church/' 블록은 수정하지 않는다` 라는 전제가 성립하지 않습니다. GCP `/etc/nginx` 실제 구성과 대조가 필요합니다 |
| **D-3** | 백엔드가 `18080` 으로 프록시되는 전제이나, 현 배포의 내부 포트 구성은 VM 접근 없이 확인할 수 없습니다 |

> 위 D-1~D-3 때문에 **현재 스니펫을 그대로 적용하면 안 됩니다.** GCP VM 의 nginx 구성 읽기 권한이 필요합니다.

### 5.4 STEP 02 테스트·롤백 계획 (제안, 미실행)

1. `nginx -t` (원본 백업 + SHA256 기록 후)
2. 단계 1: API 만 게이트 (`GOOGLE_GATE_ENFORCED=1`, nginx 미변경) → 공개 카탈로그 영향 측정
3. 단계 2: SPA 화면 게이트 (nginx `auth_request` 추가)
4. 각 단계마다: 허용 사용자 신규/재로그인, **비허용 계정 거부**, 기존 로컬 로그인, OAuth callback 통과, 비인증 API 거부, 직통 포트 차단, `/career/api/health` 200 유지
5. 롤백: 스니펫 백업 복원 + `nginx -s reload`, `GOOGLE_GATE_ENFORCED=0`
6. 회귀: `/career/api/health`·`/health/db` 200, 배포 SHA 불변, Auto-CD 정상

**실행은 PM 의 경로별 보호 정책 승인 + GCP 배포 승인 후에만 가능합니다.**

## 6. PM 승인 요청 목록

| # | 항목 | 관련 이슈 | 이유 |
|---|---|---|---|
| 1 | 기능 PR 스택 병합 (#348→#351→#352→#354→#355→#357→#359, 이후 #346 #347 #362) 및 부수 PR(#334 #331 #363 #335 #343 #345 #380 #381 #382) | #277 #292 #297 #298 #300 #301 #303 #307~#311 #314 #320 #368 #370 | main 보호 규칙이 독립 리뷰 승인 1건을 요구하며 자기 PR 승인 불가. **이 세션의 하네스가 병합을 수행할 수 없습니다** |
| 2 | 운영 Cloud SQL 에 migration 0002~0010 적용 | #344 #341 #295 #314 #320 | 운영 DB 변경 |
| 3 | 운영 환경 합성 계정 E2E (회원가입·로그인·쓰기 경로) | #278~#285 #288~#298 #312 #313 | 운영 DB 쓰기 |
| 4 | 메일 공급자 설정 | #283 | 비밀번호 재설정이 운영에서 503 |
| 5 | Google Gate 경로별 보호 정책 승인 + 적용 | #340 #263 #266 #267 | 공개 경로를 닫는 변경 |
| 6 | JobKorea provider permission | #367 #365 #305 #306 | 외부 서비스 승인 |
| 7 | 신규 기능 플래그 운영 활성화 | #287 #292 #297 #298 #300~#303 #307~#311 | 운영 설정 변경 |
| 8 | 탈퇴 철회(재인증) 정책 결정 | #285 | 코드가 정책 미결로 명시 |
| 9 | GCP VM nginx 구성 읽기 권한 | #340 | §5.3 D-1~D-3 확인 |
| 10 | `slatech.co.kr` 루트가 `/career/` 로 가는 구성 확인 (Redmine 이전/종료 여부) | #270(종료됨) #269 | 운영 구성 확인 |

## 7. 재현 방법

```bash
# 1) 일회용 PostgreSQL 18.6
initdb -D <scratch>/pgdata -U postgres -A trust -E UTF8 --locale=C
pg_ctl -D <scratch>/pgdata -o "-p 55433 -c listen_addresses=127.0.0.1" start

# 2) career 스키마 + seed  (PGCLIENTENCODING=UTF8 필요: Windows 기본 UHC 는 한글 리터럴 실패)
psql -p 55433 -U postgres -c "CREATE ROLE career_app LOGIN PASSWORD '...'" \
                          -c "CREATE DATABASE ai_career_local OWNER career_app"
psql -p 55433 -U career_app -d ai_career_local -c 'CREATE SCHEMA career'
for f in database/migrations/000{1,2,3}_*.sql database/seeds/0001_initial_seed.sql; do
  psql -p 55433 -U career_app -d ai_career_local -v ON_ERROR_STOP=1 -f "$f"; done

# 3) backend (플래그 전부 기본값)
DATABASE_URL=... JWT_SECRET=... AUTH_COOKIE_SECURE=false \
  python -m uvicorn app.main:app --host 127.0.0.1 --port 18099

# 4) frontend (실제 API 모드)
DEV_API_PROXY_TARGET=http://127.0.0.1:18099 npm run dev

# 5) 브라우저 E2E — 로컬
PLAYWRIGHT_CORE=<path> E2E_BASE_URL=http://127.0.0.1:5173 E2E_TIERS=R,H,A \
  E2E_SEEKER=... E2E_ADMIN=... E2E_PASSWORD=... node e2e/phase1-fe27.mjs

# 6) 브라우저 E2E — 배포 환경 (GET 전용 강제)
PLAYWRIGHT_CORE=<path> E2E_BASE_URL=https://slatech.co.kr/career \
  E2E_TIERS=R,H E2E_READONLY=1 node e2e/phase1-fe27.mjs
```

API E2E (위 §3):

```bash
E2E_API=http://127.0.0.1:18099 E2E_DSN=postgresql://career_app:...@127.0.0.1:55433/ai_career_local   python tests/integration/phase1_api_e2e.py
```

크롤러 PG 스위트:

```bash
PYTHONUTF8=1 CRAWLER_GCP_SYNC_PG_TEST=1 \
  CRAWLER_GCP_SYNC_ADMIN_DSN=postgresql://postgres@127.0.0.1:55433/postgres \
  python -m unittest crawler.tests.local_gcp_sync_pg crawler.tests.local_daily_inflow_pg -v
```

## 8. 환경 주의사항 (다음 작업자용)

| 항목 | 내용 |
|---|---|
| `PYTHONUTF8=1` | 없으면 crawler fixture 읽기가 cp949 로 실패 |
| `PGCLIENTENCODING=UTF8` | 없으면 한글 리터럴이 포함된 migration 이 UHC 변환 실패 |
| Windows POSIX 모드 | `DOCUMENT_STORAGE_ROOT` 0700 검사를 통과할 수 없어 문서 저장 테스트 32건이 로컬에서 실패. 코드 결함 아님 |
| Git Bash TZ | `TZ=Asia/Seoul` 가 무시되고 UTC 로 출력됨. KST 는 PowerShell `Get-Date` 사용 |
| `.env` 의 Cloud SQL 계정 | `career` 스키마에 `USAGE` 권한이 없어(`permission denied for schema career`) 운영 DB 테이블 조회 불가. 스키마 소유자는 `career_app` |
