# Windows production setup (NSSM + nginx)

Windows equivalent of `deploy/systemd/` -- the API runs as an NSSM service
instead of a systemd unit, and there is currently no Windows equivalent of
the auto-publish timer set up (see "Not yet set up on Windows" below).

## What runs

| Component | How | Port | Notes |
|---|---|---:|---|
| story-api (`api.app:app`, uvicorn) | NSSM service `story-api` | 8003 | `deploy/windows/run-api.ps1` |
| Frontend | Static build, served by nginx | (via nginx) | `frontend/dist/`, see "Frontend build" below |

story-api also runs its own in-process background worker (feature
extraction -> clustering -> verification -> context) on an interval --
see `api/app.py`'s `lifespan`. Nothing separate needs scheduling for that
part; only auto-publish (below) is a genuinely separate job.

**Do not run more than one story-api instance against the same MongoDB
long-term.** Two were briefly running in parallel during initial setup on
this host (a leftover checkout and this one) -- harmless (idempotent
queues) but wasteful, and confusing to debug. The other checkout
(`C:\opt\news-story`) has since been removed; if you ever stand up a
second checkout for testing, tear it down (service + scheduled tasks +
nginx routes + env file) when you're done with it, not just the directory
-- see the git history around 2026-08-24 for exactly what that cleanup
involved if you need the checklist.

## Install / reinstall

Requires: the repo checked out, `.venv` created in `backend/` with
`requirements.txt` installed, an env file populated (see
`news-story.env.example` -- either a dedicated
`C:\ProgramData\news-story\news-story.env` or reusing news-collection's,
see `load-env.ps1`'s param default), and NSSM available (this host has it
at `%LOCALAPPDATA%\Microsoft\WinGet\Links\nssm.exe`).

From an elevated (Administrator) PowerShell:

```powershell
$nssm = "$env:LOCALAPPDATA\Microsoft\WinGet\Links\nssm.exe"
$repo = "C:\Users\Administrator\Desktop\news-story"   # adjust for wherever this is checked out

& $nssm install story-api "powershell.exe" "-NoProfile -ExecutionPolicy Bypass -File $repo\deploy\windows\run-api.ps1"
& $nssm set story-api AppDirectory "$repo\backend"
& $nssm set story-api Start SERVICE_AUTO_START
& $nssm set story-api AppStdout "$repo\backend\logs\story-api.log"
& $nssm set story-api AppStderr "$repo\backend\logs\story-api.log"
& $nssm set story-api AppRotateFiles 1
& $nssm set story-api AppRotateBytes 10485760
New-Item -ItemType Directory -Force "$repo\backend\logs" | Out-Null

Start-Service story-api
```

Restart after every pull: `Restart-Service story-api`.

Remove entirely: `Stop-Service story-api; & $nssm remove story-api confirm`.

## Frontend build

Two independent knobs, for two independent reasons:

- **`STORY_API_URL` / `BASE_PATH`** -- runtime, read from `public/env.js`
  at page load (see `src/main.tsx`, `src/api.ts`). Docker regenerates this
  file from env vars at container start (`docker-entrypoint.sh`); on
  Windows there's no such regeneration step, so `deploy/windows/build-frontend.ps1`
  patches `dist/env.js` directly after building.
- **`VITE_BASE_PATH`** -- build-time only (`vite.config.ts`'s `base`).
  Asset URLs (`<script src>`, `<link href>` in `index.html`) are baked in
  at build time and can't be changed afterward the way `env.js` can.

Root deployment (served at the domain root):

```powershell
.\deploy\windows\build-frontend.ps1
```

Path-prefixed deployment (e.g. `http://host/news-story/`, proxied through
nginx alongside other services on the same port):

```powershell
.\deploy\windows\build-frontend.ps1 -BasePath "/news-story/" -StoryApiUrl "/story-api"
```

**Run this from PowerShell, not Git Bash.** MSYS path translation mangles
a leading-slash value like `/news-story/` into a Windows path (observed:
`/news-story/` became `/Program Files/Git/news-story/`) before Vite ever
sees it -- the build silently "succeeds" with wrong asset URls and every
asset 404s. `(!) "base" option should start with a slash` in the build
output is the tell that this happened.

Never commit deployment-specific values into `frontend/public/env.js` or
hardcode a path into `vite.config.ts`'s `base` -- both are meant to stay
generic (root, empty `STORY_API_URL`) so a plain `npm run build`/Docker
image still works for a root deployment. Deployment-specific values live
only in the built `dist/env.js`, which is never committed.

## nginx routes (path-prefixed deployment only)

Not part of this repo -- lives in the host's own nginx config. Example,
serving this app under `/news-story/` on the same port as other services:

```nginx
location /news-story/ {
    alias C:/path/to/news-story/frontend/dist/;
    try_files $uri $uri/ /news-story/index.html;
}

location /story-api/ {
    proxy_pass http://127.0.0.1:8003/;   # trailing slash strips the /story-api/ prefix
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_read_timeout 60s;
}
```

After editing nginx's config: `nginx -t` to validate, then
`Restart-Service nginx` (a plain `nginx -s reload` can fail with "Access
is denied" if nginx runs as a Windows service under a different session).

## Not yet set up on Windows

`deploy/systemd/news-story-auto-publish.timer` (drains
`auto_publish_worker.py` every 5 minutes) has no Windows equivalent
currently installed. Without it, the `/auto-publish` settings page will
happily save a schedule that never actually runs. To add it, register a
Scheduled Task the same way `news-collection`'s
`deploy/windows/install-scheduled-tasks.ps1` does (`New-ScheduledTaskTrigger
-Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 5) ...`),
pointing at a `run-auto-publish.ps1` that loads the env file and runs
`python auto_publish_worker.py`.

## Known gotchas

- **A native command's exit code inside a `.ps1` does not automatically
  become the script's own exit code.** A scheduled task/service wrapper
  script that calls `python.exe ...` without an explicit
  `exit $LASTEXITCODE` at the end will report success to Task
  Scheduler/NSSM even when the inner command crashed. This is exactly
  what let a related news-collection scheduled task silently fail every
  run for 5+ days (2026-08-18 onward, `LastTaskResult: 0` throughout) --
  see that repo's `deploy/windows/README.md`. Always end a wrapper script
  with `exit $LASTEXITCODE` (or check `$LASTEXITCODE` explicitly) if
  anything should ever alert on it failing.
- **`nginx -s reload` can fail with "Access is denied"** when nginx runs
  as a Windows service (the reload signal's event handle belongs to a
  different session than an interactive shell can open, even as
  Administrator). Use `Restart-Service nginx` instead -- it briefly drops
  connections but reliably applies config changes.
