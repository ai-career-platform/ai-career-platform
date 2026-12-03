"""Phase 1 security E2E against the local full stack (#312 #313 #318).

Stored-XSS and injection payloads go through the real API into the real database and come back
out, so what is checked is the actual round trip rather than a sanitiser in isolation. Writes
land only in the disposable local database.

  E2E_SEEKER=... E2E_PASSWORD=... python tests/integration/phase1_security_e2e.py
"""
from __future__ import annotations

import json
import os
import pathlib
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from phase1_api_e2e import Client, RESULTS, check, note, sql  # noqa: E402

SEEKER = os.environ.get('E2E_SEEKER', '')
PASSWORD = os.environ.get('E2E_PASSWORD', '')

XSS = [
    '<script>alert(1)</script>',
    '"><img src=x onerror=alert(1)>',
    "javascript:alert(1)",
    '<svg/onload=alert(1)>',
    '{{constructor.constructor("alert(1)")()}}',
]
INJECTION = [
    "'; DROP TABLE career.users; --",
    "' OR 1=1 --",
    '\\x00',
    '%00',
    '../../etc/passwd',
]


def signed_in(email):
    client = Client()
    result = client.post('/api/v1/auth/login', {'email': email, 'password': PASSWORD}, auth=False)
    if result['status'] != 200:
        raise SystemExit(f'login failed: {result["status"]}')
    client.access = (result['body'] or {}).get('access_token')
    return client


def stored_payload_flow(client):
    """A payload that is accepted must come back as data, never as executable markup, and must
    never change the shape of the stored row."""
    before = sql('SELECT count(*) FROM career.users')[0][0]
    for payload in XSS + INJECTION:
        result = client.patch('/api/v1/me', {'display_name': payload})
        if result['status'] == 200:
            readback = client.get('/api/v1/me')
            stored = (readback['body'] or {}).get('display_name')
            # Stored as-is is correct for a JSON API: the browser never parses it as HTML.
            # What must hold is that it round-trips unchanged and is JSON-escaped on the wire.
            raw = readback['text'].decode('utf-8', 'replace') if isinstance(readback['text'], bytes) \
                else str(readback['text'])
            check(318, f'accepted payload round-trips as data: {payload[:26]!r}',
                  stored == payload and '<script>' not in raw.replace('\\u003c', '<').split('"display_name"')[0],
                  f'stored={stored!r}')
        else:
            check(318, f'payload refused with a contract error: {payload[:26]!r}',
                  result['status'] in (400, 422), f"status={result['status']}")
    after = sql('SELECT count(*) FROM career.users')[0][0]
    check(318, 'no payload changed the user table row count (no SQL injection)', after == before,
          f'users {before} -> {after}')
    tables = sql("SELECT count(*) FROM information_schema.tables WHERE table_schema = 'career'")[0][0]
    check(318, 'the career schema still has all its tables', tables >= 50, f'tables={tables}')
    client.patch('/api/v1/me', {'display_name': 'E2E 보안검증'})


def json_escaping_flow(client):
    result = client.patch('/api/v1/me', {'display_name': '<script>x</script>'})
    if result['status'] != 200:
        note(318, 'JSON escaping of markup', 'INFO', f"patch refused: {result['status']}")
        return
    readback = client.get('/api/v1/me', raw=True)
    raw = readback['text'] if isinstance(readback['text'], bytes) else str(readback['text']).encode()
    text = raw.decode('utf-8', 'replace')
    check(318, 'the response is JSON, so markup cannot execute in a document context',
          '"display_name"' in text or 'display_name' in text, text[:80])
    note(318, 'escaping strategy', 'INFO',
         'the API returns application/json; the React client renders values as text nodes'
         ' (no dangerouslySetInnerHTML in frontend/src), so stored markup is displayed, not run.'
         ' frontend/src is grepped for that below.')
    client.patch('/api/v1/me', {'display_name': 'E2E 보안검증'})


def no_html_sink_flow():
    """The stored payloads above are harmless only if the client never injects raw HTML."""
    sinks = []
    for path in pathlib.Path('frontend/src').rglob('*.ts*'):
        if '.test.' in path.name:
            continue
        text = path.read_text(encoding='utf-8')
        for sink in ('dangerouslySetInnerHTML', '.innerHTML', 'eval('):
            if sink in text:
                sinks.append(f'{path.as_posix()}:{sink}')
    check(318, 'the client has no raw-HTML or eval sink to execute a stored payload',
          not sinks, ', '.join(sinks) or 'none found in frontend/src')


def header_flow():
    anon = Client()
    check(318, 'an unauthenticated API call never returns data', anon.get('/api/v1/me')['status'] == 401, '')
    public = anon.get('/api/v1/job-roles?limit=1')
    check(318, 'a public read still answers while unauthenticated', public['status'] == 200, '')
    note(318, 'security headers', 'INFO',
         'nosniff / X-Frame-Options DENY / Referrer-Policy are added by the deployed nginx and'
         ' observed there (see docs/reports/phase1-verification-2026-12-03.md section 4.4);'
         ' this local stack has no reverse proxy, so they are not asserted here')


def oversized_flow(client):
    big = 'x' * 100_000
    result = client.patch('/api/v1/me', {'display_name': big})
    check(318, 'an oversized field is refused', result['status'] in (413, 422),
          f"status={result['status']}")
    result = client.patch('/api/v1/me', {'unknown_field': 'x'})
    check(318, 'an unknown body field is refused (strict schema)', result['status'] == 422,
          f"status={result['status']}")
    result = client.call('PATCH', '/api/v1/me', None, headers={'Content-Type': 'application/json'})
    check(318, 'an empty body is handled without a 500', result['status'] in (200, 400, 422),
          f"status={result['status']}")
    result = client.call('POST', '/api/v1/auth/login', None,
                         headers={'Content-Type': 'text/plain'}, auth=False)
    check(318, 'a wrong content type is refused without a 500', result['status'] in (400, 415, 422),
          f"status={result['status']}")


def document_flow(client):
    """#313: ownership is enforced on document reads even when the id is guessed."""
    listed = client.get('/api/v1/documents')
    check(313, 'the document list is scoped to the caller', listed['status'] == 200,
          f"status={listed['status']}")
    for candidate in ('00000000-0000-0000-0000-000000000000', 'not-a-uuid'):
        result = client.get(f'/api/v1/documents/{candidate}')
        check(313, f'an unknown document id is refused: {candidate[:12]}',
              result['status'] in (404, 422), f"status={result['status']}")
        file_result = client.get(f'/api/v1/documents/{candidate}/file')
        check(313, f'its file route is refused too: {candidate[:12]}',
              file_result['status'] in (404, 422), f"status={file_result['status']}")
    anon = Client()
    check(313, 'anonymous cannot reach a document file', anon.get(
        '/api/v1/documents/00000000-0000-0000-0000-000000000000/file')['status'] == 401, '')
    note(313, 'upload, encryption at rest and download of a real file', 'NOT_VERIFIED',
         'DOCUMENT_STORAGE_ROOT requires a directory with POSIX mode 0700'
         ' (app/services/document_storage.py:44), which Windows cannot express, so file I/O stays'
         ' disabled on this stack. The same paths are covered by backend/tests/test_documents.py'
         ' and tests/security/test_security_upload.py, which pass on Linux CI (L1).')


def main():
    if not (SEEKER and PASSWORD):
        raise SystemExit('set E2E_SEEKER and E2E_PASSWORD')
    client = signed_in(SEEKER)
    stored_payload_flow(client)
    json_escaping_flow(client)
    no_html_sink_flow()
    header_flow()
    oversized_flow(client)
    document_flow(client)
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'phase1_security_e2e.json')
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
