import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

// https://vite.dev/config/
export default defineConfig({
  // Asset URLs (script/link src in index.html) are baked in at build time,
  // unlike STORY_API_URL/BASE_PATH which env.js can override at runtime
  // (see src/main.tsx) -- so a reverse-proxy path prefix needs its own
  // build-time env var. Defaults to root so a plain `npm run build` (e.g.
  // the Docker image) stays correct without it.
  base: process.env.VITE_BASE_PATH || '/',
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
    // Allow access through Cloudflare quick tunnels (random *.trycloudflare.com
    // hostname each run) -- Vite blocks unrecognized Host headers by default.
    allowedHosts: [".trycloudflare.com"],
    hmr: {
      protocol: 'ws',
      host: 'localhost',
      port: 5173,
    }
  },
})
