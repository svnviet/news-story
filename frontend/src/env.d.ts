/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_STORY_API_URL: string
  readonly VITE_STORY_API_TOKEN: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}

// Set by public/env.js, overwritten at container start by
// docker-entrypoint.sh so the built image is portable across deploys.
interface Window {
  __ENV__?: {
    STORY_API_URL?: string
    STORY_API_TOKEN?: string
    // Public path this app is mounted under behind a reverse proxy, e.g.
    // "/news-story" when served at http://host/news-story/ instead of the
    // origin root. Empty/unset means "served at the root" (dev default).
    // Vite's own asset base is still "/" (unset in vite.config.ts) --
    // only react-router's basename needs this, see main.tsx.
    BASE_PATH?: string
  }
}
