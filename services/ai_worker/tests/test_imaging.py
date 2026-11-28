"""Tests for pixel-format normalisation and the decoded-size limit (K8)."""

from __future__ import annotations

import io
import struct
import zlib

import numpy as np
import pytest
from PIL import Image

from const.imaging import MAX_IMAGE_PIXELS
from imaging import InvalidImage, check_size, flatten


def png_bytes(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def reopen(image: Image.Image) -> Image.Image:
    return Image.open(io.BytesIO(png_bytes(image)))


def png_with_header_size(width: int, height: int) -> bytes:
    """A 1x1 PNG whose IHDR claims width x height (Image.open reads the header)."""
    data = bytearray(png_bytes(Image.new("L", (1, 1))))
    data[16:24] = struct.pack(">II", width, height)
    data[29:33] = struct.pack(">I", zlib.crc32(bytes(data[12:29])))
    return bytes(data)


def test_transparent_pixels_become_white_not_black() -> None:
    rgba = Image.new("RGBA", (4, 2), (0, 0, 0, 0))  # transparent, stored as black
    rgba.paste((10, 20, 30, 255), (0, 0, 2, 2))  # opaque left half
    out = np.asarray(flatten(reopen(rgba), "RGB"))
    assert out[0, 0].tolist() == [10, 20, 30]
    assert out[0, 3].tolist() == [255, 255, 255]
    assert out.dtype == np.uint8


def test_half_transparent_pixel_is_blended_with_white() -> None:
    rgba = Image.new("RGBA", (1, 1), (0, 0, 0, 128))
    value = np.asarray(flatten(rgba, "L"))[0, 0]
    assert 125 <= value <= 129


def test_palette_with_transparency_is_composited() -> None:
    palette = Image.new("P", (2, 1), 0)
    palette.putpalette([0, 0, 0, 200, 0, 0] + [0] * 762)
    palette.putpixel((1, 0), 1)
    palette.info["transparency"] = 0
    out = np.asarray(flatten(reopen(palette), "RGB"))
    assert out[0, 0].tolist() == [255, 255, 255]
    assert out[0, 1].tolist() == [200, 0, 0]


def test_16bit_samples_are_scaled_not_clipped() -> None:
    ramp = np.linspace(0, 65535, 256 * 64).astype(np.uint16).reshape(64, 256)
    wide = reopen(Image.fromarray(ramp))  # uint16 -> I;16
    assert wide.mode in ("I;16", "I")
    out = np.asarray(flatten(wide, "L")).astype(float)
    clipped = np.asarray(wide.convert("L")).astype(float)
    assert out.min() == 0 and out.max() == 255
    assert out.std() == pytest.approx(73.9, abs=1.0)  # uniform 0..255
    assert clipped.std() < 20  # what a plain convert("L") gives


def test_plain_modes_take_the_plain_conversion() -> None:
    rgb = Image.effect_noise((32, 16), 60).convert("RGB")
    for mode in ("RGB", "L"):
        assert np.array_equal(
            np.asarray(flatten(rgb, mode)), np.asarray(rgb.convert(mode))
        )
    cmyk = rgb.convert("CMYK")
    assert np.array_equal(
        np.asarray(flatten(cmyk, "RGB")), np.asarray(cmyk.convert("RGB"))
    )


def test_check_size_refuses_more_pixels_than_the_limit() -> None:
    check_size(Image.new("L", (10, 10)), limit=100)
    with pytest.raises(InvalidImage, match="limit"):
        check_size(Image.new("L", (11, 10)), limit=100)


def test_header_over_the_limit_is_refused_without_decoding() -> None:
    with pytest.warns(Image.DecompressionBombWarning):
        image = Image.open(io.BytesIO(png_with_header_size(8000, 7000)))
    with image:
        assert image.size[0] * image.size[1] > MAX_IMAGE_PIXELS
        with pytest.raises(InvalidImage):
            check_size(image)
