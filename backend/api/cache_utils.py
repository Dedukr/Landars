"""Shared cache helpers: stable keys, stampede protection, generation invalidation."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from collections.abc import Callable
from typing import Any, TypeVar

from django.core.cache import cache
from django.http import HttpResponseNotModified
from django.utils.cache import patch_cache_control
from django.utils.translation import gettext
from rest_framework.response import Response

logger = logging.getLogger(__name__)

T = TypeVar("T")

# During a blue/green release the old and the new version run side by side on the SAME Redis. Cached API payloads
# are therefore keyed by release (APP_RELEASE, set by deploy/compose/slot.yml): a payload shape that changed in the
# new code can never be served by - or to - the other version, even if nobody bumped the manual version below.
# Unset (development, tests) = the plain keys. The products generation key stays shared on purpose: an admin
# change invalidates the product lists of both versions.
_RELEASE_SUFFIX = (os.getenv("APP_RELEASE") or "")[:12]


def release_scoped(key: str) -> str:
    return f"{key}@{_RELEASE_SUFFIX}" if _RELEASE_SUFFIX else key


PRODUCTS_CACHE_GEN_KEY = "products_list_gen"
PRODUCTS_CACHE_VERSION = release_scoped("v16")
# Base names: the stored keys add the site language (``localized_key``).
CATEGORIES_LIST_CACHE_KEY = release_scoped("categories_list_v9")
CATEGORY_GROUPS_LIST_CACHE_KEY = release_scoped("category_groups_list_v6")


def _language() -> str:
    from localization.content import current_language

    return current_language()


def localized_key(base: str, language: str | None = None) -> str:
    """``base`` for one site language: every cached payload holds text in one language."""
    return f"{base}:{language or _language()}"


def localized_keys(base: str) -> list[str]:
    """``base`` in every site language (for invalidation)."""
    from localization.languages import SITE_LANGUAGES

    return [localized_key(base, language) for language in SITE_LANGUAGES]


def stable_query_hash(query_params) -> str:
    """Process-stable hash for cache keys (unlike built-in hash())."""
    items = sorted((k, v) for k, v in query_params.items())
    normalized = json.dumps(items, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(normalized.encode()).hexdigest()[:16]


def products_list_cache_key(query_params) -> str:
    gen = get_products_cache_generation()
    # The language is part of the key whether it came as ``?lang=`` or as a header, and
    # ``lang`` itself is left out of the hash so both spellings share one entry.
    params = {k: v for k, v in query_params.items() if k != "lang"}
    query_hash = stable_query_hash(params)
    return f"products_{PRODUCTS_CACHE_VERSION}_{gen}_{_language()}_{query_hash}"


def product_detail_cache_key(product_id: int | str) -> str:
    gen = get_products_cache_generation()
    return f"product_detail_{PRODUCTS_CACHE_VERSION}_{gen}_{_language()}_{int(product_id)}"


def get_products_cache_generation() -> int:
    try:
        gen = cache.get(PRODUCTS_CACHE_GEN_KEY)
    except Exception:
        logger.warning("Cache get failed for products generation", exc_info=True)
        return 1
    if gen is None:
        try:
            cache.set(PRODUCTS_CACHE_GEN_KEY, 1, timeout=86400 * 365)
        except Exception:
            logger.warning("Cache set failed for products generation", exc_info=True)
        return 1
    return int(gen)


def bump_products_cache_generation() -> None:
    current = get_products_cache_generation()
    try:
        cache.set(PRODUCTS_CACHE_GEN_KEY, current + 1, timeout=86400 * 365)
    except Exception:
        logger.warning("Failed to bump products cache generation", exc_info=True)


def safe_cache_get(key: str) -> Any:
    try:
        return cache.get(key)
    except Exception:
        logger.warning("Cache get failed for key %s", key, exc_info=True)
        return None


def safe_cache_set(key: str, value: Any, timeout: int | None) -> None:
    try:
        cache.set(key, value, timeout)
    except Exception:
        logger.warning("Cache set failed for key %s", key, exc_info=True)


def safe_cache_add(key: str, value: Any, timeout: int) -> bool:
    try:
        return cache.add(key, value, timeout)
    except Exception:
        logger.warning("Cache add failed for key %s", key, exc_info=True)
        return False


def safe_cache_delete(key: str) -> None:
    try:
        cache.delete(key)
    except Exception:
        logger.warning("Cache delete failed for key %s", key, exc_info=True)


def cache_get_or_compute(key: str, ttl: int, compute: Callable[[], T]) -> T:
    """
    Return cached value or compute once with single-flight lock (stampede protection).
    Falls back to compute() if cache is unavailable.
    """
    cached = safe_cache_get(key)
    if cached is not None:
        return cached

    lock_key = f"{key}:lock"
    if safe_cache_add(lock_key, 1, 30):
        try:
            value = compute()
            safe_cache_set(key, value, ttl)
            return value
        finally:
            safe_cache_delete(lock_key)

    for _ in range(3):
        time.sleep(0.05)
        cached = safe_cache_get(key)
        if cached is not None:
            return cached

    return compute()


# --- HTTP caching for public catalogue GETs ---------------------------------------------

# Browsers may reuse a catalogue response for ``CATALOG_MAX_AGE`` seconds without asking,
# then keep showing it for up to ``CATALOG_STALE_SECONDS`` more while revalidating in the
# background, so moving around the shop (back button, a filter toggled twice, a product
# opened twice) costs no request. A revalidation that finds nothing new is a bodyless 304.
CATALOG_MAX_AGE = 30
CATALOG_STALE_SECONDS = 300


def catalog_etag(cache_key: str, ttl: int) -> str:
    """
    Validator for a cached catalogue payload.

    Built from the cache key (which carries the products generation) plus a time bucket
    as long as the server-side TTL, so a payload that was rebuilt after its TTL (sold
    counters change without any product save) is never reported as unchanged.
    """
    bucket = int(time.time() // max(ttl, 1))
    digest = hashlib.sha256(f"{cache_key}:{bucket}".encode()).hexdigest()[:20]
    return f'W/"{digest}"'


def _etag_matches(header: str | None, etag: str) -> bool:
    if not header:
        return False
    return any(part.strip() == etag for part in header.split(","))


def apply_catalog_cache_headers(response, etag: str | None = None):
    patch_cache_control(
        response,
        public=True,
        max_age=CATALOG_MAX_AGE,
        stale_while_revalidate=CATALOG_STALE_SECONDS,
    )
    if etag:
        response["ETag"] = etag
    return response


def cached_catalog_response(
    request,
    cache_key: str,
    ttl: int,
    compute: Callable[[], Any],
):
    """
    Serve a public catalogue payload from the shared cache with HTTP validators.

    ``compute`` returns the JSON-able payload, or ``None`` for "not found" (answered
    with a 404 and never cached by the browser). A matching ``If-None-Match`` is
    answered with 304 before anything is built or even read from the cache.
    """
    etag = catalog_etag(cache_key, ttl)
    if _etag_matches(request.headers.get("If-None-Match"), etag):
        return apply_catalog_cache_headers(HttpResponseNotModified(), etag)

    payload = cache_get_or_compute(cache_key, ttl, compute)
    if payload is None:
        return Response({"error": gettext("Product not found")}, status=404)
    return apply_catalog_cache_headers(Response(payload), etag)
