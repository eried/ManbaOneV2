"""Light Show effects and themes: frame lists for the modder's LED engine.

LEDs 0-4 are the right grip (bottom to top), 5-9 the left grip (top to bottom), as the player
holds the controller, so the 10 LEDs form one loop. Every effect returns
(frames, frame time in ms, fade); a frame is 10 colors like "#ff8000".
"""

import colorsys
import math
import random

OFF = "#000000"


def hexc(r, g, b):
    return "#%02x%02x%02x" % tuple(max(0, min(255, round(v))) for v in (r, g, b))


def rgb(c):
    return int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16)


def hue(h, v=1.0, sat=1.0):
    return hexc(*(255 * c for c in colorsys.hsv_to_rgb(h % 1, sat, v)))


def dim(c, v):
    return hexc(*(k * v for k in rgb(c)))


def blend(a, b, t):
    ra, rb = rgb(a), rgb(b)
    return hexc(*(ra[k] + (rb[k] - ra[k]) * t for k in range(3)))


def height(i):
    """0 at the bottom of a grip, 4 at the top."""
    return i if i < 5 else 9 - i


def by_height(levels):
    """The same picture on both grips: levels[0] at the bottom to levels[4] at the top."""
    return [levels[height(i)] for i in range(10)]


def grey(c):
    v = max(rgb(c))
    return hexc(v, v, v)


# ----------------------------------------------------------------------------- effects
def rainbow_cycle():
    return [[hue(i / 10 + f / 10) for i in range(10)] for f in range(10)], 150, True


def rainbow_rise():
    return [by_height([hue(h / 5 - f / 10) for h in range(5)]) for f in range(10)], 120, True


def comet(c="#00a0ff"):
    tail = [1.0, 0.45, 0.18, 0.06]
    return [[dim(c, tail[(p - i) % 10]) if (p - i) % 10 < 4 else OFF for i in range(10)]
            for p in range(10)], 90, True


def meteor(c="#ffffff"):
    tail = [1.0, 0.4, 0.12]
    return [by_height([dim(c, tail[p - h]) if 0 <= p - h < 3 else OFF for h in range(5)])
            for p in range(8)], 90, True


def chase(c="#00a0ff"):
    return [[c if i == p else OFF for i in range(10)] for p in range(10)], 120, False


def bounce(c="#ff2040"):
    path = [0, 1, 2, 3, 4, 3, 2, 1]
    return [by_height([dim(c, max(0, 1 - abs(h - p) * 0.6)) for h in range(5)]) for p in path], 110, True


def fill_up(c="#40ff60"):
    steps = [[c if h < n else OFF for h in range(5)] for n in range(6)]
    steps += [[c if h >= n else OFF for h in range(5)] for n in range(1, 5)]
    return [by_height(s) for s in steps], 120, True


def wipe(a="#ff0060", b="#00c0ff"):
    out = [[a if i <= p else b for i in range(10)] for p in range(10)]
    out += [[b if i <= p else a for i in range(10)] for p in range(10)]
    return out, 70, False


def breathe(c="#ff0040"):
    return [[c] * 10, [dim(c, 0.05)] * 10], 1200, True


def heartbeat(c="#ff0020"):
    return [[dim(c, v)] * 10 for v in (1.0, 0.15, 0.8, 0.04, 0.04, 0.04)], 140, True


def strobe(c="#ffffff"):
    return [[c] * 10, [OFF] * 10], 50, False


def blink(c="#ffffff"):
    return [[c] * 10, [OFF] * 10], 400, False


def twinkle(c="#ffffff", seed=5):
    r = random.Random(seed)
    return [[dim(c, r.choice([0, 0, 0, 0.15, 1.0])) for _ in range(10)] for _ in range(16)], 160, True


def sparkle(c="#0040ff", seed=3):
    r = random.Random(seed)
    return [["#ffffff" if r.random() < 0.15 else dim(c, 0.35) for _ in range(10)] for _ in range(16)], 110, True


def alternate(a="#ff0000", b="#0000ff"):
    return [[a if i % 2 else b for i in range(10)], [b if i % 2 else a for i in range(10)]], 400, True


def fire(seed=9):
    r = random.Random(seed)
    return [[hexc(255 * v, 70 * v * r.random() + 20 * v, 0) for v in (r.uniform(0.35, 1.0) for _ in range(10))]
            for _ in range(16)], 90, True


def candle(seed=4):
    r = random.Random(seed)
    return [[dim("#ff9329", r.uniform(0.55, 1.0)) for _ in range(10)] for _ in range(16)], 130, True


def waves(h1, h2):
    return [[hue(h1 + (h2 - h1) * (0.5 + 0.5 * math.sin(f / 16 * 2 * math.pi + height(i) * 0.9)),
                 0.4 + 0.6 * (0.5 + 0.5 * math.sin(f / 16 * 4 * math.pi + i)))
             for i in range(10)] for f in range(16)]


def aurora():
    return waves(0.33, 0.8), 220, True


def ocean():
    return waves(0.5, 0.66), 200, True


def police():
    red, blue = "#ff0000", "#0030ff"
    left, right = [OFF] * 5 + [red] * 5, [blue] * 5 + [OFF] * 5
    return [left, [OFF] * 10, left, [OFF] * 10, right, [OFF] * 10, right, [OFF] * 10], 70, False


def solid(c):
    return [[c] * 10], 200, False


def grips(left, right):
    return [[right] * 5 + [left] * 5], 200, False


def height_gradient(bottom, top):
    return [by_height([blend(bottom, top, h / 4) for h in range(5)])], 200, False


def order_test():
    return [[hue(i / 10) if j == i else OFF for j in range(10)] for i in range(10)], 1000, False


# ----------------------------------------------------------------------------- themes
def anim(effect, react="none", menu_color=False, ms=None):
    frames, default_ms, fade = effect
    if menu_color:
        frames = [[grey(c) for c in f] for f in frames]
    return {"frames": frames, "ms": ms or default_ms, "fade": fade, "menu_color": menu_color, "react": react}


# Each theme sets the four light modes: Always on + Multicolor, Always on + a color (follows the menu
# color), Breathing + Multicolor, Breathing + a color (follows the menu color).
THEMES = {
    "Neon": lambda: (anim(rainbow_cycle()), anim(comet("#ffffff"), menu_color=True),
                     anim(rainbow_rise()), anim(breathe("#ffffff"), menu_color=True)),
    "Fire and ice": lambda: (anim(fire()), anim(meteor("#ffffff"), menu_color=True),
                             anim(ocean()), anim(heartbeat("#ffffff"), menu_color=True)),
    "Aurora": lambda: (anim(aurora()), anim(twinkle("#ffffff"), menu_color=True),
                       anim((waves(0.75, 0.95), 240, True)), anim(breathe("#ffffff"), menu_color=True, ms=2000)),
    "Racing": lambda: (anim(height_gradient("#00ff40", "#ff0000"), react="triggers"),
                       anim(solid("#ffffff"), react="triggers", menu_color=True),
                       anim(rainbow_cycle(), react="triggers_glow"),
                       anim(fill_up("#ffffff"), menu_color=True)),
    "Reactive": lambda: (anim(rainbow_cycle(), react="buttons"),
                         anim(solid("#ffffff"), react="buttons", menu_color=True),
                         anim(aurora(), react="sticks"),
                         anim(solid("#ffffff"), react="sticks", menu_color=True)),
    "Calm": lambda: (anim(candle()), anim(breathe("#ffffff"), menu_color=True, ms=2000),
                     anim((waves(0.45, 0.6), 400, True)), anim(sparkle("#ffffff"), menu_color=True, ms=300)),
    "Battery gauge": lambda: (anim(height_gradient("#ff0000", "#00ff40"), react="battery"),
                              anim(solid("#ffffff"), react="battery", menu_color=True),
                              anim(rainbow_rise(), react="battery"),
                              anim(breathe("#ffffff"), react="battery", menu_color=True)),
}
