"""#370 daily inflow monitor against real PostgreSQL (opt-in, throwaway server only).

CRAWLER_GCP_SYNC_PG_TEST=1 and CRAWLER_GCP_SYNC_ADMIN_DSN=<superuser DSN of a disposable server>
(the same opt-in as local_gcp_sync_pg). Creates its own database holding BOTH sides — the real
`career` schema (database/migrations 0001-0003 plus the production grants) and the real crawler
`crawler_training` schema with the night-job tables — then drops it.

The monitor reads both sides, so the test drives a real GCP sync and real night-job rows and
checks that the daily report reproduces what the database actually holds. READ ONLY on both
connections, exactly as the CLI opens them.
"""
import json
import os
import unittest
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from crawler.jobs import daily_inflow as di
from crawler.jobs import gcp_sync as g

ROOT = Path(__file__).resolve().parents[2]
ENABLED = os.environ.get('CRAWLER_GCP_SYNC_PG_TEST') == '1'
ADMIN_DSN = os.environ.get('CRAWLER_GCP_SYNC_ADMIN_DSN', '')
SYNC_PASSWORD = 'local-test-only'
DAY = date(2026, 11, 16)
NOON_KST = datetime(2026, 11, 16, 12, 0, tzinfo=g.KST)
SEEN = datetime(2026, 11, 16, 2, 4, tzinfo=timezone.utc)


def posting(n, **over):
    body = {'source_code': 'jobkorea', 'external_posting_id': str(n),
            'source_url': f'https://www.jobkorea.co.kr/Recruit/GI_Read/{n}', 'title': f'데이터 엔지니어 {n}',
            'company_name': f'회사{n % 3}', 'location_text': '서울', 'employment_type': 'full_time',
            'published_on': None, 'expires_on': '2027-01-31', 'status': 'published'}
    body.update(over)
    return body


@unittest.skipUnless(ENABLED and ADMIN_DSN, 'set CRAWLER_GCP_SYNC_PG_TEST=1 and CRAWLER_GCP_SYNC_ADMIN_DSN')
class DailyInflowPostgresTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import psycopg
        cls.psycopg = psycopg
        cls.db = f'daily_inflow_test_{uuid.uuid4().hex[:8]}'
        try:
            cls._build()
        except Exception:
            cls.tearDownClass()
            raise

    @classmethod
    def _build(cls):
        psycopg = cls.psycopg
        from psycopg.conninfo import conninfo_to_dict, make_conninfo
        with psycopg.connect(ADMIN_DSN, autocommit=True) as admin:
            admin.execute(f'CREATE DATABASE {cls.db}')
            if not admin.execute("SELECT 1 FROM pg_roles WHERE rolname = 'career_sync'").fetchone():
                admin.execute(f"CREATE ROLE career_sync LOGIN PASSWORD '{SYNC_PASSWORD}'")
        base = conninfo_to_dict(ADMIN_DSN)
        cls.owner_dsn = make_conninfo(**dict(base, dbname=cls.db))
        cls.sync_dsn = make_conninfo(**dict(base, dbname=cls.db, user='career_sync', password=SYNC_PASSWORD))
        with psycopg.connect(cls.owner_dsn, autocommit=True) as owner:
            owner.execute('CREATE SCHEMA career')
            for name in ('0001_initial_schema.sql', '0002_deletion_request_unscheduled.sql',
                         '0003_market_metric_skill_dimension.sql'):
                owner.execute((ROOT / 'database/migrations' / name).read_text(encoding='utf-8'))
            owner.execute((ROOT / 'poc/staging/automation/gcp-sync/target_grants.sql').read_text(encoding='utf-8'))
            owner.execute((ROOT / 'crawler/storage/local_training_schema.sql').read_text(encoding='utf-8'))
            # The run-status tables gcp_sync.read_source checks before reading.
            owner.execute("CREATE TABLE crawler_training.runs (status text NOT NULL);"
                          "CREATE TABLE crawler_training.keyword_jobs (status text NOT NULL)")
            # The night-job tables the monitor reads, with the real 0012 + 0014 column set.
            owner.execute("""
                CREATE TABLE crawler_training.search_keywords (
                  keyword_id bigserial PRIMARY KEY, keyword text NOT NULL UNIQUE);
                CREATE TABLE crawler_training.night_job_results (
                  job_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
                  keyword_id bigint NOT NULL REFERENCES crawler_training.search_keywords(keyword_id),
                  night_date date NOT NULL, attempt smallint NOT NULL, mode text NOT NULL,
                  outcome text NOT NULL, http_requests integer, fetched integer, inserted integer,
                  updated integer, unchanged integer, duplicates integer, failed integer,
                  error_code text, started_at timestamptz NOT NULL DEFAULT now(), ended_at timestamptz,
                  list_seen integer, list_unique integer, detail_skipped_duplicate integer,
                  detail_fetched integer)""")
            owner.execute("INSERT INTO career.data_sources (code, name, license_ref, retention_days)"
                          " VALUES ('jobkorea_live', 'JobKorea live', 'test approval', 30)")
            for n in range(1, 4):
                owner.execute('INSERT INTO crawler_training.postings (source_code, external_posting_id, payload, updated_at)'
                              ' VALUES (%s, %s, %s, %s)',
                              ('jobkorea_live', str(n), psycopg.types.json.Jsonb(posting(n)), SEEN))
            # Rows of other sources, so the report shows a real SOURCE_NOT_SELECTED tally.
            owner.execute('INSERT INTO crawler_training.postings (source_code, external_posting_id, payload, updated_at)'
                          " VALUES ('jobkorea_imported', '880', %s, %s), ('jobkorea', 'SYNTH-1', %s, %s)",
                          (psycopg.types.json.Jsonb(posting(880)), SEEN,
                           psycopg.types.json.Jsonb(posting(1, external_posting_id='SYNTH-1')), SEEN))

    @classmethod
    def tearDownClass(cls):
        with cls.psycopg.connect(ADMIN_DSN, autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS {cls.db} WITH (FORCE)')

    # -- helpers
    def owner(self, sql, params=()):
        with self.psycopg.connect(self.owner_dsn, autocommit=True) as owner:
            cursor = owner.execute(sql, params)
            return cursor.fetchall() if cursor.description else None

    def night_job(self, keyword, **values):
        self.owner('INSERT INTO crawler_training.search_keywords (keyword) VALUES (%s)'
                   ' ON CONFLICT DO NOTHING', (keyword,))
        columns = dict(night_date=DAY, attempt=1, mode='live', outcome='SUCCEEDED',
                       started_at=datetime.combine(DAY, datetime.min.time(), g.KST) + timedelta(hours=1))
        columns.update(values)
        names = ', '.join(columns)
        marks = ', '.join(['%s'] * len(columns))
        self.owner(f'INSERT INTO crawler_training.night_job_results (keyword_id, {names})'
                   f' SELECT keyword_id, {marks} FROM crawler_training.search_keywords WHERE keyword = %s',
                   tuple(columns.values()) + (keyword,))

    def sync(self, mode='run', now=NOON_KST, at_hour=2):
        """Run a real sync, then place its run row at a fixed hour of DAY.

        ``ingestion_runs.started_at`` defaults to the database clock, so without this the row
        would land on the day the test happens to run and fall outside the window under test.
        Only the timestamp is moved; every count stays exactly as the sync wrote it.
        """
        source = self.psycopg.connect(self.owner_dsn)
        source.read_only = True
        target = self.psycopg.connect(self.sync_dsn)
        try:
            result = g.run_sync(source, target, mode=mode, publish=False, now=now)
        finally:
            source.close()
            target.close()
        if result.get('run_id'):
            self.owner('UPDATE career.ingestion_runs SET started_at = %s WHERE ingestion_run_id = %s',
                       (datetime.combine(DAY, datetime.min.time(), g.KST) + timedelta(hours=at_hour),
                        result['run_id']))
        return result

    def collect(self, **kwargs):
        source = self.psycopg.connect(self.owner_dsn)
        source.read_only = True
        target = self.psycopg.connect(self.owner_dsn)
        target.read_only = True
        try:
            return di.collect(DAY, {}, source_connection=source, target_connection=target, **kwargs)
        finally:
            source.close()
            target.close()

    # -- tests
    def test_01_a_day_with_no_live_run_and_no_sync_is_attention(self):
        report = self.collect()
        self.assertEqual(report['status'], 'ATTENTION')
        self.assertIn('NO_LIVE_RUN', report['flags'])
        self.assertIn('SCHEDULE_NOT_RUN', report['flags'])
        self.assertEqual(report['source']['table_rows'], 3)
        self.assertEqual(report['goal']['shortfall'], di.DAILY_TARGET)

    def test_02_real_sync_counts_are_read_back_from_the_run_row(self):
        result = self.sync()
        self.assertEqual(result['status'], 'SUCCEEDED')
        self.assertEqual((result['inserted'], result['skipped']), (3, 2))
        report = self.collect()
        target = report['target']
        self.assertEqual((target['runs'], target['succeeded'], target['fetched'],
                          target['inserted'], target['skipped']), (1, 1, 5, 3, 2))
        self.assertEqual(target['skipped_by_reason'],
                         {'SOURCE_NOT_SELECTED': {'jobkorea': 1, 'jobkorea_imported': 1}})
        self.assertTrue(target['accounting_ok'])
        self.assertNotIn('SCHEDULE_NOT_RUN', report['flags'])

    def test_03_a_rerun_is_idempotent_and_shows_as_unchanged_not_new(self):
        before = self.owner('SELECT count(*) FROM career.job_postings')[0][0]
        result = self.sync(now=NOON_KST + timedelta(hours=1), at_hour=3)
        self.assertEqual((result['inserted'], result['duplicate']), (0, 3))
        self.assertEqual(self.owner('SELECT count(*) FROM career.job_postings')[0][0], before)
        report = self.collect()
        self.assertEqual(report['target']['runs'], 2)
        self.assertEqual(report['target']['inserted'], 3)  # the first run only
        self.assertEqual(report['target']['unchanged'], 3)

    def test_04_per_keyword_live_metrics_including_the_dedupe_saving(self):
        self.night_job('AX', http_requests=7, fetched=5, inserted=2, updated=1, unchanged=1,
                       duplicates=1, failed=0, list_seen=6, list_unique=5,
                       detail_skipped_duplicate=1, detail_fetched=4)
        self.night_job('데이터 분석', http_requests=7, fetched=5, inserted=1, updated=0, unchanged=4,
                       duplicates=0, failed=0, list_seen=5, list_unique=5,
                       detail_skipped_duplicate=0, detail_fetched=5)
        report = self.collect()
        source = report['source']
        self.assertEqual(source['live_jobs'], 2)
        self.assertEqual(source['source_new_inserted'], 3)
        self.assertEqual(source['candidate_offered'], 11)
        self.assertEqual(source['candidate_unique'], 10)
        self.assertEqual(source['detail_requested'], 9)
        self.assertEqual(source['detail_calls_saved'], 1)
        self.assertEqual({k['keyword'] for k in source['keywords']}, {'AX', '데이터 분석'})
        self.assertNotIn('NO_LIVE_RUN', report['flags'])
        self.assertNotIn('ZERO_NEW_STAGING', report['flags'])

    def test_05_a_job_blocked_before_the_list_page_reads_as_unknown_not_zero(self):
        self.night_job('빅데이터', attempt=2, outcome='FAILED', error_code='RATE_LIMITED',
                       http_requests=1, fetched=0, inserted=0, updated=0, unchanged=0,
                       duplicates=0, failed=0)
        report = self.collect()
        blocked = next(k for k in report['source']['keywords'] if k['keyword'] == '빅데이터')
        self.assertEqual(blocked['outcome'], 'FAILED')
        self.assertIsNone(blocked['list_seen'])
        self.assertIsNone(blocked['detail_requested'])
        # Totals still add up over the measured jobs.
        self.assertEqual(report['source']['detail_requested'], 9)

    def test_06_the_p0_shape_zero_new_while_the_source_changed(self):
        """Sync SUCCEEDED, every step fine, nothing new, and the source had changed."""
        self.owner("UPDATE crawler_training.postings SET updated_at = now()"
                   " WHERE source_code = 'jobkorea_live' AND external_posting_id = '1'")
        result = self.sync(now=NOON_KST + timedelta(hours=2), at_hour=4)
        self.assertEqual(result['status'], 'SUCCEEDED')
        self.assertEqual(result['inserted'], 0)
        self.assertGreater(result['source_changed_since_last_sync'], 0)
        runs = self.owner("SELECT error_summary FROM career.ingestion_runs ORDER BY started_at DESC LIMIT 1")
        self.assertGreater(json.loads(runs[0][0])['source_changed_since_last_sync'], 0)
        # Isolate the last run so the day total is not masked by the earlier inserting run.
        self.owner("DELETE FROM career.ingestion_runs WHERE ingestion_run_id IN"
                   " (SELECT ingestion_run_id FROM career.ingestion_runs ORDER BY started_at LIMIT 2)")
        report = self.collect()
        self.assertEqual(report['target']['inserted'], 0)
        self.assertIn('ZERO_NEW_GCP_WHILE_SOURCE_CHANGED', report['flags'])
        self.assertEqual(report['status'], 'ATTENTION')

    def test_07_a_consecutive_zero_insert_streak_is_named(self):
        history = [{'target_inserted': 0, 'target_fetched': 5}, {'target_inserted': 0, 'target_fetched': 5}]
        report = self.collect(history=history)
        self.assertIn('ZERO_INSERT_DAYS_3', report['flags'])

    def test_08_a_low_disk_reading_is_reported_next_to_the_counts(self):
        report = self.collect(disk_free_percent=2.5)
        self.assertEqual(report['disk_free_percent'], 2.5)
        self.assertIn('HOST_DISK_LOW', report['flags'])
        self.assertIn('Host disk free 2.5%', di.format_slack(report))

    def test_09_the_monitor_never_writes(self):
        """#370 safety: the report must be derivable with a read-only connection only."""
        fingerprint = self.owner(
            "SELECT (SELECT count(*) FROM career.job_postings), (SELECT count(*) FROM career.ingestion_runs),"
            " (SELECT count(*) FROM crawler_training.postings),"
            " (SELECT count(*) FROM crawler_training.night_job_results)")
        source = self.psycopg.connect(self.owner_dsn)
        target = self.psycopg.connect(self.owner_dsn)
        source.read_only = target.read_only = True
        try:
            di.collect(DAY, {}, source_connection=source, target_connection=target)
        finally:
            source.close()
            target.close()
        self.assertEqual(self.owner(
            "SELECT (SELECT count(*) FROM career.job_postings), (SELECT count(*) FROM career.ingestion_runs),"
            " (SELECT count(*) FROM crawler_training.postings),"
            " (SELECT count(*) FROM crawler_training.night_job_results)"), fingerprint)

    def test_10_collected_drafts_stay_out_of_the_public_catalogue(self):
        """#342 regression the monitor is asked to keep checking: synced rows are drafts and the
        public read path must not serve them."""
        statuses = self.owner("SELECT DISTINCT p.status FROM career.job_postings p"
                              " JOIN career.job_posting_external_refs r USING (job_posting_id)")
        self.assertEqual([s[0] for s in statuses], ['draft'])
        public = self.owner("SELECT count(*) FROM career.job_postings WHERE status = 'published'")
        self.assertEqual(public[0][0], 0)


if __name__ == '__main__':
    unittest.main()
