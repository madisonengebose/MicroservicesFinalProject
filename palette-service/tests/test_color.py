import io

import numpy as np
import pytest
from PIL import Image

from app.color import (ciede2000, extract_palette, hex_to_rgb, lab_to_srgb, match_colors,
                       srgb_to_lab, swatch_color)


SHARMA_PAIRS = [
    ((50.0000, 2.6772, -79.7751), (50.0000, 0.0000, -82.7485), 2.0425),
    ((50.0000, 0.0000, 0.0000), (50.0000, -1.0000, 2.0000), 2.3669),
    ((50.0000, 2.5000, 0.0000), (73.0000, 25.0000, -18.0000), 27.1492),
    ((60.2574, -34.0099, 36.2677), (60.4626, -34.1751, 39.4387), 1.2644),
    ((22.7233, 20.0904, -46.6940), (23.0331, 14.9730, -42.5619), 2.0373),
    ((90.9257, -0.5406, -0.9208), (88.6381, -0.8985, -0.7239), 1.5381),
]


@pytest.mark.parametrize("lab1,lab2,expected", SHARMA_PAIRS)
def test_ciede2000_matches_published_values(lab1, lab2, expected):
    assert ciede2000(np.array(lab1), np.array(lab2)) == pytest.approx(expected, abs=1e-4)


def test_ciede2000_is_symmetric_and_zero_for_identical():
    a, b = np.array([55.0, 20.0, -10.0]), np.array([40.0, -5.0, 30.0])
    assert ciede2000(a, b) == pytest.approx(ciede2000(b, a))
    assert ciede2000(a, a) == pytest.approx(0.0)


def test_lab_conversion_known_points_and_round_trip():
    assert srgb_to_lab(np.array([255, 255, 255])) == pytest.approx([100, 0, 0], abs=0.01)
    assert srgb_to_lab(np.array([0, 0, 0])) == pytest.approx([0, 0, 0], abs=0.01)
    rgb = np.array([[200, 120, 90], [20, 60, 140], [128, 128, 128]], dtype=float)
    assert lab_to_srgb(srgb_to_lab(rgb)) == pytest.approx(rgb, abs=0.5)


def _blocks_image(colors_and_widths):
    """An image made of solid vertical stripes, e.g. a toy 'sunset'."""
    total = sum(w for _, w in colors_and_widths)
    img = Image.new("RGB", (total, 60))
    x = 0
    for color, width in colors_and_widths:
        img.paste(color, (x, 0, x + width, 60))
        x += width
    return img


def test_extract_palette_finds_the_stripes_in_size_order():
    peach, navy, lavender = (244, 179, 147), (43, 58, 85), (180, 167, 214)
    img = _blocks_image([(peach, 300), (navy, 200), (lavender, 100)])
    palette = extract_palette(img, k=3)
    assert len(palette) == 3
    for found, expected in zip(palette, [peach, navy, lavender]):
        assert ciede2000(srgb_to_lab(np.array(found["rgb"])), srgb_to_lab(np.array(expected))) < 1.0
    assert palette[0]["share"] == pytest.approx(0.5, abs=0.02)
    assert sum(c["share"] for c in palette) == pytest.approx(1.0, abs=1e-3)


def test_extract_palette_is_deterministic():
    img = Image.effect_noise((120, 90), 60).convert("RGB")
    assert extract_palette(img, k=5) == extract_palette(img, k=5)


def test_match_picks_closest_paint_and_flags_no_match():
    paints = [
        {"id": 1, "name": "Payne's Gray", "hex": "#536878"},
        {"id": 2, "name": "Titanium White", "hex": "#f8f8f4"},
        {"id": 3, "name": "Cadmium Red", "hex": "#e30022"},
    ]
    result = match_colors(["#4a5f70", "#b4a7d6"], paints, top_k=2, threshold=15)
    dark_blue, lavender = result
    assert dark_blue["best"]["name"] == "Payne's Gray"
    assert not dark_blue["no_close_match"]
    assert len(dark_blue["options"]) == 2
    assert dark_blue["options"][0]["delta_e"] <= dark_blue["options"][1]["delta_e"]
    assert lavender["no_close_match"]


def test_match_with_empty_collection():
    result = match_colors(["#123456"], [], top_k=3)
    assert result[0]["no_close_match"] and result[0]["options"] == []


def test_hex_to_rgb():
    assert hex_to_rgb("#536878") == (83, 104, 120)


def _textured_swatch(base=(222, 23, 72), border=(255, 255, 255), size=200, border_px=20):
    """A swatch photo like the ones on paint makers' sites: a solid color with brush
    texture, a lighter band of glare on one side, and a white border."""
    rng = np.random.default_rng(1)
    img = np.empty((size, size, 3))
    img[:] = base
    img += rng.normal(0, 6, img.shape)
    img[:, : size // 4] += 18
    img[:border_px, :] = img[-border_px:, :] = border
    img[:, :border_px] = img[:, -border_px:] = border
    return Image.fromarray(np.clip(img, 0, 255).astype(np.uint8))


def test_swatch_color_ignores_glare_and_border():
    base = (222, 23, 72)
    found = swatch_color(_textured_swatch(base))
    assert ciede2000(srgb_to_lab(np.array(found["rgb"])), srgb_to_lab(np.array(base))) < 2.0


def test_swatch_color_works_for_white_paint():
    found = swatch_color(_textured_swatch((246, 245, 240), border=(255, 255, 255)))
    assert found["rgb"][0] > 235 and found["rgb"][2] > 228
