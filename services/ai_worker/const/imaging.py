"""Decoded-image limits shared by the quality scorer and the SSCD embedder."""

from typing import Final, Tuple

# Same limit as the gateway (MaxImagePixels in internal/constants/const.go).
MAX_IMAGE_PIXELS: Final[int] = 50_000_000
# Transparent pixels are composited on this background before analysis.
ALPHA_BACKGROUND_RGB: Final[Tuple[int, int, int]] = (255, 255, 255)
# Pillow modes holding 16- or 32-bit integer samples.
WIDE_INTEGER_MODES: Final[Tuple[str, ...]] = ("I;16", "I;16L", "I;16B", "I;16N", "I")
ALPHA_MODES: Final[Tuple[str, ...]] = ("RGBA", "LA", "PA", "RGBa", "La")
