"""#370 daily inflow monitor: window maths, aggregation, business flags, Slack text, CLI."""
import io
import json
import unittest
from contextlib import redirect_stdout
from datetime import date, datetime, timezone
from unittest.mock import patch

from crawler.jobs import daily_inflow as di


def job(keyword='AX', **over):
    base = dict(keyword=keyword, outcome='SUCCEEDED', error_code=None, http_requests=7, fetched=5,
                inserted=2, updated=1, unchanged=1, duplicates=1, failed=0, list_seen=6,
                list_unique=5, detail_skipped_duplicate=1, detail_fetched=4,
                started_at=datetime(2026, 11, 12, 13, 0, tzinfo=timezone.utc))
    base.update(over)
    return base


def run(**over):
    summary = dict(inserted=1, updated=0, duplicate=28, skipped=30, failed=0,
                   skipped_by_source={'SOURCE_NOT_SELECTED': {'jobkorea': 2, 'jobkorea_imported': 28}},
                   source_changed_since_last_sync=1)
    summary.update(over.pop('summary', {}))
    base = dict(ingestion_run_id='r-1', status='succeeded',
                started_at=datetime(2026, 11, 16, 23, 5, tzinfo=timezone.utc), ended_at=None,
                fetched_count=59, error_summary=json.dumps(summary))
    base.update(over)
    return base


class WindowTests(unittest.TestCase):
    def test_kst_day_is_a_half_open_utc_window(self):
        start, end = di.day_window(date(2026, 11, 16))
        self.assertEqual(start, datetime(2026, 11, 15, 15, 0, tzinfo=timezone.utc))
        self.assertEqual(end, datetime(2026, 11, 16, 15, 0, tzinfo=timezone.utc))

    def test_night_window_spans_2100_to_0800_of_the_next_day(self):
        start, end = di.day_window(date(2026, 11, 16), night=True)
        self.assertEqual(start, datetime(2026, 11, 16, 12, 0, tzinfo=timezone.utc))
        self.assertEqual(end, datetime(2026, 11, 16, 23, 0, tzinfo=timezone.utc))


class SourceSummaryTests(unittest.TestCase):
    def test_per_keyword_and_totals_with_measured_waste(self):
        summary = di.summarise_source([job(), job('데이터 분석', inserted=4, duplicates=0,
                                                 detail_skipped_duplicate=0, detail_fetched=5,
                                                 list_seen=5, list_unique=5)], table_rows=59)
        self.assertEqual(summary['live_jobs'], 2)
        self.assertEqual(summary['source_new_inserted'], 6)
        self.assertEqual(summary['candidate_offered'], 11)
        self.assertEqual(summary['candidate_unique'], 10)
        self.assertEqual(summary['detail_requested'], 9)
        self.assertEqual(summary['detail_skipped_duplicate'], 1)
        self.assertEqual(summary['same_page_repeat_rate'], round(1 / 11, 4))
        self.assertEqual(summary['detail_calls_saved'], 1)
        self.assertEqual(summary['detail_calls_saved_rate'], round(1 / 10, 4))
        self.assertEqual([k['keyword'] for k in summary['keywords']], ['AX', '데이터 분석'])

    def test_a_null_metric_is_none_per_keyword_and_zero_in_the_total(self):
        summary = di.summarise_source([job(list_seen=None, list_unique=None,
                                           detail_fetched=None, detail_skipped_duplicate=None)],
                                      table_rows=0)
        self.assertIsNone(summary['keywords'][0]['list_seen'])
        self.assertIsNone(summary['keywords'][0]['detail_requested'])
        self.assertEqual((summary['candidate_offered'], summary['detail_requested']), (0, 0))

    def test_an_empty_day_has_no_rates_rather_than_a_fake_zero(self):
        summary = di.summarise_source([], table_rows=59)
        self.assertEqual(summary['live_jobs'], 0)
        self.assertIsNone(summary['same_page_repeat_rate'])
        self.assertIsNone(summary['detail_calls_saved_rate'])


class TargetSummaryTests(unittest.TestCase):
    def test_counts_and_skip_reasons_come_from_the_stored_run_row(self):
        summary = di.summarise_target([run()])
        self.assertEqual((summary['runs'], summary['succeeded'], summary['fetched'],
                          summary['inserted'], summary['unchanged'], summary['skipped']),
                         (1, 1, 59, 1, 28, 30))
        self.assertEqual(summary['skipped_by_reason'],
                         {'SOURCE_NOT_SELECTED': {'jobkorea': 2, 'jobkorea_imported': 28}})
        self.assertTrue(summary['accounting_ok'])

    def test_a_stored_run_that_does_not_add_up_is_reported(self):
        summary = di.summarise_target([run(fetched_count=60)])
        self.assertFalse(summary['accounting_ok'])

    def test_a_non_json_error_summary_is_not_read_as_counts(self):
        summary = di.summarise_target([run(error_summary='connection reset', fetched_count=0)])
        self.assertEqual((summary['inserted'], summary['skipped']), (0, 0))
        self.assertTrue(summary['accounting_ok'])

    def test_failed_runs_and_error_codes_are_kept(self):
        summary = di.summarise_target([run(status='failed',
                                           error_summary=json.dumps({'error_code': 'COUNT_MISMATCH'}))])
        self.assertEqual((summary['failed'], summary['error_codes']), (1, {'COUNT_MISMATCH': 1}))


class FlagTests(unittest.TestCase):
    def test_the_p0_shape_is_caught_sync_succeeded_but_nothing_new(self):
        """Three days of 'SUCCEEDED, Slack sent, 0 new postings' must not read as OK."""
        source = di.summarise_source([], table_rows=59)
        target = di.summarise_target([run(summary={'inserted': 0, 'duplicate': 28, 'skipped': 30,
                                                   'source_changed_since_last_sync': 0},
                                          fetched_count=58)])
        history = [{'target_inserted': 0, 'target_fetched': 58}, {'target_inserted': 0, 'target_fetched': 58}]
        raised = di.flags(source, target, history=history)
        self.assertIn('NO_LIVE_RUN', raised)
        self.assertIn('ZERO_INSERT_DAYS_3', raised)

    def test_zero_new_gcp_while_the_source_changed_is_its_own_flag(self):
        source = di.summarise_source([job(inserted=1)], table_rows=59)
        target = di.summarise_target([run(summary={'inserted': 0, 'source_changed_since_last_sync': 1})])
        self.assertIn('ZERO_NEW_GCP_WHILE_SOURCE_CHANGED', di.flags(source, target))

    def test_live_ran_but_stored_nothing_new(self):
        source = di.summarise_source([job(inserted=0)], table_rows=59)
        raised = di.flags(source, di.summarise_target([run()]))
        self.assertIn('ZERO_NEW_STAGING', raised)
        self.assertNotIn('NO_LIVE_RUN', raised)

    def test_schedule_not_run_and_fetched_drop(self):
        source = di.summarise_source([job()], table_rows=59)
        self.assertIn('SCHEDULE_NOT_RUN', di.flags(source, di.summarise_target([])))
        dropped = di.summarise_target([run(fetched_count=10, summary={'inserted': 1, 'duplicate': 9,
                                                                      'skipped': 0, 'failed': 0})])
        self.assertIn('SYNC_FETCHED_DROP',
                      di.flags(source, dropped, history=[{'target_inserted': 1, 'target_fetched': 59}]))

    def test_a_healthy_day_raises_nothing(self):
        source = di.summarise_source([job()], table_rows=59)
        target = di.summarise_target([run()])
        self.assertEqual(di.flags(source, target, disk_free_percent=55.0), [])

    def test_low_host_disk_is_flagged_and_an_unknown_disk_is_not(self):
        source = di.summarise_source([job()], table_rows=59)
        target = di.summarise_target([run()])
        self.assertIn('HOST_DISK_LOW', di.flags(source, target, disk_free_percent=0.1))
        self.assertEqual(di.flags(source, target, disk_free_percent=None), [])


class ReportTests(unittest.TestCase):
    def report(self, **over):
        source = di.summarise_source([job()], table_rows=59)
        target = di.summarise_target([run()])
        return di.build_report(date(2026, 11, 16), source, target, **over)

    def test_the_target_shortfall_is_reported_as_a_shortfall(self):
        goal = self.report()['goal']
        self.assertEqual((goal['target_per_day'], goal['gcp_new'], goal['staging_new']), (1000, 1, 2))
        self.assertFalse(goal['achieved'])
        self.assertEqual(goal['shortfall'], 999)
        self.assertEqual(goal['attainment_rate'], 0.001)

    def test_a_day_with_flags_is_attention_not_ok(self):
        self.assertEqual(self.report()['status'], 'OK')
        source = di.summarise_source([], table_rows=59)
        attention = di.build_report(date(2026, 11, 16), source, di.summarise_target([run()]))
        self.assertEqual(attention['status'], 'ATTENTION')
        self.assertIn('NO_LIVE_RUN', attention['flags'])

    def test_slack_text_names_every_stage_and_never_claims_an_unmet_goal(self):
        text = di.format_slack(self.report())
        for fragment in ('Daily inflow 2026-11-16', 'LIVE jobs 1', 'List: offered 6',
                         'Staging: new 2', 'GCP: runs 1', 'Skipped `SOURCE_NOT_SELECTED`',
                         'Goal 1000/day', 'SHORT by 999'):
            self.assertIn(fragment, text)
        self.assertNotIn('MET', text.split('Goal')[1])


class NotifyAndCliTests(unittest.TestCase):
    def report(self):
        return di.build_report(date(2026, 11, 16), di.summarise_source([job()], table_rows=59),
                               di.summarise_target([run()]))

    def test_notification_is_off_unless_explicitly_enabled(self):
        hook = {'SLACK_WEBHOOK_URL': 'https://hooks.slack.com/services/T/B/SECRET'}
        self.assertEqual(di.notify(self.report(), hook),
                         {'slack': 'DISABLED', 'reason': 'NOTIFY_NOT_ENABLED'})

    def test_enabled_without_a_webhook_still_sends_nothing(self):
        result = di.notify(self.report(), {'CRAWLER_INFLOW_NOTIFY': '1'})
        self.assertEqual(result, {'slack': 'DISABLED', 'reason': 'NOT_CONFIGURED'})

    def run_cli(self, argv, **patch_collect):
        """Run the CLI and return (exit code, parsed JSON) without printing to the test output."""
        stream = io.StringIO()
        with patch.object(di, 'collect', **patch_collect), redirect_stdout(stream):
            code = di.main(argv)
        return code, json.loads(stream.getvalue())

    def test_cli_exit_code_carries_the_day_verdict(self):
        code, printed = self.run_cli(['--day', '2026-11-16'], return_value=self.report())
        self.assertEqual((code, printed['status'], printed['flags']), (0, 'OK', []))
        attention = di.build_report(date(2026, 11, 16), di.summarise_source([], table_rows=59),
                                    di.summarise_target([run()]))
        code, printed = self.run_cli(['--day', '2026-11-16'], return_value=attention)
        self.assertEqual((code, printed['status']), (1, 'ATTENTION'))
        self.assertIn('NO_LIVE_RUN', printed['flags'])

    def test_cli_reports_a_failure_code_instead_of_raising(self):
        code, printed = self.run_cli(['--day', '2026-11-16'],
                                     side_effect=di.InflowError('SOURCE_UNREACHABLE'))
        self.assertEqual((code, printed), (2, {'report': 'daily_inflow', 'status': 'FAILED',
                                               'error_code': 'SOURCE_UNREACHABLE'}))


if __name__ == '__main__':
    unittest.main()
