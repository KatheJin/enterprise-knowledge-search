# Workstation search API

The default `python -m eks` serves health probes. To enable the versioned API, use a verified development checkout with [active corpora](corpora.md), the current database revision and the existing bindings. Verify the API port is unused. Keep the process in the foreground, with exactly one worker. Stop it with Ctrl+C.

```powershell
$python = '.\.venv\Scripts\python.exe'
& $python -m tools.pair
& $python -m eks --library
```

The pairing command creates a separate 256-bit random web password in `.eks-bindings/web_login` once. Subsequent calls verify and reuse the local file. Keep it under private filesystem ACLs. Enter it only at the exact loopback address served by your own process. Never put the value in a URL, terminal command, log, screenshot or Git. Restart after an assignment change. Guard the entire checkout against untrusted local users.

## Contract

Use `http://127.0.0.1:8001` or the configured loopback port. Send JSON POST bodies with a known length up to 32 KiB. Responses have `Cache-Control: no-store`. The API rejects foreign hosts, origins, cross-site browser fetches and proxy-derived identities. There is no CORS allowlist or remote listener.

| Method and path | Inputs and result |
| --- | --- |
| POST `/api/v1/session` | A JSON `password` string returns an opaque bearer token and lifetime in seconds. Ten failed logins in a minute temporarily limit new logins. |
| DELETE `/api/v1/session` | Revoke the presented bearer token. |
| GET `/api/v1/corpora` | List the profile's currently readable scopes. A denied or unavailable scope is omitted. |
| GET `/api/v1/corpora/{id}` and `/api/v1/corpora/{id}/index-status` | Return ID, label, kind, live count, coverage, epoch, state and searchability. |
| POST `/api/v1/search` | Require `corpus` UUID and `query` up to 2,048 characters. Optional `top_k` from 1 to 50 defaults to 10. Optional exact `language`, `source` UUID and signed `cursor`. Return eligible hits and the next cursor. |
| GET `/api/v1/documents/{id}?corpus={id}` | Return the authorized current revision with body, language, title and locator. Compare the returned version with the hit before displaying. |

Except for login, send `Authorization: Bearer <session>`. Hold the token in memory only. Sessions expire in 30 minutes, on logout, process exit or eviction beyond 16 active sessions. A 401 requires a new login. A 403 indicates unavailable access or scope. Invalid requests return 400 or 422. Restart pagination on cursor rejection. Error responses omit rejected values. No database credentials or internal binding travel to the browser.

The password represents one trusted workstation reader profile with access to the configured assignments. It cannot manage scopes. Each operation resolves only those assignments, then uses the ordinary authorization, search and document services. A revoked database grant remains decisive with a valid web token. New sessions cannot undo a revocation. This deployment assumes a trusted OS account and local network stack. Production authentication, multi-user policy administration, credential rotation and TLS remain out of scope.

## Task 001G verification

With the API port free, run `python -m tools.web_check`. This command binds a private loopback socket before sending credentials, tests each real benchmark and releases its own server. Windows verified anonymous denial, login, coverage, two distinct pages, current detail, cursor rejection, CLI parity and logout. `python -m pytest -q` passed 157 tests and 7 subtests. The [synthetic API cases](../tests/application/test_web.py) include independent revocation, foreign scopes, origin checks, limits, expiry and redaction.
