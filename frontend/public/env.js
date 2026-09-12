// Dev/default runtime config. In Docker, docker-entrypoint.sh overwrites this
// file at container start from STORY_API_URL/STORY_API_TOKEN env vars, so the
// same built image can point at a different story_intelligence API per
// deploy without a rebuild (Vite's import.meta.env is baked in at build
// time, which doesn't work for that). Empty values here mean "fall back to
// VITE_STORY_API_URL from .env" -- see src/api.ts.
window.__ENV__ = {
  STORY_API_URL: 'http://127.0.0.1:8002',
  STORY_API_TOKEN: '',
  BASE_PATH: '',
}
