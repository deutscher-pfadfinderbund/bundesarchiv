"""An unauthenticated request gets the door, not an answer — on every path, so a real article and a
made-up one look alike (ADR 0018)."""

from collections.abc import Callable

from django.conf import settings
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.urls import Resolver404, resolve

from bundesarchiv.app.web.auth_views import login_redirect, safe_next
from bundesarchiv.app.web.viewers import RequestKind, htmx_redirect, request_kind, viewer_of
from bundesarchiv.domain.viewer import Public

#: The routes the gate may never bounce: the login flow itself (bouncing it would be a loop), the
#: logout, which must stay usable while the cookie it clears is unreadable, and nginx's upload gate,
#: whose auth_request would read the door's 200 as "allowed" and buffer the body.
_EXEMPT_ROUTES = frozenset({"login", "oidc-callback", "logout", "upload-gate"})


class AnonymousGateMiddleware:
    """Answer every anonymous request with the door, whose login keeps where they were going."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        if _passes(request):
            return self.get_response(request)
        return _door(request)


def _door(request: HttpRequest) -> HttpResponse:
    """For htmx, ``HX-Redirect``: a swapped door lands inside the target region, and a 302 to
    Keycloak's cross-origin URL is blocked, so htmx would silently swap nothing."""
    if request_kind(request) is not RequestKind.PAGE:
        return htmx_redirect(login_redirect(request.get_full_path()))
    sign_in = login_redirect(safe_next(request.get_full_path()) or "/")
    return render(request, "workbench/door.html", {"sign_in_href": sign_in})


def _passes(request: HttpRequest) -> bool:
    return (
        not settings.ANONYMOUS_GATE_ENABLED
        or _is_exempt(request)
        or not isinstance(viewer_of(request), Public)
    )


def _is_exempt(request: HttpRequest) -> bool:
    """The paths that answer an anonymous request themselves. ``/static/*`` is public by design
    (ADR 0016) and WhiteNoise answers it before this middleware even runs — naming it here keeps that
    contract a decision rather than a consequence of the middleware order."""
    if request.path.startswith(settings.STATIC_URL):
        return True
    try:
        return resolve(request.path_info).url_name in _EXEMPT_ROUTES
    except Resolver404:
        return False
