#!/bin/sh
# Runs automatically at container start (nginx:alpine's own entrypoint
# executes every executable *.sh under /docker-entrypoint.d/ before starting
# nginx). Writes STORY_API_URL/STORY_API_TOKEN into env.js so the same built
# image can point at a different story_intelligence API per deploy -- see
# public/env.js and src/api.ts.
set -eu

cat > /usr/share/nginx/html/env.js <<EOF
window.__ENV__ = {
  STORY_API_URL: "${STORY_API_URL:-}",
  STORY_API_TOKEN: "${STORY_API_TOKEN:-}",
}
EOF
