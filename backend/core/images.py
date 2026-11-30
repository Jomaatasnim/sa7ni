"""Safe image ingestion.

* the real format is detected by Pillow from the bytes (the filename/extension and the client's
  Content-Type are ignored), only JPEG / PNG / WebP / GIF are accepted;
* size and pixel-count limits (decompression-bomb guard);
* the image is fully decoded and re-encoded as a fresh JPEG: EXIF/GPS/ICC metadata and any
  trailing payload are dropped, orientation is applied first;
* resized so the longest side is at most IMAGE_MAX_SIDE (1000px);
* saved under a random name, never the uploaded one.
"""

import io
import uuid
import warnings

from django.conf import settings
from django.core.files.base import ContentFile
from PIL import Image, ImageOps, UnidentifiedImageError

ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP", "GIF"}


class ImageRejected(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


def _read_limited(fileobj, limit):
    fileobj.seek(0)
    data = fileobj.read(limit + 1)
    if len(data) > limit:
        raise ImageRejected("image_too_large", f"Image must be at most {limit // (1024 * 1024)} MB.")
    if not data:
        raise ImageRejected("image_invalid", "Empty file.")
    return data


def process_image(fileobj, *, max_bytes=None, max_side=None) -> ContentFile:
    max_bytes = max_bytes or settings.IMAGE_MAX_UPLOAD_BYTES
    max_side = max_side or settings.IMAGE_MAX_SIDE
    size = getattr(fileobj, "size", None)
    if size is not None and size > max_bytes:
        raise ImageRejected("image_too_large", f"Image must be at most {max_bytes // (1024 * 1024)} MB.")
    data = _read_limited(fileobj, max_bytes)

    Image.MAX_IMAGE_PIXELS = settings.IMAGE_MAX_PIXELS
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as probe:
                fmt = probe.format
                if fmt not in ALLOWED_FORMATS:
                    raise ImageRejected("image_type", "Unsupported image type. Use JPG, PNG or WebP.")
                probe.verify()  # structural check
            img = Image.open(io.BytesIO(data))
            if img.width * img.height > settings.IMAGE_MAX_PIXELS:
                raise ImageRejected("image_too_large", "Image dimensions are too large.")
            img.seek(0)  # first frame of animations
            img.load()
    except ImageRejected:
        raise
    except (UnidentifiedImageError, Image.DecompressionBombError, Image.DecompressionBombWarning,
            OSError, SyntaxError, ValueError, EOFError):
        raise ImageRejected("image_invalid", "The file is not a valid image.") from None

    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        bg = Image.new("RGB", rgba.size, (255, 255, 255))
        bg.paste(rgba, mask=rgba.getchannel("A"))
        img = bg
    else:
        img = img.convert("RGB")
    img.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)

    out = io.BytesIO()
    img.save(out, format="JPEG", quality=85, optimize=True, progressive=True)  # no exif/icc passed
    return ContentFile(out.getvalue(), name=f"{uuid.uuid4().hex}.jpg")
