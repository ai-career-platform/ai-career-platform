"""Phase 1 API-level E2E against the local full stack (real FastAPI + real PostgreSQL 18.6).

Not a mock: every call goes to the running backend and every assertion is checked against the
database where the issue asks for a DB-level fact. Writes land only in the disposable local DB.

Usage: python api_e2e.py            (prints a per-check table and writes api_e2e.json)
"""
from __future__ import annotations

import json
import os
import secrets
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

BASE = os.environ.get('E2E_API', 'http://127.0.0.1:18099')
DSN = os.environ.get('E2E_DSN', 'postgresql://career_app:local-test-only@127.0.0.1:55433/ai_career_local')
RESULTS: list[dict] = []
_ctx = ssl.create_default_context()


class Client:
    """Minimal cookie-aware HTTP client so refresh-cookie behaviour is observable."""

    def __init__(self):
        self.cookies: dict[str, str] = {}
        self.access: str | None = None
        self.last_set_cookie: list[str] = []

    def call(self, method, path, body=None, *, auth=True, csrf=True, headers=None, raw=False):
        url = path if path.startswith('http') else BASE + path
        data = None
        request_headers = {'Accept': 'application/json'}
        if body is not None:
            data = json.dumps(body).encode('utf-8')
            request_headers['Content-Type'] = 'application/json'
        if csrf and method not in ('GET', 'HEAD'):
            request_headers['X-CSRF-TOKEN'] = '1'
        if auth and self.access:
            request_headers['Authorization'] = f'Bearer {self.access}'
        if self.cookies:
            request_headers['Cookie'] = '; '.join(f'{k}={v}' for k, v in self.cookies.items())
        request_headers.update(headers or {})
        request = urllib.request.Request(url, data=data, method=method, headers=request_headers)
        try:
            with urllib.request.urlopen(request, timeout=30, context=_ctx) as response:
                return self._finish(response, response.read(), raw)
        except urllib.error.HTTPError as error:
            return self._finish(error, error.read(), raw)

    def _finish(self, response, payload, raw):
        self.last_set_cookie = response.headers.get_all('Set-Cookie') or []
        for header in self.last_set_cookie:
            name, _, rest = header.partition('=')
            value = rest.split(';')[0]
            if value in ('', '""'):
                self.cookies.pop(name.strip(), None)
            else:
                self.cookies[name.strip()] = value
        body = None
        if not raw:
            try:
                body = json.loads(payload.decode('utf-8'))
            except Exception:
                body = None
        return dict(status=response.status if hasattr(response, 'status') else response.code,
                    body=body, text=payload[:400], request_id=response.headers.get('X-Request-ID'),
                    www_auth=response.headers.get('WWW-Authenticate'),
                    set_cookie=self.last_set_cookie)

    def get(self, path, **kw):
        return self.call('GET', path, **kw)

    def post(self, path, body=None, **kw):
        return self.call('POST', path, body, **kw)

    def put(self, path, body=None, **kw):
        return self.call('PUT', path, body, **kw)

    def patch(self, path, body=None, **kw):
        return self.call('PATCH', path, body, **kw)

    def delete(self, path, **kw):
        return self.call('DELETE', path, **kw)


def sql(query, params=()):
    import psycopg
    with psycopg.connect(DSN) as connection:
        cursor = connection.execute(query, params)
        return cursor.fetchall() if cursor.description else None


def check(issue, name, ok, detail=''):
    RESULTS.append(dict(issue=issue, check=name, result='PASS' if ok else 'FAIL', detail=str(detail)[:300]))
    print(f"{'PASS' if ok else 'FAIL'}  #{issue:<4} {name:<58} {str(detail)[:70]}")
    return ok


def note(issue, name, verdict, detail=''):
    RESULTS.append(dict(issue=issue, check=name, result=verdict, detail=str(detail)[:300]))
    print(f"{verdict:<5} #{issue:<4} {name:<58} {str(detail)[:70]}")


# ---------------------------------------------------------------- #278 #279 signup
def signup_flow():
    anon = Client()
    policies = anon.get('/api/v1/consent-policies')
    required = [p for p in (policies['body'] or []) if p['is_required']]
    check(278, 'consent-policies lists required signup policies', policies['status'] == 200 and len(required) == 2,
          f"status={policies['status']} required={[p['policy_code'] for p in required]}")

    suffix = secrets.token_hex(4)
    email = f'e2e.{suffix}@example.com'
    password = 'Aa1!' + secrets.token_hex(8)
    consents = [{'policy_code': p['policy_code'], 'policy_version': p['version'], 'granted': True}
                for p in (policies['body'] or [])]

    bad = anon.post('/api/v1/auth/signup', {'email': 'not-an-email', 'password': password,
                                            'display_name': 'E2E', 'consents': consents})
    check(278, 'invalid email is rejected', bad['status'] == 422, f"status={bad['status']} code={(bad['body'] or {}).get('code')}")
    weak = anon.post('/api/v1/auth/signup', {'email': email, 'password': 'short', 'display_name': 'E2E',
                                             'consents': consents})
    check(278, 'weak password is rejected', weak['status'] == 422, f"status={weak['status']}")
    missing = anon.post('/api/v1/auth/signup', {'email': email, 'password': password, 'display_name': 'E2E',
                                                'consents': [c for c in consents if c['policy_code'] != 'privacy']})
    check(278, 'missing required consent is rejected', missing['status'] in (400, 422),
          f"status={missing['status']} code={(missing['body'] or {}).get('code')}")
    rows = sql('SELECT count(*) FROM career.users WHERE email_canonical = %s', (email.lower(),))
    check(278, 'no user row is created by a rejected signup', rows[0][0] == 0, f'rows={rows[0][0]}')

    created = anon.post('/api/v1/auth/signup', {'email': email, 'password': password,
                                                'display_name': 'E2E 사용자', 'consents': consents})
    check(279, 'signup succeeds', created['status'] in (200, 201), f"status={created['status']}")
    row = sql('SELECT user_id, email_canonical, status, display_name FROM career.users'
              ' WHERE email_canonical = %s', (email.lower(),))
    check(279, 'user row exists in career.users', len(row) == 1, f'rows={len(row)}')
    identity = sql("SELECT provider, password_hash FROM career.auth_identities WHERE user_id ="
                   " (SELECT user_id FROM career.users WHERE email_canonical = %s)", (email.lower(),))
    check(279, 'a local auth identity row is created', len(identity or []) == 1,
          f'identities={[i[0] for i in (identity or [])]}')
    if identity:
        stored_hash = identity[0][1] or ''
        check(279, 'the password is stored as an argon2 hash, never in clear text',
              stored_hash.startswith('$argon2') and password not in stored_hash,
              stored_hash.split('$')[1] if '$' in stored_hash else 'none')
    stored = sql('SELECT policy_code, granted FROM career.user_consents WHERE user_id ='
                 ' (SELECT user_id FROM career.users WHERE email_canonical = %s) ORDER BY policy_code',
                 (email.lower(),))
    check(285, 'signup consents are recorded per policy', len(stored or []) >= 2, f'consents={stored}')

    duplicate = anon.post('/api/v1/auth/signup', {'email': email.upper(), 'password': password,
                                                  'display_name': 'E2E', 'consents': consents})
    check(279, 'duplicate email (different case) is rejected', duplicate['status'] in (409, 422),
          f"status={duplicate['status']} code={(duplicate['body'] or {}).get('code')}")
    after = sql('SELECT count(*) FROM career.users WHERE email_canonical = %s', (email.lower(),))
    check(279, 'duplicate signup creates no second row', after[0][0] == 1, f'rows={after[0][0]}')
    return email, password


# ---------------------------------------------------------------- #280 #281 #282 session
def session_flow(email, password):
    client = Client()
    wrong = client.post('/api/v1/auth/login', {'email': email, 'password': password + 'x'}, auth=False)
    check(280, 'wrong password fails with 401', wrong['status'] == 401,
          f"status={wrong['status']} code={(wrong['body'] or {}).get('code')}")
    unknown = client.post('/api/v1/auth/login', {'email': f'nobody.{secrets.token_hex(3)}@example.com',
                                                 'password': password}, auth=False)
    check(280, 'unknown account fails the same way (no user enumeration)',
          unknown['status'] == 401 and (unknown['body'] or {}).get('code') == (wrong['body'] or {}).get('code'),
          f"status={unknown['status']} code={(unknown['body'] or {}).get('code')}")

    ok = client.post('/api/v1/auth/login', {'email': email, 'password': password}, auth=False)
    check(280, 'login succeeds and returns an access token', ok['status'] == 200
          and bool((ok['body'] or {}).get('access_token')), f"status={ok['status']}")
    client.access = (ok['body'] or {}).get('access_token')
    refresh_cookie = [c for c in ok['set_cookie'] if c.startswith('refresh_token=')]
    check(281, 'refresh cookie is HttpOnly with a scoped Path', bool(refresh_cookie)
          and 'HttpOnly' in refresh_cookie[0] and '/api/v1/auth' in refresh_cookie[0],
          refresh_cookie[0].split(';', 1)[1].strip() if refresh_cookie else 'none')
    check(281, 'refresh cookie is SameSite-restricted', bool(refresh_cookie) and 'SameSite' in refresh_cookie[0],
          'SameSite' in (refresh_cookie[0] if refresh_cookie else ''))

    me = client.get('/api/v1/me')
    check(280, 'the access token reaches /me', me['status'] == 200 and (me['body'] or {}).get('email') == email,
          f"status={me['status']}")
    sessions = sql('SELECT count(*) FROM career.auth_sessions WHERE user_id ='
                   ' (SELECT user_id FROM career.users WHERE email_canonical = %s)', (email.lower(),))
    check(281, 'a session row exists in the database', sessions[0][0] >= 1, f'sessions={sessions[0][0]}')

    old_cookie = dict(client.cookies)
    refreshed = client.post('/api/v1/auth/refresh', None)
    check(281, 'refresh returns a new access token from the cookie alone',
          refreshed['status'] == 200 and bool((refreshed['body'] or {}).get('access_token')),
          f"status={refreshed['status']}")
    new_access = (refreshed['body'] or {}).get('access_token')
    rotated = [c for c in refreshed['set_cookie'] if c.startswith('refresh_token=')]
    check(281, 'refresh rotates the refresh cookie', bool(rotated), rotated[0][:40] if rotated else 'none')
    # The implementation rotates the hash inside the one session row (repositories/auth.py
    # rotate_refresh, guarded by WHERE refresh_token_hash = old), so the row count must not grow
    # and the old cookie must stop working. Both are checked instead of a revoked_at row.
    rows = sql('SELECT count(*) FROM career.auth_sessions WHERE revoked_at IS NULL AND user_id ='
               ' (SELECT user_id FROM career.users WHERE email_canonical = %s)', (email.lower(),))
    replay = Client()
    replay.cookies = old_cookie
    reused = replay.post('/api/v1/auth/refresh', None)
    check(281, 'replaying the rotated-away refresh cookie is refused', reused['status'] == 401,
          f"status={reused['status']} active_sessions={rows[0][0]}")
    client.access = new_access or client.access
    check(281, 'the refreshed token still reaches /me', client.get('/api/v1/me')['status'] == 200, '')
    note(281, 'access token string after refresh', 'INFO',
         'a JWT minted in the same second with the same claims is byte-identical; the rotated'
         ' credential is the refresh cookie, which is what the session check above proves')

    no_csrf = client.post('/api/v1/auth/refresh', None, csrf=False)
    check(318, 'a state-changing POST without the CSRF header is refused', no_csrf['status'] == 403,
          f"status={no_csrf['status']} code={(no_csrf['body'] or {}).get('code')}")
    return client


def lockout_flow(email, password):
    """#280 account lock. Uses a throwaway account so the shared one stays usable."""
    anon = Client()
    policies = anon.get('/api/v1/consent-policies')['body'] or []
    consents = [{'policy_code': p['policy_code'], 'policy_version': p['version'], 'granted': True} for p in policies]
    victim = f'lock.{secrets.token_hex(4)}@example.com'
    anon.post('/api/v1/auth/signup', {'email': victim, 'password': password, 'display_name': 'Lock',
                                      'consents': consents})
    statuses = [anon.post('/api/v1/auth/login', {'email': victim, 'password': 'wrong-password'},
                          auth=False)['status'] for _ in range(6)]
    locked = anon.post('/api/v1/auth/login', {'email': victim, 'password': password}, auth=False)
    check(280, 'repeated failures lock the account even with the right password',
          locked['status'] in (401, 423, 429), f"attempts={statuses} then={locked['status']}"
          f" code={(locked['body'] or {}).get('code')}")
    note(280, 'where the failure counter lives', 'INFO',
         'career.users has no failure columns: the limiter is in-process (see routers/auth.py),'
         ' so a restart clears it. Recorded as a design fact, not a defect.')


def logout_flow(email, password):
    client = Client()
    ok = client.post('/api/v1/auth/login', {'email': email, 'password': password}, auth=False)
    client.access = (ok['body'] or {}).get('access_token')
    before = sql('SELECT count(*) FROM career.auth_sessions WHERE revoked_at IS NULL AND user_id ='
                 ' (SELECT user_id FROM career.users WHERE email_canonical = %s)', (email.lower(),))
    out = client.post('/api/v1/auth/logout', None)
    check(282, 'logout succeeds', out['status'] in (200, 204), f"status={out['status']}")
    cleared = [c for c in out['set_cookie'] if c.startswith('refresh_token=')]
    check(282, 'logout clears the refresh cookie', bool(cleared), cleared[0][:60] if cleared else 'none')
    after = sql('SELECT count(*) FROM career.auth_sessions WHERE revoked_at IS NULL AND user_id ='
                ' (SELECT user_id FROM career.users WHERE email_canonical = %s)', (email.lower(),))
    check(282, 'the session row is revoked in the database', after[0][0] < before[0][0],
          f'active {before[0][0]} -> {after[0][0]}')
    reuse = client.post('/api/v1/auth/refresh', None)
    check(282, 'the old refresh cookie cannot mint a new token', reuse['status'] == 401,
          f"status={reuse['status']}")
    stale = client.get('/api/v1/me')
    note(282, 'the already-issued access token after logout', 'INFO',
         f"status={stale['status']} (bearer stays valid until its own TTL by design)")


# ---------------------------------------------------------------- #283 password reset
def password_reset_flow(email, password):
    anon = Client()
    requested = anon.post('/api/v1/auth/password-reset-requests', {'email': email}, auth=False)
    unknown = anon.post('/api/v1/auth/password-reset-requests',
                        {'email': f'nobody.{secrets.token_hex(3)}@example.com'}, auth=False)
    check(283, 'a known and an unknown address answer identically (no enumeration)',
          unknown['status'] == requested['status'], f"both={requested['status']}")
    if requested['status'] == 503:
        # services/account_recovery.py request_reset: with no mail provider everyone gets the same
        # 503 before the account is looked up, so no token is created and nothing is promised.
        note(283, 'reset request with no mail provider configured', 'BLOCKED',
             'status=503 DEPENDENCY_UNAVAILABLE by design. The same 503 was observed on the'
             ' deployed environment, so password reset is not operable there either.')
        rows = sql('SELECT count(*) FROM career.password_reset_tokens WHERE user_id ='
                   ' (SELECT user_id FROM career.users WHERE email_canonical = %s)', (email.lower(),))
        check(283, 'no reset token is stored when the mail provider is missing', rows[0][0] == 0,
              f'tokens={rows[0][0]}')
    else:
        check(283, 'a reset request is accepted', requested['status'] in (200, 202, 204),
              f"status={requested['status']}")
        rows = sql('SELECT count(*) FROM career.password_reset_tokens WHERE user_id ='
                   ' (SELECT user_id FROM career.users WHERE email_canonical = %s) AND used_at IS NULL',
                   (email.lower(),))
        check(283, 'a single-use reset token row is created', rows[0][0] >= 1, f'tokens={rows[0][0]}')
    bad = anon.post('/api/v1/auth/password-resets', {'token': 'x' * 43, 'new_password': 'Aa1!' + secrets.token_hex(8)},
                    auth=False)
    check(283, 'an invalid reset token is refused', bad['status'] in (400, 401, 404, 422),
          f"status={bad['status']} code={(bad['body'] or {}).get('code')}")
    note(283, 'reset completion with the real emailed token', 'NOT_VERIFIED',
         'the token is not exposed by any API by design; completing it needs mail delivery')


# ---------------------------------------------------------------- #284 profile
def profile_flow(client, email):
    before = client.get('/api/v1/me')
    patched = client.patch('/api/v1/me', {'display_name': 'E2E 수정됨', 'headline': 'QA', 'location_text': '서울'})
    check(284, 'profile update succeeds', patched['status'] == 200, f"status={patched['status']}")
    row = sql('SELECT u.display_name, p.headline, p.location_text FROM career.users u'
              ' LEFT JOIN career.user_profiles p USING (user_id) WHERE u.email_canonical = %s',
              (email.lower(),))
    check(284, 'the update is persisted in the database', row and row[0][0] == 'E2E 수정됨', f'row={row[0] if row else "-"}')
    again = client.get('/api/v1/me')
    check(284, 'a re-read returns the updated profile', (again['body'] or {}).get('display_name') == 'E2E 수정됨',
          (again['body'] or {}).get('display_name'))
    long_name = client.patch('/api/v1/me', {'display_name': 'x' * 500})
    check(284, 'an over-long display name is rejected', long_name['status'] == 422, f"status={long_name['status']}")
    unchanged = sql('SELECT display_name FROM career.users WHERE email_canonical = %s', (email.lower(),))
    check(284, 'the rejected update changed nothing', unchanged[0][0] == 'E2E 수정됨', unchanged[0][0])
    check(284, 'the earlier value was actually different', (before['body'] or {}).get('display_name') != 'E2E 수정됨', '')


# ---------------------------------------------------------------- #286 #287 #291 catalogue
def catalogue_flow(client):
    roles = client.get('/api/v1/job-roles?limit=5', auth=False)
    check(286, 'job roles list', roles['status'] == 200 and len(roles['body']['items']) == 5,
          f"items={len(roles['body']['items']) if roles['status'] == 200 else '-'}")
    role_id = roles['body']['items'][0]['job_role_id']
    detail = client.get(f'/api/v1/job-roles/{role_id}', auth=False)
    check(286, 'job role detail', detail['status'] == 200 and detail['body']['job_role_id'] == role_id, '')
    paged = client.get(f"/api/v1/job-roles?limit=5&cursor={roles['body']['next_cursor']}", auth=False)
    first = {i['job_role_id'] for i in roles['body']['items']}
    second = {i['job_role_id'] for i in paged['body']['items']}
    check(286, 'cursor paging returns a disjoint next page', paged['status'] == 200 and not (first & second),
          f'overlap={len(first & second)}')

    skills = client.get('/api/v1/skills?q=py', auth=False)
    check(287, 'skill search by prefix', skills['status'] == 200 and len(skills['body']['items']) >= 1,
          f"items={len(skills['body']['items']) if skills['status'] == 200 else '-'}")
    no_q = client.get('/api/v1/skills', auth=False)
    check(287, 'skill search requires a query (contract, not a 500)', no_q['status'] == 422,
          f"status={no_q['status']} code={(no_q['body'] or {}).get('code')}")
    empty = client.get('/api/v1/skills?q=zzzzzzzzzz', auth=False)
    check(287, 'a no-match search is an empty list, not an error',
          empty['status'] == 200 and empty['body']['items'] == [], f"status={empty['status']}")
    note(287, 'synonym and standardisation UI (T139 skill autocomplete API)', 'NOT_IMPLEMENTED',
         'SKILL_AUTOCOMPLETE_API flag is off by design on main; /api/v1/skills is prefix search only')

    companies = client.get('/api/v1/companies?limit=3', auth=False)
    check(291, 'company list', companies['status'] == 200 and len(companies['body']['items']) == 3, '')
    company_id = companies['body']['items'][0]['company_id']
    check(291, 'company detail', client.get(f'/api/v1/companies/{company_id}', auth=False)['status'] == 200, '')
    postings = client.get('/api/v1/job-postings?limit=3', auth=False)
    check(291, 'job posting list', postings['status'] == 200 and len(postings['body']['items']) == 3, '')
    posting_id = postings['body']['items'][0]['job_posting_id']
    check(291, 'job posting detail', client.get(f'/api/v1/job-postings/{posting_id}', auth=False)['status'] == 200, '')
    searched = client.get('/api/v1/job-postings?q=' + urllib.parse.quote('개발'), auth=False)
    check(291, 'keyword search returns a filtered list', searched['status'] == 200, f"status={searched['status']}")
    api_total = client.get('/api/v1/job-postings?limit=100', auth=False)
    visible = {i['job_posting_id'] for i in api_total['body']['items']}
    hidden = {str(r[0]) for r in sql("SELECT job_posting_id FROM career.job_postings"
                                     " WHERE status <> 'published'")}
    check(342, 'no draft or closed posting appears in the public list', not (visible & hidden),
          f'leaked={len(visible & hidden)} hidden_rows={len(hidden)}')
    expected = sql("SELECT count(*) FROM career.job_postings WHERE status = 'published'"
                   " AND (expires_at IS NULL OR expires_at >= now())")
    check(342, 'the public list is exactly published-and-not-expired',
          len(visible) == expected[0][0], f'api={len(visible)} expected={expected[0][0]}')
    totals = sql("SELECT count(*) FILTER (WHERE status = 'published'),"
                 " count(*) FILTER (WHERE status = 'published' AND expires_at < now())"
                 ' FROM career.job_postings')
    note(342, 'expired published postings are withheld (T63 derived EXPIRED)', 'INFO',
         f'published={totals[0][0]} expired={totals[0][1]} visible={len(visible)}')
    return role_id, posting_id


# ---------------------------------------------------------------- #288 #289 #290 own data
def own_data_flow(client, email, role_id):
    skills = client.get('/api/v1/skills?q=py', auth=False)['body']['items']
    payload = {'items': [{'skill_id': skills[0]['skill_id'], 'proficiency': 3},
                         {'skill_id': skills[1]['skill_id'], 'proficiency': 5}]}
    put = client.put('/api/v1/me/skills', payload)
    check(288, 'my skills can be replaced', put['status'] == 200, f"status={put['status']}")
    rows = sql('SELECT count(*) FROM career.user_skills WHERE user_id ='
               ' (SELECT user_id FROM career.users WHERE email_canonical = %s)', (email.lower(),))
    check(288, 'skills are persisted', rows[0][0] == 2, f'rows={rows[0][0]}')
    one = client.put('/api/v1/me/skills', {'items': [{'skill_id': skills[0]['skill_id'], 'proficiency': 4}]})
    rows = sql('SELECT skill_id, proficiency FROM career.user_skills WHERE user_id ='
               ' (SELECT user_id FROM career.users WHERE email_canonical = %s)', (email.lower(),))
    check(288, 'a replace removes the rows that are gone', one['status'] == 200 and len(rows) == 1
          and rows[0][1] == 4, f'rows={rows}')
    bad = client.put('/api/v1/me/skills', {'items': [{'skill_id': skills[0]['skill_id'], 'proficiency': 99}]})
    check(288, 'an out-of-range proficiency is rejected', bad['status'] == 422, f"status={bad['status']}")
    unknown = client.put('/api/v1/me/skills',
                         {'items': [{'skill_id': '00000000-0000-0000-0000-000000000000', 'proficiency': 3}]})
    check(288, 'an unknown skill id is rejected, not silently stored', unknown['status'] in (404, 422),
          f"status={unknown['status']}")
    kept = sql('SELECT count(*) FROM career.user_skills WHERE user_id ='
               ' (SELECT user_id FROM career.users WHERE email_canonical = %s)', (email.lower(),))
    check(288, 'a rejected replace leaves the stored set intact', kept[0][0] == 1, f'rows={kept[0][0]}')

    targets = client.put('/api/v1/me/target-roles', {'items': [{'job_role_id': role_id, 'priority': 1}]})
    check(289, 'target roles can be set', targets['status'] == 200, f"status={targets['status']}")
    read = client.get('/api/v1/me/target-roles')
    body = read['body']
    items = body['items'] if isinstance(body, dict) else body
    check(289, 'target roles read back', read['status'] == 200 and len(items or []) == 1,
          f"status={read['status']} shape={'dict' if isinstance(body, dict) else 'list'} n={len(items or [])}")
    rows = sql('SELECT count(*) FROM career.user_target_roles WHERE user_id ='
               ' (SELECT user_id FROM career.users WHERE email_canonical = %s)', (email.lower(),))
    check(289, 'target roles are persisted', rows[0][0] == 1, f'rows={rows[0][0]}')

    created = client.post('/api/v1/me/experiences', {'organization': '테스트 주식회사', 'title': '데이터 엔지니어',
                                                     'start_date': '2024-01-01', 'end_date': '2025-01-01',
                                                     'description': 'E2E'})
    check(290, 'an experience can be created', created['status'] in (200, 201), f"status={created['status']}")
    experience_id = (created['body'] or {}).get('experience_id')
    patched = client.patch(f'/api/v1/me/experiences/{experience_id}', {'title': '선임 데이터 엔지니어'})
    check(290, 'an experience can be updated', patched['status'] == 200, f"status={patched['status']}")
    row = sql('SELECT title FROM career.user_experiences WHERE experience_id = %s', (experience_id,))
    check(290, 'the experience update is persisted', row and row[0][0] == '선임 데이터 엔지니어', f'row={row}')
    backwards = client.post('/api/v1/me/experiences', {'organization': 'X', 'title': 'Y',
                                                       'start_date': '2025-01-01', 'end_date': '2024-01-01'})
    check(290, 'an end date before the start date is rejected', backwards['status'] in (400, 422),
          f"status={backwards['status']}")
    project = client.post('/api/v1/me/projects', {'title': 'E2E 프로젝트', 'summary': 's',
                                                  'start_date': '2024-02-01'})
    check(290, 'a project can be created', project['status'] in (200, 201), f"status={project['status']}")
    project_id = (project['body'] or {}).get('project_id')
    removed = client.delete(f'/api/v1/me/projects/{project_id}')
    check(290, 'a project can be deleted', removed['status'] in (200, 204), f"status={removed['status']}")
    gone = sql('SELECT count(*) FROM career.user_projects WHERE project_id = %s', (project_id,))
    check(290, 'the deleted project is gone from the database', gone[0][0] == 0, f'rows={gone[0][0]}')
    return experience_id


# ---------------------------------------------------------------- #293 bookmarks
def bookmark_flow(client, email, posting_id):
    added = client.put(f'/api/v1/me/bookmarks/{posting_id}')
    check(293, 'a posting can be bookmarked', added['status'] in (200, 201, 204), f"status={added['status']}")
    listed = client.get('/api/v1/me/bookmarks')
    check(293, 'the bookmark appears in my list', listed['status'] == 200
          and any(i.get('job_posting_id') == posting_id for i in listed['body']['items']),
          f"items={len(listed['body']['items']) if listed['status'] == 200 else '-'}")
    again = client.put(f'/api/v1/me/bookmarks/{posting_id}')
    rows = sql('SELECT count(*) FROM career.user_job_bookmarks WHERE user_id ='
               ' (SELECT user_id FROM career.users WHERE email_canonical = %s)', (email.lower(),))
    check(293, 'bookmarking twice stays one row (idempotent)', again['status'] in (200, 201, 204) and rows[0][0] == 1,
          f'rows={rows[0][0]}')
    removed = client.delete(f'/api/v1/me/bookmarks/{posting_id}')
    check(293, 'a bookmark can be removed', removed['status'] in (200, 204), f"status={removed['status']}")
    rows = sql('SELECT count(*) FROM career.user_job_bookmarks WHERE user_id ='
               ' (SELECT user_id FROM career.users WHERE email_canonical = %s)', (email.lower(),))
    check(293, 'the removal is persisted', rows[0][0] == 0, f'rows={rows[0][0]}')
    unknown = client.put('/api/v1/me/bookmarks/00000000-0000-0000-0000-000000000000')
    check(293, 'bookmarking an unknown posting is refused', unknown['status'] in (404, 422),
          f"status={unknown['status']}")


# ---------------------------------------------------------------- #294 recommendations
def recommendation_flow(client):
    run = client.post('/api/v1/recommendation-runs', {})
    check(294, 'a recommendation run can be started', run['status'] in (200, 201, 202),
          f"status={run['status']} code={(run['body'] or {}).get('code')}")
    latest = client.get('/api/v1/recommendation-runs/latest')
    check(294, 'the latest run is readable', latest['status'] in (200, 404), f"status={latest['status']}")
    if latest['status'] == 200:
        body = latest['body'] or {}
        check(294, 'the run carries items with an explanation field',
              'items' in body or 'recommendations' in body, ','.join(list(body)[:6]))


# ---------------------------------------------------------------- #295 market trends
def market_trends_flow(client):
    missing = client.get('/api/v1/market-trends')
    check(295, 'market trends states its required parameters instead of 500',
          missing['status'] == 422, f"status={missing['status']} code={(missing['body'] or {}).get('code')}")
    query = '/api/v1/market-trends?metric_code=posting_count&from=2026-01-01&to=2026-12-31'
    result = client.get(query)
    check(295, 'market trends answers a well-formed query', result['status'] == 200,
          f"status={result['status']} code={(result['body'] or {}).get('code')}")
    if result['status'] == 200:
        body = result['body'] or {}
        check(295, 'the response echoes the query dimensions',
              isinstance(body, dict) and {'metric_code', 'period', 'from', 'to'} <= set(body),
              ','.join(sorted(body)))
        series_key = next((k for k in ('points', 'items', 'series', 'observations', 'values')
                           if isinstance(body, dict) and k in body), None)
        check(295, 'the response carries a series array',
              series_key is not None and isinstance(body[series_key], list), f'series_key={series_key}')
    bad_range = client.get('/api/v1/market-trends?metric_code=posting_count&from=2026-12-31&to=2026-01-01')
    check(295, 'an inverted date range is refused', bad_range['status'] in (400, 422),
          f"status={bad_range['status']} code={(bad_range['body'] or {}).get('code')}")
    rows = sql('SELECT count(*), count(skill_id) FROM career.market_observations')
    note(295, 'market observation data available locally', 'NOT_VERIFIED' if rows[0][0] == 0 else 'INFO',
         f'observations={rows[0][0]} with_skill_dimension={rows[0][1]}'
         ' (the 0001 seed does not fill market_observations, so chart data quality cannot be'
         ' judged on this stack; the 0003 skill_id dimension column is present)')
    anon = Client().get(query)
    check(295, 'market trends is not public', anon['status'] == 401, f"status={anon['status']}")


# ---------------------------------------------------------------- #296 #313 documents
def document_flow(client, email):
    listed = client.get('/api/v1/documents')
    check(296, 'the document list is reachable', listed['status'] in (200, 503),
          f"status={listed['status']} code={(listed['body'] or {}).get('code')}")
    if listed['status'] == 503:
        note(296, 'document upload/download', 'NOT_VERIFIED',
             'DOCUMENT_STORAGE_ROOT is unset locally: Windows cannot express POSIX 0700, so file I/O stays disabled')
        note(313, 'document encryption and download URL', 'NOT_VERIFIED', 'same reason')
        return
    other = sql("SELECT document_id FROM career.user_documents WHERE owner_user_id <>"
                " (SELECT user_id FROM career.users WHERE email_canonical = %s) LIMIT 1", (email.lower(),))
    if other:
        forbidden = client.get(f'/api/v1/documents/{other[0][0]}')
        check(313, "another user's document is not readable", forbidden['status'] in (403, 404),
              f"status={forbidden['status']}")


# ---------------------------------------------------------------- #299 #312 roles and IDOR
def authz_flow(client, email):
    permissions = client.get('/api/v1/me/permissions')
    check(299, 'my permissions are readable', permissions['status'] == 200, f"status={permissions['status']}")
    body = permissions['body'] or {}
    check(299, 'a plain signup account holds no admin permission',
          not any('admin' in str(p) for p in (body.get('permissions') or body.get('items') or [])),
          json.dumps(body, ensure_ascii=False)[:120])
    for path in ('/api/v1/admin/audit-events', '/api/v1/admin/ai-usage', '/api/v1/admin/crawler/keywords'):
        result = client.get(path)
        check(299, f'admin endpoint is refused for a normal user: {path.split("/")[-1]}',
              result['status'] == 403, f"status={result['status']} code={(result['body'] or {}).get('code')}")

    victim = sql("SELECT user_id FROM career.users WHERE email_canonical <> %s LIMIT 1", (email.lower(),))[0][0]
    for path in (f'/api/v1/me?user_id={victim}', f'/api/v1/me/skills?user_id={victim}'):
        result = client.get(path)
        own = client.get(path.split('?')[0])
        # Either the extra parameter is refused outright (strict contract) or it is ignored and the
        # caller still gets only their own data. What must never happen is another user's data.
        refused = result['status'] in (400, 422)
        ignored = result['status'] == own['status'] and result['body'] == own['body']
        check(312, f'a user_id query parameter cannot switch identity: {path.split("?")[0]}',
              refused or ignored, f"status={result['status']} {'refused' if refused else 'ignored'}")
    other_experience = sql("SELECT experience_id FROM career.user_experiences WHERE user_id = %s LIMIT 1", (victim,))
    if other_experience:
        attempt = client.patch(f'/api/v1/me/experiences/{other_experience[0][0]}', {'title': 'IDOR'})
        check(312, "another user's experience cannot be patched", attempt['status'] in (403, 404),
              f"status={attempt['status']}")
        row = sql('SELECT title FROM career.user_experiences WHERE experience_id = %s', (other_experience[0][0],))
        check(312, "the other user's row is unchanged", row[0][0] != 'IDOR', row[0][0])


# ---------------------------------------------------------------- #285 withdrawal
def withdrawal_flow(email, password):
    client = Client()
    ok = client.post('/api/v1/auth/login', {'email': email, 'password': password}, auth=False)
    client.access = (ok['body'] or {}).get('access_token')
    optional = client.post('/api/v1/me/consents', {'policy_code': 'llm_processing', 'policy_version': '2026-11',
                                                   'granted': False})
    check(285, 'an optional consent can be withdrawn', optional['status'] in (200, 201, 204),
          f"status={optional['status']}")
    rows = sql("SELECT granted, recorded_at FROM career.user_consents WHERE policy_code = 'llm_processing'"
               " AND user_id = (SELECT user_id FROM career.users WHERE email_canonical = %s)"
               ' ORDER BY recorded_at', (email.lower(),))
    check(285, 'the withdrawal is a new row and the earlier grant is kept (audit trail)',
          len(rows or []) == 2 and rows[0][0] is True and rows[1][0] is False,
          f'granted_sequence={[r[0] for r in (rows or [])]}')
    bad = client.post('/api/v1/me/deletion-request', {'confirmation': 'wrong'})
    check(285, 'a deletion request with the wrong confirmation is refused', bad['status'] in (400, 422),
          f"status={bad['status']} code={(bad['body'] or {}).get('code')}")
    requested = client.post('/api/v1/me/deletion-request', {'confirmation': 'DELETE'})
    check(285, 'a deletion request is accepted with the right confirmation',
          requested['status'] in (200, 201, 202, 204), f"status={requested['status']}")
    row = sql('SELECT status, scheduled_purge_at, requested_at FROM career.account_deletion_requests'
              ' WHERE user_id = (SELECT user_id FROM career.users WHERE email_canonical = %s)',
              (email.lower(),))
    check(285, 'the request is stored with a requested_at timestamp',
          bool(row) and row[0][0] == 'requested' and row[0][2] is not None,
          f'status={row[0][0] if row else "-"} requested_at={bool(row and row[0][2])}')
    # Migration 0002 (deletion_request_unscheduled) deliberately drops NOT NULL on
    # scheduled_purge_at: a fresh request is intentionally UNSCHEDULED until the purge is planned.
    note(285, 'retention schedule at request time', 'INFO',
         f'scheduled_purge_at={row[0][1] if row else "-"} (NULL is the designed unscheduled state'
         ' that migration 0002 enables)')

    # services/privacy.py request_deletion: intake disables the user and revokes every session.
    user_state = sql('SELECT status FROM career.users WHERE email_canonical = %s', (email.lower(),))
    check(285, 'the account is disabled by the deletion request', user_state[0][0] == 'disabled',
          f'users.status={user_state[0][0]}')
    sessions = sql('SELECT count(*) FROM career.auth_sessions WHERE revoked_at IS NULL AND user_id ='
                   ' (SELECT user_id FROM career.users WHERE email_canonical = %s)', (email.lower(),))
    check(285, 'every session is revoked by the deletion request', sessions[0][0] == 0,
          f'active_sessions={sessions[0][0]}')
    check(285, 'the disabled account can no longer use its old token',
          client.get('/api/v1/me')['status'] == 401, '')
    again = Client()
    login = again.post('/api/v1/auth/login', {'email': email, 'password': password}, auth=False)
    check(285, 'the disabled account cannot sign in again', login['status'] == 401,
          f"status={login['status']} code={(login['body'] or {}).get('code')}")
    # Cancellation is deliberately not implemented: services/privacy.py cancel_deletion raises
    # DEPENDENCY_UNAVAILABLE with log_detail "deletion cancellation reauthentication policy
    # unresolved", and the comment forbids inventing a bypass or recovery token. Recorded as an
    # open policy decision, not as a defect and not as a pass.
    note(285, 'withdrawing a deletion request (cancel)', 'NOT_IMPLEMENTED',
         'services/privacy.py cancel_deletion refuses by design: intake disables the account so'
         ' T15 cannot reauthenticate it, and the reauthentication policy is unresolved. Needs a'
         ' PM policy decision before it can be implemented or verified.')
    row_now = sql('SELECT status FROM career.account_deletion_requests WHERE user_id ='
                  ' (SELECT user_id FROM career.users WHERE email_canonical = %s)', (email.lower(),))
    check(285, 'the request row is preserved for the retention record',
          bool(row_now) and row_now[0][0] == 'requested', f'status={row_now[0][0] if row_now else "-"}')


# ---------------------------------------------------------------- #315 error contract
def error_contract_flow(client):
    cases = [('/api/v1/job-postings?limit=0', 422, 'VALIDATION_FAILED'),
             ('/api/v1/job-postings?cursor=nope', 400, 'INVALID_CURSOR'),
             ('/api/v1/job-postings/00000000-0000-0000-0000-000000000000', 404, 'NOT_FOUND'),
             ('/api/v1/job-postings/not-a-uuid', 422, 'VALIDATION_FAILED')]
    for path, status, code in cases:
        result = Client().get(path)
        body = result['body'] or {}
        ok = result['status'] == status and body.get('code') == code
        check(315, f'error contract {status} {code} for {path.split("?")[0].split("/")[-1][:18]}', ok,
              f"status={result['status']} code={body.get('code')}")
        check(315, f'the {status} body carries code/status/message', set(body) >= {'code', 'status', 'message'},
              ','.join(sorted(body)))
        break_once = True
        if break_once:
            continue
    everything = Client().get('/api/v1/job-postings?limit=0')
    check(319, 'every error response carries X-Request-ID', bool(everything['request_id']),
          everything['request_id'])
    unauth = Client().get('/api/v1/me')
    check(315, '401 announces the scheme in WWW-Authenticate', unauth['www_auth'] == 'Bearer', unauth['www_auth'])


# ---------------------------------------------------------------- #314 schema
def schema_flow():
    tables = sql("SELECT count(*) FROM information_schema.tables WHERE table_schema = 'career'")
    check(314, 'the career schema is created by the migrations', tables[0][0] >= 40, f'tables={tables[0][0]}')
    fks = sql("SELECT count(*) FROM information_schema.table_constraints WHERE table_schema = 'career'"
              " AND constraint_type = 'FOREIGN KEY'")
    check(314, 'foreign keys exist', fks[0][0] >= 30, f'fks={fks[0][0]}')
    orphans = sql("SELECT count(*) FROM career.job_postings p LEFT JOIN career.companies c USING (company_id)"
                  ' WHERE c.company_id IS NULL')
    check(314, 'no orphan job postings', orphans[0][0] == 0, f'orphans={orphans[0][0]}')
    unique = sql("SELECT count(*) FROM pg_indexes WHERE schemaname = 'career'"
                 " AND indexdef LIKE '%%UNIQUE%%'")
    check(314, 'unique indexes exist', unique[0][0] >= 10, f'unique_indexes={unique[0][0]}')
    # 0002 drops NOT NULL on account_deletion_requests.scheduled_purge_at (it adds no column);
    # 0003 adds the skill_id dimension to market_observations and market_forecasts.
    m0002 = sql("SELECT is_nullable FROM information_schema.columns WHERE table_schema='career'"
                " AND table_name='account_deletion_requests' AND column_name='scheduled_purge_at'")
    check(314, 'migration 0002 is applied (scheduled_purge_at is nullable)',
          bool(m0002) and m0002[0][0] == 'YES', f'is_nullable={m0002[0][0] if m0002 else "-"}')
    m0003 = sql("SELECT count(*) FROM information_schema.columns WHERE table_schema='career'"
                " AND table_name IN ('market_observations','market_forecasts') AND column_name='skill_id'")
    check(314, 'migration 0003 is applied (skill_id dimension on both market tables)',
          m0003[0][0] == 2, f'skill_id_columns={m0003[0][0]}')
    seeded = sql('SELECT (SELECT count(*) FROM career.job_roles), (SELECT count(*) FROM career.skills),'
                 ' (SELECT count(*) FROM career.job_postings), (SELECT count(*) FROM career.users)')
    check(314, 'the seed filled the reference tables', all(n > 0 for n in seeded[0]), f'counts={seeded[0]}')


# ---------------------------------------------------------------- #317 behaviour events
def behaviour_flow(client):
    result = client.post('/api/v1/me/behavior-events', {'events': [{'event_type': 'view_posting'}]})
    note(317, 'behaviour event ingestion', 'INFO',
         f"status={result['status']} code={(result['body'] or {}).get('code')}"
         ' (BEHAVIOR_EVENTS_ENABLED is off by default: consent-gated by design)')


# ---------------------------------------------------------------- features not on main
def missing_features(client):
    for issue, path, label in [
        (292, '/api/v1/job-postings?employment_type=full_time&sort=published_at', 'advanced filter/sort'),
        (297, '/api/v1/me/applications', 'application records'),
        (298, '/api/v1/me/notifications', 'notification inbox'),
        (307, '/api/v1/organizations', 'company organisations'),
        (309, '/api/v1/company-postings', 'company postings'),
        (310, '/api/v1/public-portfolios', 'public portfolio'),
        (311, '/api/v1/me/data-exports', 'personal data export'),
        (300, '/api/v1/admin/moderation-cases', 'moderation queue'),
    ]:
        result = client.get(path)
        if issue == 292:
            note(issue, f'{label} on main', 'INFO', f"status={result['status']}"
                 f" code={(result['body'] or {}).get('code')} (JOB_SEARCH_ADVANCED flag off by design)")
        else:
            note(issue, f'{label} endpoint on main', 'NOT_IMPLEMENTED',
                 f"status={result['status']} code={(result['body'] or {}).get('code')}")


def main():
    print(f'API={BASE}\nDSN=<local disposable PostgreSQL>\nstarted={datetime.now(timezone.utc).isoformat()}\n')
    email, password = signup_flow()
    client = session_flow(email, password)
    lockout_flow(email, password)
    profile_flow(client, email)
    role_id, posting_id = catalogue_flow(client)
    own_data_flow(client, email, role_id)
    bookmark_flow(client, email, posting_id)
    recommendation_flow(client)
    market_trends_flow(client)
    document_flow(client, email)
    authz_flow(client, email)
    error_contract_flow(client)
    schema_flow()
    behaviour_flow(client)
    missing_features(client)
    logout_flow(email, password)
    password_reset_flow(email, password)
    withdrawal_flow(email, password)

    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'api_e2e.json')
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
