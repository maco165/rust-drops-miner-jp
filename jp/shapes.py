"""
The icons and the round shapes of the window. Tk can't draw smooth edges, so all of them are images.
"""
from __future__ import annotations

import re
import math
from functools import lru_cache
from typing import NamedTuple, TYPE_CHECKING

from PIL import Image, ImageDraw

if TYPE_CHECKING:
    from typing_extensions import TypeAlias


Point: TypeAlias = "tuple[float, float]"
# everything is drawn this many times larger at first
DETAIL = 8
TOKENS = re.compile(r"[A-Za-z]|-?(?:\d*\.\d+|\d+)")
VALUES = {'M': 2, 'L': 2, 'H': 1, 'V': 1, 'C': 6, 'A': 7, 'Z': 0}


class Stroke(NamedTuple):
    """The path is written like in an SVG file, but its arcs have to be parts of a circle."""
    path: str
    width: float = 1.75
    filled: bool = False
    dash: tuple[float, float] | None = None


def _circle(x: float, y: float, r: float) -> str:
    return f"M{x - r} {y}A{r} {r} 0 0 1 {x + r} {y}A{r} {r} 0 0 1 {x - r} {y}Z"


def _box(x: float, y: float, w: float, h: float, r: float) -> str:
    return (
        f"M{x + r} {y}H{x + w - r}A{r} {r} 0 0 1 {x + w} {y + r}V{y + h - r}A{r} {r} 0 0 1 {x + w - r} {y + h}"
        f"H{x + r}A{r} {r} 0 0 1 {x} {y + h - r}V{y + r}A{r} {r} 0 0 1 {x + r} {y}Z"
    )


# all of them are 20 x 20
ICONS: dict[str, tuple[Stroke, ...]] = {
    "live": (Stroke("M5 11.5v4M10 4.5v11M15 8v7.5", 2.6),),
    "start": (Stroke("M6.2 4.8v10.4l8.6-5.2z", filled=True),),
    "stop": (Stroke(_box(5.5, 5.5, 9, 9, 2), 0, True),),
    "next": (Stroke("M5.5 5.6v8.8l6.6-4.4z", filled=True), Stroke("M14.5 5.5v9")),
    "gift": (
        Stroke(_box(4, 8.5, 12, 8, 1.5)),
        Stroke("M3 5.75h14V8.5H3zM10 5.75V16.5"),
        Stroke("M10 5.75c-1.6 0-3.2-.6-3.2-1.8 0-1.5 2.4-1.4 3.2 1.8.8-3.2 3.2-3.3 3.2-1.8 0 1.2-1.6 1.8-3.2 1.8z"),
    ),
    "done": (Stroke(_circle(10, 10, 7.25)), Stroke("M6.6 10.3l2.4 2.4 4.5-4.9")),
    "now": (Stroke(_circle(10, 10, 7.25)), Stroke(_circle(10, 10, 3.25), 0, True)),
    "later": (Stroke(_circle(10, 10, 7.25), dash=(2.5, 3)),),
    "small": (Stroke(_box(3, 4, 14, 12, 3)), Stroke(_box(10, 9.5, 5, 4.5, 1), 0, True)),
    "tray": (
        Stroke("M10 3.5V11M6.75 8 10 11.25 13.25 8"),
        Stroke("M4 13.5v1.25a1.75 1.75 0 0 0 1.75 1.75h8.5A1.75 1.75 0 0 0 16 14.75V13.5"),
    ),
    "folder": (Stroke(
        "M3 6.5A1.5 1.5 0 0 1 4.5 5h3a1.5 1.5 0 0 1 1.2.6l.9 1.2h5.9A1.5 1.5 0 0 1 17 8.3v6.2a1.5 1.5 0 0 1-1.5 1.5"
        "h-11A1.5 1.5 0 0 1 3 14.5z"
    ),),
    "open": (Stroke("M7.5 5.5h7v7M14.5 5.5l-9 9"),),
    "up": (Stroke("M10 15.5v-11M5.5 9 10 4.5 14.5 9"),),
    "close": (Stroke("M5.5 5.5l9 9M14.5 5.5l-9 9"),),
    "check": (Stroke("M4.5 10.5l3.5 3.5 7.5-8"),),
    "down": (Stroke("M6 8l4 4 4-4"),),
    "fold": (Stroke("M6 12l4-4 4 4"),),
    "dot": (Stroke(_circle(10, 10, 4), 0, True),),
    "square": (Stroke(_box(4, 4, 12, 12, 4), 0, True),),
}


def _bend(start: Point, r: float, large: bool, sweep: bool, end: Point) -> list[Point]:
    """Part of a circle, without its first point"""
    half_x, half_y = (start[0] - end[0]) / 2, (start[1] - end[1]) / 2
    square = half_x ** 2 + half_y ** 2
    # a bit too small is enough to only just reach the other end
    factor = math.sqrt(max(0.0, r * r - square) / square) * (1 if large != sweep else -1)
    x = (start[0] + end[0]) / 2 + factor * half_y
    y = (start[1] + end[1]) / 2 - factor * half_x
    first = math.atan2(start[1] - y, start[0] - x)
    turn = math.atan2(end[1] - y, end[0] - x) - first
    if sweep and turn < 0:
        turn += 2 * math.pi
    elif not sweep and turn > 0:
        turn -= 2 * math.pi
    steps = math.ceil(abs(turn) / (math.pi / 32))
    radius = math.hypot(start[0] - x, start[1] - y)
    return [
        (x + radius * math.cos(first + turn * i / steps), y + radius * math.sin(first + turn * i / steps))
        for i in range(1, steps + 1)
    ]


def _curve(p0: Point, p1: Point, p2: Point, p3: Point, steps: int = 16) -> list[Point]:
    result: list[Point] = []
    for i in range(1, steps + 1):
        t = i / steps
        a, b, c, d = (1 - t) ** 3, 3 * (1 - t) ** 2 * t, 3 * (1 - t) * t ** 2, t ** 3
        result.append((
            a * p0[0] + b * p1[0] + c * p2[0] + d * p3[0], a * p0[1] + b * p1[1] + c * p2[1] + d * p3[1]
        ))
    return result


def trace(path: str) -> list[list[Point]]:
    """Turns a path into lines that are made out of points."""
    lines: list[list[Point]] = []
    tokens = TOKENS.findall(path)
    command, x, y = '', 0.0, 0.0
    while tokens:
        if tokens[0].isalpha():
            command = tokens.pop(0)
        count = VALUES[command.upper()]
        v = [float(token) for token in tokens[:count]]
        del tokens[:count]
        left, top = (x, y) if command.islower() else (0.0, 0.0)
        kind = command.upper()
        if kind == 'M':
            x, y = left + v[0], top + v[1]
            lines.append([(x, y)])
            # what follows without another letter is a line
            command = 'l' if command.islower() else 'L'
            continue
        elif kind == 'Z':
            points = [lines[-1][0]]
        elif kind == 'H':
            points = [(left + v[0], y)]
        elif kind == 'V':
            points = [(x, top + v[0])]
        elif kind == 'C':
            points = _curve(
                (x, y), (left + v[0], top + v[1]), (left + v[2], top + v[3]), (left + v[4], top + v[5])
            )
        elif kind == 'A':
            points = _bend((x, y), v[0], bool(v[3]), bool(v[4]), (left + v[5], top + v[6]))
        else:
            points = [(left + v[0], top + v[1])]
        lines[-1].extend(points)
        x, y = points[-1]
    return lines


def _split(points: list[Point], dash: tuple[float, float]) -> list[list[Point]]:
    """Into the parts of a dashed line"""
    parts: list[list[Point]] = [[points[0]]]
    index, left = 0, dash[0]
    for start, end in zip(points, points[1:]):
        length, done = math.dist(start, end), 0.0
        while length - done > left:
            done += left
            point = (
                start[0] + (end[0] - start[0]) * done / length, start[1] + (end[1] - start[1]) * done / length
            )
            if index == 0:
                parts[-1].append(point)
            else:
                parts.append([point])
            index = 1 - index
            left = dash[index]
        left -= length - done
        if index == 0:
            parts[-1].append(end)
    return parts


def draw_strokes(strokes: tuple[Stroke, ...], size: int, units: float) -> Image.Image:
    """Returns how much of every pixel is covered."""
    scale = size * DETAIL / units
    mask = Image.new('L', (size * DETAIL, size * DETAIL))
    draw = ImageDraw.Draw(mask)
    for stroke in strokes:
        width = stroke.width * scale
        for line in trace(stroke.path):
            for part in ([line] if stroke.dash is None else _split(line, stroke.dash)):
                points = [(x * scale, y * scale) for x, y in part]
                if stroke.filled:
                    draw.polygon(points, fill=255)
                if width:
                    draw.line(points, fill=255, width=round(width), joint="curve")
                    for x, y in (points[0], points[-1]):
                        draw.ellipse((x - width / 2, y - width / 2, x + width / 2, y + width / 2), fill=255)
    return mask.reduce(DETAIL)


@lru_cache(maxsize=None)
def _icon_mask(name: str, size: int) -> Image.Image:
    return draw_strokes(ICONS[name], size, 20)


def _tint(mask: Image.Image, color: str) -> Image.Image:
    image = Image.new("RGBA", mask.size, color)
    image.putalpha(mask)
    return image


def draw_icon(name: str, size: int, color: str) -> Image.Image:
    return _tint(_icon_mask(name, size), color)


@lru_cache(maxsize=256)
def _round_mask(width: int, height: int, radius: float) -> Image.Image:
    mask = Image.new('L', (width * DETAIL, height * DETAIL))
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, width * DETAIL - 1, height * DETAIL - 1), radius * DETAIL, fill=255
    )
    return mask.reduce(DETAIL)


def draw_round(
    width: int, height: int, radius: float, color: str, behind: str | None = None, ring: str | None = None
) -> Image.Image:
    """Without a colour behind it, its corners are transparent. That takes longer to show."""
    if behind is None:
        image = _tint(_round_mask(width, height, radius), color)
    else:
        image = Image.new("RGB", (width, height), behind)
    image.paste(ring or color, mask=_round_mask(width, height, radius))
    if ring is not None:
        inside = _round_mask(width - 4, height - 4, max(0.0, radius - 2))
        image.paste(color, (2, 2), mask=inside)
    return image


def draw_bar(width: int, height: int, share: float, color: str, empty: str, behind: str) -> Image.Image:
    radius = height / 2
    image = draw_round(width, height, radius, empty, behind)
    # even the shortest one is round
    filled = round(width * share) if share <= 0 else max(height, round(width * min(share, 1.0)))
    if filled:
        image.paste(color, (0, 0), mask=_round_mask(filled, height, radius))
    return image


#######################
# ICON OF THE PROGRAM #
#######################

# of the disc, of what's on it, and of the space inside of a ring: as usual, and when something is wrong
LOGO_COLORS = ("#f0763c", "#1c0c04", "#1e2225"), ("#ffd77a", "#1a1f23", "#1e2225")
HEAD = "M9.2 9.7A13 13 0 0 1 23.3 23.8A40 40 0 0 0 9.2 9.7Z"
SMALL_HEAD = "M9.8 10.3A12.2 12.2 0 0 1 22.7 23.2A36 36 0 0 0 9.8 10.3Z"


def draw_logo(size: int, state: str, disc: str, sign: str, inside: str) -> Image.Image:
    """
    The pickaxe on a disc, or on a ring when nothing is being watched. The lines are a bit thicker in the small ones.
    """
    tiny = size <= 20
    if state == "error":
        layers = [
            (disc, Stroke(_circle(16, 16, 16), 0, True)),
            (sign, Stroke("M16 8v10.5", 4.5 if tiny else 4)),
            (sign, Stroke(_circle(16, 24, 2.6 if tiny else 2.4), 0, True)),
        ]
    elif state == "active":
        layers = [
            (disc, Stroke(_circle(16, 16, 16), 0, True)),
            (sign, Stroke(HEAD, 0, True)),
            (sign, Stroke("M9.4 23.6l9-9", 3.5 if tiny else 3.25 if size <= 24 else 3)),
        ]
    else:
        ring = _circle(16, 16, 14 if tiny else 14.5)
        dash = None if state == "idle" else (6.0, 5.0) if tiny else (5.0, 4.11)
        layers = [
            (inside, Stroke(ring, 0, True)),
            (disc, Stroke(ring, 4 if tiny else 3, dash=dash)),
            (disc, Stroke(SMALL_HEAD, 0, True)),
            (disc, Stroke("M10.2 22.8l8-8", 3 if tiny else 2.75)),
        ]
    image = Image.new("RGBA", (size, size))
    for color, stroke in layers:
        image.alpha_composite(_tint(draw_strokes((stroke,), size, 32), color))
    return image
