"""Anime-style landscapes, drawn here from scratch, so no pictures by others are used.

Every scene is painted on a sheet of 1600 x 1000 and looks the same each time."""
import math
import random

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import (
    QBrush, QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF,
    QRadialGradient,
)

WIDE, HIGH = 1600, 1000
NONE = Qt.PenStyle.NoPen


def color(value, alpha=255):
    result = QColor(value)
    result.setAlpha(alpha)
    return result


def down(p, top, bottom, *stops):
    shade = QLinearGradient(0, top, 0, bottom)
    for number, value in enumerate(stops):
        shade.setColorAt(number / (len(stops) - 1), QColor(value))
    p.fillRect(QRectF(0, top, WIDE, bottom - top), shade)


def glow(p, x, y, radius, value, strength=255):
    light = QRadialGradient(QPointF(x, y), radius)
    light.setColorAt(0, color(value, strength))
    light.setColorAt(.35, color(value, strength * 45 // 100))
    light.setColorAt(1, color(value, 0))
    p.fillRect(QRectF(x - radius, y - radius, 2 * radius, 2 * radius), light)


def dot(p, x, y, radius, value, alpha=255):
    p.setPen(NONE)
    p.setBrush(color(value, alpha))
    p.drawEllipse(QPointF(x, y), radius, radius)


def shape(p, points, fill):
    p.setPen(NONE)
    p.setBrush(QBrush(fill) if isinstance(fill, QLinearGradient) else QColor(fill))
    p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in points]))


def cloud(p, dice, x, y, wide, high, light, middle, shade):
    """Heaps of round puffs in three flat tones, lit from the top left."""
    puffs = []
    count = max(9, int(wide / 26))
    for number in range(count):
        place = number / (count - 1)
        top = math.sin(place * math.pi) ** .8 * (.65 + .35 * math.sin(place * 9 + x))
        for level in range(1 + int(top * high / 60)):
            size = dice.uniform(.55, 1) * (26 + top * high * .24) * (1 - level * .035)
            puffs.append((x + place * wide + dice.uniform(-14, 14),
                          y - level * 52 - dice.uniform(0, 18), max(16, size)))
    whole = QPainterPath()
    whole.setFillRule(Qt.FillRule.WindingFill)
    for px, py, size in puffs:
        whole.addEllipse(QPointF(px, py), size * 1.12, size)
    p.save()
    under = QPainterPath()
    under.addRect(QRectF(x - 200, y - high * 3, wide + 400, high * 3 + 22))
    p.setClipPath(under)
    p.setPen(NONE)
    p.setBrush(QColor(shade))
    p.drawPath(whole)
    p.setClipPath(whole, Qt.ClipOperation.IntersectClip)
    for value, dx, dy, part in ((middle, -5, -13, .93), (light, -13, -27, .70)):
        p.setBrush(QColor(value))
        for px, py, size in puffs:
            p.drawEllipse(QPointF(px + dx * size / 55, py + dy * size / 55),
                          size * 1.12 * part, size * part)
    p.restore()


def hills(p, dice, base, rough, fill, step=40):
    phase = dice.uniform(0, 9)
    points = [(-10, HIGH + 10)]
    for x in range(-10, WIDE + step, step):
        points.append((x, base + math.sin(x / 260 + phase) * rough
                       + math.sin(x / 97 + phase * 2) * rough * .3))
    points.append((WIDE + step, HIGH + 10))
    shape(p, points, fill)


def grass(p, dice, base, value, count, high):
    p.setBrush(QColor(value))
    p.setPen(NONE)
    for _ in range(count):
        x, tall, lean = dice.uniform(0, WIDE), dice.uniform(.4, 1) * high, dice.uniform(-.5, .5)
        y = base + dice.uniform(-6, 30)
        blade = QPainterPath(QPointF(x - 3, y))
        blade.quadTo(QPointF(x - 1, y - tall * .6), QPointF(x + lean * tall, y - tall))
        blade.quadTo(QPointF(x + 4, y - tall * .5), QPointF(x + 4, y))
        p.drawPath(blade)


def stars(p, dice, count, lowest, value="#ffffff"):
    for _ in range(count):
        x, y = dice.uniform(0, WIDE), dice.uniform(0, 1) ** 1.3 * lowest
        size = dice.choice((.8, .8, 1.1, 1.1, 1.5, 2.1))
        dot(p, x, y, size, value, dice.randint(110, 255))
        if size > 2 and dice.random() < .5:
            p.setPen(QPen(color(value, 170), 1))
            p.drawLine(QPointF(x - 8, y), QPointF(x + 8, y))
            p.drawLine(QPointF(x, y - 8), QPointF(x, y + 8))


def petal(p, x, y, size, angle, value, flat=1.0):
    """One cherry petal, with the little notch at its end."""
    p.save()
    p.translate(x, y)
    p.rotate(angle)
    p.scale(size, size * flat)
    path = QPainterPath(QPointF(0, 0))
    path.cubicTo(QPointF(.62, -.25), QPointF(.52, -.95), QPointF(.14, -1.04))
    path.lineTo(QPointF(0, -.86))
    path.lineTo(QPointF(-.14, -1.04))
    path.cubicTo(QPointF(-.52, -.95), QPointF(-.62, -.25), QPointF(0, 0))
    p.setPen(NONE)
    p.setBrush(QColor(value))
    p.drawPath(path)
    p.restore()


def blossom(p, dice, x, y, size):
    turn = dice.uniform(0, 72)
    tone = dice.choice(("#ffd9e8", "#ffc7dd", "#ffeaf3", "#ffb9d4"))
    for number in range(5):
        petal(p, x, y, size, turn + number * 72, tone)
    dot(p, x, y, size * .2, "#e8588f")
    for number in range(5):
        angle = math.radians(turn + number * 72 + 36)
        dot(p, x + math.cos(angle) * size * .36, y + math.sin(angle) * size * .36,
            size * .06, "#c93a74")


def branch(p, dice, x, y, angle, length, thick, ends):
    """A crooked branch that splits. ends collects where the flowers go."""
    steps = 5
    for number in range(steps):
        angle += dice.uniform(-.22, .22)
        nx, ny = x + math.cos(angle) * length / steps, y + math.sin(angle) * length / steps
        p.setPen(QPen(QColor("#5b3440"), thick * (1 - number * .1), Qt.PenStyle.SolidLine,
                      Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(x, y), QPointF(nx, ny))
        x, y = nx, ny
        if thick < 13:
            ends.append((x, y))
        if thick > 3 and number and dice.random() < .75:
            branch(p, dice, x, y, angle + dice.choice((-1, 1)) * dice.uniform(.5, .95),
                   length * dice.uniform(.42, .62), thick * .55, ends)


def torii(p, x, y, size, main, dark):
    """A shrine gate that stands at x, y."""
    p.save()
    p.translate(x, y)
    p.scale(size, size)
    for side in (-1, 1):
        shape(p, [(side * 62 - 8, 0), (side * 62 + 8, 0), (side * 54 + 6, -170),
                  (side * 54 - 6, -170)], main)
        shape(p, [(side * 62 - 12, 0), (side * 62 + 12, 0), (side * 61 + 11, -16),
                  (side * 61 - 11, -16)], dark)
    shape(p, [(-82, -128), (82, -128), (82, -116), (-82, -116)], main)
    shape(p, [(-8, -168), (8, -168), (8, -128), (-8, -128)], dark)
    top = QPainterPath(QPointF(-112, -192))
    top.quadTo(QPointF(0, -170), QPointF(112, -192))
    top.lineTo(104, -172)
    top.quadTo(QPointF(0, -154), QPointF(-104, -172))
    top.closeSubpath()
    p.setBrush(QColor(main))
    p.drawPath(top)
    roof = QPainterPath(QPointF(-120, -203))
    roof.quadTo(QPointF(0, -180), QPointF(120, -203))
    roof.lineTo(113, -190)
    roof.quadTo(QPointF(0, -168), QPointF(-113, -190))
    roof.closeSubpath()
    p.setBrush(QColor(dark))
    p.drawPath(roof)
    p.restore()


def cat(p, x, y, size, value):
    """A cat that sits with its back to us."""
    p.save()
    p.translate(x, y)
    p.scale(size, size)
    p.setPen(NONE)
    p.setBrush(QColor(value))
    body = QPainterPath(QPointF(-26, 0))
    body.cubicTo(QPointF(-34, -34), QPointF(-18, -52), QPointF(-13, -66))
    body.lineTo(13, -66)
    body.cubicTo(QPointF(18, -52), QPointF(34, -34), QPointF(26, 0))
    body.closeSubpath()
    p.drawPath(body)
    p.drawEllipse(QPointF(0, -76), 21, 18)
    shape(p, [(-20, -80), (-18, -106), (-3, -91)], value)
    shape(p, [(20, -80), (18, -106), (3, -91)], value)
    tail = QPainterPath(QPointF(20, -5))
    tail.cubicTo(QPointF(62, 2), QPointF(58, -38), QPointF(44, -44))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(value), 9, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawPath(tail)
    p.restore()


def houses(p, dice, base, low, high, wall, lights, share):
    """A row of buildings, with some of the windows lit."""
    x = -20
    while x < WIDE + 20:
        wide, tall = dice.randint(58, 130), dice.randint(low, high)
        top = base - tall
        p.setPen(NONE)
        p.setBrush(QColor(wall))
        p.drawRect(QRectF(x, top, wide + 1, HIGH - top))
        if dice.random() < .35:
            p.drawRect(QRectF(x + wide * .3, top - 22, wide * .3, 23))
        if dice.random() < .3:
            p.drawRect(QRectF(x + wide * .7, top - 52, 3, 53))
        for wy in range(int(top) + 14, HIGH, 24):
            for wx in range(int(x) + 10, int(x + wide) - 12, 19):
                if dice.random() < share:
                    p.fillRect(QRectF(wx, wy, 10, 13), color(dice.choice(lights), dice.randint(150, 255)))
        x += wide + dice.choice((0, 0, 6, 14))


def wires(p, x, y, size, value, reach):
    """A power pole with its lines, like on every street in an anime."""
    p.setPen(QPen(QColor(value), 9 * size))
    p.drawLine(QPointF(x, y), QPointF(x, y - 470 * size))
    p.setPen(QPen(QColor(value), 6 * size))
    for height, half in ((440, 62), (398, 48)):
        p.drawLine(QPointF(x - half * size, y - height * size), QPointF(x + half * size, y - height * size))
    p.fillRect(QRectF(x + 6 * size, y - 372 * size, 24 * size, 42 * size), QColor(value))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(value), 1.8 * size))
    for height, half in ((446, -56), (446, 56), (404, -42), (404, 42)):
        start = QPointF(x + half * size, y - height * size)
        for side in (-1, 1):
            line = QPainterPath(start)
            line.quadTo(QPointF(start.x() + side * reach / 2, start.y() + 95 * size),
                        QPointF(start.x() + side * reach, start.y() - 25 * size))
            p.drawPath(line)


# ==========================================
# THE SCENES
# A yield starts the next layer: first what is far away, then what is near.
# ==========================================

def spring(p, dice):
    down(p, 0, 760, "#6fb7f2", "#a9d6fb", "#ffe3ee")
    glow(p, 1240, 130, 420, "#fffbe8", 210)
    cloud(p, dice, 640, 520, 700, 210, "#ffffff", "#eaf4ff", "#c9def5")
    cloud(p, dice, 60, 600, 520, 120, "#ffffff", "#f3f0ff", "#d5dbf5")
    cloud(p, dice, 1180, 620, 560, 140, "#ffffff", "#fdeef6", "#e6d3ea")
    yield
    hills(p, dice, 650, 32, "#a5c9dd")
    hills(p, dice, 720, 30, "#86bd9e")
    for x in range(-20, WIDE, 58):          # a row of cherry trees far away
        y = 752 + math.sin(x / 190) * 14
        for number in range(6):
            dot(p, x + dice.uniform(-34, 34), y - dice.uniform(8, 50), dice.uniform(18, 32),
                dice.choice(("#f7a8c8", "#fbbcd6", "#ffd0e3")))
    hills(p, dice, 792, 14, "#79c07b")
    hills(p, dice, 880, 20, "#5dab68")
    grass(p, dice, 965, "#458f58", 420, 62)
    torii(p, 520, 862, .95, "#d9483b", "#5a2a33")
    yield
    ends = []
    branch(p, dice, 1640, 70, math.pi * .93, 720, 30, ends)
    branch(p, dice, 1650, 330, math.pi * 1.02, 430, 20, ends)
    dice.shuffle(ends)
    for x, y in ends:
        for _ in range(3):
            blossom(p, dice, x + dice.uniform(-30, 30), y + dice.uniform(-26, 26), dice.uniform(13, 25))
    for _ in range(95):
        petal(p, dice.uniform(0, WIDE), dice.uniform(60, HIGH), dice.uniform(7, 17),
              dice.uniform(0, 360), dice.choice(("#ffc4db", "#ffdbe9", "#ffaccb")), dice.uniform(.4, 1))


def summer(p, dice):
    down(p, 640, 720, "#a6e1fb", "#a6e1fb")       # behind the sea, seen when that moves
    down(p, 0, 660, "#1672d4", "#3f9ff0", "#a6e1fb")
    glow(p, 260, 90, 380, "#ffffff", 190)
    cloud(p, dice, 760, 640, 760, 420, "#ffffff", "#e6f3ff", "#b3d4f3")
    cloud(p, dice, 40, 650, 620, 190, "#ffffff", "#e9f6ff", "#bcdcf4")
    cloud(p, dice, 1330, 650, 420, 170, "#ffffff", "#e6f3ff", "#bcdcf4")
    yield
    down(p, 652, HIGH, "#2a86cf", "#1fa3cf", "#5fd3d6")
    for _ in range(420):
        y = 656 + dice.random() ** 1.6 * 250
        wide = (y - 640) * dice.uniform(.1, .5)
        p.fillRect(QRectF(dice.uniform(0, WIDE), y, wide, 1.5 + (y - 650) / 90),
                   color("#ffffff", dice.randint(50, 170)))
    shape(p, [(1130, 672), (1230, 610), (1340, 590), (1470, 600), (1610, 560), (1610, 690)], "#4c9a6b")
    shape(p, [(1130, 672), (1240, 652), (1420, 662), (1610, 640), (1610, 700)], "#35795a")
    shape(p, [(1388, 602), (1430, 602), (1424, 470), (1394, 470)], "#ffffff")
    shape(p, [(1409, 602), (1430, 602), (1424, 470), (1409, 470)], "#d4e4f2")
    shape(p, [(1391, 548), (1427, 548), (1425, 518), (1393, 518)], "#e5574f")
    p.fillRect(QRectF(1388, 440, 42, 30), QColor("#ffe58a"))
    shape(p, [(1382, 442), (1436, 442), (1409, 412)], "#e5574f")
    for x, y, size in ((420, 230, 26), (490, 262, 19), (560, 205, 16), (980, 150, 18)):
        p.setPen(QPen(QColor("#ffffff"), size / 6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.setBrush(Qt.BrushStyle.NoBrush)
        bird = QPainterPath(QPointF(x - size, y - size * .3))
        bird.quadTo(QPointF(x - size * .4, y - size * .7), QPointF(x, y))
        bird.quadTo(QPointF(x + size * .4, y - size * .7), QPointF(x + size, y - size * .3))
        p.drawPath(bird)
    yield
    hills(p, dice, 890, 24, "#46b06a")
    grass(p, dice, 915, "#2f9258", 380, 70)
    hills(p, dice, 962, 12, "#2f9258")
    grass(p, dice, 1000, "#227848", 420, 82)
    for _ in range(46):                     # sunflowers
        x, y, size = dice.uniform(0, WIDE), dice.uniform(880, 975), dice.uniform(9, 17)
        p.setPen(QPen(QColor("#227848"), size / 4))
        p.drawLine(QPointF(x, y), QPointF(x + 3, y + 70))
        for number in range(12):
            petal(p, x, y, size * 1.25, number * 30, "#ffc928", .95)
        dot(p, x, y, size * .52, "#7a4a24")


def sunset(p, dice):
    p.fillRect(QRectF(0, 0, WIDE, HIGH), QColor("#ffcf7d"))
    down(p, 0, 700, "#3d2a6d", "#a8447f", "#f7785f", "#ffcf7d")
    stars(p, dice, 60, 240)
    glow(p, 1010, 560, 620, "#ffe7a3", 235)
    dot(p, 1010, 560, 74, "#fff3cf")
    for x, y, wide, tone in ((80, 300, 540, "#e0668a"), (900, 240, 620, "#d45c8d"),
                             (420, 420, 470, "#ff9a78"), (1180, 440, 460, "#ffa77a")):
        cloud(p, dice, x, y, wide, 58, "#ffd2a4", tone, "#8f4487")
    peak = QLinearGradient(0, 330, 0, 720)
    peak.setColorAt(0, QColor("#6a4a93"))
    peak.setColorAt(1, QColor("#b8628f"))
    shape(p, [(140, 720), (330, 560), (468, 392), (500, 372), (566, 372), (600, 392), (742, 560),
              (950, 720)], peak)
    shape(p, [(426, 443), (468, 392), (500, 372), (566, 372), (600, 392), (644, 445), (612, 430),
              (590, 468), (562, 428), (534, 478), (508, 430), (478, 462), (456, 428)], "#ffe9e4")
    hills(p, dice, 690, 24, "#7d3f77")
    houses(p, dice, 770, 14, 66, "#5b2f66", ("#ffd98a", "#ffb870"), .16)
    hills(p, dice, 815, 26, "#40234f")
    wires(p, 1335, 905, 1.0, "#2b1738", 760)
    torii(p, 640, 880, 1.35, "#7c1f3a", "#2b1230")
    hills(p, dice, 895, 16, "#2b1738")
    grass(p, dice, 960, "#1f102a", 420, 64)
    p.setBrush(Qt.BrushStyle.NoBrush)
    for x, y, size in ((760, 250, 15), (800, 230, 12), (838, 262, 11), (1130, 330, 13), (1165, 312, 10)):
        p.setPen(QPen(QColor("#3a1f4d"), 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        bird = QPainterPath(QPointF(x - size, y - 5))
        bird.quadTo(QPointF(x - size * .4, y - size * .8), QPointF(x, y))
        bird.quadTo(QPointF(x + size * .4, y - size * .8), QPointF(x + size, y - 5))
        p.drawPath(bird)


def city(p, dice):
    down(p, 0, HIGH, "#0c1038", "#2a2468", "#6a3b8f", "#c4589a")
    stars(p, dice, 230, 560)
    glow(p, 1120, 280, 430, "#cfd8ff", 200)
    dot(p, 1120, 280, 116, "#fdf6dc")
    for x, y, size in ((1080, 250, 24), (1150, 320, 32), (1170, 230, 13), (1090, 335, 13)):
        dot(p, x, y, size, "#efe2bf")
    cloud(p, dice, 690, 420, 430, 52, "#8f7cc4", "#6f5bab", "#4d3f8a")
    cloud(p, dice, 1200, 500, 460, 60, "#a583c6", "#7d5fae", "#54438d")
    cloud(p, dice, 40, 330, 380, 46, "#7d70bd", "#5e519f", "#43387f")
    lamps = ("#ffe9a6", "#ffd27a", "#9fe8ff", "#ff9fd0")
    houses(p, dice, 720, 90, 250, "#4a3a86", lamps, .22)
    houses(p, dice, 800, 60, 220, "#2f2763", lamps, .34)
    houses(p, dice, 900, 40, 170, "#1b1844", lamps, .40)
    p.fillRect(QRectF(0, 900, WIDE, 100), QColor("#100d2c"))
    p.fillRect(QRectF(0, 892, WIDE, 11), QColor("#2a2458"))
    for x in range(560, WIDE, 46):
        p.fillRect(QRectF(x, 832, 4, 62), QColor("#0b0920"))
    p.fillRect(QRectF(560, 828, WIDE, 6), QColor("#0b0920"))
    for x, size in ((985, 1.15), (1088, .84)):
        cat(p, x + 3, 829, size * 1.03, "#c9b8ff")       # moonlight on their backs
        cat(p, x, 832, size, "#070616")
    wires(p, 420, 905, 1.12, "#0b0920", 700)


def comet(p, dice):
    down(p, 0, HIGH, "#060b2a", "#10276a", "#2b63a8", "#8fd0d8")
    for _ in range(260):                    # the milky way
        place = dice.uniform(-.1, 1.1)
        x = place * WIDE + dice.gauss(0, 46)
        y = 690 - place * 640 + dice.gauss(0, 58)
        dot(p, x, y, dice.uniform(16, 62), dice.choice(("#7fa8ff", "#b48cff", "#62d0f0")), 9)
    stars(p, dice, 620, 780)
    for x, y, length, wide, tone in ((1090, 330, 760, 30, "#8fe3ff"), (1235, 250, 420, 13, "#ffb3e0"),
                                     (520, 190, 230, 6, "#ffffff"), (300, 330, 150, 5, "#ffffff")):
        p.save()
        p.translate(x, y)
        p.rotate(-33)
        tail = QLinearGradient(0, 0, length, 0)
        tail.setColorAt(0, color(tone, 235))
        tail.setColorAt(.3, color(tone, 100))
        tail.setColorAt(1, color(tone, 0))
        shape(p, [(0, -wide / 5), (length, -wide), (length, wide), (0, wide / 5)], tail)
        p.restore()
        glow(p, x, y, wide * 3.2, "#ffffff", 235)
        dot(p, x, y, max(2, wide / 5), "#ffffff")
    yield
    cloud(p, dice, -60, 800, 620, 80, "#a9dbe8", "#7fb6d6", "#4f86b5")
    cloud(p, dice, 1050, 810, 640, 90, "#b8e4ea", "#86bfda", "#4f86b5")
    hills(p, dice, 790, 34, "#1d4a7c")
    hills(p, dice, 850, 26, "#123260")
    lake = QLinearGradient(0, 838, 0, 900)
    lake.setColorAt(0, QColor("#9fdbe6"))
    lake.setColorAt(1, QColor("#2f6aa5"))
    p.setPen(NONE)
    p.setBrush(QBrush(lake))
    p.drawEllipse(QPointF(820, 872), 390, 26)
    yield
    hills(p, dice, 915, 18, "#0a1f43")
    grass(p, dice, 965, "#071632", 480, 78)
    trunk = "#050f26"
    shape(p, [(1392, 930), (1424, 930), (1414, 700), (1402, 700)], trunk)
    for _ in range(60):
        angle, far = dice.uniform(0, 2 * math.pi), dice.random() ** .5
        dot(p, 1408 + math.cos(angle) * far * 125, 655 + math.sin(angle) * far * 82,
            dice.uniform(20, 38), trunk)
    for _ in range(46):
        x, y = dice.uniform(0, WIDE), dice.uniform(800, 985)
        glow(p, x, y, 15, "#d9ff8a", 210)
        dot(p, x, y, 2, "#fbffdc")


SCENES = {"spring": spring, "summer": summer, "sunset": sunset, "city": city, "comet": comet}


def paint(name, size=QSize(1920, 1200)):
    image = QImage(size, QImage.Format.Format_RGB32)
    image.fill(0)
    p = QPainter(image)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(size.width() / WIDE, size.height() / HIGH)
    for _ in SCENES[name](p, random.Random(name)) or ():
        pass
    p.end()
    return image


def paint_layers(name, size):
    """The scene as separate pictures, see-through where the ones behind it show."""
    result = []
    p = QPainter()

    def next_one():
        if p.isActive():
            p.end()
        result.append(QImage(size, QImage.Format.Format_ARGB32_Premultiplied))
        result[-1].fill(0)
        p.begin(result[-1])
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.scale(size.width() / WIDE, size.height() / HIGH)

    next_one()
    for _ in SCENES[name](p, random.Random(name)) or ():
        next_one()
    p.end()
    result[0] = result[0].convertToFormat(QImage.Format.Format_RGB32)
    return result
