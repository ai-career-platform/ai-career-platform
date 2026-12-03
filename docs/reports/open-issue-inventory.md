# Open Issue 인벤토리 (STEP 01)

- 조회 일시: 2026-12-03 (KST)
- 대상 저장소: `ai-career-platform/ai-career-platform`
- 조회 명령: `gh issue list --state open --limit 200` (PR 제외)
- **최초 Open Issue 수: 69** (지시서의 69개와 일치)
- main HEAD (조회 시점): `a12b65c`
- 배포 중인 환경: `https://slatech.co.kr/career/` — `/career/api/version` = `f7e8549`, `environment=staging`

## 0. 환경 사실 확인 (검증 가능성 판정의 근거)

| 항목 | 확인 결과 | 근거 |
|---|---|---|
| `backend/`·`frontend/`·`database/` 가 배포 SHA와 main 사이에 동일한가 | **동일 (diff 없음)** | `git diff --stat f7e8549..origin/main -- backend frontend database` → 출력 없음. `f7e8549..a12b65c` 8개 커밋은 모두 `crawler/`·`docs/`·`poc/staging`·`scripts/windows`·CI 변경 |
| → 따라서 배포 환경 검증의 의미 | **배포 환경 검증 = 현재 main 앱 코드 검증** | 위와 동일 |
| 구 Staging 내부망 `10.2.10.104:18080` | **도달 불가** | `Test-NetConnection` = False (관리 PC 네트워크 변경) |
| 구 Staging 공개 URL `sulfite-footbath-next.ngrok-free.dev/career/` | **403** | `curl -o /dev/null -w %{http_code}` = 403 |
| 현 배포 URL `slatech.co.kr/career/` | **200** | 동일 방법 |
| 현 배포 API | **정상** | `/career/api/health` = `{"status":"ok"}`, `/career/api/version` = `f7e8549`, OpenAPI 61 paths |
| 로컬 PostgreSQL | **18.6 Running** | `postgresql-x64-18` 서비스, `psql 18.6` |
| 로컬 backend 테스트 | **1775 passed / 1 failed / 314 skipped / 31 errors** | `pytest -q`. 실패·오류 **32건 전부** `DOCUMENT_STORAGE_ROOT must have mode 0700` — Windows 가 POSIX 0700 을 표현하지 못하는 환경 제약 (`app/services/document_storage.py:44`). Linux CI 에서는 동일 테스트가 PASS |
| LIVE 외부 수집 | **BLOCKED** | `AGENTS.md` + `docs/data/T61_PM_APPROVAL_POLICY.md`: provider permission `NOT_CONFIRMED` → `BLOCKED_PERMISSION: PROVIDER_PERMISSION_MISSING` |
| main 보호 규칙 | ruleset `protect-main` (active) | squash 전용, 승인 1건, 필수 체크 `CI Smoke Test`, 리뷰 스레드 해결 필수 |

## 1. 구조 — Parent / Subtask

```
#263 [Staging][Security] ngrok Google OAuth + Allowlist (PARENT)
 ├─ #265 PoC-02 인증 경계 설계
 ├─ #266 PoC-03 Staging 한정 적용·롤백
 ├─ #267 PoC-04 2단계 인증 E2E·회귀
 └─ #328 SSO 대안 (Redmine Google OAuth Callback 재사용)

#269 [Staging][Manual E2E] 수동 E2E 총괄 (PARENT, 52 subtask)
 ├─ #270 /career/ 격리·Redmine Root 보존
 └─ #277 ~ #327 Phase1 E2E-006 ~ E2E-056 (51건)

#365 [P0] 크롤러·데이터 파이프라인 (상위)
 ├─ #366 Fetched 58 / Inserted 0 계보 조사
 ├─ #367 일 1,000건 목표 공급량·병목 분석
 ├─ #368 외부 PK 기반 조기 중복 제거
 ├─ #369 Skipped 30건 제외 사유 영구 기록
 └─ #370 일일 유입량 모니터링·격리 회귀

독립: #337 크롤러→Cloud SQL 일일 이관, #340 Google Gate URL 범위,
      #341 GCP E2E 통합 점검, #342 jobkorea_live 공개 노출 차단,
      #344 Migration 0002·0003 운영 적용
```

## 2. 핵심 차단 요인 — main에 병합되지 않은 기능 PR 스택

Phase1 E2E 이슈 다수가 "미구현"으로 보이는 실제 원인은 **기능이 PR에만 있고 main에 없다**는 점입니다.
`docs/verification/FINAL_PR_MERGE_READINESS.md`(PR #362)에 병합 순서가 정리되어 있습니다.

```
main ─┬─ #348 (migration 0004 지원이력 T101~T103, 0005 알림함 T95~T97 — #350 포함)
      │    └─ #351 (0006 개인정보 내려받기 T141~T143)
      │         └─ #352 (0007 공개 포트폴리오 T128~T130)
      │              ├─ #354 (알림 채널 분리, migration 없음)
      │              └─ #355 (0008 기업 조직 T122~T124)
      │                   └─ #357 (0009 기업 공고 T125~T127)
      │                        └─ #359 (0010 관리자 검수 T80~T82)
      ├─ #346 (T100 고급 공고 검색 실제 API)
      ├─ #347 (T85 관리자 감사·AI 사용량 실제 API)
      └─ #349 (T125·T128 DDL 설계 — 0007/0009 로 대체, 병합하지 않음)
```

조회 시점 CI (2026-12-03):

| PR | base | mergeable | CI | 비고 |
|---|---|---|---|---|
| #348 | main | MERGEABLE / BLOCKED(리뷰) | SUCCESS 9 | 스택 시작점 |
| #351 | feat/t97-notifications-inbox | MERGEABLE / CLEAN | SUCCESS 4 | base 를 main 으로 변경 필요 |
| #352 | feat/t142-personal-data-export | MERGEABLE / CLEAN | SUCCESS 13 | 동일 |
| #354 | feat/t129-public-portfolio-sql | MERGEABLE / CLEAN | SUCCESS 1 | 동일 |
| #355 | feat/t129-public-portfolio-sql | MERGEABLE / CLEAN | SUCCESS 13 | 동일 |
| #357 | feat/t122-organizations-sql | MERGEABLE / CLEAN | SUCCESS 13 | 동일 |
| #359 | feat/t125-company-postings-sql | MERGEABLE / CLEAN | SUCCESS 5 | 동일 |
| #346 | main | MERGEABLE / BLOCKED | FAILURE 1 / SUCCESS 3 | `offline-tests` — #348 병합 후 main merge 로 해소 예상 |
| #347 | main | MERGEABLE / BLOCKED | FAILURE 1 / SUCCESS 3 | 동일 |
| #343 | main | MERGEABLE / BLOCKED | SUCCESS 5 | #342 수정 |
| #334 | main | MERGEABLE / BLOCKED | SUCCESS 4 | #277 D-1·D-2 수정 |
| #331 | main | MERGEABLE / BLOCKED | SUCCESS 4 | E2E-005 접근성 이름 |
| #363 | main | MERGEABLE / BLOCKED | SUCCESS 5 | FSE-001 consent-policies 500 |
| #335 | main | MERGEABLE / BLOCKED | SUCCESS 3 | `outputs/` gitignore |
| #345 | main | MERGEABLE / BLOCKED | SUCCESS 7 | #344 PG18 CI 리허설 |
| #361 | main | Draft | SUCCESS 11 | 전체 시스템 E2E 테스트 |
| #353 #356 #358 #360 #364 | - | Draft | - | **ci-only, 병합 금지** |

Migration 번호는 **0004→0010 순서대로만** 병합해야 합니다 (T115 gate 가 빈 번호를 거부).

## 3. 이슈별 분류 및 작업 순서

상태 코드: `ALREADY_COMPLETED` / `IMPLEMENTED_NOT_VERIFIED` / `PARTIALLY_COMPLETED` / `NOT_STARTED` / `BLOCKED` / `DUPLICATED` / `SUPERSEDED` / `PARENT`

### STEP 02 — 크롤러·데이터 파이프라인 (7건)

| 순서 | Issue | 분류(초기) | 근거 | 선행 의존 |
|---|---|---|---|---|
| 1 | #366 | ALREADY_COMPLETED | 2026-11-15 읽기전용 계보 조사 + 11-16 실제 insert 동기화 확인 코멘트 2건 | 없음 |
| 2 | #369 | IMPLEMENTED_NOT_VERIFIED | 구현은 PR #371(`a134e40`)로 **main 에 병합 완료**. 격리 검증만 되어 있어 main 기준 재검증 필요 | #371(완료) |
| 3 | #368 | IMPLEMENTED_NOT_VERIFIED | 동일 (#371 조기 중복 제거) | #371(완료) |
| 4 | #367 | PARTIALLY_COMPLETED / BLOCKED | 공급량 측정 probe 는 `#376` 으로 main 병합. 실제 1,000건 달성은 LIVE 차단(provider permission)으로 불가 | provider permission |
| 5 | #337 | PARTIALLY_COMPLETED | 동기화 구현·1건 실제 insert 검증 완료(`#338`). 스케줄러는 Windows 이관 중(cron 중지) | #372, 이관 완료 |
| 6 | #370 | NOT_STARTED | 코멘트 2건 모두 "설계 입력", 구현 없음 → **신규 개발 필요** | #369 |
| 7 | #365 | PARENT | 하위 #366~#370 종료 후 판정 | 위 전부 |

### STEP 03 — Staging·인증 (7건)

| 순서 | Issue | 분류(초기) | 근거 |
|---|---|---|---|
| 1 | #270 | IMPLEMENTED_NOT_VERIFIED | `#271` 로 main 병합. 구 Staging 재검증은 FAIL/BLOCKED 기록. 현 배포(`slatech.co.kr/career/`)로 재검증 가능 |
| 2 | #265 | PARTIALLY_COMPLETED | 설계 3회 검토, PARTIAL 유지 |
| 3 | #266 | BLOCKED | 구 Staging(ngrok) 도달 불가 + Client Secret·Allowlist 미설정 |
| 4 | #267 | BLOCKED | 로컬 가짜 IdP 10/10 PASS, 실제 Google E2E NOT_RUN |
| 5 | #328 | PARTIALLY_COMPLETED | Backend `#330`·Frontend `#332`·배포구성 `#333` 모두 main 병합 완료, 플래그 OFF. 실제 Google 자격증명 미설정 |
| 6 | #263 | PARENT | 하위 4건 종료 후 |
| 7 | #269 | PARENT | 하위 52건 종료 후 |

구 Staging(ngrok/내부망) 전제의 이슈는 플랫폼이 GCP 로 이전되어 **SUPERSEDED 가능성**이 있으나,
폐기 판단은 PM 정책 결정 사항이므로 근거를 수집한 뒤 승인 요청 대상으로 둡니다.

### STEP 04 — GCP 운영·통합 (4건)

| 순서 | Issue | 분류(초기) | 근거 |
|---|---|---|---|
| 1 | #342 | IMPLEMENTED_NOT_VERIFIED | PR #343 CI SUCCESS 5, 미병합 |
| 2 | #344 | BLOCKED | 운영 Cloud SQL 변경 = PM 승인 필요. PG18 CI 리허설은 PR #345 |
| 3 | #340 | NOT_STARTED | 코멘트 0건 |
| 4 | #341 | PARTIALLY_COMPLETED | 2026-11-14 읽기전용 PARTIAL. P2 = migration 0002·0003 미적용(#344 종속) |

`#344` 는 `#295`(시장 추세 차트)·`#341` P2 와 **동일 근본 원인**: 운영·Staging 양쪽 DB 에 migration 0003 미적용 → `/api/v1/market-trends` 503.

### STEP 05 — Phase1 E2E (51건)

| Issue 범위 | 건수 | 분류(초기) | 근거 |
|---|---|---|---|
| #277 | 1 | PARTIALLY_COMPLETED | E2E-006 FAIL 기록 + 수정 PR #334(LOCAL_PASS, 미병합) |
| #278 ~ #327 | 50 | NOT_STARTED (`NOT_RUN`) | **코멘트 0건**. 본문 증거란 전체가 `NOT_RUN` |

검증 순서는 지시서의 7구간 순서를 따릅니다.

| 구간 | 이슈 | 주요 선행 의존 |
|---|---|---|
| 1 환경·배포·오류 | #277 | PR #334 병합 |
| 2 회원·인증 | #278~#285 | #363(consent-policies 500 수정), #285 는 #351(0006) |
| 3 일반 사용자 | #286~#298 | #292←#346, #295←migration 0003, #297←#348(0004), #298←#348(0005) |
| 4 관리자·크롤러 | #299~#306 | #300·#301←#359(0010), #303←#347 |
| 5 기업·공개 | #307~#313 | #307·#308←#355(0008), #309←#357(0009), #310←#352(0007), #311←#351(0006) |
| 6 DB·보안·운영 | #314~#323 | #314·#320←migration 0004~0010 병합 |
| 7 최종 통합 | #324~#327 | 위 전부 |

### 검증 환경 정책 (각 이슈 판정 기준)

이슈 본문은 "Mock 성공/CI 성공만으로 실제 Staging PASS 금지"를 요구합니다. 본 작업에서는 다음 3계층으로 구분해 기록하고,
**계층을 혼동해 상위 판정으로 올리지 않습니다.**

| 계층 | 표기 | 의미 |
|---|---|---|
| L1 | `CI_PASS` / `LOCAL_UNIT` | 단위·통합 테스트 (실제 E2E 아님) |
| L2 | `LOCAL_FULL_STACK` | 로컬 실제 backend + 실제 PostgreSQL 18 + 실제 브라우저. Mock 아님. 단, 배포 환경 아님 |
| L3 | `DEPLOYED_READ_ONLY` / `DEPLOYED_E2E` | `slatech.co.kr/career/` 실제 배포 환경. **앱 코드가 main 과 동일함이 확인된 환경** |

- 공개·읽기 경로: L3 로 검증 가능 → `DEPLOYED_READ_ONLY`.
- 쓰기 경로(계정 생성, 관리자 쓰기, DB 변경): 운영 DB 쓰기는 PM 승인 사항 → 기본적으로 L2 에서 검증하고, L3 쓰기 검증은 `NOT_VERIFIED(운영 DB 쓰기 승인 필요)` 로 기록.
- 구 Staging(ngrok/내부망) 전제 항목: `BLOCKED(ENV_UNREACHABLE)`.

## 4. PM 승인이 필요한 항목 (사전 식별)

| 항목 | 관련 이슈 | 이유 |
|---|---|---|
| 운영 Cloud SQL migration 0002~0010 적용 | #344 #341 #295 #314 #320 | 운영 DB 변경 |
| 운영 Cloud SQL `career_app` 비밀번호 교체 | #344 | 운영 자격증명 변경 |
| 운영 DB 쓰기를 포함하는 E2E (계정 생성 등) | #278~#285 #296~#313 | 운영 데이터 변경 |
| GCP 운영 재배포 (main → 배포 SHA 갱신) | #321 #327 | 운영 배포 |
| JobKorea provider permission 확보 | #367 #365 #305 #306 | 외부 서비스 승인 |
| Google OAuth Client ID/Secret·Allowlist 운영 설정 | #263 #265 #266 #267 #328 #340 | 외부 서비스 권한 변경 |
| 신규 기능 플래그 운영 활성화 | #292 #297 #298 #300 #301 #303 #307~#311 | 운영 설정 변경 |
| 구 Staging 전제 이슈의 폐기(SUPERSEDED) 확정 | #263 #265 #266 #267 | 정책 결정 |

## 5. 작업 순서 확정

1. STEP 02 크롤러 (#366 → #369 → #368 → #367 → #337 → #370 → #365)
2. 기능 PR 스택 병합 (#348 → #351 → #352 → #354 → #355 → #357 → #359 → #346/#347 → #362), 부수 PR(#334 #331 #363 #335 #343 #345) 병합
3. STEP 03 Staging·인증 (#270 → #265 → #266 → #267 → #328 → #263)
4. STEP 04 GCP (#342 → #341 → #340 → #344)
5. STEP 05 Phase1 E2E 51건 (구간 1→7)
6. STEP 06 최종 통합 (#324 → #325 → #326 → #327), #269 종료 판정
7. STEP 07 최종 보고서
