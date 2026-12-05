"""Photo safety: check it really is a photo, strip hidden metadata, shrink it."""
import io

from PIL import Image, ImageOps

MAX_BYTES = 5 * 1024 * 1024
MAX_SIDE = 1600
MAX_PIXELS = 40_000_000
ALLOWED = {"JPEG", "PNG", "WEBP"}
TOO_LARGE = "That photo is too large (5 MB max)."


class BadImage(ValueError):
    pass


def process_image(data: bytes) -> bytes:
    """Returns a clean JPEG: no EXIF (photos of notes often carry GPS location),
    rotated upright, at most 1600px on the long side."""
    if not data:
        raise BadImage("No photo was received.")
    if len(data) > MAX_BYTES:
        raise BadImage(TOO_LARGE)
    try:
        img = Image.open(io.BytesIO(data))
        if img.format not in ALLOWED:
            raise BadImage("Use a JPEG, PNG or WebP photo.")
        if img.width * img.height > MAX_PIXELS:  # checked before decoding: no decompression bombs
            raise BadImage("That image is too large.")
        img.load()
    except BadImage:
        raise
    except Exception:
        raise BadImage("We couldn't read that photo.")

    img = ImageOps.exif_transpose(img)  # apply the camera's rotation before the tag is dropped
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        flat = Image.new("RGB", rgba.size, "white")
        flat.paste(rgba, mask=rgba.getchannel("A"))
        img = flat
    else:
        img = img.convert("RGB")
    img.thumbnail((MAX_SIDE, MAX_SIDE), Image.Resampling.LANCZOS)

    out = io.BytesIO()
    img.save(out, "JPEG", quality=85, optimize=True, progressive=True)  # no exif= passed: nothing is kept
    return out.getvalue()
