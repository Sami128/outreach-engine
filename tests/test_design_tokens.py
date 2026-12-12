"""The page's colors must stay readable: small grey labels included, in light and dark.

This reads the color tokens straight from the stylesheet and checks them against the
WCAG contrast guideline for normal-size text (4.5:1), so a later palette change cannot
quietly make the labels too faint again.
"""

import re
import unittest
from pathlib import Path

STYLESHEET = Path(__file__).resolve().parent.parent / "web" / "src" / "index.css"
MINIMUM = 4.5

TEXT = ("ink", "muted", "faint", "accent-ink", "bad")
BACKGROUNDS = ("paper", "surface", "sunken", "accent-soft")
FILLS = ("ok", "warn", "bad", "idle", "accent")


def luminance(color: str) -> float:
    channels = [int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(first: str, second: str) -> float:
    lighter, darker = sorted((luminance(first), luminance(second)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def themes() -> dict[str, dict[str, str]]:
    css = STYLESHEET.read_text(encoding="utf-8")
    dark = css.index('[data-theme="dark"] {')
    blocks = {"light": css[css.index(":root {") : dark], "dark": css[dark : css.index("@theme")]}
    token = re.compile(r"--([a-z-]+):\s*(#[0-9a-fA-F]{6})\b")
    return {name: dict(token.findall(block)) for name, block in blocks.items()}


class ContrastTests(unittest.TestCase):
    def test_every_text_color_is_readable_on_every_background(self):
        for theme, colors in themes().items():
            for text in TEXT:
                for background in BACKGROUNDS:
                    with self.subTest(theme=theme, text=text, background=background):
                        ratio = contrast(colors[text], colors[background])
                        self.assertGreaterEqual(ratio, MINIMUM)

    def test_every_badge_and_button_label_is_readable_on_its_fill(self):
        for theme, colors in themes().items():
            for fill in FILLS:
                with self.subTest(theme=theme, fill=fill):
                    ratio = contrast(colors[f"on-{fill}"], colors[fill])
                    self.assertGreaterEqual(ratio, MINIMUM)

    def test_the_guideline_arithmetic_itself(self):
        self.assertAlmostEqual(contrast("#000000", "#ffffff"), 21.0, places=1)
        self.assertAlmostEqual(contrast("#777777", "#ffffff"), 4.48, places=2)


if __name__ == "__main__":
    unittest.main()
