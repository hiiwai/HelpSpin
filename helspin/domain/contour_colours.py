"""Colours for a 2D spectrum's contour PAIR: positive and negative levels.

A 2D map can carry peaks of either sign -- the CH2 peaks of a
multiplicity-edited HSQC, folded peaks, NOE/ROE cross-peaks, a difference
map -- so each spectrum is drawn in two colours. The rules:

* The negative colour is, by default, the COMPLEMENT of the positive one
  (hue turned half way round the colour wheel). That keeps the pair
  unmistakably different from each other, and it keeps the pairing
  automatic: change a spectrum's colour and its negative colour follows.

* BOTH colours must be visible as thin lines on the white plot. Several
  palette colours are pale (Tol bright #CCBB44, Rainbow #FFE119, ...), and the
  complement of a mid-tone is often pale too -- the complement of pure blue is
  pure yellow, which all but disappears on white. Any colour below the WCAG
  2.1 non-text contrast of 3:1 against white is darkened, keeping its hue and
  saturation, until it reaches 3:1. Lines are only ever made darker, never
  lighter, so a colour that is already visible is drawn exactly as chosen.

* Black, greys and white have no hue to turn round, and "complement of
  black" would be white -- invisible. Their negative colour is a fixed red,
  the conventional black/red pairing for positive/negative contours.

Pure stdlib (colorsys): the domain layer stays importable without a GUI or a
plotting library. Colours are '#rrggbb' strings; '#rgb' is accepted too.
"""

from __future__ import annotations

import colorsys

# WCAG 2.1 SC 1.4.11, non-text contrast: graphical objects need 3:1 against
# their background. Contour lines are graphical objects on a white plot.
MIN_CONTRAST = 3.0

# Negative colour for a positive colour without a hue (black, grey, white).
ACHROMATIC_NEGATIVE = "#D62728"

# HLS saturation below which a colour reads as grey and its hue means nothing.
_ACHROMATIC_SATURATION = 0.12
# Lightness extremes at which even a saturated colour reads as black / white.
_ACHROMATIC_DARK = 0.04
_ACHROMATIC_LIGHT = 0.96
# A complement darker than this is too close to black for its hue to show,
# which would make a dark positive colour and its complement look alike.
_MIN_COMPLEMENT_LIGHTNESS = 0.30
# A very muted colour has a very muted complement; lift it enough to read as
# a colour rather than as another grey.
_MIN_COMPLEMENT_SATURATION = 0.45


def parse_hex(color) -> tuple[float, float, float] | None:
    """'#rrggbb' or '#rgb' -> (r, g, b) in 0..1. None for anything else."""
    if not isinstance(color, str):
        return None
    text = color.strip()
    if not text.startswith("#"):
        return None
    digits = text[1:]
    if len(digits) == 3:
        digits = "".join(ch * 2 for ch in digits)
    if len(digits) != 6:
        return None
    try:
        values = [int(digits[i:i + 2], 16) for i in (0, 2, 4)]
    except ValueError:
        return None
    return values[0] / 255.0, values[1] / 255.0, values[2] / 255.0


def to_hex(rgb: tuple[float, float, float]) -> str:
    """(r, g, b) in 0..1 -> '#RRGGBB', clamped to the valid range."""
    parts = []
    for value in rgb:
        value = min(1.0, max(0.0, float(value)))
        parts.append(int(round(value * 255.0)))
    return "#{:02X}{:02X}{:02X}".format(*parts)


def relative_luminance(rgb: tuple[float, float, float]) -> float:
    """WCAG relative luminance of an sRGB colour (0 black .. 1 white)."""
    def linear(channel: float) -> float:
        if channel <= 0.03928:
            return channel / 12.92
        return ((channel + 0.055) / 1.055) ** 2.4

    r, g, b = (linear(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_on_white(color) -> float:
    """WCAG contrast ratio of a colour against white (1 .. 21).

    Accepts '#rrggbb' or an (r, g, b) tuple. 1.0 for an unparseable colour,
    which is the conservative answer: it is treated as not visible.
    """
    rgb = parse_hex(color) if isinstance(color, str) else color
    if rgb is None:
        return 1.0
    return 1.05 / (relative_luminance(rgb) + 0.05)


def visible_on_white(color: str, min_contrast: float = MIN_CONTRAST) -> str:
    """The colour itself if it has min_contrast against white, else the
    lightest darker shade of the SAME hue and saturation that does.

    Lightness is found by bisection: contrast against white rises
    monotonically as HLS lightness falls, and lightness 0 (black) always
    qualifies, so a solution always exists. An unparseable colour is returned
    unchanged -- it is the caller's colour and only the caller can judge it.
    """
    rgb = parse_hex(color)
    if rgb is None:
        return color
    if contrast_on_white(rgb) >= min_contrast:
        return color
    hue, lightness, saturation = colorsys.rgb_to_hls(*rgb)
    low, high = 0.0, lightness       # low always passes, high always fails
    for _ in range(40):
        middle = (low + high) / 2.0
        shade = colorsys.hls_to_rgb(hue, middle, saturation)
        if contrast_on_white(shade) >= min_contrast:
            low = middle
        else:
            high = middle
    candidate = to_hex(colorsys.hls_to_rgb(hue, low, saturation))
    # Rounding to 8-bit channels can nudge the result a hair under the
    # threshold; step down until it is genuinely on the right side.
    while contrast_on_white(candidate) < min_contrast and low > 0.0:
        low = max(0.0, low - 0.005)
        candidate = to_hex(colorsys.hls_to_rgb(hue, low, saturation))
    return candidate


def is_achromatic(color: str) -> bool:
    """True for black, greys and white: colours with no usable hue."""
    rgb = parse_hex(color)
    if rgb is None:
        return False
    _hue, lightness, saturation = colorsys.rgb_to_hls(*rgb)
    return (
        saturation < _ACHROMATIC_SATURATION
        or lightness <= _ACHROMATIC_DARK
        or lightness >= _ACHROMATIC_LIGHT
    )


def complementary(color: str) -> str:
    """The automatic negative-contour colour for a positive colour.

    Hue turned by 180 degrees, made visible on white. A colour with no hue
    gets ACHROMATIC_NEGATIVE. An unparseable colour also gets it: a negative
    colour that is guaranteed visible beats guessing.
    """
    rgb = parse_hex(color)
    if rgb is None or is_achromatic(color):
        return ACHROMATIC_NEGATIVE
    hue, lightness, saturation = colorsys.rgb_to_hls(*rgb)
    turned = (hue + 0.5) % 1.0
    lightness = max(lightness, _MIN_COMPLEMENT_LIGHTNESS)
    saturation = max(saturation, _MIN_COMPLEMENT_SATURATION)
    return visible_on_white(to_hex(colorsys.hls_to_rgb(turned, lightness, saturation)))


def contour_pair(positive: str, negative: str | None = None) -> tuple[str, str]:
    """(positive, negative) colours as DRAWN for one 2D spectrum.

    ``negative`` is the user's explicit choice, or None for the automatic
    complement of ``positive``. Both are passed through visible_on_white, so
    neither line of the pair can vanish on the white plot.
    """
    drawn_negative = (
        visible_on_white(negative) if negative else complementary(positive)
    )
    return visible_on_white(positive), drawn_negative
