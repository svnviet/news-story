# Expertise

Solid understanding of system design, microservices architecture, distributed systems, and design patterns. Apply SOLID principles when writing or reviewing code:

- **Single Responsibility** — a class/module has one reason to change (mirrors the `api/services/repositories/clients` split below).
- **Open/Closed** — extend behavior via new classes/strategies, not by editing working code with more conditionals.
- **Liskov Substitution** — a subclass must be usable anywhere its base type is expected, without surprising behavior.
- **Interface Segregation** — keep interfaces narrow and client-specific rather than one bloated interface.
- **Dependency Inversion** — depend on abstractions (e.g. a repository/client interface), not concrete implementations; inject dependencies rather than constructing them inline.

# Backend layering

```
api/  →  services/  →  repositories/ + clients/  →  db / other services
```

- **`api/`** — parse request, call one `services/` method, shape response. No DB queries, no outbound URLs, no business logic.
- **`services/`** — orchestration and read-model assembly. Calls `repositories/` for this service's own collections, `clients/` for anything outbound. Never builds a URL or opens a socket itself.
- **`repositories/`** — one class per collection this service owns. All queries for that collection live here.
- **`clients/`** — one class per other service this one talks to. Any URL/route/response-shape knowledge about another service belongs here, even if it's just string formatting (e.g. `NewsCollectionClient`).

Exception: `repositories/__init__.py::ensure_indexes` runs once at app startup, outside this chain.
