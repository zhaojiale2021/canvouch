# Security policy

## Reporting a vulnerability

Please open a private security advisory on GitHub
(<https://github.com/zhaojiale2021/canvouch/security/advisories/new>)
or contact the maintainer. Do not open a public issue with exploitable details
before a fix is available.

## Deployment notes

- The web app has **no authentication by default** and binds to `127.0.0.1`
  in the launchers. Exposing it on a network is only safe behind an
  authenticated reverse proxy or with `CANVOUCH_API_TOKEN` set.
- When `CANVOUCH_API_TOKEN` is set, every `/api/*` request must send
  `X-API-Token: <token>` (or `Authorization: Bearer <token>`). The web UI
  stores the token in the browser's localStorage.
- Upload limits: `CANVOUCH_MAX_UPLOAD_MB` (per file, default 200) and
  `CANVOUCH_MAX_REQUEST_MB` (per request, default 400). Upload requests must
  send `Content-Length`; chunked uploads are rejected with 411 because the
  body cannot be metered before Starlette spools it.
- User-supplied signal regexes (`signals.checksum_pattern`, `rc_pattern`,
  `patterns_file`) run through the `regex` package with a 1-second per-match
  timeout; a runaway pattern aborts the run with a config error instead of
  stalling a worker. The web UI should still be treated as an operator tool.
- Uploaded traces are deleted when the job reaches a terminal state; only the
  rendered HTML report is retained (LRU, 20 runs).
- The job registry and report store are in-process. Run a single uvicorn
  worker unless you move them to shared storage.
