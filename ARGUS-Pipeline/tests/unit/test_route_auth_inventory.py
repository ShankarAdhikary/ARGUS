"""Every new API route must declare authentication or join the reviewed public allowlist."""

from auth_security import get_current_user
from main import app


PUBLIC = {
    ("GET", "/api/v1/auth/config"),
    ("POST", "/api/v1/auth/login"),
    ("POST", "/api/v1/auth/password/change-required"),
    ("POST", "/api/v1/auth/mfa/verify"),
    ("POST", "/api/v1/auth/mfa/enroll/begin"),
    ("POST", "/api/v1/auth/mfa/enroll/complete"),
}


def _routes(routes):
    for route in routes:
        if hasattr(route, "original_router"):
            yield from _routes(route.original_router.routes)
        elif hasattr(route, "dependant"):
            yield route


def _dependencies(dependant):
    for dependency in dependant.dependencies:
        yield dependency.call
        yield from _dependencies(dependency)


def test_every_api_route_requires_authentication_unless_reviewed_public():
    unauthenticated = {
        (method, route.path)
        for route in _routes(app.routes)
        if route.path.startswith("/api/v1")
        and get_current_user not in set(_dependencies(route.dependant))
        for method in route.methods
    }
    assert unauthenticated == PUBLIC
