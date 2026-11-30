"""Versioned cache for the public recipe list: any change bumps the version, old keys just expire."""

from django.core.cache import cache

VERSION_KEY = "recipes:list:version"


def recipes_version() -> int:
    v = cache.get(VERSION_KEY)
    if v is None:
        cache.add(VERSION_KEY, 1, timeout=None)
        v = cache.get(VERSION_KEY) or 1
    return int(v)


def bump_recipes_version():
    try:
        cache.incr(VERSION_KEY)
    except ValueError:
        cache.set(VERSION_KEY, 2, timeout=None)
