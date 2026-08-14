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
  }
}
