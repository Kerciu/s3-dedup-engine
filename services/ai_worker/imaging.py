"""Pixel-format normalisation shared by the quality scorer and the SSCD embedder.

A plain ``Image.convert("RGB"/"L")`` drops the alpha channel, so transparent
pixels keep whatever colour they store (usually black), and it clips 16-bit
samples to 255, so a 16-bit PNG becomes almost white. ``flatten`` composites
transparency on white and rescales wide integer samples to 8 bits; any other
mode, including every JPEG, takes exactly the plain conversion as before.
"""

from __future__ import annotations

from typing import Literal, Tuple, Type

import numpy as np
from PIL import Image

from const.imaging import (
    ALPHA_BACKGROUND_RGB,
    ALPHA_MODES,
    MAX_IMAGE_PIXELS,
    WIDE_INTEGER_MODES,
)

# Pillow's own decompression-bomb guard: a warning above the limit, an error
# above twice the limit. ``check_size`` below refuses anything over the limit.
Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS

Mode = Literal["RGB", "L"]


class InvalidImage(ValueError):
    """The client sent an image the worker refuses to analyse."""


# Errors that mean the received bytes are not an acceptable image. OSError
# covers UnidentifiedImageError and truncated files.
DECODE_ERRORS: Tuple[Type[BaseException], ...] = (
    OSError,
    InvalidImage,
    Image.DecompressionBombError,
)


def check_size(image: Image.Image, limit: int = MAX_IMAGE_PIXELS) -> None:
    """Raises InvalidImage when the header declares more pixels than ``limit``."""
    width, height = image.size
    if width * height > limit:
        raise InvalidImage(f"image has {width * height} pixels, limit is {limit}")


def has_transparency(image: Image.Image) -> bool:
    """True for alpha modes and for palette or RGB/L images with a tRNS entry."""
    return image.mode in ALPHA_MODES or "transparency" in image.info


def flatten(image: Image.Image, mode: Mode) -> Image.Image:
    """Returns an 8-bit ``mode`` copy with transparency on white, wide samples scaled."""
    if image.mode in WIDE_INTEGER_MODES:
        samples = np.asarray(image).astype(np.int64)
        if image.mode == "I":
            samples = np.clip(samples, 0, 65535)
        gray = Image.fromarray((samples >> 8).astype(np.uint8), "L")
        return gray.convert(mode)
    if has_transparency(image):
        rgba = image.convert("RGBA")
        background = Image.new("RGBA", rgba.size, (*ALPHA_BACKGROUND_RGB, 255))
        return Image.alpha_composite(background, rgba).convert(mode)
    return image.convert(mode)
