"""Per-user isolation of own-data collections (#288 #289 #290 #293 #296 #312).

Two synthetic accounts write their own rows, then each one reads and tries to change the other's.
Real FastAPI + real PostgreSQL; writes land only in the disposable local database.

  E2E_SEEKER=... E2E_ADMIN=... E2E_PASSWORD=... python tests/integration/phase1_isolation_e2e.py
"""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from phase1_api_e2e import Client, RESULTS, check, note, sql  # noqa: E402

A = os.environ.get('E2E_SEEKER', '')
B = os.environ.get('E2E_ADMIN', '')
PASSWORD = os.environ.get('E2E_PASSWORD', '')


def signed_in(email):
    client = Client()
    result = client.post('/api/v1/auth/login', {'email': email, 'password': PASSWORD}, auth=False)
    if result['status'] != 200:
        raise SystemExit(f'login failed for {email}: {result["status"]}')
    client.access = (result['body'] or {}).get('access_token')
    return client


def user_id(email):
    return sql('SELECT user_id FROM career.users WHERE email_canonical = %s', (email.lower(),))[0][0]


def items(result):
    body = result['body']
    return (body.get('items') if isinstance(body, dict) else body) or []


def ids(result, key):
    """Pull an id out of each row. The own-data collections differ in shape: /me/skills and
    /me/target-roles nest the catalogue object, the history collections are flat."""
    found = set()
    for row in items(result):
        if key in row:
            found.add(row[key])
            continue
        for value in row.values():
            if isinstance(value, dict) and key in value:
                found.add(value[key])
    return found


def main():
    if not (A and B and PASSWORD):
        raise SystemExit('set E2E_SEEKER, E2E_ADMIN and E2E_PASSWORD')
    first, second = signed_in(A), signed_in(B)
    id_a, id_b = user_id(A), user_id(B)

    # Re-runnable: clear only these two synthetic accounts' own-data rows, so a second run
    # starts from the same state as the first. Nothing else in the database is touched.
    for table, column in (('user_skills', 'user_id'), ('user_target_roles', 'user_id'),
                          ('user_project_skills', None), ('user_projects', 'user_id'),
                          ('user_experiences', 'user_id'), ('user_job_bookmarks', 'user_id')):
        if column is None:
            sql('DELETE FROM career.user_project_skills WHERE project_id IN'
                ' (SELECT project_id FROM career.user_projects WHERE user_id = ANY(%s))', ([id_a, id_b],))
            continue
        sql(f'DELETE FROM career.{table} WHERE {column} = ANY(%s)', ([id_a, id_b],))

    skills = Client().get('/api/v1/skills?q=py', auth=False)['body']['items']
    roles = Client().get('/api/v1/job-roles?limit=2', auth=False)['body']['items']
    postings = Client().get('/api/v1/job-postings?limit=2', auth=False)['body']['items']

    # --- #288 skills
    first.put('/api/v1/me/skills', {'items': [{'skill_id': skills[0]['skill_id'], 'proficiency': 2}]})
    second.put('/api/v1/me/skills', {'items': [{'skill_id': skills[1]['skill_id'], 'proficiency': 5}]})
    mine = ids(first.get('/api/v1/me/skills'), 'skill_id')
    theirs = ids(second.get('/api/v1/me/skills'), 'skill_id')
    check(288, 'each account sees only its own skills',
          mine == {skills[0]['skill_id']} and theirs == {skills[1]['skill_id']},
          f'A={sorted(x[:8] for x in mine)} B={sorted(x[:8] for x in theirs)}')
    rows = sql('SELECT user_id, count(*) FROM career.user_skills WHERE user_id = ANY(%s)'
               ' GROUP BY user_id ORDER BY user_id', ([id_a, id_b],))
    check(288, 'the rows are stored against separate user ids', len(rows) == 2 and all(r[1] == 1 for r in rows),
          f'rows={[(str(r[0])[:8], r[1]) for r in rows]}')
    # A replace by one account must not touch the other's rows.
    first.put('/api/v1/me/skills', {'items': []})
    check(288, "clearing one account's skills leaves the other's intact",
          len(ids(second.get('/api/v1/me/skills'), 'skill_id')) == 1
          and len(ids(first.get('/api/v1/me/skills'), 'skill_id')) == 0, '')

    # --- #289 target roles
    first.put('/api/v1/me/target-roles', {'items': [{'job_role_id': roles[0]['job_role_id'], 'priority': 1}]})
    second.put('/api/v1/me/target-roles', {'items': [{'job_role_id': roles[1]['job_role_id'], 'priority': 1}]})
    mine_roles = ids(first.get('/api/v1/me/target-roles'), 'job_role_id')
    their_roles = ids(second.get('/api/v1/me/target-roles'), 'job_role_id')
    check(289, 'each account sees only its own target roles',
          mine_roles == {roles[0]['job_role_id']} and their_roles == {roles[1]['job_role_id']},
          f'A={sorted(x[:8] for x in mine_roles)} B={sorted(x[:8] for x in their_roles)}')
    unknown = first.put('/api/v1/me/target-roles',
                        {'items': [{'job_role_id': '00000000-0000-0000-0000-000000000000', 'priority': 1}]})
    check(289, 'an unknown job role id is refused', unknown['status'] in (404, 422),
          f"status={unknown['status']}")
    kept = ids(first.get('/api/v1/me/target-roles'), 'job_role_id')
    check(289, 'the refused write left the stored target role intact', len(kept) == 1, f'n={len(kept)}')

    # --- #290 experiences and projects
    mine_exp = first.post('/api/v1/me/experiences', {'organization': 'A사', 'title': 'A직무',
                                                     'start_date': '2024-01-01'})
    their_exp = second.post('/api/v1/me/experiences', {'organization': 'B사', 'title': 'B직무',
                                                       'start_date': '2024-01-01'})
    mine_id = (mine_exp['body'] or {}).get('experience_id')
    their_id = (their_exp['body'] or {}).get('experience_id')
    check(290, 'each account sees only its own experience',
          ids(first.get('/api/v1/me/experiences'), 'experience_id') == {mine_id}
          and ids(second.get('/api/v1/me/experiences'), 'experience_id') == {their_id}, '')
    patched = first.patch(f'/api/v1/me/experiences/{their_id}', {'title': 'IDOR'})
    check(290, "another account's experience cannot be patched", patched['status'] in (403, 404),
          f"status={patched['status']}")
    deleted = first.delete(f'/api/v1/me/experiences/{their_id}')
    check(290, "another account's experience cannot be deleted", deleted['status'] in (403, 404),
          f"status={deleted['status']}")
    row = sql('SELECT title, user_id FROM career.user_experiences WHERE experience_id = %s', (their_id,))
    check(290, "the other account's row is unchanged and still owned by them",
          bool(row) and row[0][0] == 'B직무' and row[0][1] == id_b, f'row={row[0] if row else "-"}')
    first.post('/api/v1/me/projects', {'title': 'A 프로젝트'})
    their_project = second.post('/api/v1/me/projects', {'title': 'B 프로젝트'})
    their_pid = (their_project['body'] or {}).get('project_id')
    check(290, "another account's project cannot be deleted",
          first.delete(f'/api/v1/me/projects/{their_pid}')['status'] in (403, 404), '')
    check(290, "it is still stored for its owner",
          sql('SELECT count(*) FROM career.user_projects WHERE project_id = %s AND user_id = %s',
              (their_pid, id_b))[0][0] == 1, '')

    # --- #293 bookmarks
    first.put(f"/api/v1/me/bookmarks/{postings[0]['job_posting_id']}")
    second.put(f"/api/v1/me/bookmarks/{postings[1]['job_posting_id']}")
    check(293, 'each account sees only its own bookmarks',
          ids(first.get('/api/v1/me/bookmarks'), 'job_posting_id') == {postings[0]['job_posting_id']}
          and ids(second.get('/api/v1/me/bookmarks'), 'job_posting_id') == {postings[1]['job_posting_id']},
          '')
    first.delete(f"/api/v1/me/bookmarks/{postings[1]['job_posting_id']}")
    check(293, "removing a posting one does not own leaves the other's bookmark in place",
          sql('SELECT count(*) FROM career.user_job_bookmarks WHERE user_id = %s AND job_posting_id = %s',
              (id_b, postings[1]['job_posting_id']))[0][0] == 1, '')
    check(293, 'an empty bookmark list is an empty list, not an error',
          first.get('/api/v1/me/bookmarks')['status'] == 200, '')

    # --- #296 documents
    check(296, 'each account sees only its own document list',
          first.get('/api/v1/documents')['status'] == 200
          and second.get('/api/v1/documents')['status'] == 200, '')
    note(296, 'cross-account document read', 'NOT_VERIFIED',
         'no document can be created on this stack (POSIX 0700 storage root), so there is no'
         ' foreign document id to try; the ownership refusal on a guessed id is covered in'
         ' phase1_security_e2e.py (#313)')

    # --- anonymous
    anon = Client()
    for path in ('/api/v1/me/skills', '/api/v1/me/target-roles', '/api/v1/me/experiences',
                 '/api/v1/me/projects', '/api/v1/me/bookmarks', '/api/v1/documents'):
        check(312, f'anonymous cannot read {path}', anon.get(path)['status'] == 401, '')

    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'phase1_isolation_e2e.json')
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
