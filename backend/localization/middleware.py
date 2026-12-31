"""Turn the storefront's language on for the customer API, and nowhere else.

The frontend says which language a page is in with ``?lang=ru`` (catalogue requests,
so the URL - and with it every cache - differs per language) or the ``X-Site-Language``
header (everything else the browser sends through the shared HTTP client). The query
parameter wins when both are present.

Only customer-facing API paths are switched. The admin, the staff API, the festival till,
payment webhooks and every non-API URL keep Django's default (English), whatever the
request says: staff, Telegram, invoices and Slack stay English by design.

Nothing is switched without an explicit request: ``Accept-Language`` is ignored on
purpose (the browser's language is not the language of the page being looked at).
"""

from __future__ import annotations

from django.utils import translation
from django.utils.cache import patch_vary_headers

from .content import _explicit_language
from .languages import SOURCE_LANGUAGE, normalize_language

LANGUAGE_HEADER = "X-Site-Language"
LANGUAGE_QUERY_PARAM = "lang"

CUSTOMER_API_PREFIX = "/api/"
# Staff / machine endpoints under /api/ that must stay English.
EXCLUDED_PREFIXES = (
    "/api/admin/",
    "/api/festival/",
    "/api/payments/webhook/",
    "/api/shipping/webhook/",
    "/api/development-files/",
)


def is_customer_api_path(path: str) -> bool:
    return path.startswith(CUSTOMER_API_PREFIX) and not path.startswith(EXCLUDED_PREFIXES)


def requested_language(request) -> str | None:
    """The language the request explicitly asks for, if it is one of ours."""
    return normalize_language(request.GET.get(LANGUAGE_QUERY_PARAM)) or normalize_language(
        request.headers.get(LANGUAGE_HEADER)
    )


class SiteLanguageMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not is_customer_api_path(request.path):
            return self.get_response(request)

        explicit = requested_language(request)
        language = explicit or SOURCE_LANGUAGE
        request.site_language = language
        token = _explicit_language.set(explicit)
        try:
            with translation.override(language):
                response = self.get_response(request)
        finally:
            _explicit_language.reset(token)
        if explicit:
            remember_language(getattr(request, "user", None), explicit)
        response["Content-Language"] = language
        # A cached answer that took its language from the header must not be served for
        # another language: browsers and proxies key on the header too.
        patch_vary_headers(response, (LANGUAGE_HEADER,))
        return response


def remember_language(user, language: str) -> None:
    """
    Keep a signed-in customer's ``preferred_language`` equal to the language they last
    used the site in (account emails are written in it). One UPDATE, only on a change.

    ``request.user`` is the DRF-authenticated user here: DRF copies it onto the Django
    request once the view authenticates.
    """
    if user is None or not getattr(user, "is_authenticated", False):
        return
    if getattr(user, "preferred_language", language) == language:
        return
    type(user).objects.filter(pk=user.pk).update(preferred_language=language)
    user.preferred_language = language
