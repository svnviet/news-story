"""OBS reporting through svn-obskit; silent when ``OBSKIT_PLATFORM_URL`` is unset."""

from contextlib import asynccontextmanager

from svn_obskit import Observability
from svn_obskit.middleware.fastapi import ObservabilityMiddleware

SERVICE = "learning-engine"


def instrument(app) -> None:
    obs = Observability(SERVICE)

    @asynccontextmanager
    async def lifespan(_):
        obs.initialize()
        yield
        obs.shutdown()

    app.router.lifespan_context = lifespan
    app.add_middleware(ObservabilityMiddleware, service_name=SERVICE)
