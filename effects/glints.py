"""Twinkling stars of light on the lamps, candles and fairy lights in a
background picture, each in the colour of its light."""

from __future__ import annotations

import math
from dataclasses import dataclass
from functools import cache

import cv2
import numpy as np

# Lights are looked for at this height, whatever the picture's size is.
HEIGHT = 720
# The most stars in one picture, and the closest two of them may be, as a
# share of the picture height.
MOST = 90
APART = 0.026
# A picture with more than this share of bright pixels was taken by day.
DAYLIGHT = 0.12
# Side of the pictures the stars are drawn from.
SIZE = 256


@dataclass
class Light:
    # Position and size as shares of the picture's height.
    x: float
    y: float
    size: float
    # Blue, green, red; the strongest of them is 1.
    color: np.ndarray
    # 0..1, how much it stands out.
    power: float


def _among(pixels: np.ndarray, found: np.ndarray, flames: bool) -> list[Light]:
    """Those of the bright spots marked in `found` that are lights, or, with
    `flames`, those that light up something coloured right around them."""
    height, width = found.shape
    lights = []
    count, labels, stats, centers = cv2.connectedComponentsWithStats(found.astype(np.uint8), connectivity=8)
    for index in range(1, count):
        left, top, wide, high, area = stats[index]
        # Lettering is long, thin or has gaps; a lamp or a flame is compact.
        if area < 3 or area > (2000 if flames else 900) or area < (0.4 if flames else 0.5) * wide * high:
            continue
        if wide > (3.0 if flames else 1.8) * high + 1 or high > 3.2 * wide + 1:
            continue
        x, y = centers[index]
        radius = math.sqrt(area / math.pi)
        reach = int(math.ceil(radius * 2.0 + 10))
        x0, y0 = max(0, int(x) - reach), max(0, int(y) - reach)
        x1, y1 = min(width, int(x) + reach + 1), min(height, int(y) + reach + 1)
        part = pixels[y0:y1, x0:x1]
        mine = (labels[y0:y1, x0:x1] == index).astype(np.uint8)
        away = cv2.distanceTransform(1 - mine, cv2.DIST_L2, 3)
        others = (labels[y0:y1, x0:x1] != 0) & (mine == 0)
        bright = part.max(axis=2)
        if float(bright[mine > 0].max()) < 246.0:
            continue
        ring = (away > 2.0) & (away <= 4.5) & ~others
        beyond = (away > 6.0) & ~others
        if ring.sum() < 8 or beyond.sum() < 8:
            continue
        # Light fades outwards; around lettering there is just the wall.
        if float(bright[ring].mean()) < 1.12 * float(np.median(bright[beyond])) + 6.0:
            continue
        spill = part[ring].mean(axis=0)
        strongest = float(spill.max())
        if strongest < (150 if flames else 60):
            continue
        if flames and float(spill.min()) > 0.55 * strongest:
            continue
        peak = float(bright[mine > 0].mean())
        color = spill / strongest
        # The burnt-out middle hides the colour; the spill shows it.
        power = min(1.0, (peak - 190.0) / 60.0) * min(1.0, 0.45 + radius / 9.0)
        lights.append(Light(x / height, y / height, radius / height, color, power))
    return lights


def find_lights(picture: np.ndarray) -> list[Light]:
    """The point lights in `picture`, strongest first.

    Something white is not a light yet: lettering and snow are just as bright.
    A light burns out the middle and spills its colour around it."""
    scale = HEIGHT / picture.shape[0]
    small = cv2.resize(picture, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    value = small.max(axis=2)
    # By day, snow, clouds and windows are as bright as any lamp.
    if (value > 205).mean() > DAYLIGHT:
        return []
    # What is bright compared with its surroundings, and small.
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (35, 35))
    stands_out = cv2.morphologyEx(value, cv2.MORPH_TOPHAT, kernel)
    pixels = small.astype(np.float32)
    # The second look finds flames inside something that is lit by them.
    lights = _among(pixels, (value > 205) & (stands_out > 70), False) + _among(pixels, value > 248, True)
    lights.sort(key=lambda light: -light.power)
    kept: list[Light] = []
    for light in lights:
        if all(math.hypot(light.x - other.x, light.y - other.y) > APART for other in kept):
            kept.append(light)
            if len(kept) == MOST:
                break
    return kept


@cache
def _star() -> tuple[np.ndarray, np.ndarray]:
    """The rays and the glow of one star, 0..1."""
    grid = (np.arange(SIZE, dtype=np.float32) + 0.5) / SIZE * 2.0 - 1.0
    x, y = np.meshgrid(grid, grid)
    away = np.sqrt(x * x + y * y)
    rays = np.zeros_like(x)
    for turn, length, strength in ((0.0, 1.0, 1.0), (math.pi / 4.0, 0.5, 0.55)):
        for angle in (turn, turn + math.pi / 2.0):
            along = np.abs(x * math.cos(angle) + y * math.sin(angle)) / length
            across = np.abs(y * math.cos(angle) - x * math.sin(angle))
            # Each ray gets thinner and fainter towards its tip.
            fade = np.clip(1.0 - along, 0.0, 1.0)
            rays += strength * fade ** 1.6 * np.exp(-((across / (0.008 + 0.022 * fade)) ** 2))
    edge = np.clip(1.0 - away, 0.0, 1.0)
    glow = 0.34 * np.exp(-((away / 0.30) ** 2)) * edge + 0.7 * np.exp(-((away / 0.07) ** 2))
    return np.clip(rays, 0.0, 1.0).astype(np.float32), np.clip(glow, 0.0, 1.0).astype(np.float32)


def _stamp(light: Light, part: np.ndarray, reach: float, white: float, width: int, height: int):
    """Where to add which light: `part` of a star, `reach` pixels long."""
    x, y = light.x * height, light.y * height
    x0, y0 = max(0, int(x - reach)), max(0, int(y - reach))
    x1, y1 = min(width, int(x + reach) + 2), min(height, int(y + reach) + 2)
    if x1 <= x0 or y1 <= y0:
        return None
    # Shrink first, or the thin rays break up.
    size = min(SIZE, max(8, math.ceil(2.0 * reach)))
    part = cv2.resize(part, (size, size), interpolation=cv2.INTER_AREA)
    scale = 2.0 * reach / size
    matrix = np.array([[scale, 0.0, x - reach - x0], [0.0, scale, y - reach - y0]])
    part = cv2.warpAffine(part, matrix, (x1 - x0, y1 - y0), flags=cv2.INTER_LINEAR)
    color = 255.0 * (light.color * (1.0 - white) + white)
    return slice(y0, y1), slice(x0, x1), np.round(part[:, :, None] * color).astype(np.uint8)


class Glints:
    """Every star is drawn once per picture; from then on only the brightness
    of its glow and of its rays changes, which costs next to nothing."""

    def __init__(self):
        self.picture: np.ndarray | None = None
        self.stars: list[tuple] = []

    def _prepare(self, picture: np.ndarray) -> None:
        self.picture = picture
        self.stars = []
        height, width = picture.shape[:2]
        rays, glow = _star()
        rng = np.random.default_rng(7)
        for light in find_lights(picture):
            reach = height * (0.022 + 0.075 * light.power ** 1.5) * rng.uniform(0.8, 1.2)
            # The rays carry the light's colour, the middle is nearer to white.
            stamps = (_stamp(light, glow, 0.6 * reach, 0.35, width, height),
                      _stamp(light, rays, reach, 0.15, width, height))
            if all(stamps):
                self.stars.append((light.power, *rng.uniform(0.0, 2.0 * math.pi, 2), rng.uniform(0.6, 1.5), *stamps))

    def draw(self, picture: np.ndarray, amount: float, time_s: float) -> np.ndarray:
        """`picture` with its lights twinkling; the original is left alone."""
        if picture is not self.picture:
            self._prepare(picture)
        if not self.stars or amount <= 0.01:
            return picture
        picture = picture.copy()
        for power, phase, other, pace, glow, rays in self.stars:
            # Two waves that rarely peak together: mostly a calm shimmer, and
            # now and then a light flashes up.
            wave = 0.5 + 0.5 * math.sin(phase + time_s * pace * 1.7)
            flash = wave * (0.5 + 0.5 * math.sin(other + time_s * pace * 0.83))
            strength = amount * (0.5 + 0.5 * power)
            for (rows, columns, light), shine in ((glow, strength * (0.35 + 0.65 * wave)),
                                                  (rays, strength * (0.20 + 1.5 * flash))):
                if shine > 0.04:
                    place = picture[rows, columns]
                    cv2.scaleAdd(light, min(shine, 1.3), place, dst=place)
        return picture
