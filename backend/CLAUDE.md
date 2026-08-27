# Backend layering

```
api/  →  services/  →  repositories/ + clients/  →  db / other services
```

- **`api/`** — parse request, call one `services/` method, shape response. No DB queries, no outbound URLs, no business logic.
- **`services/`** — orchestration and read-model assembly. Calls `repositories/` for this service's own collections, `clients/` for anything outbound. Never builds a URL or opens a socket itself.
- **`repositories/`** — one class per collection this service owns. All queries for that collection live here.
- **`clients/`** — one class per other service this one talks to. Any URL/route/response-shape knowledge about another service belongs here, even if it's just string formatting (e.g. `NewsCollectionClient`).

Exception: `repositories/__init__.py::ensure_indexes` runs once at app startup, outside this chain.
