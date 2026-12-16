"""WCAG contrast check of the web colour tokens (hotelflow-ui skill).

Reads the light (`:root`) and dark (`[data-theme='dark']`) token blocks of web/src/index.css and
checks every text pair (>= 4.5:1) and border/focus pair (>= 3:1) in both themes. Exits 1 on a
failure.

Usage: python3 scripts/check_contrast.py [web/src/index.css]
"""

import re
import sys
from pathlib import Path

TEXT = 4.5
UI = 3.0

PAIRS: list[tuple[str, str, float]] = [
    ("ink", "bg", TEXT),
    ("ink", "surface", TEXT),
    ("ink", "surface-2", TEXT),
    ("muted", "bg", TEXT),
    ("muted", "surface", TEXT),
    ("muted", "surface-2", TEXT),
    ("on-primary", "primary", TEXT),
    ("on-primary", "primary-hover", TEXT),
    ("ink", "primary-soft", TEXT),
    ("muted", "primary-soft", TEXT),
    ("accent-ink", "bg", TEXT),
    ("accent-ink", "surface", TEXT),
    ("accent-ink", "surface-2", TEXT),
    ("accent-ink", "primary-soft", TEXT),
    ("primary", "bg", TEXT),
    ("primary", "surface", TEXT),
    ("success-ink", "success-soft", TEXT),
    ("success-ink", "surface", TEXT),
    ("success-ink", "bg", TEXT),
    ("on-success", "success", TEXT),
    ("error-ink", "error-soft", TEXT),
    ("error-ink", "surface", TEXT),
    ("error-ink", "bg", TEXT),
    ("on-error", "error", TEXT),
    ("line-strong", "surface", UI),
    ("line-strong", "bg", UI),
    ("focus", "bg", UI),
    ("focus", "surface", UI),
]


def tokens(css: str, selector: str) -> dict[str, str]:
    start = css.index(selector)
    end = css.index("}", start)
    return dict(re.findall(r"--([\w-]+):\s*(#[0-9a-fA-F]{6})", css[start:end]))


def luminance(hex_colour: str) -> float:
    channels = [int(hex_colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def ratio(a: str, b: str) -> float:
    dark, light = sorted([luminance(a), luminance(b)])
    return (light + 0.05) / (dark + 0.05)


def main() -> int:
    path = Path(sys.argv[1] if len(sys.argv) > 1 else "web/src/index.css")
    css = path.read_text()
    light = tokens(css, ":root,")
    dark = tokens(css, "[data-theme='dark']")
    failures = 0
    print(f"{'pair':32} light  dark")
    for fg, bg, target in PAIRS:
        lr = ratio(light[fg], light[bg])
        dr = ratio(dark[fg], dark[bg])
        ok = lr >= target and dr >= target
        failures += not ok
        print(f"{fg + ' on ' + bg:32} {lr:5.1f} {dr:5.1f}{'' if ok else '  <-- FAIL'}")
    print(f"brass on surface (light, never text): {ratio(light['brass'], light['surface']):.2f}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
