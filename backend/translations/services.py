import hashlib
import logging
from concurrent.futures import ThreadPoolExecutor

from django.conf import settings
from django.core.cache import cache

from .models import Translation
from .providers import TranslationError, get_provider

log = logging.getLogger(__name__)
CACHE_TTL = 60 * 60 * 24


def _hash(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _ckey(h, src, dst):
    return f"tr:{h}:{src}:{dst}"


def translate_many(texts, src, dst):
    """Translate a batch. Returns a list aligned with `texts`; None where the provider failed.
    Lookup order: process cache -> DB cache -> provider (concurrently, bounded)."""
    results = [None] * len(texts)
    hashes = [_hash(t) for t in texts]
    pending = {}
    for i, t in enumerate(texts):
        if src == dst or not t.strip():
            results[i] = t
        else:
            pending.setdefault(hashes[i], []).append(i)
    if not pending:
        return results

    hits = cache.get_many([_ckey(h, src, dst) for h in pending])
    for h in list(pending):
        val = hits.get(_ckey(h, src, dst))
        if val is not None:
            for i in pending.pop(h):
                results[i] = val
    if pending:
        rows = Translation.objects.filter(source_hash__in=list(pending), source_lang=src, target_lang=dst)
        found = {}
        for row in rows:
            found[row.source_hash] = row.translated_text
            for i in pending.pop(row.source_hash, []):
                results[i] = row.translated_text
        if found:
            cache.set_many({_ckey(h, src, dst): v for h, v in found.items()}, CACHE_TTL)
    if not pending:
        return results

    provider = get_provider()

    def work(h):
        text = texts[pending[h][0]]
        try:
            return h, provider.translate(text, src, dst)
        except TranslationError:
            return h, None
        except Exception:  # pragma: no cover - never let a provider bug become a 500
            log.exception("translation provider crashed")
            return h, None

    with ThreadPoolExecutor(max_workers=max(1, settings.TRANSLATION_MAX_WORKERS)) as pool:
        done = list(pool.map(work, list(pending)))

    new_rows, new_cache = [], {}
    for h, out in done:
        if out is None:
            continue
        for i in pending[h]:
            results[i] = out
        new_rows.append(Translation(source_hash=h, source_lang=src, target_lang=dst,
                                    source_text=texts[pending[h][0]], translated_text=out, provider=provider.name))
        new_cache[_ckey(h, src, dst)] = out
    if new_rows:
        Translation.objects.bulk_create(new_rows, ignore_conflicts=True)
        cache.set_many(new_cache, CACHE_TTL)
    return results
