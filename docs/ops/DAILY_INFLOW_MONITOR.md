# 일일 유입량 모니터 (#370)

LIVE → Staging → GCP 의 하루치 유입량을 **읽기 전용**으로 집계해 업무 목표 관점의 이상을 이름 붙여 보고합니다.

- 구현: `crawler/jobs/daily_inflow.py`
- 단위 테스트: `crawler/tests/test_daily_inflow.py`
- 통합 테스트(격리 PostgreSQL): `crawler/tests/local_daily_inflow_pg.py`

## 1. 왜 필요한가

P0 사고의 형태는 **"동기화 SUCCEEDED, Slack 전송됨, 신규 0건, 3일 연속"** 이었습니다.
개별 실행은 모두 성공이었으므로 아무 경보도 울리지 않았습니다.
이 모니터는 개별 실행이 아니라 **하루의 업무 결과**를 보고, 모든 단계가 성공했어도 결과가 잘못된 날에 이름 붙은 플래그를 올립니다.

## 2. 실행

```bash
# 어제(KST) 하루 집계. 아무것도 전송하지 않고 JSON 을 출력합니다.
python -m crawler.jobs.daily_inflow

# 특정 날짜, 야간(21:00~08:00) 창, 호스트 디스크 여유 포함
python -m crawler.jobs.daily_inflow --day 2026-11-16 --night --disk-path /

# Slack 전송 (두 조건이 모두 필요)
CRAWLER_INFLOW_NOTIFY=1 python -m crawler.jobs.daily_inflow --notify
```

필요 환경변수는 기존 `gcp_sync` 와 동일합니다 (`GCP_SYNC_SOURCE`, `CRAWLER_LOCAL_DATABASE_URL` 또는
Staging 설정, Cloud SQL 타깃 설정). 모니터는 **자체 환경변수를 새로 요구하지 않습니다.**

### 종료 코드

| 코드 | 의미 |
|---|---|
| 0 | 플래그 없음 (`status=OK`) |
| 1 | 플래그 1개 이상 (`status=ATTENTION`) |
| 2 | 집계 실패 (`error_code` 출력) |

스케줄러가 JSON 을 파싱하지 않고도 판정을 쓸 수 있도록 종료 코드에 하루 판정을 담았습니다.

## 3. 집계 항목

### 소스(LIVE → Staging), 키워드별 + 합계

| 항목 | 의미 |
|---|---|
| `live_jobs` / `live_jobs_finished` | 창 안에서 시작된 야간 작업 수 / 그중 SUCCEEDED·PARTIAL |
| `http_requests` | 실제 HTTP 요청 수 |
| `candidate_offered` (`list_seen`) | 검색 결과가 제시한 정규 상세 링크 수 (중복 제거 전) |
| `candidate_unique` (`list_unique`) | 그중 고유 외부 ID 수 |
| `detail_requested` (`detail_fetched`) | 실제로 보낸 상세 요청 수 |
| `detail_skipped_duplicate` | 같은 밤 다른 키워드가 이미 가져가서 **요청 전에** 건너뛴 수 (#368) |
| `source_new_inserted` / `source_updated` | Staging 신규 INSERT / 변경 UPDATE |
| `unchanged` / `duplicate` / `invalid` | 변화 없음 / 중복 / 정규화 실패 |
| `same_page_repeat_rate` | `(offered - unique) / offered` — 같은 페이지 내 반복률 |
| `detail_calls_saved` / `_rate` | 조기 중복 제거로 절감한 상세 호출 수와 비율 |

키워드별로 **측정되지 않은 값은 `null`** 입니다 (목록 단계 전에 차단된 작업). 합계에서는 0 으로 더합니다.
`null` 을 측정된 0 으로 읽지 않기 위한 구분입니다.

### 타깃(Staging → GCP)

`career.ingestion_runs` 의 실행 행에서 읽습니다: `runs`, `succeeded`, `failed`, `running`,
`fetched`, `inserted`, `updated`, `unchanged`, `skipped`, `failed_items`,
`skipped_by_reason`(사유 → source_code → 건수), `error_codes`,
`source_changed_since_last_sync`, `accounting_ok`.

`accounting_ok` 는 저장된 실행 행에 대해
`fetched = inserted + updated + duplicate + skipped + failed` 를 **다시** 확인합니다 (#369).

### 목표 대비 (#367)

| 항목 | 의미 |
|---|---|
| `target_per_day` | 1,000 (유효 고유 신규 INSERT) |
| `staging_new` / `gcp_new` | Staging 신규와 GCP 신규를 **분리** 기록 |
| `achieved` | `gcp_new >= 1000` 일 때만 true |
| `shortfall` / `attainment_rate` | 미달량 / 달성률 |
| `cumulative_gcp_new` | 호출자가 주는 누적값 (옵션) |
| `duplicate_rate` | 중복률 |
| `detail_calls_saved` | 상세 호출 절감량 |

**미달은 미달로만 기록합니다.** 이 모니터는 미달을 성공으로 바꾸어 적지 않습니다.

## 4. 플래그

| 플래그 | 조건 | 대응 |
|---|---|---|
| `NO_LIVE_RUN` | 창 안에 야간 작업 0건 | 승인·플래그·스케줄러 확인 |
| `ZERO_NEW_STAGING` | 작업은 돌았으나 신규 0건 | 키워드 소진/중복 과다 확인 |
| `SCHEDULE_NOT_RUN` | 동기화 실행 0건 | cron/Task 확인 |
| `SCHEDULE_PARTIAL` | 기대 실행 수 미달 | 동일 |
| `ZERO_NEW_GCP_WHILE_SOURCE_CHANGED` | 소스는 변했는데 GCP 신규 0건 | **P0 와 같은 형태.** 동기화 필터·source 선택 확인 |
| `SYNC_FETCHED_DROP` | 직전 이력 최대치의 절반 미만 | 소스 조회 범위·삭제 확인 |
| `ZERO_INSERT_DAYS_<n>` | 신규 0건이 3일 이상 연속 | 수집 중단 여부 확인 |
| `SYNC_RUN_FAILED` | 실패 실행 또는 `error_code` 존재 | 해당 `error_code` 확인 |
| `COUNT_MISMATCH_IN_STORED_RUN` | 저장된 실행의 집계가 맞지 않음 | #369 가드 확인 |
| `HOST_DISK_LOW` | 여유 10% 미만 | 이미지·빌드 캐시·journald 정리 |

디스크 값을 주지 않으면(`--disk-path` 미지정) `HOST_DISK_LOW` 는 올라가지 않습니다.
**알 수 없는 값을 정상으로도, 이상으로도 단정하지 않습니다.**

## 5. 안전 규칙

- 두 연결 모두 `read_only = True`. DML·DDL 을 실행하지 않습니다 (`local_daily_inflow_pg.test_09` 가 쓰기 0건을 확인).
- 자체 외부 요청이 없습니다. Slack 은 **웹훅이 이미 설정되어 있고** `CRAWLER_INFLOW_NOTIFY=1` 일 때만 전송합니다. 기본값은 전송 없음.
- 개인정보를 읽지 않습니다. 건수·외부 공고 ID·사유 코드만 다룹니다.
- 새 외부 수신지를 만들지 않습니다 (기존 Slack 웹훅만 사용).

## 6. 주기적 점검 계획

| 주기 | 작업 | 산출물 |
|---|---|---|
| 매일 09:00 KST | `--day <어제> --disk-path /` 실행 | JSON 보고 + 종료 코드 |
| 플래그 발생 시 | 플래그별 대응표(4절) 수행 | 원인 기록 |
| 주 1회 | 7일 누적 달성률·중복률·절감량 비교 | #367 확장 계획 갱신 |
| 월 1회 | `#342` 회귀 (수집 Draft 공개 노출 0건) 재확인 | `test_10` 결과 |

스케줄 등록, Slack 전송 활성화, Cloud SQL 변경, 운영 배포는 **별도 PM 승인** 대상입니다.
이 PR 은 코드와 테스트만 추가하며 어떤 스케줄도 켜지 않습니다.

## 7. 검증 결과

| 항목 | 결과 |
|---|---|
| 단위 테스트 | `crawler.tests.test_daily_inflow` 22 OK |
| 통합 테스트 (실제 PostgreSQL 18.6, migration 0001–0003 + 운영 grants + 야간 테이블) | `crawler.tests.local_daily_inflow_pg` 10 OK |
| 쓰기 0건 | `test_09` — 집계 전후 4개 테이블 카운트 동일 |
| P0 형태 감지 | `test_06` — 동기화 SUCCEEDED·신규 0·소스 변경 → `ZERO_NEW_GCP_WHILE_SOURCE_CHANGED` |
| 재실행 멱등 | `test_03` — 2회차 inserted 0 / duplicate 3, 행 수 불변 |
| #342 회귀 | `test_10` — 동기화된 공고는 전부 `draft`, `published` 0건 |
