"""Translation providers. The provider email / key never leave the server."""

import html
import json
import re
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings

MAX_CHUNK_BYTES = 450
_SENTENCES = re.compile(r"[^.!?؟:;،]+[.!?؟:;،]*\s*")


class TranslationError(Exception):
    pass


def chunks(text: str) -> list[str]:
    """Port of the front-end's chunker: split on sentence punctuation, pack pieces up to 450 UTF-8
    bytes (MyMemory accepts ~500), hard-split very long sentences on a space before char 200."""
    parts = _SENTENCES.findall(text) or [text]
    out, cur = [], ""
    for p in parts:
        if len((cur + p).encode()) <= MAX_CHUNK_BYTES:
            cur += p
            continue
        if cur:
            out.append(cur)
        cur = p
        while len(cur.encode()) > MAX_CHUNK_BYTES:
            cut = cur.rfind(" ", 0, 201)
            if cut <= 0:
                cut = 200
            out.append(cur[:cut])
            cur = cur[cut:]
    if cur.strip():
        out.append(cur)
    return out


class MyMemoryProvider:
    name = "mymemory"

    def _call(self, part, src, dst):
        params = {"q": part, "langpair": f"{'Autodetect' if src == 'auto' else src}|{dst}"}
        if settings.MYMEMORY_EMAIL:
            params["de"] = settings.MYMEMORY_EMAIL
        if settings.MYMEMORY_KEY:
            params["key"] = settings.MYMEMORY_KEY
        if not settings.MYMEMORY_URL.startswith("https://"):  # never file:// or plain http
            raise TranslationError("provider URL must be https")
        url = settings.MYMEMORY_URL + "?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(url, headers={"User-Agent": "sa7ni-backend/1.0"})  # noqa: S310
        try:
            with urllib.request.urlopen(req, timeout=settings.TRANSLATION_TIMEOUT) as resp:  # noqa: S310
                body = json.loads(resp.read(1_000_000).decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, ValueError, OSError) as exc:
            raise TranslationError("provider unreachable") from exc
        out = (body or {}).get("responseData", {}).get("translatedText")
        status = str((body or {}).get("responseStatus", ""))
        if not out or status != "200" or re.match(r"^MYMEMORY WARNING", out, re.I):
            raise TranslationError("provider refused")
        if re.match(r"^PLEASE SELECT TWO DISTINCT", out, re.I):
            return part
        return html.unescape(out)

    def translate(self, text, src, dst):
        return " ".join(self._call(p, src, dst) for p in chunks(text)).strip()


class EchoProvider:
    """Offline provider for demos / smoke tests: tags the text with the target language."""

    name = "echo"

    def translate(self, text, src, dst):
        return f"[{dst}] {text}"


class DisabledProvider:
    name = "none"

    def translate(self, text, src, dst):
        raise TranslationError("translation disabled")


def get_provider():
    return {"mymemory": MyMemoryProvider, "echo": EchoProvider}.get(settings.TRANSLATION_PROVIDER,
                                                                      DisabledProvider)()
