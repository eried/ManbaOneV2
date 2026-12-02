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


def position_test(right="#ff0000", left="#0040ff"):
    """Which LED is where: the right grip in red (1 alone, 2 and 4, 1 3 5), then the left grip in
    blue (6 alone, 7 and 9, 6 8 10), each after a dark gap and held 1.2 s; then all ten white, to
    compare how bright each looks."""
    def lit(nums, c):
        return [c if n + 1 in nums else OFF for n in range(10)]
    frames = []
    for nums, c in (({1}, right), ({2, 4}, right), ({1, 3, 5}, right), ({6}, left), ({7, 9}, left),
                    ({6, 8, 10}, left), (set(range(1, 11)), "#ffffff")):
        frames += [[OFF] * 10, lit(nums, c), lit(nums, c)]
    return frames, 600, False


def spectrum():
    return [[hue(f / 12)] * 10 for f in range(12)], 250, True


def rainbow_breathe():
    base = [hue(i / 10) for i in range(10)]
    return [base, [dim(c, 0.05) for c in base]], 1300, True


def twin_comets(a="#ff0040", b="#00c0ff"):
    tail = [1.0, 0.4, 0.12]
    out = []
    for p in range(10):
        f = []
        for i in range(10):
            da, db = (p - i) % 10, (p + 5 - i) % 10
            f.append(dim(a, tail[da]) if da < 3 else dim(b, tail[db]) if db < 3 else OFF)
        out.append(f)
    return out, 100, True


def spin(a="#ff00ff", b="#00ffff"):
    return [[a if (i - p) % 10 < 5 else b for i in range(10)] for p in range(10)], 120, True


def scanner(c="#ff0000"):
    path = list(range(10)) + list(range(8, 0, -1))
    tail = [1.0, 0.3, 0.08]
    return [[dim(c, tail[abs(i - p)]) if abs(i - p) < 3 else OFF for i in range(10)] for p in path], 70, True


def rain(c="#40a0ff", seed=6):
    r = random.Random(seed)
    drops = [r.randrange(8) for _ in range(2)]
    out = []
    for f in range(16):
        levels_l, levels_r = [OFF] * 5, [OFF] * 5
        for k, start in enumerate((drops[0], drops[1])):
            h = 4 - ((f + start * 3) % 6)
            if 0 <= h < 5:
                (levels_l if k else levels_r)[h] = c
        out.append(levels_r + levels_l[::-1])
    return out, 90, True


def bubbles(c="#40ffc0"):
    return [by_height([c if (h - f) % 4 == 0 else dim(c, 0.08) for h in range(5)]) for f in range(4)], 160, True


def grip_swap(a="#ff0000", b="#0000ff"):
    return [[b] * 5 + [a] * 5, [a] * 5 + [b] * 5], 500, True


def pulse_wave(c="#8000ff"):
    return [by_height([dim(c, 0.15 + 0.85 * (0.5 + 0.5 * math.sin((h - f) * math.pi / 3))) for h in range(5)])
            for f in range(6)], 110, True


def color_fade(a="#ff0060", b="#0060ff"):
    return [[a] * 10, [b] * 10], 1000, True


def lava():
    r = random.Random(11)
    return [[blend("#ff2000", "#ff8000", r.random()) if r.random() < 0.7 else "#801000" for _ in range(10)]
            for _ in range(12)], 300, True


def forest():
    return waves(0.22, 0.4), 260, True


def sunset():
    return [by_height([blend("#ff4000", "#6000c0", (h + f) % 8 / 7 if (h + f) % 8 < 8 else 0) for h in range(5)])
            for f in range(8)], 300, True


def lightning(seed=8):
    r = random.Random(seed)
    out = []
    for f in range(20):
        flash = r.random() < 0.15
        out.append(["#ffffff" if flash else dim("#2030ff", 0.25 + 0.1 * r.random()) for _ in range(10)])
    return out, 80, False


def candy_cane(a="#ff0000", b="#ffffff"):
    return [by_height([a if (h + f) % 4 < 2 else b for h in range(5)]) for f in range(4)], 180, True


def christmas_lights(seed=12):
    r = random.Random(seed)
    palette = ["#ff0000", "#00ff00", "#ffb000", "#0040ff", "#ff00a0"]
    base = [palette[i % 5] for i in range(10)]
    return [[dim(c, r.choice([1.0, 1.0, 0.4, 0.15])) for c in base] for _ in range(12)], 250, True


def christmas_tree(seed=13):
    r = random.Random(seed)
    palette = ["#ff0000", "#ffd000", "#0040ff", "#ff00ff", "#ffffff"]
    out = []
    for _ in range(12):
        out.append([r.choice(palette) if r.random() < 0.3 else "#00a020" for _ in range(10)])
    return out, 300, True


def red_green(a="#ff0000", b="#00ff00"):
    return [[a if i % 2 else b for i in range(10)], [b if i % 2 else a for i in range(10)]], 700, True


def snowfall(seed=14):
    r = random.Random(seed)
    out = []
    flakes = [(r.randrange(2), r.randrange(10)) for _ in range(3)]
    for f in range(20):
        levels = {0: ["#000a30"] * 5, 1: ["#000a30"] * 5}
        for grip, start in flakes:
            h = 4 - ((f + start) % 7)
            if 0 <= h < 5:
                levels[grip][h] = "#ffffff"
        out.append(levels[0] + levels[1][::-1])
    return out, 110, True


def halloween(seed=15):
    r = random.Random(seed)
    return [[r.choice(["#ff6000", "#ff6000", "#7000c0", "#200030"]) for _ in range(10)] for _ in range(12)], 200, True


def pumpkin(seed=16):
    r = random.Random(seed)
    return [[dim("#ff5a00", r.uniform(0.35, 1.0)) for _ in range(10)] for _ in range(14)], 110, True


def ghost():
    return [[dim("#a0ffc0", v)] * 10 for v in (0.05, 0.3, 0.8, 0.3, 0.05, 0.0, 0.0)], 300, True


def valentine():
    return [[dim(c, v)] * 10 for c, v in (("#ff0040", 1.0), ("#ff60a0", 0.2), ("#ff0040", 0.8),
                                           ("#ff60a0", 0.05), ("#ff60a0", 0.05))], 160, True


def shamrock():
    return waves(0.28, 0.38), 240, True


def fireworks(seed=17):
    r = random.Random(seed)
    out = []
    for burst in range(5):
        c = hue(r.random())
        center = r.randrange(10)
        for step, v in enumerate((1.0, 0.7, 0.4, 0.15)):
            out.append([dim(c, v) if min((i - center) % 10, (center - i) % 10) <= step else OFF for i in range(10)])
        out.append([OFF] * 10)
    return out, 90, True


def new_year(seed=18):
    r = random.Random(seed)
    return [["#ffffff" if r.random() < 0.15 else dim("#ffb000", r.uniform(0.3, 1.0)) for _ in range(10)]
            for _ in range(14)], 120, True


def easter():
    pastels = ["#ffb0d0", "#b0e0ff", "#fff0a0", "#c0ffb0", "#e0c0ff"]
    return [[pastels[(i + f) % 5] for i in range(10)] for f in range(5)], 500, True


def tricolor(a="#ff0000", b="#ffffff", c="#0040ff"):
    cols = [a, b, c]
    return [[cols[(i + f) % 3] for i in range(10)] for f in range(3)], 400, True


# ----------------------------------------------------------------------------- the effect library
class Effect:
    """One entry of the gallery: ``make(*colors)`` -> (frames, ms, fade)."""

    def __init__(self, name, category, make, colors=(), about=""):
        self.name, self.category, self.make, self.colors, self.about = name, category, make, list(colors), about


CATEGORIES = ["Rainbow", "Motion", "Pulse", "Nature", "Holidays", "Tests"]
EFFECTS = [
    Effect("Rainbow cycle", "Rainbow", rainbow_cycle, about="A rainbow running around both grips."),
    Effect("Rainbow rise", "Rainbow", rainbow_rise, about="Rainbow bands rising up both grips."),
    Effect("Spectrum", "Rainbow", spectrum, about="All lights together through every color."),
    Effect("Rainbow breathe", "Rainbow", rainbow_breathe, about="A still rainbow fading in and out."),
    Effect("Comet", "Motion", comet, ["#00a0ff"], "A light with a fading tail running around."),
    Effect("Twin comets", "Motion", twin_comets, ["#ff0040", "#00c0ff"], "Two comets chasing each other."),
    Effect("Meteor", "Motion", meteor, ["#ffffff"], "Streaks rising up both grips."),
    Effect("Chase", "Motion", chase, ["#00a0ff"], "One light running around."),
    Effect("Scanner", "Motion", scanner, ["#ff0000"], "A light sweeping back and forth."),
    Effect("Bounce", "Motion", bounce, ["#ff2040"], "A light bouncing up and down both grips."),
    Effect("Spin", "Motion", spin, ["#ff00ff", "#00ffff"], "Two halves turning around."),
    Effect("Fill up", "Motion", fill_up, ["#40ff60"], "Both grips filling up, then emptying."),
    Effect("Color wipe", "Motion", wipe, ["#ff0060", "#00c0ff"], "One color sweeping over the other."),
    Effect("Rain", "Motion", rain, ["#40a0ff"], "Drops falling down the grips."),
    Effect("Bubbles", "Motion", bubbles, ["#40ffc0"], "Bubbles rising."),
    Effect("Breathe", "Pulse", breathe, ["#ff0040"], "One color fading in and out."),
    Effect("Heartbeat", "Pulse", heartbeat, ["#ff0020"], "A double beat, then rest."),
    Effect("Color fade", "Pulse", color_fade, ["#ff0060", "#0060ff"], "Fading from one color to the other."),
    Effect("Pulse wave", "Pulse", pulse_wave, ["#8000ff"], "Brightness waves up the grips."),
    Effect("Grip swap", "Pulse", grip_swap, ["#ff0000", "#0000ff"], "The grips trading colors."),
    Effect("Alternate", "Pulse", alternate, ["#ff0000", "#0000ff"], "Every other light trading colors."),
    Effect("Blink", "Pulse", blink, ["#ffffff"], "On and off."),
    Effect("Strobe", "Pulse", strobe, ["#ffffff"], "Fast flashes."),
    Effect("Police", "Pulse", police, about="Red and blue flashes, one grip at a time."),
    Effect("Fire", "Nature", fire, about="Flickering flames."),
    Effect("Candle", "Nature", candle, about="A warm, gentle flicker."),
    Effect("Lava", "Nature", lava, about="Slow glowing reds and oranges."),
    Effect("Aurora", "Nature", aurora, about="Green and purple waves."),
    Effect("Ocean", "Nature", ocean, about="Blue and cyan waves."),
    Effect("Forest", "Nature", forest, about="Moving greens."),
    Effect("Sunset", "Nature", sunset, about="Orange to purple, drifting."),
    Effect("Lightning", "Nature", lightning, about="A dark blue storm with flashes."),
    Effect("Twinkle", "Nature", twinkle, ["#ffffff"], "Random stars."),
    Effect("Sparkle", "Nature", sparkle, ["#0040ff"], "White sparkles over a color."),
    Effect("Candy cane", "Holidays", candy_cane, ["#ff0000", "#ffffff"], "Red and white stripes climbing."),
    Effect("Christmas lights", "Holidays", christmas_lights, about="A string of colored bulbs twinkling."),
    Effect("Christmas tree", "Holidays", christmas_tree, about="Green with blinking ornaments."),
    Effect("Red and green", "Holidays", red_green, ["#ff0000", "#00ff00"], "Alternating holiday colors."),
    Effect("Snowfall", "Holidays", snowfall, about="Snowflakes falling through the night."),
    Effect("Halloween", "Holidays", halloween, about="Orange and purple, spooky flicker."),
    Effect("Pumpkin", "Holidays", pumpkin, about="A flickering jack-o'-lantern."),
    Effect("Ghost", "Holidays", ghost, about="A pale glow that fades away."),
    Effect("Valentine", "Holidays", valentine, about="A pink and red heartbeat."),
    Effect("St. Patrick's", "Holidays", shamrock, about="Shimmering greens."),
    Effect("Fireworks", "Holidays", fireworks, about="Colored bursts that fade."),
    Effect("New Year", "Holidays", new_year, about="Gold with white sparkles."),
    Effect("Easter", "Holidays", easter, about="Pastels rolling around."),
    Effect("Flag colors", "Holidays", tricolor, ["#ff0000", "#ffffff", "#0040ff"], "Three colors running around."),
    Effect("Order test", "Tests", order_test, about="LED 1 to 10, one second each, to see the order."),
    Effect("Position test", "Tests", position_test, ["#ff0000", "#0040ff"],
           "Right grip red: 1, then 2 and 4, then 1 3 5. Left grip blue: 6, then 7 and 9, then 6 8 10. "
           "Then all ten white."),
    Effect("Stock colors", "Tests", lambda: ([["#ff0000", "#ff8000", "#ffff00", "#00ff00", "#00ffff",
                                               "#0000ff", "#8000ff", "#ff00ff", "#ff2040", "#ffffff"]], 200, False),
           about="The stock still rainbow, to edit."),
]
BY_NAME = {e.name: e for e in EFFECTS}


# ----------------------------------------------------------------------------- themes
def anim(effect, react="none", menu_color=False, ms=None):
    frames, default_ms, fade = effect
    if menu_color:
        frames = [[grey(c) for c in f] for f in frames]
    return {"frames": frames, "ms": ms or default_ms, "fade": fade, "menu_color": menu_color, "react": react}


# Each theme sets the four light modes: Always on + Multicolor, Always on + a color (follows the menu
# color), Breathing + Multicolor, Breathing + a color (follows the menu color).
W = "#ffffff"
THEMES = {
    "Neon": ("Rainbows, and comets in your menu color.",
             lambda: (anim(rainbow_cycle()), anim(comet(W), menu_color=True),
                      anim(rainbow_rise()), anim(breathe(W), menu_color=True))),
    "Fire and ice": ("Flames and ocean, meteors and a heartbeat.",
                     lambda: (anim(fire()), anim(meteor(W), menu_color=True),
                              anim(ocean()), anim(heartbeat(W), menu_color=True))),
    "Aurora": ("Northern lights and stars.",
               lambda: (anim(aurora()), anim(twinkle(W), menu_color=True),
                        anim((waves(0.75, 0.95), 240, True)), anim(breathe(W), menu_color=True, ms=2000))),
    "Racing": ("Triggers fill the grips like a rev meter.",
               lambda: (anim(height_gradient("#00ff40", "#ff0000"), react="triggers"),
                        anim(solid(W), react="triggers", menu_color=True),
                        anim(rainbow_cycle(), react="triggers_glow"),
                        anim(fill_up(W), menu_color=True))),
    "Reactive": ("Lights up with your buttons and sticks.",
                 lambda: (anim(rainbow_cycle(), react="buttons"),
                          anim(solid(W), react="buttons", menu_color=True),
                          anim(aurora(), react="sticks"),
                          anim(solid(W), react="sticks", menu_color=True))),
    "Calm": ("Slow candle light and soft waves.",
             lambda: (anim(candle()), anim(breathe(W), menu_color=True, ms=2000),
                      anim((waves(0.45, 0.6), 400, True)), anim(sparkle(W), menu_color=True, ms=300))),
    "Battery gauge": ("The grips show the charge level.",
                      lambda: (anim(height_gradient("#ff0000", "#00ff40"), react="battery"),
                               anim(solid(W), react="battery", menu_color=True),
                               anim(rainbow_rise(), react="battery"),
                               anim(breathe(W), react="battery", menu_color=True))),
    "Christmas": ("Candy canes, tree lights and snow.",
                  lambda: (anim(candy_cane()), anim(twinkle(W), menu_color=True),
                           anim(christmas_tree()), anim(snowfall()))),
    "Halloween": ("Pumpkins, ghosts and spooky flicker.",
                  lambda: (anim(halloween()), anim(pumpkin()), anim(ghost()), anim(lightning()))),
    "Winter": ("Snow, ice and northern lights.",
               lambda: (anim(snowfall()), anim(sparkle(W), menu_color=True),
                        anim(ocean()), anim(breathe(W), menu_color=True, ms=1800))),
    "Valentine's": ("Hearts beating in pink and red.",
                    lambda: (anim(valentine()), anim(heartbeat(W), menu_color=True),
                             anim(color_fade("#ff0040", "#ff80c0")), anim(breathe(W), menu_color=True))),
    "New Year": ("Fireworks and gold sparkles.",
                 lambda: (anim(fireworks()), anim(twinkle(W), menu_color=True),
                          anim(new_year()), anim(strobe(W), menu_color=True, ms=120))),
    "Easter": ("Soft pastels.",
               lambda: (anim(easter()), anim(breathe(W), menu_color=True, ms=1600),
                        anim(color_fade("#ffb0d0", "#b0e0ff")), anim(bubbles(W), menu_color=True))),
    "St. Patrick's": ("Shimmering greens.",
                      lambda: (anim(shamrock()), anim(sparkle(W), menu_color=True),
                               anim(forest()), anim(breathe(W), menu_color=True))),
    "Party": ("Fast colors, strobes and comets.",
              lambda: (anim(spin("#ff00ff", "#00ffff")), anim(strobe(W), menu_color=True),
                       anim(twin_comets()), anim(scanner(W), menu_color=True))),
    "Stealth": ("Dim and quiet: the lights only wake when you play.",
                lambda: (anim(solid("#202020"), react="buttons"), anim(solid(W), react="buttons", menu_color=True),
                         anim(solid("#303030"), react="sticks"), anim(breathe(W), menu_color=True, ms=2000))),
}
