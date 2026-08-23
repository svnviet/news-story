#!/bin/sh
# Runs automatically at container start (nginx:alpine's own entrypoint
# executes every executable *.sh under /docker-entrypoint.d/ before starting
# nginx). Writes STORY_API_URL/STORY_API_TOKEN/BASE_PATH into env.js so the
# same built image can point at a different story_intelligence API, and be
# mounted under a different reverse-proxy path prefix, per deploy -- see
# public/env.js and src/api.ts / src/main.tsx.
set -eu

cat > /usr/share/nginx/html/env.js <<EOF
window.__ENV__ = {
  STORY_API_URL: "${STORY_API_URL:-}",
  STORY_API_TOKEN: "${STORY_API_TOKEN:-}",
  BASE_PATH: "${BASE_PATH:-}",
}
EOF
