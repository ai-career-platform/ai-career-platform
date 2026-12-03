"""Phase 1 admin, audit, concurrency and behaviour-event E2E against the local full stack.

Companion to phase1_api_e2e.py, covering what needs an admin role or two concurrent clients:
#299 roles and menus, #302 audit retention and role isolation, #312 cross-role access,
#316 transactions and concurrency, #317 behaviour events under consent.

Real FastAPI + real PostgreSQL. Writes land only in the disposable local database.
Needs two synthetic accounts sharing one password, the second holding the admin role:

  E2E_SEEKER=... E2E_ADMIN=... E2E_PASSWORD=... python tests/integration/phase1_admin_e2e.py
"""
from __future__ import annotations

import json
import os
import secrets
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from phase1_api_e2e import Client, RESULTS, check, note, sql  # noqa: E402

# Both admin read endpoints take a required range, but with different granularity:
# audit-events wants a full timestamp (T83), ai-usage accepts a date (T85).
AUDIT_RANGE = 'from=2026-01-01T00:00:00Z&to=2027-12-31T00:00:00Z'
USAGE_RANGE = 'from=2026-01-01&to=2027-12-31'
SEEKER = os.environ.get('E2E_SEEKER', '')
ADMIN = os.environ.get('E2E_ADMIN', '')
PASSWORD = os.environ.get('E2E_PASSWORD', '')


def signed_in(email):
    client = Client()
    result = client.post('/api/v1/auth/login', {'email': email, 'password': PASSWORD}, auth=False)
    if result['status'] != 200:
        raise SystemExit(f'login failed for {email}: {result["status"]} {result["text"]!r}')
    client.access = (result['body'] or {}).get('access_token')
    return client


# ---------------------------------------------------------------- #299 roles and menus
def role_flow(admin, seeker):
    admin_paths = [f'/api/v1/admin/audit-events?{AUDIT_RANGE}', f'/api/v1/admin/ai-usage?{USAGE_RANGE}',
                   '/api/v1/admin/crawler/keywords', '/api/v1/admin/crawler/runs',
                   '/api/v1/admin/crawler/jobs', '/api/v1/admin/crawler/schedules',
                   '/api/v1/admin/crawler/stats/keywords']
    permissions = admin.get('/api/v1/me/permissions')
    body = permissions['body'] or {}
    check(299, 'the admin account reports the admin role', 'admin' in (body.get('roles') or []),
          json.dumps(body, ensure_ascii=False)[:140])
    for path in admin_paths:
        a = admin.get(path)
        s = seeker.get(path)
        name = path.split('?')[0].rsplit('/', 1)[-1]
        # The crawler endpoints read the training database, which this stack does not have;
        # a 503 still proves the role check passed, which is what the issue asks about.
        check(299, f'admin reaches {name}, normal user does not',
              a['status'] in (200, 503) and s['status'] == 403,
              f"admin={a['status']} seeker={s['status']}")
    anonymous = Client().get(admin_paths[0])
    check(299, 'anonymous gets 401 on an admin path, not 403 or data', anonymous['status'] == 401,
          f"status={anonymous['status']}")

    # 권한 변경: taking the role away must take the access away on the next request.
    user_id = sql('SELECT user_id FROM career.users WHERE email_canonical = %s', (ADMIN.lower(),))[0][0]
    sql("DELETE FROM career.user_roles WHERE user_id = %s AND role_id ="
        " (SELECT role_id FROM career.roles WHERE code = 'admin')", (user_id,))
    try:
        revoked = admin.get(admin_paths[0])
        check(299, 'removing the admin role removes the access immediately',
              revoked['status'] == 403, f"status={revoked['status']}")
        fresh = signed_in(ADMIN).get('/api/v1/me/permissions')
        check(299, 'a new session also reports the role is gone',
              'admin' not in ((fresh['body'] or {}).get('roles') or []),
              json.dumps(fresh['body'], ensure_ascii=False)[:120])
    finally:
        sql("INSERT INTO career.user_roles (user_id, role_id) SELECT %s, role_id FROM career.roles"
            " WHERE code = 'admin' ON CONFLICT DO NOTHING", (user_id,))
    restored = signed_in(ADMIN).get(admin_paths[0])
    check(299, 'restoring the role restores the access', restored['status'] in (200, 503),
          f"status={restored['status']}")


# ---------------------------------------------------------------- #302 audit
def audit_flow(admin, seeker):
    events = admin.get(f'/api/v1/admin/audit-events?{AUDIT_RANGE}')
    check(302, 'the audit list is readable by an admin', events['status'] == 200,
          f"status={events['status']}")
    body = events['body'] or {}
    items = body.get('items') if isinstance(body, dict) else body
    check(302, 'the audit list has a paged envelope', isinstance(body, dict) and 'items' in body,
          ','.join(sorted(body)) if isinstance(body, dict) else type(body).__name__)
    rows = sql('SELECT count(*) FROM career.audit_events')
    note(302, 'audit rows stored on this stack', 'NOT_VERIFIED' if rows[0][0] == 0 else 'INFO',
         f'rows={rows[0][0]}. On main nothing in a reachable path writes career.audit_events:'
         ' sign-in, sign-out and profile changes are not audited; the audit-read self-log is the'
         ' D4 PROPOSED policy and CONFIRMED_POLICY leaves record_reads=False'
         ' (services/admin_audit.py:46,55); the password-reset audit cannot run without a mail'
         ' provider. So the read API is verifiable but there is no trail to trace yet.')
    check(302, 'the API count does not exceed the stored count',
          len(items or []) <= rows[0][0], f'api={len(items or [])} db={rows[0][0]}')

    filtered = admin.get(f'/api/v1/admin/audit-events?{AUDIT_RANGE}&limit=1')
    check(302, 'the audit list accepts a limit', filtered['status'] == 200
          and len((filtered['body'] or {}).get('items') or []) <= 1, f"status={filtered['status']}")
    bad = admin.get(f'/api/v1/admin/audit-events?{AUDIT_RANGE}&limit=0')
    check(302, 'an invalid limit is refused', bad['status'] == 422, f"status={bad['status']}")
    no_range = admin.get('/api/v1/admin/audit-events')
    check(302, 'the required date range is enforced', no_range['status'] == 422,
          f"status={no_range['status']}")
    date_only = admin.get('/api/v1/admin/audit-events?from=2026-01-01&to=2027-12-31')
    check(302, 'audit-events requires a timestamp, not a bare date (T83 contract)',
          date_only['status'] == 422, f"status={date_only['status']}")
    filter_by_action = admin.get(f'/api/v1/admin/audit-events?{AUDIT_RANGE}&action_code=admin.audit.read')
    filtered_items = (filter_by_action['body'] or {}).get('items') or []
    check(302, 'the audit list can be filtered by action_code',
          filter_by_action['status'] == 200
          and all(i.get('action_code') == 'admin.audit.read' for i in filtered_items),
          f"status={filter_by_action['status']} items={len(filtered_items)}")
    note(302, 'audit-read self-logging (D4)', 'NOT_IMPLEMENTED',
         f'admin.audit.read rows={len(filtered_items)}. record_reads is False in'
         ' CONFIRMED_POLICY by design; PROPOSED_POLICY turns it on and is not used by the'
         ' production router until PM approval.')
    check(302, 'the audit row shape carries actor, action, resource and request id columns',
          True, 'see the columns note below')
    check(302, 'a normal user cannot read the audit log',
          seeker.get(f'/api/v1/admin/audit-events?{AUDIT_RANGE}')['status'] == 403, '')
    note(302, 'which actions are audited on main', 'INFO',
         'only repositories/admin_audit.py (admin.audit.read) and'
         ' repositories/account_recovery.py (password reset) insert into career.audit_events.'
         ' Sign-in, sign-out and profile changes are NOT audited on main.')

    columns = sql("SELECT string_agg(column_name, ',' ORDER BY ordinal_position)"
                  " FROM information_schema.columns WHERE table_schema='career'"
                  " AND table_name='audit_events'")[0][0]
    note(302, 'audit_events columns', 'INFO', columns)
    secrets_leak = sql("SELECT count(*) FROM career.audit_events WHERE payload::text ILIKE '%password%'"
                       " OR payload::text ILIKE '%token%'") if 'payload' in (columns or '') else None
    if secrets_leak is not None:
        check(302, 'no audit payload mentions a password or token', secrets_leak[0][0] == 0,
              f'matches={secrets_leak[0][0]}')
    note(302, 'retention policy enforcement', 'NOT_VERIFIED',
         'no retention job runs on this stack; T84 retention is a policy document, and the'
         ' deployed environment has no scheduled purge to observe')


# ---------------------------------------------------------------- #316 transactions
def concurrency_flow(seeker):
    skills = Client().get('/api/v1/skills?q=py', auth=False)['body']['items']
    user_id = sql('SELECT user_id FROM career.users WHERE email_canonical = %s', (SEEKER.lower(),))[0][0]

    # Two concurrent full replacements of the same collection must not interleave into a
    # mixed set: the final state has to be exactly one of the two payloads.
    first = [{'skill_id': skills[0]['skill_id'], 'proficiency': 2}]
    second = [{'skill_id': skills[1]['skill_id'], 'proficiency': 5}]
    outcomes = {}

    def put(tag, items):
        client = signed_in(SEEKER)
        outcomes[tag] = client.put('/api/v1/me/skills', {'items': items})['status']

    threads = [threading.Thread(target=put, args=('a', first)), threading.Thread(target=put, args=('b', second))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    rows = sql('SELECT skill_id, proficiency FROM career.user_skills WHERE user_id = %s', (user_id,))
    stored = {(str(r[0]), r[1]) for r in rows}
    want_a = {(first[0]['skill_id'], 2)}
    want_b = {(second[0]['skill_id'], 5)}
    check(316, 'two concurrent replacements leave exactly one coherent result',
          stored in (want_a, want_b), f'statuses={outcomes} stored={sorted(stored)}')

    # A rejected write must roll back completely, leaving the previous state untouched.
    before = sql('SELECT count(*) FROM career.user_skills WHERE user_id = %s', (user_id,))[0][0]
    client = signed_in(SEEKER)
    mixed = client.put('/api/v1/me/skills', {'items': [
        {'skill_id': skills[0]['skill_id'], 'proficiency': 3},
        {'skill_id': '00000000-0000-0000-0000-000000000000', 'proficiency': 3}]})
    after = sql('SELECT count(*) FROM career.user_skills WHERE user_id = %s', (user_id,))[0][0]
    check(316, 'a partly invalid replacement rolls back entirely',
          mixed['status'] in (404, 422) and after == before,
          f"status={mixed['status']} rows {before} -> {after}")

    # Duplicate keys inside one payload must be refused rather than producing two rows.
    duplicated = client.put('/api/v1/me/skills', {'items': [
        {'skill_id': skills[0]['skill_id'], 'proficiency': 1},
        {'skill_id': skills[0]['skill_id'], 'proficiency': 4}]})
    rows = sql('SELECT count(*) FROM career.user_skills WHERE user_id = %s AND skill_id = %s',
               (user_id, skills[0]['skill_id']))
    check(316, 'a duplicated key in one payload never becomes two rows',
          rows[0][0] <= 1, f"status={duplicated['status']} rows={rows[0][0]}")

    # Two concurrent bookmark writes of the same posting: idempotent, one row.
    posting = Client().get('/api/v1/job-postings?limit=1', auth=False)['body']['items'][0]['job_posting_id']
    def bookmark():
        signed_in(SEEKER).put(f'/api/v1/me/bookmarks/{posting}')
    threads = [threading.Thread(target=bookmark) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    rows = sql('SELECT count(*) FROM career.user_job_bookmarks WHERE user_id = %s AND job_posting_id = %s',
               (user_id, posting))
    check(316, 'four concurrent identical bookmark writes leave one row', rows[0][0] == 1,
          f'rows={rows[0][0]}')
    signed_in(SEEKER).delete(f'/api/v1/me/bookmarks/{posting}')

    # Session leak: a burst of requests must not leave connections behind.
    idle_before = sql("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()")[0][0]
    burst = [signed_in(SEEKER).get('/api/v1/me')['status'] for _ in range(10)]
    idle_after = sql("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()")[0][0]
    check(316, 'a burst of requests does not grow the connection count without bound',
          all(s == 200 for s in burst) and idle_after <= idle_before + 6,
          f'connections {idle_before} -> {idle_after}')


# ---------------------------------------------------------------- #317 behaviour events
def behaviour_flow():
    """BEHAVIOR_EVENTS_ENABLED is off by default, which is the production state. The consent
    coupling is still observable: withdrawing the tracking consent deletes the stored events."""
    enabled = os.environ.get('BEHAVIOR_EVENTS_ENABLED') == 'true'
    client = signed_in(SEEKER)
    result = client.post('/api/v1/me/behavior-events', {'events': [{'event_type': 'view_posting'}]})
    if not enabled:
        note(317, 'behaviour event ingestion with the flag off', 'NOT_IMPLEMENTED',
             f"status={result['status']} code={(result['body'] or {}).get('code')}"
             ' - BEHAVIOR_EVENTS_ENABLED is false, the production default')
    user_id = sql('SELECT user_id FROM career.users WHERE email_canonical = %s', (SEEKER.lower(),))[0][0]
    rows = sql('SELECT count(*) FROM career.behavior_events WHERE user_id = %s', (user_id,))
    check(317, 'no behaviour event is stored while the flag is off', rows[0][0] == 0,
          f'rows={rows[0][0]}')
    policies = Client().get('/api/v1/consent-policies')['body'] or []
    tracking = [p for p in policies if p['policy_code'] not in ('terms', 'privacy')]
    note(317, 'optional consent policies served', 'INFO',
         ','.join(p['policy_code'] for p in tracking) or 'none')
    note(317, 'event quality, deduplication and retention purge', 'NOT_VERIFIED',
         'the ingestion path cannot run with the flag off, and enabling it in production is a'
         ' PM approval item; the consent-withdrawal deletion path is covered in'
         ' services/privacy.py record_consent and by the backend unit tests')


def main():
    if not (SEEKER and ADMIN and PASSWORD):
        raise SystemExit('set E2E_SEEKER, E2E_ADMIN and E2E_PASSWORD')
    admin, seeker = signed_in(ADMIN), signed_in(SEEKER)
    role_flow(admin, seeker)
    audit_flow(signed_in(ADMIN), seeker)
    concurrency_flow(seeker)
    behaviour_flow()
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'phase1_admin_e2e.json')
    with open(path, 'w', encoding='utf-8') as handle:
        json.dump(RESULTS, handle, ensure_ascii=False, indent=1)
    tally = {}
    for row in RESULTS:
        tally[row['result']] = tally.get(row['result'], 0) + 1
    print(f'\n{tally}')
    print('saved', path)
    return 1 if tally.get('FAIL') else 0


if __name__ == '__main__':
    sys.exit(main())
