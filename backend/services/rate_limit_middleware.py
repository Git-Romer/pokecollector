"""SlowAPI middleware that can see routes on included routers.

FastAPI 0.137+ keeps each ``include_router()`` call as a single wrapper in
``app.routes``. That wrapper matches the request but exposes no ``endpoint``,
so slowapi 0.1.9's ``SlowAPIMiddleware`` cannot find the handler and treats
every route on an included router as exempt: ``default_limits`` then only
reach routes declared directly on the app (laurentS/slowapi#281).

This middleware resolves the handler through the wrapper's effective
(prefixed) routes instead, and otherwise behaves like ``SlowAPIMiddleware``.
Drop it once a slowapi release resolves included routers itself.

``iter_route_contexts()`` flattens the same wrappers, but it only appears in
releases after 0.137.0, so the finder follows ``effective_route_contexts()``,
which 0.137.0 already provides. A mounted sub-application matches a full path
with no endpoint and is skipped: none is mounted here, and a mounted app runs
its own middleware stack.
"""

from typing import Callable, Iterable, Optional

from slowapi.middleware import SlowAPIMiddleware, _should_exempt, sync_check_limits
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import BaseRoute, Match
from starlette.types import Scope


def find_route_handler(routes: Iterable[BaseRoute], scope: Scope) -> Optional[Callable]:
    """Return the endpoint the router would dispatch ``scope`` to, if any."""
    for route in routes:
        effective_route_contexts = getattr(route, "effective_route_contexts", None)
        if callable(effective_route_contexts):
            # An included router: its contexts carry the full prefixed path,
            # ``matches()`` and ``endpoint``, nested includes already flattened.
            handler = find_route_handler(effective_route_contexts(), scope)
        else:
            match, _ = route.matches(scope)
            handler = getattr(route, "endpoint", None) if match == Match.FULL else None
        if handler is not None:
            # First full match wins, as in routing, so exemptions follow the
            # route that actually runs.
            return handler
    return None


class RouterAwareSlowAPIMiddleware(SlowAPIMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        app = request.app
        limiter = app.state.limiter

        if not limiter.enabled:
            return await call_next(request)

        handler = find_route_handler(app.routes, request.scope)
        if _should_exempt(limiter, handler):
            return await call_next(request)

        error_response, should_inject_headers = sync_check_limits(
            limiter, request, handler, app
        )
        if error_response is not None:
            return error_response

        response = await call_next(request)
        if should_inject_headers:
            response = limiter._inject_headers(response, request.state.view_rate_limit)
        return response
