"""Load bill images and prepare them for the model."""

import io

from PIL import Image, ImageOps, UnidentifiedImageError

from .errors import BillImageError

MIN_EDGE = 300
# Keeps requests small. Bills are still sharp at this size.
MAX_EDGE = 3072
# Top, middle and bottom, overlapping so no line is cut in every close-up.
BANDS = (("first", 0.0, 0.4), ("middle", 0.3, 0.7), ("last", 0.6, 1.0))


def open_bill(data: bytes) -> Image.Image:
    """Decode an image and apply the phone's rotation tag."""
    if not data:
        raise BillImageError("The file is empty.")
    try:
        image = Image.open(io.BytesIO(data))
        image.load()
        image = ImageOps.exif_transpose(image).convert("RGB")
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError, SyntaxError) as e:
        raise BillImageError("This file isn't a readable image. Upload a PNG or JPG of the bill.") from e
    if min(image.size) < MIN_EDGE:
        raise BillImageError(
            f"The image is too small to read ({image.width}x{image.height}). Upload a larger photo or scan."
        )
    return image


def _jpeg(image: Image.Image) -> bytes:
    image = image.copy()
    image.thumbnail((MAX_EDGE, MAX_EDGE), Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=95, subsampling=0)
    return buffer.getvalue()


def image_parts(data: bytes, detail: bool) -> list[str | bytes]:
    """The whole bill, plus overlapping close-ups if detail is needed.

    Gemini gives each image the same number of tokens whatever its size, so close-ups are
    what make small print readable.
    """
    image = open_bill(data)
    parts: list[str | bytes] = ["The whole bill:", _jpeg(image)]
    if detail:
        w, h = image.size
        for name, start, end in BANDS:
            box = (0, int(h * start), w, int(h * end)) if h >= w else (int(w * start), 0, int(w * end), h)
            parts += [f"Close-up of the {name} part of the same bill:", _jpeg(image.crop(box))]
    return parts
