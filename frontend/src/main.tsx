import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import './index.css'
import App from './App.tsx'

// BASE_PATH set at container start (docker-entrypoint.sh -> public/env.js)
// when this app is reverse-proxied under a path prefix, e.g. "/news-story"
// -- without it, react-router matches window.location.pathname against
// routes defined without that prefix, so every route except "/" 404s on a
// direct navigation/refresh (client-side <Link> clicks look fine either
// way, since those never re-derive the pathname from the full URL).
const basename = window.__ENV__?.BASE_PATH || undefined

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <BrowserRouter basename={basename}>
      <App />
    </BrowserRouter>
  </StrictMode>,
)
