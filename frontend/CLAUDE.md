# Frontend boundary

Talks to exactly one backend: story-api, via `src/api.ts`. It does not know the URL or route scheme of any other service (news-collection, news-vimo-ai, yb-integration, ...).

A link into another service must arrive as a field in story-api's JSON response (the backend builds it via `clients/`). Don't add a `VITE_*`/`window.__ENV__` entry for another service and format the link here.
