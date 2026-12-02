"""#370 daily inflow monitor: LIVE -> Staging -> GCP, in one read-only 24h (KST) report.

Why this exists: the P0 incident was "sync SUCCEEDED, Slack sent, 0 new postings, for three
days". Every individual run reported success, so nothing complained. This job looks at the day
as a business outcome instead of at single runs, and raises named flags when the outcome is
wrong even though every step passed.

Safety:
- READ ONLY. Both connections are put in read-only mode and the job never issues DML/DDL.
- No external request of its own. Slack is only used when a webhook is already configured AND
  ``CRAWLER_INFLOW_NOTIFY=1`` is set explicitly; the default prints the report and sends nothing.
- No personal data: only counts, external posting ids and reason codes are read.

Scope note: the 1,000 new-unique-per-day target (#367) is reported as measured actual vs target.
A shortfall is reported as a shortfall; this job never relabels it as success.
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, time as dtime, timedelta, timezone
from zoneinfo import ZoneInfo

KST = ZoneInfo('Asia/Seoul')
DEFAULT_SOURCE_CODE = 'jobkorea_live'
DAILY_TARGET = 1000  # #367 goal: valid unique new INSERTs per day
NIGHT_START = dtime(21)
NIGHT_END = dtime(8)
DISK_FREE_WARN_PERCENT = 10  # #370 2026-11-16 input: Staging / reached 100%
# A "sync ran" day is one with at least one finished run. The schedule is one run per day.
EXPECTED_SYNC_RUNS_PER_DAY = 1


class InflowError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


# ---------------------------------------------------------------- window
def day_window(day, *, night=False):
    """UTC half-open window for one KST day, or for the night that *starts* on that day."""
    if night:
        start = datetime.combine(day, NIGHT_START, KST)
        end = datetime.combine(day + timedelta(days=1), NIGHT_END, KST)
    else:
        start = datetime.combine(day, dtime(0), KST)
        end = start + timedelta(days=1)
    return start.astimezone(timezone.utc), end.astimezone(timezone.utc)


# ---------------------------------------------------------------- source side (crawler DB)
SOURCE_SQL = """
SELECT k.keyword, r.outcome, r.error_code, r.http_requests, r.fetched, r.inserted, r.updated,
       r.unchanged, r.duplicates, r.failed, r.list_seen, r.list_unique,
       r.detail_skipped_duplicate, r.detail_fetched, r.started_at
  FROM crawler_training.night_job_results r
  JOIN crawler_training.search_keywords k USING (keyword_id)
 WHERE r.started_at >= %s AND r.started_at < %s
 ORDER BY r.started_at
"""

SOURCE_COUNT_SQL = """
SELECT count(*) FROM crawler_training.postings WHERE source_code = %s
"""


def read_source(cursor, start, end, *, source_code=DEFAULT_SOURCE_CODE):
    cursor.execute(SOURCE_SQL, (start, end))
    columns = [c.name for c in cursor.description]
    jobs = [dict(zip(columns, row)) for row in cursor.fetchall()]
    cursor.execute(SOURCE_COUNT_SQL, (source_code,))
    return jobs, cursor.fetchone()[0]


def summarise_source(jobs, table_rows):
    """Per-keyword and total source-side counts.

    Per keyword a NULL column is reported as None (a job that never reached the list stage has
    no measurement), while the totals treat NULL as 0 so a partial day still adds up.
    """
    keywords = [{
        'keyword': j['keyword'], 'outcome': j['outcome'], 'error_code': j['error_code'],
        'http_requests': j['http_requests'], 'list_seen': j['list_seen'], 'list_unique': j['list_unique'],
        'detail_requested': j['detail_fetched'], 'detail_skipped_duplicate': j['detail_skipped_duplicate'],
        'source_inserted': j['inserted'], 'source_updated': j['updated'],
        'unchanged': j['unchanged'], 'duplicates': j['duplicates'], 'invalid': j['failed'],
    } for j in jobs]
    live_jobs = len(jobs)
    inserted = sum(j['inserted'] or 0 for j in jobs)
    detail_requested = sum(j['detail_fetched'] or 0 for j in jobs)
    detail_skipped = sum(j['detail_skipped_duplicate'] or 0 for j in jobs)
    candidate_unique = sum(j['list_unique'] or 0 for j in jobs)
    offered = sum(j['list_seen'] or 0 for j in jobs)
    return {
        'live_jobs': live_jobs,
        'live_jobs_finished': sum(1 for j in jobs if j['outcome'] in ('SUCCEEDED', 'PARTIAL')),
        'http_requests': sum(j['http_requests'] or 0 for j in jobs),
        'candidate_offered': offered,
        'candidate_unique': candidate_unique,
        'detail_requested': detail_requested,
        'detail_skipped_duplicate': detail_skipped,
        'source_new_inserted': inserted,
        'source_updated': sum(j['updated'] or 0 for j in jobs),
        'unchanged': sum(j['unchanged'] or 0 for j in jobs),
        'duplicate': sum(j['duplicates'] or 0 for j in jobs),
        'invalid': sum(j['failed'] or 0 for j in jobs),
        'table_rows': table_rows,
        'keywords': keywords,
        # Measured waste, not an estimate: the share of offered links that repeated, and the
        # detail requests the #368 early dedupe avoided.
        'same_page_repeat_rate': _rate(offered - candidate_unique, offered),
        'detail_calls_saved': detail_skipped,
        'detail_calls_saved_rate': _rate(detail_skipped, detail_requested + detail_skipped),
    }


def _rate(part, whole):
    return None if not whole else round(part / whole, 4)


# ---------------------------------------------------------------- target side (Cloud SQL)
TARGET_SQL = """
SELECT r.ingestion_run_id, r.status, r.started_at, r.ended_at, r.fetched_count, r.error_summary
  FROM career.ingestion_runs r
  JOIN career.data_sources s USING (source_id)
 WHERE s.code = %s AND r.started_at >= %s AND r.started_at < %s
 ORDER BY r.started_at
"""


def read_target(cursor, start, end, *, source_code=DEFAULT_SOURCE_CODE):
    cursor.execute(TARGET_SQL, (source_code, start, end))
    columns = [c.name for c in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def _summary_obj(value):
    """error_summary is text holding JSON for sync runs; anything else is not a count source."""
    if isinstance(value, dict):
        return value
    try:
        parsed = json.loads(value) if value else {}
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def summarise_target(runs):
    totals = dict(runs=len(runs), succeeded=0, failed=0, running=0, fetched=0, inserted=0,
                  updated=0, unchanged=0, skipped=0, failed_items=0)
    by_reason = {}
    error_codes = {}
    source_changed = 0
    for run in runs:
        summary = _summary_obj(run['error_summary'])
        if run['status'] == 'succeeded':
            totals['succeeded'] += 1
        elif run['status'] == 'failed':
            totals['failed'] += 1
        else:
            totals['running'] += 1
        totals['fetched'] += run['fetched_count'] or 0
        totals['inserted'] += summary.get('inserted') or 0
        totals['updated'] += summary.get('updated') or 0
        totals['unchanged'] += summary.get('duplicate') or 0
        totals['skipped'] += summary.get('skipped') or 0
        totals['failed_items'] += summary.get('failed') or 0
        source_changed += summary.get('source_changed_since_last_sync') or 0
        for reason, per_source in (summary.get('skipped_by_source') or {}).items():
            bucket = by_reason.setdefault(reason, {})
            for code, count in per_source.items():
                bucket[code] = bucket.get(code, 0) + count
        if summary.get('error_code'):
            error_codes[summary['error_code']] = error_codes.get(summary['error_code'], 0) + 1
    totals['skipped_by_reason'] = by_reason
    totals['error_codes'] = error_codes
    totals['source_changed_since_last_sync'] = source_changed
    # The accounting the sync itself enforces, re-checked here from the stored run rows (#369).
    totals['accounting_ok'] = all(
        (run['fetched_count'] or 0) == sum((_summary_obj(run['error_summary']).get(k) or 0)
                                           for k in ('inserted', 'updated', 'duplicate', 'skipped', 'failed'))
        for run in runs if run['status'] == 'succeeded')
    return totals


# ---------------------------------------------------------------- business flags
def flags(source, target, *, history=(), disk_free_percent=None):
    """Named day-level problems. Each flag says what is wrong in business terms, not which
    step returned non-zero: every step can succeed on a day that produced nothing."""
    out = []
    if source['live_jobs'] == 0:
        out.append('NO_LIVE_RUN')
    if source['live_jobs'] > 0 and source['source_new_inserted'] == 0:
        out.append('ZERO_NEW_STAGING')
    if target['runs'] == 0:
        out.append('SCHEDULE_NOT_RUN')
    elif target['runs'] < EXPECTED_SYNC_RUNS_PER_DAY:
        out.append('SCHEDULE_PARTIAL')
    if target['inserted'] == 0 and target['source_changed_since_last_sync'] > 0:
        out.append('ZERO_NEW_GCP_WHILE_SOURCE_CHANGED')
    previous = [h for h in history if h.get('target_fetched') is not None]
    if previous and target['runs'] > 0:
        baseline = max(h['target_fetched'] for h in previous)
        if baseline > 0 and target['fetched'] < baseline / 2:
            out.append('SYNC_FETCHED_DROP')
    zero_streak = 0
    for day in list(history)[::-1]:
        if day.get('target_inserted') == 0:
            zero_streak += 1
        else:
            break
    if target['inserted'] == 0:
        zero_streak += 1
    if zero_streak >= 3:
        out.append(f'ZERO_INSERT_DAYS_{zero_streak}')
    if target['failed'] or target['error_codes']:
        out.append('SYNC_RUN_FAILED')
    if not target['accounting_ok']:
        out.append('COUNT_MISMATCH_IN_STORED_RUN')
    if disk_free_percent is not None and disk_free_percent < DISK_FREE_WARN_PERCENT:
        out.append('HOST_DISK_LOW')
    return out


def build_report(day, source, target, *, night=False, history=(), disk_free_percent=None,
                 source_code=DEFAULT_SOURCE_CODE, cumulative_new=None):
    start, end = day_window(day, night=night)
    raised = flags(source, target, history=history, disk_free_percent=disk_free_percent)
    goal = {
        'target_per_day': DAILY_TARGET,
        'staging_new': source['source_new_inserted'],
        'gcp_new': target['inserted'],
        # Measured against GCP new rows, the KPI the service actually serves.
        'achieved': target['inserted'] >= DAILY_TARGET,
        'shortfall': max(DAILY_TARGET - target['inserted'], 0),
        'attainment_rate': _rate(target['inserted'], DAILY_TARGET),
        'cumulative_gcp_new': cumulative_new,
        'duplicate_rate': _rate(source['duplicate'], source['detail_requested'] + source['duplicate']),
        'detail_calls_saved': source['detail_calls_saved'],
    }
    return {
        'report': 'daily_inflow', 'version': 1, 'source_code': source_code,
        'day': day.isoformat(), 'window': 'night' if night else 'kst_day',
        'window_start_utc': start.isoformat(), 'window_end_utc': end.isoformat(),
        'source': source, 'target': target, 'goal': goal, 'flags': raised,
        'disk_free_percent': disk_free_percent,
        'status': 'OK' if not raised else 'ATTENTION',
    }


# ---------------------------------------------------------------- output
def format_slack(report):
    icon = ':white_check_mark:' if report['status'] == 'OK' else ':warning:'
    source, target, goal = report['source'], report['target'], report['goal']
    lines = [f"{icon} *Daily inflow {report['day']} ({report['window']})* — {report['status']}",
             f"LIVE jobs {source['live_jobs']} (finished {source['live_jobs_finished']})"
             f" · HTTP {source['http_requests']}",
             f"List: offered {source['candidate_offered']} → unique {source['candidate_unique']}"
             f" · detail requested {source['detail_requested']}"
             f" · detail skipped (already fetched tonight) {source['detail_skipped_duplicate']}",
             f"Staging: new {source['source_new_inserted']} · updated {source['source_updated']}"
             f" · unchanged {source['unchanged']} · invalid {source['invalid']}"
             f" · table rows {source['table_rows']}",
             f"GCP: runs {target['runs']} · fetched {target['fetched']} · inserted {target['inserted']}"
             f" · updated {target['updated']} · unchanged {target['unchanged']}"
             f" · skipped {target['skipped']} · failed {target['failed_items']}"]
    for reason, per_source in sorted(target['skipped_by_reason'].items()):
        detail = ', '.join(f'{code} {n}' for code, n in sorted(per_source.items()))
        lines.append(f"Skipped `{reason}`: {detail}")
    lines.append(f"Goal {goal['target_per_day']}/day: GCP new {goal['gcp_new']}"
                 f" ({'MET' if goal['achieved'] else 'SHORT by ' + str(goal['shortfall'])})"
                 f" · Staging new {goal['staging_new']}")
    if report['disk_free_percent'] is not None:
        lines.append(f"Host disk free {report['disk_free_percent']}%")
    if report['flags']:
        lines.append('Flags: ' + ', '.join(f'`{f}`' for f in report['flags']))
    return '\n'.join(lines)


def notify(report, environ):
    """Send only when a webhook is already configured AND notification is explicitly enabled."""
    from crawler.notifications.slack import send, webhook_config
    if environ.get('CRAWLER_INFLOW_NOTIFY') != '1':
        return {'slack': 'DISABLED', 'reason': 'NOTIFY_NOT_ENABLED'}
    url, config = webhook_config(environ)
    if url is None:
        return {'slack': 'DISABLED', 'reason': config['reason']}
    accepted, http_status, _ = send(url, {'text': format_slack(report)})
    return {'slack': 'SENT' if accepted else 'FAILED', 'http_status': http_status}


# ---------------------------------------------------------------- collection
def collect(day, environ, *, night=False, source_connection=None, target_connection=None,
            disk_free_percent=None, history=(), cumulative_new=None):
    """Read both sides read-only and build the report. Connections are provided by the caller
    (the CLI opens them through the existing gcp_sync helpers), so this stays unit-testable."""
    from crawler.jobs import gcp_sync
    source_code = (environ.get('GCP_SYNC_SOURCE_CODE') or DEFAULT_SOURCE_CODE).strip()
    start, end = day_window(day, night=night)
    opened = []
    try:
        if source_connection is None:
            source_connection = (gcp_sync.connect_local_source(environ)
                                 if gcp_sync.source_kind(environ) == 'local' else gcp_sync.connect_source())
            opened.append(source_connection)
        if target_connection is None:
            target_connection = gcp_sync.connect_target(environ)
            target_connection.read_only = True
            opened.append(target_connection)
        with source_connection.cursor() as cursor:
            jobs, table_rows = read_source(cursor, start, end, source_code=source_code)
        with target_connection.cursor() as cursor:
            runs = read_target(cursor, start, end, source_code=source_code)
    finally:
        for connection in opened:
            try:
                connection.close()
            except Exception:
                pass
    return build_report(day, summarise_source(jobs, table_rows), summarise_target(runs),
                        night=night, history=history, disk_free_percent=disk_free_percent,
                        source_code=source_code, cumulative_new=cumulative_new)


def _disk_free_percent(path):
    import shutil
    usage = shutil.disk_usage(path)
    return round(usage.free * 100 / usage.total, 1)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--day', help='KST date, YYYY-MM-DD (default: yesterday KST)')
    parser.add_argument('--night', action='store_true', help='21:00-08:00 window starting on --day')
    parser.add_argument('--disk-path', help='Report free space of this filesystem')
    parser.add_argument('--notify', action='store_true',
                        help='Send the report to the configured Slack webhook (also needs CRAWLER_INFLOW_NOTIFY=1)')
    args = parser.parse_args(argv)
    environ = os.environ
    if args.day:
        day = datetime.strptime(args.day, '%Y-%m-%d').date()
    else:
        day = (datetime.now(timezone.utc).astimezone(KST) - timedelta(days=1)).date()
    try:
        report = collect(day, environ, night=args.night,
                         disk_free_percent=_disk_free_percent(args.disk_path) if args.disk_path else None)
    except Exception as error:
        code = getattr(error, 'code', None) or type(error).__name__
        print(json.dumps({'report': 'daily_inflow', 'status': 'FAILED', 'error_code': code}))
        return 2
    if args.notify:
        report['notification'] = notify(report, environ)
    print(json.dumps(report, default=str))
    # Exit code carries the day-level verdict so a scheduler can act on it without parsing JSON.
    return 1 if report['flags'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
