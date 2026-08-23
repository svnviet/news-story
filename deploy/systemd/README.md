# news-story-auto-publish systemd units

Runs `backend/auto_publish_worker.py` (one non-blocking tick of
`pipeline/auto_publish/worker.py`) every 5 minutes. The auto-publish
settings page (`/auto-publish` in the frontend) only *stores* the global
schedule in MongoDB (`auto_publish_configs`, a single document -- not
per-category, since YouTube doesn't need topical consistency within a
channel) -- nothing runs on its own until this timer is installed and
enabled.

## Install

1. Edit `news-story-auto-publish.service` -- fix `User`, `Group`,
   `WorkingDirectory`, and the `.venv` path in `ExecStart` to match where
   this repo's `backend/` is actually checked out and its venv created.
2. Copy the env file:
   ```bash
   sudo mkdir -p /etc/news-story
   sudo cp news-story.env.example /etc/news-story/news-story.env
   sudo chmod 600 /etc/news-story/news-story.env
   # then edit /etc/news-story/news-story.env with real values
   ```
3. Install the units:
   ```bash
   sudo cp news-story-auto-publish.service news-story-auto-publish.timer /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now news-story-auto-publish.timer
   ```
4. Verify:
   ```bash
   systemctl list-timers | grep news-story
   sudo systemctl start news-story-auto-publish.service   # run one tick immediately
   sudo journalctl -u news-story-auto-publish.service -n 50
   ```

## Before enabling auto-publish on the settings page

`AUTO_PUBLISH_CONCURRENCY=1` in the env file assumes news-vimo-ai is sized
for one video generation at a time (see backend/settings/__init__.py's
comment on that setting, and news-vimo-ai's own README on its
single-process-worker limitation). Raise it only after that machine is
sized and tuned for more.
