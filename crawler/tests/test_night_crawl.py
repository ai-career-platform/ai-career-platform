"""CRAWLER_NIGHT_01 pure policy: KST window, keyword pacing, retries, live gate, wiring, Slack text."""
from crawler.tests.provider_fixture import provider as _provider
import json
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch
from zoneinfo import ZoneInfo

from crawler.jobs import night_crawl as nc
from crawler.jobs.dispatcher import night_step
from crawler.notifications.slack import format_night_job, format_night_summary, notify_night
from crawler.policy.source_approval_gate import SourceApproval

KST = ZoneInfo('Asia/Seoul')
KW = [(11, 'AX'), (12, '데이터 분석'), (13, '빅데이터'), (14, 'AI 엔지니어'), (15, '머신러닝'), (16, '딥러닝')]


def at(day, hh, mm=0):
    return datetime(2026, 11, day, hh, mm, tzinfo=KST)


def row(kid, attempt, outcome, code=None, ended=None):
    return dict(keyword_id=kid, attempt=attempt, outcome=outcome, error_code=code, ended_at=ended)


class WindowTests(unittest.TestCase):
    def test_boundaries_and_midnight(self):
        self.assertIsNone(nc.night_position(at(13, 20, 59)))
        self.assertEqual(nc.night_position(at(13, 21)), (date(2026, 11, 13), 0))
        self.assertEqual(nc.night_position(at(13, 23, 59)), (date(2026, 11, 13), 179))
        self.assertEqual(nc.night_position(at(14, 0, 0)), (date(2026, 11, 13), 180))
        self.assertEqual(nc.night_position(at(14, 7, 59)), (date(2026, 11, 13), 659))
        self.assertIsNone(nc.night_position(at(14, 8, 0)))
        with self.assertRaises(ValueError):
            nc.night_position(datetime(2026, 11, 13, 21))

    def test_jobs_may_start_until_0800_with_per_request_window_guard(self):
        self.assertEqual(nc.plan_next(at(14, 7, 45), KW, [])[1], 'DUE')
        self.assertEqual(nc.plan_next(at(14, 7, 59), KW, [])[1], 'DUE')
        self.assertEqual(nc.plan_next(at(14, 8, 0), KW, []), (None, 'OUTSIDE_WINDOW'))
        self.assertEqual(nc.plan_next(at(13, 12, 0), KW, []), (None, 'OUTSIDE_WINDOW'))


class PlanTests(unittest.TestCase):
    def test_one_keyword_per_hour_in_order(self):
        choice, _ = nc.plan_next(at(13, 21, 5), KW, [])
        self.assertEqual((choice.keyword_id, choice.attempt), (11, 1))
        done = [row(11, 1, 'SUCCEEDED')]
        self.assertEqual(nc.plan_next(at(13, 21, 30), KW, done), (None, 'NOTHING_DUE'))
        self.assertEqual(nc.plan_next(at(13, 22, 0), KW, done)[0].keyword_id, 12)
        everything = [row(k, 1, 'SUCCEEDED') for k, _ in KW]
        self.assertEqual(nc.plan_next(at(14, 3, 0), KW, everything), (None, 'NOTHING_DUE'))

    def test_late_keyword_catches_up_in_order(self):
        # Timer was down until 01:10 -> AX first, then 데이터 분석 on the next poll.
        self.assertEqual(nc.plan_next(at(14, 1, 10), KW, [])[0].keyword_id, 11)
        self.assertEqual(nc.plan_next(at(14, 1, 15), KW, [row(11, 1, 'PARTIAL')])[0].keyword_id, 12)

    def test_running_blocks_and_stop_code_halts(self):
        self.assertEqual(nc.plan_next(at(13, 22), KW, [row(11, 1, 'RUNNING')]), (None, 'JOB_RUNNING'))
        halted = [row(11, 1, 'FAILED', 'RATE_LIMITED', at(13, 21, 1))]
        self.assertEqual(nc.plan_next(at(14, 2), KW, halted), (None, 'NIGHT_HALTED'))

    def test_bounded_retry_with_backoff(self):
        failed = [row(11, 1, 'FAILED', 'TEMPORARY_IO', at(13, 21, 0))]
        self.assertEqual(nc.plan_next(at(13, 21, 0, ) + timedelta(seconds=30), KW, failed), (None, 'NOTHING_DUE'))
        retry = nc.plan_next(at(13, 21, 5), KW, failed)[0]
        self.assertEqual((retry.keyword_id, retry.attempt), (11, 2))
        exhausted = [row(11, a, 'FAILED', 'TEMPORARY_IO', at(13, 21, a)) for a in (1, 2, 3)]
        self.assertEqual(nc.plan_next(at(13, 21, 30), KW, exhausted), (None, 'NOTHING_DUE'))
        crashed = [row(11, 1, 'FAILED', 'WORKER_CRASH', at(13, 21, 0))]
        self.assertEqual(nc.plan_next(at(13, 21, 30), KW, crashed), (None, 'NOTHING_DUE'))


def approval(**extra):
    values = dict(source_code='jobkorea', approval_status='APPROVED', enabled=True, approved_by='pm',
                  evidence_ref='ref', valid_from_utc=datetime(2026, 1, 1, tzinfo=timezone.utc),
                  review_due_utc=datetime(2027, 1, 1, tzinfo=timezone.utc), collection_method='WEB',
                  allowed_urls=('https://www.jobkorea.co.kr/Recruit/GI_Read/1',),
                  allowed_purposes=(nc.PURPOSE,), max_requests=10, retention_days=30, stop_on_block=True,
                  provider_permission=_provider())
    values.update(extra)
    return SourceApproval(**values)


class GateTests(unittest.TestCase):
    def test_fail_closed_layers(self):
        now = at(13, 21)
        self.assertEqual(nc.live_gate(environ={}, keyword='AX', now=now), ('PM_ACTIVATION_REQUIRED', None))
        env = {'CRAWLER_LIVE_SCHEDULE_APPROVED': '1'}
        self.assertEqual(nc.live_gate(environ=env, keyword='AX', now=now), ('UNAPPROVED_SOURCE', None))
        env['CRAWLER_NIGHT_POLICY_FILE'] = '/nonexistent/policy.json'
        self.assertEqual(nc.live_gate(environ=env, keyword='AX', now=now), ('UNAPPROVED_SOURCE', None))

    def test_current_t61_scope_rejects_keyword_search_even_with_full_approval(self):
        env = {'CRAWLER_LIVE_SCHEDULE_APPROVED': '1', 'CRAWLER_NIGHT_POLICY_FILE': 'x'}
        self.assertEqual(nc.live_gate(environ=env, keyword='AX', now=at(13, 21),
                                      approval_loader=lambda p: approval()), ('OUT_OF_SCOPE', None))

    def test_listed_search_url_with_bounded_discovery_is_admitted(self):
        # CRAWLER_NIGHT_09: the gate now has a search URL type. Still needs every layer above.
        env = {'CRAWLER_LIVE_SCHEDULE_APPROVED': '1', 'CRAWLER_NIGHT_POLICY_FILE': 'x'}
        scoped = approval(allowed_urls=(nc.search_url('AX'),), max_discovered_details=nc.DETAIL_LIMIT)
        state, granted = nc.live_gate(environ=env, keyword='AX', now=at(13, 21), approval_loader=lambda p: scoped)
        self.assertEqual((state, granted), ('ALLOWED', scoped))
        # only the listed keyword
        self.assertEqual(nc.live_gate(environ=env, keyword='LLM', now=at(13, 21), approval_loader=lambda p: scoped),
                         ('OUT_OF_SCOPE', None))
        # HOLD, a too-small request budget, or no env activation stay closed
        hold = approval(allowed_urls=(nc.search_url('AX'),), max_discovered_details=5, approval_status='HOLD')
        self.assertEqual(nc.live_gate(environ=env, keyword='AX', now=at(13, 21), approval_loader=lambda p: hold),
                         ('NOT_APPROVED', None))
        small = approval(allowed_urls=(nc.search_url('AX'),), max_discovered_details=5, max_requests=6)
        self.assertEqual(nc.live_gate(environ=env, keyword='AX', now=at(13, 21), approval_loader=lambda p: small),
                         ('OUT_OF_SCOPE', None))
        self.assertEqual(nc.live_gate(environ={}, keyword='AX', now=at(13, 21), approval_loader=lambda p: scoped),
                         ('PM_ACTIVATION_REQUIRED', None))

    def test_every_night_keyword_search_url_is_canonical(self):
        from crawler.policy.source_approval_gate import _canonical_jobkorea_search
        for keyword in nc.NIGHT_KEYWORDS:
            self.assertTrue(_canonical_jobkorea_search(nc.search_url(keyword)), keyword)

    def test_search_url_is_the_existing_public_search_page(self):
        self.assertEqual(nc.search_url('데이터 분석'),
                         'https://www.jobkorea.co.kr/Search/?stext=%EB%8D%B0%EC%9D%B4%ED%84%B0%20%EB%B6%84%EC%84%9D&tabType=recruit')

    def test_policy_file_loader(self):
        import tempfile, os
        data = dict(source_code='jobkorea', approval_status='APPROVED', enabled=True, approved_by='pm',
                    evidence_ref='r', valid_from_utc='2026-01-01T00:00:00Z', review_due_utc='2027-01-01T00:00:00Z',
                    collection_method='WEB', allowed_urls=[], allowed_purposes=[nc.PURPOSE], max_requests=7,
                    retention_days=1, stop_on_block=True)
        with tempfile.NamedTemporaryFile('w', suffix='.json', delete=False, encoding='utf-8') as f:
            json.dump(data, f)
        self.addCleanup(os.unlink, f.name)
        self.assertEqual(nc.load_approval(f.name).max_requests, 7)
        self.assertIsNone(nc.load_approval(f.name + '.missing'))


class BoundedPagesTests(unittest.TestCase):
    def test_counts_requests_and_stops_at_deadline(self):
        counter = [0]
        pages = iter([('u1', '<html>'), ('u2', '<html>')])
        out = nc._bounded(pages, deadline=float('inf'), counter=counter)
        self.assertEqual([u for u, _ in out], ['u1', 'u2'])
        self.assertEqual(counter[0], 4)  # robots + list + 2 details
        with self.assertRaises(nc.FetchError):
            next(nc._bounded(iter([('u', 'h')]), deadline=0, counter=[0]))

    def test_first_pull_failure_is_counted_as_upper_bound(self):
        def pages():
            raise nc.FetchError('HTTP_429')
            yield
        counter = [0]
        with self.assertRaises(nc.FetchError):
            next(nc._bounded(pages(), deadline=float('inf'), counter=counter))
        self.assertEqual(counter[0], 3)  # robots + list + first detail: never under-count (F-08)


class WiringTests(unittest.TestCase):
    class Store:
        def __init__(self, free=True):
            self.free, self.calls, self.connection = free, [], object()

        def lock(self, key):
            self.calls.append(('lock', key)); return self.free

        def unlock(self, key):
            self.calls.append(('unlock', key))

    def test_disabled_by_default_without_lock_or_db(self):
        store = self.Store()
        self.assertEqual(night_step(store, environ={}), {'night': 'DISABLED'})
        self.assertEqual(store.calls, [])

    def test_runs_under_dispatcher_lock_and_swallows_errors(self):
        store = self.Store()
        with patch('crawler.jobs.night_crawl.run_night_step', side_effect=RuntimeError('boom')):
            self.assertEqual(night_step(store, environ={'CRAWLER_NIGHT_ENABLED': '1'})['night'], 'ERROR')
        self.assertEqual(store.calls, [('lock', 0), ('unlock', 0)])
        self.assertEqual(night_step(self.Store(free=False), environ={'CRAWLER_NIGHT_ENABLED': '1'}),
                         {'night': 'LOCKED'})


class SkipFetchedTonightTests(unittest.TestCase):
    """#368 early dedupe predicate: canonical IDs only, never over-skips."""
    BASE = 'https://www.jobkorea.co.kr/Recruit/GI_Read/'

    def test_skips_only_ids_fetched_tonight_and_records_them(self):
        skipped = []
        skip = nc.skip_fetched_tonight({'50350626'}, skipped)
        self.assertTrue(skip(self.BASE + '50350626'))
        self.assertFalse(skip(self.BASE + '50350627'))  # new posting is still requested
        self.assertEqual(skipped, [('jobkorea_live', '50350626')])

    def test_uses_the_stored_id_parser_not_string_splitting(self):
        skipped = []
        skip = nc.skip_fetched_tonight({'50350626', 'x'}, skipped)
        # Same posting on the bare host and with a different path case: the canonical parser agrees.
        self.assertTrue(skip('https://jobkorea.co.kr/Recruit/gi_read/50350626'))
        # Unparseable / non-canonical URLs are never skipped; the import path rejects them visibly.
        for url in (self.BASE + '50350626?Oem_Code=C1', self.BASE + '50350626/', 'https://example.com/x',
                    self.BASE + 'x', None):
            self.assertFalse(skip(url), url)
        self.assertEqual(skipped, [('jobkorea_live', '50350626')])

    def test_empty_seen_set_never_skips(self):
        skipped = []
        self.assertFalse(nc.skip_fetched_tonight(set(), skipped)(self.BASE + '1'))
        self.assertEqual(skipped, [])


class DedupeMetricsTests(unittest.TestCase):
    """#368 requirement 5: list_seen / list_unique / detail_skipped_duplicate / detail_fetched."""
    BASE = 'https://www.jobkorea.co.kr/Recruit/GI_Read/'
    ROBOTS = 'User-agent: *\nAllow: /\n'
    SEARCH = 'https://www.jobkorea.co.kr/Search/?stext=AX'

    def link(self, href):
        return f'<a href="{href}">p</a>'

    def test_list_metrics_separate_same_page_repetition_from_unique_ids(self):
        from crawler.adapters.jobkorea_html_offline import parse_jobkorea_list_html
        html = ''.join(self.link(h) for h in (
            self.BASE + '1', self.BASE + '1?Oem_Code=C1',       # same id, tracking query -> repeat
            '/Recruit/GI_Read/2',                               # relative, new id
            'https://example.com/Recruit/GI_Read/3',            # other origin: rejected outright
            '/about',                                           # not a posting link: not counted
        ))
        metrics = {}
        urls = parse_jobkorea_list_html(html, limit=10, metrics=metrics)
        self.assertEqual(urls, [self.BASE + '1', self.BASE + '2'])
        self.assertEqual(metrics, {'list_seen': 3, 'list_unique': 2})

    def test_a_failed_parse_leaves_no_counts_behind(self):
        from crawler.adapters.jobkorea_html_offline import HtmlPostingError, parse_jobkorea_list_html
        metrics = {'list_seen': 7}
        with self.assertRaises(HtmlPostingError):
            parse_jobkorea_list_html('   ', metrics=metrics)
        self.assertEqual(metrics, {'list_seen': 7})  # untouched, not reset to 0

    def _approval(self, approve=(), discover=2):
        return SourceApproval(
            source_code='jobkorea', approval_status='APPROVED', enabled=True, approved_by='test',
            evidence_ref='test-only', valid_from_utc=datetime(2020, 1, 1, tzinfo=timezone.utc),
            review_due_utc=datetime(9000, 1, 1, tzinfo=timezone.utc), collection_method='WEB',
            allowed_urls=(self.SEARCH,) + tuple(approve), allowed_purposes=(nc.PURPOSE,),
            max_requests=10, retention_days=1, stop_on_block=True, max_discovered_details=discover,
            provider_permission=_provider(valid_until_utc=datetime(9999, 1, 1, tzinfo=timezone.utc)))

    def _fetch(self, responses, *, seen_tonight=(), approve=(), discover=2, urls=None):
        from crawler.jobs import import_jobkorea_html as importer
        skipped = []
        metrics = {}
        skip = nc.skip_fetched_tonight(set(seen_tonight), skipped)
        call = dict(urls=urls) if urls else dict(list_url=self.SEARCH)
        with patch.object(importer, '_get', side_effect=responses), patch.object(importer.time, 'sleep'):
            pages = list(importer.fetch_pages(limit=2, approval=self._approval(approve, discover),
                                              purpose=nc.PURPOSE, skip=skip, metrics=metrics, **call))
        return pages, metrics, skipped

    def test_detail_metrics_count_skipped_and_fetched_separately(self):
        listing = self.link(self.BASE + '1') + self.link(self.BASE + '2')
        pages, metrics, skipped = self._fetch([self.ROBOTS, listing, '<html>two</html>'],
                                              seen_tonight=['1'])
        self.assertEqual([url for url, _ in pages], [self.BASE + '2'])
        self.assertEqual(metrics, {'list_seen': 2, 'list_unique': 2,
                                   'detail_skipped_duplicate': 1, 'detail_fetched': 1})
        self.assertEqual(skipped, [('jobkorea_live', '1')])

    def test_detail_fetched_counts_a_request_that_failed_but_not_one_never_made(self):
        from crawler.jobs import import_jobkorea_html as importer
        from crawler.jobs.import_jobkorea_html import FetchBlocked, FetchError
        listing = self.link(self.BASE + '1') + self.link(self.BASE + '2')
        # first detail answers with a retryable error (request made), second is blocked by the
        # rate limiter, which stops the generator before a request is made for it
        responses = [self.ROBOTS, listing, FetchError('TEMPORARY_IO'), FetchBlocked('HTTP_429', http_status=429)]
        metrics = {}
        with patch.object(importer, '_get', side_effect=responses), patch.object(importer.time, 'sleep'):
            pages = importer.fetch_pages(list_url=self.SEARCH, limit=2, approval=self._approval(),
                                         purpose=nc.PURPOSE, metrics=metrics)
            with self.assertRaises(FetchBlocked):
                list(pages)
        self.assertEqual(metrics['detail_fetched'], 1)
        self.assertEqual(metrics['detail_skipped_duplicate'], 0)

    def test_explicit_url_mode_reports_the_given_urls_as_the_list_stage(self):
        """No search page, so list_seen/list_unique describe the URLs the caller supplied."""
        pages, metrics, _ = self._fetch([self.ROBOTS, '<html>one</html>'],
                                        urls=[self.BASE + '1', self.BASE + '1'],
                                        approve=(self.BASE + '1',), discover=0)
        self.assertEqual([url for url, _ in pages], [self.BASE + '1'])
        self.assertEqual(metrics, {'list_seen': 2, 'list_unique': 1,
                                   'detail_skipped_duplicate': 0, 'detail_fetched': 1})

    def test_run_job_only_persists_metrics_the_fetcher_reported(self):
        self.assertEqual(nc.METRIC_KEYS,
                         ('list_seen', 'list_unique', 'detail_skipped_duplicate', 'detail_fetched'))
        report = dict(inserted=0, updated=0, unchanged=0, invalid=0, duplicates=0)
        report.update({k: v for k, v in {'list_seen': 3}.items() if k in nc.METRIC_KEYS})
        # a fetcher that never reached the list stage leaves the columns absent, so they stay NULL
        self.assertIsNone(report.get('detail_fetched'))
        self.assertEqual(report['list_seen'], 3)


class SlackNightTests(unittest.TestCase):
    job = dict(job_id='j-1', keyword='AX', keyword_id=11, mode='live', attempt=1, outcome='SUCCEEDED',
               started_at=datetime(2026, 11, 13, 12, 0, tzinfo=timezone.utc),
               ended_at=datetime(2026, 11, 13, 12, 1, tzinfo=timezone.utc),
               http_requests=7, fetched=5, inserted=3, updated=1, unchanged=1, duplicates=0, failed=0, error_code=None)

    def test_job_message(self):
        text = format_night_job(self.job)['text']
        for part in ('SUCCEEDED', 'Keyword: AX', 'LIVE', 'j-1', '2026-11-13 21:00:00 KST', 'Requests 7',
                     'Inserted 3', 'Updated 1', 'Duplicate/unchanged 1', 'Failed 0'):
            self.assertIn(part, text)

    def test_summary_counts_and_unprocessed(self):
        rows = [self.job, dict(self.job, job_id='j-2', keyword='데이터 분석', keyword_id=12, outcome='FAILED',
                               inserted=0, updated=0, unchanged=0, failed=2, error_code='RATE_LIMITED')]
        text = format_night_summary(date(2026, 11, 13), rows, planned=['AX', '데이터 분석', '빅데이터'], missing=['딥러닝'])['text']
        for part in ('Jobs 2', 'Succeeded 1', 'Failed 1', 'Inserted 3', 'Updated 1', 'Failed items 2',
                     'Unprocessed keywords: 데이터 분석, 빅데이터, 딥러닝', '`RATE_LIMITED`'):
            self.assertIn(part, text)

    def test_notify_disabled_and_never_raises(self):
        self.assertIsNone(notify_night('job', None, [self.job], {}))
        hook = {'SLACK_WEBHOOK_URL': 'https://hooks.slack.com/services/T/B/SECRET'}
        self.assertEqual(notify_night('job', None, [self.job], hook, sender=lambda u, p: (True, 200, 'OK')), 200)
        self.assertIsNone(notify_night('job', None, [{}], hook, sender=lambda u, p: (True, 200, 'OK')))


if __name__ == '__main__':
    unittest.main()
