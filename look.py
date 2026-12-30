"""The themes and the glass look.

Glass is painted here: every panel shows the backdrop of the window a little
enlarged, like a lens, with a rim that bends it the other way and a bright edge.
"""
import math
import subprocess
import time
import weakref
from pathlib import Path
from string import Template

from PySide6.QtCore import (
    QBuffer, QEasingCurve, QEvent, QIODevice, QPoint, QPointF, QPropertyAnimation, QRect, QRectF,
    QSize, Qt, QTimer,
)
from PySide6.QtGui import (
    qGray,
    QBrush, QColor, QCursor, QGuiApplication, QIcon, QImage, QImageReader, QLinearGradient, QPainter, QPainterPath,
    QPalette, QPen, QPixmap, QRadialGradient, QRegion, QTransform,
)
from PySide6.QtWidgets import QApplication, QFrame, QWidget
from shiboken6 import isValid

import core
import scenes

DARK = {
    "name": "Dark", "dark": True,
    "text": "#e8e9ee", "dim": "#9aa0b0", "soft": "#c3c7d3", "off": "#7a8090",
    "bad": "#ff9c9c", "accent": "#4fd6e6", "accent2": "#7be3ef", "on_accent": "#0d1418",
    "accent_off": "#27434a", "on_accent_off": "#8fa5aa", "brand": "#ff7ac6",
    "low": "#ffd866", "done": "#7ddf7d",
    "bg": ["#15171d"], "side": "#101217", "card": "#1d2029", "line": "#2a2e3a",
    "button": "#2a2e3a", "button2": "#343949", "button_line": "#383d4c", "button_off": "#1f222b",
    "nav2": "#1b1e27", "nav_on": "#242836", "field": "#0f1116", "field2": "#13151b",
    "field_line": "#333847", "popup": "#1d2029", "select": "#24454c", "on_select": "#ffffff",
    "handle": "#3a3f4f", "box": "#7a8194", "notice": "#2b2233", "notice_line": "#6a3f63",
    "glass_dim": "#ccd2e0", "glass_bad": "#ffbcbc", "glass_brand": "#ffa0d8", "glass_bg": ["#0f1322", "#1b1533", "#0e202c"],
    "blobs": [(.12, .12, .5, "#1c4a6d"), (.92, .2, .45, "#5e2860"), (.55, 1.05, .5, "#11515a")],
}
LIGHT = {
    "name": "Light", "dark": False,
    "text": "#1b1f2c", "dim": "#525a6e", "soft": "#343a4b", "off": "#8a91a1",
    "bad": "#b3202e", "accent": "#0b7285", "accent2": "#095c6b", "on_accent": "#ffffff",
    "accent_off": "#c4dde2", "on_accent_off": "#5f7f86", "brand": "#c2186b",
    "low": "#d99a00", "done": "#2e9e4f",
    "bg": ["#f3f5f9"], "side": "#e8ebf2", "card": "#ffffff", "line": "#d9dde7",
    "button": "#ffffff", "button2": "#eaeef5", "button_line": "#c5cbd8", "button_off": "#eef0f5",
    "nav2": "#dde2ec", "nav_on": "#ffffff", "field": "#ffffff", "field2": "#f5f7fb",
    "field_line": "#c0c7d5", "popup": "#ffffff", "select": "#cdeaf0", "on_select": "#10222a",
    "handle": "#b4bccb", "box": "#7a8194", "notice": "#fdeef6", "notice_line": "#e9a9cb",
    "glass_dim": "#454c5f", "glass_bad": "#a31a28", "glass_brand": "#b0125f", "glass_bg": ["#e6eefc", "#f8ecf7", "#e2f5f7"],
    "blobs": [(.12, .1, .5, "#a3c8ff"), (.93, .25, .45, "#f7b9de"), (.55, 1.05, .5, "#a2e6e4")],
}
PINK = {
    **LIGHT,
    "text": "#451230", "dim": "#743257", "soft": "#5a2243", "off": "#a87691",
    "bad": "#a3112b", "accent": "#c9186f", "accent2": "#a81059", "accent_off": "#f1bcd6",
    "on_accent_off": "#8d4a6b", "brand": "#b80f60",
    "side": "rgba(255,255,255,0.50)", "card": "rgba(255,255,255,0.66)", "line": "#f0b7d2",
    "button": "#fff4f9", "button2": "#ffe3f0", "button_line": "#e79dc1", "button_off": "#fbe3ee",
    "nav2": "rgba(255,255,255,0.45)", "nav_on": "#fff4f9", "field": "#fff8fb",
    "field2": "#fff0f7", "field_line": "#e5a3c3", "popup": "#fff4f9", "select": "#ffc9e1",
    "on_select": "#451230", "handle": "#e08db5", "box": "#b8648d", "notice": "#fff0c9",
    "notice_line": "#e3b95a", "glass_dim": "#6a2a4e", "glass_bad": "#a3112b", "glass_brand": "#b80f60",
}
THEMES = {
    "dark": DARK,
    "light": LIGHT,
    "bubblegum": {
        **PINK, "name": "Bubblegum",
        "bg": ["#ffdcee", "#ffbfdc", "#ffd3c6"], "glass_bg": ["#ffdcee", "#ffbfdc", "#ffd3c6"],
        "blobs": [(.1, .1, .45, "#fff0f8"), (.95, .2, .5, "#ff97c9"), (.5, 1.05, .5, "#ffc7a6")],
    },
    "cotton": {
        **PINK, "name": "Cotton candy",
        "text": "#371a50", "dim": "#5c3d78", "soft": "#472a61", "accent": "#a8209a",
        "accent2": "#8a167e", "brand": "#a8209a", "on_select": "#371a50", "glass_dim": "#533570", "glass_brand": "#a8209a",
        "handle": "#b493d6", "line": "#d9bdf0", "button_line": "#c79be3", "field_line": "#c79be3",
        "bg": ["#ffc6e5", "#e2c9ff", "#bfe2ff"], "glass_bg": ["#ffc6e5", "#e2c9ff", "#bfe2ff"],
        "blobs": [(.08, .1, .45, "#ffa9d8"), (.9, .15, .45, "#d3b2ff"), (.7, 1.05, .5, "#a5dcff")],
    },
    "sakura": {
        **DARK, "name": "Sakura night",
        "text": "#ffeff7", "dim": "#e6b9d0", "soft": "#f2d3e3", "off": "#a97a93",
        "bad": "#ffb3b3", "accent": "#ff8fc7", "accent2": "#ffb0d8", "on_accent": "#3a0b27",
        "accent_off": "#6d3a56", "on_accent_off": "#c79bb2", "brand": "#ff9ccf",
        "bg": ["#260c20", "#4a1739", "#742751"], "side": "rgba(20,4,16,0.45)",
        "card": "rgba(28,7,23,0.55)", "line": "#7a3a60", "button": "#5b2446",
        "button2": "#733059", "button_line": "#8f4872", "button_off": "#43203a",
        "nav2": "rgba(255,255,255,0.08)", "nav_on": "rgba(255,143,199,0.20)",
        "field": "#1f0a1a", "field2": "#290f22", "field_line": "#7a3a60", "popup": "#3a1430",
        "select": "#8a2f63", "handle": "#8f4872", "box": "#c07a9f", "notice": "#4a2a12",
        "notice_line": "#a8713a", "glass_dim": "#f7d9e8", "glass_bad": "#ffdcdc", "glass_brand": "#ffb0da",
        "glass_bg": ["#260c20", "#4a1739", "#6a2349"],
        "blobs": [(.1, .1, .45, "#5c2068"), (.95, .15, .45, "#742350"), (.5, 1.05, .5, "#6c2140")],
    },
}


# ==========================================
# THEMES MADE FROM ONE COLOR
# ==========================================

def tone(hue, strength, light):
    return QColor.fromHslF((hue % 360) / 360, min(1, strength), max(0, min(1, light))).name()


def brightness(value):
    """How bright a color looks, from 0 to 1, as used to measure if text is readable."""
    value = QColor(value)
    parts = [c / 12.92 if c <= .03928 else ((c + .055) / 1.055) ** 2.4
             for c in (value.redF(), value.greenF(), value.blueF())]
    return .2126 * parts[0] + .7152 * parts[1] + .0722 * parts[2]


def contrast(one, other):
    one, other = sorted((brightness(one), brightness(other)))
    return (other + .05) / (one + .05)


def readable(hue, strength, light, step, against, wanted):
    """The first tone that can be read well on another color."""
    while 0 < light < 1 and contrast(tone(hue, strength, light), against) < wanted:
        light += step
    return tone(hue, strength, light)


def make_theme(name, hue, dark=False, second=None, strength=1.0):
    """hue: 0 to 360. second: the hue that the background runs to."""
    second = hue + 25 if second is None else second
    s = strength

    if dark:
        bg = [tone(hue, .55 * s, .08), tone(hue, .50 * s, .14), tone(second, .50 * s, .20)]
        accent = readable(hue, .90 * s, .60, .01, tone(hue, .5 * s, .18), 6.5)
        return {
            **DARK, "name": name, "text": tone(hue, .6 * s, .96), "dim": tone(hue, .35 * s, .80),
            "soft": tone(hue, .45 * s, .88), "off": tone(hue, .18 * s, .56), "bad": "#ffb3b3",
            "accent": accent, "accent2": QColor(accent).lighter(115).name(),
            "on_accent": tone(hue, .7 * s, .09), "accent_off": tone(hue, .28 * s, .28),
            "on_accent_off": tone(hue, .22 * s, .66), "brand": accent,
            "bg": bg, "side": "rgba(0,0,0,0.35)", "card": "rgba(0,0,0,0.38)",
            "line": tone(hue, .32 * s, .32), "button": tone(hue, .40 * s, .22),
            "button2": tone(hue, .40 * s, .29), "button_line": tone(hue, .35 * s, .40),
            "button_off": tone(hue, .30 * s, .17), "nav2": "rgba(255,255,255,0.08)",
            "nav_on": "rgba(255,255,255,0.13)", "field": tone(hue, .50 * s, .07),
            "field2": tone(hue, .45 * s, .095), "field_line": tone(hue, .32 * s, .34),
            "popup": tone(hue, .45 * s, .14), "select": tone(hue, .50 * s, .32),
            "on_select": "#ffffff", "handle": tone(hue, .32 * s, .42), "box": tone(hue, .30 * s, .62),
            "glass_dim": tone(hue, .45 * s, .88), "glass_bad": "#ffdcdc",
            "glass_brand": QColor(accent).lighter(112).name(), "glass_bg": bg,
            "blobs": [(.1, .1, .45, tone(hue - 25, .55 * s, .22)),
                      (.95, .15, .45, tone(second, .52 * s, .24)),
                      (.5, 1.05, .5, tone(second + 25, .50 * s, .19))],
        }

    bg = [tone(hue, .95 * s, .93), tone(hue, .90 * s, .86), tone(second, .90 * s, .88)]
    accent = readable(hue, .82 * s, .46, -.01, tone(hue, .9 * s, .93), 5)
    return {
        **PINK, "name": name, "text": tone(hue, .55 * s, .15), "dim": tone(hue, .38 * s, .28),
        "soft": tone(hue, .45 * s, .21), "off": tone(hue, .20 * s, .55),
        "accent": accent, "accent2": QColor(accent).darker(120).name(),
        "accent_off": tone(hue, .55 * s, .80), "on_accent_off": tone(hue, .30 * s, .40),
        "brand": accent, "bg": bg, "line": tone(hue, .55 * s, .80),
        "button": tone(hue, .90 * s, .975), "button2": tone(hue, .90 * s, .92),
        "button_line": tone(hue, .50 * s, .68), "button_off": tone(hue, .55 * s, .92),
        "nav_on": tone(hue, .90 * s, .975), "field": tone(hue, .80 * s, .985),
        "field2": tone(hue, .80 * s, .955), "field_line": tone(hue, .48 * s, .66),
        "popup": tone(hue, .90 * s, .975), "select": tone(hue, .85 * s, .84),
        "on_select": tone(hue, .55 * s, .15), "handle": tone(hue, .42 * s, .68),
        "box": tone(hue, .35 * s, .48), "glass_dim": tone(hue, .42 * s, .25),
        "glass_brand": accent, "glass_bg": bg,
        "blobs": [(.1, .1, .45, tone(hue - 15, .95 * s, .91)), (.95, .2, .5, tone(second, .90 * s, .78)),
                  (.5, 1.05, .5, tone(second + 20, .85 * s, .80))],
    }


THEMES.update({
    "sky": make_theme("Sky blue", 206, second=188),
    "mint": make_theme("Mint", 158, second=178, strength=.85),
    "lavender": make_theme("Lavender", 262, second=290),
    "peach": make_theme("Peach", 20, second=345),
    "lemon": make_theme("Lemon", 48, second=30),
    "rainbow": {
        **make_theme("Rainbow", 268, second=200),
        "bg": ["#ffc9d8", "#ffe1c2", "#fff6c4", "#cdf5d6", "#c4e6ff", "#dccfff"],
        "glass_bg": ["#ffc9d8", "#ffe1c2", "#fff6c4", "#cdf5d6", "#c4e6ff", "#dccfff"], "blobs": [],
    },
    "midnight": make_theme("Midnight blue", 222, True, 245),
    "grape": make_theme("Grape", 274, True, 300),
    "forest": make_theme("Forest", 152, True, 178, .85),
    "cherry": make_theme("Cherry", 352, True, 330),
})
COLORS = ("bubblegum", "cotton", "sakura", "sky", "mint", "lavender", "peach", "lemon", "rainbow",
          "midnight", "grape", "forest", "cherry")


def for_picture(theme):
    """Stronger text colors, so that more of the picture can be seen behind the text."""
    dark, text = theme["dark"], QColor(theme["text"])
    hue, strength = max(0, QColor(theme["accent"]).hslHueF()) * 360, text.hslSaturationF()
    dim = tone(hue, strength * .8, .93 if dark else .17)
    brand = readable(hue, .9 * min(1, strength * 1.6), .80 if dark else .34, .01 if dark else -.01,
                     theme["bg"][0], 12 if dark else 9)
    return {**theme, "dim": dim, "soft": dim, "glass_dim": dim, "brand": brand, "glass_brand": brand,
            "bad": "#ffd0d0" if dark else "#8f0f1c", "glass_bad": "#ffd9d9" if dark else "#8f0f1c",
            "off": tone(hue, strength * .4, .74 if dark else .40)}


# Pictures get the colors that go with them
PICTURES = {
    "spring": make_theme("Spring blossoms", 336, second=205),
    "summer": make_theme("Summer sea", 207, second=190),
    # Off the Themes page for now. Take away the # to bring one back:
    # "sunset": make_theme("Shrine at sunset", 12, True, 320, .9),
    # "city": make_theme("City cats", 256, True, 300),
    "comet": make_theme("Comet night", 212, True, 230),
}
PICTURES = {key: for_picture(theme) for key, theme in PICTURES.items()}
THEMES.update(PICTURES)
NAMES = {"system": "System", **{key: theme["name"] for key, theme in THEMES.items()},
         "own_color": "My color", "own_picture": "My picture"}
sheets = {}                    # the pictures that were used, at full size
parts = {}                     # the same for the layers of a scene


BIGGEST = 3840                 # the longest side of an own picture that is kept
CALM = .32                     # how bright a picture is on average, at most, in a dark theme
SMALL = 1920                   # a smaller one is enlarged once, with a better method than Qt's


def own_file():
    return core.DATA / "background.jpg"


def color_theme(value):
    """A theme from the color that was picked. A dark color gives a dark theme."""
    value = QColor(value)
    if not value.isValid():
        value = QColor("#7c5cff")
    hue, strength = max(0, value.hslHueF()) * 360, value.hslSaturationF()
    return make_theme("My color", hue, value.lightnessF() < .30, strength=min(1, strength * 1.1))


def picture_theme(image, wanted="auto"):
    """The strongest color of the picture. Dark or light: as wanted, or like the picture."""
    small = image.scaled(48, 32, Qt.AspectRatioMode.IgnoreAspectRatio,
                         Qt.TransformationMode.SmoothTransformation)
    hues = [0.0] * 24
    light = total = 0

    for y in range(small.height()):
        for x in range(small.width()):
            value = small.pixelColor(x, y)
            light += value.lightnessF()
            weight = value.hslSaturationF() * (1 - abs(2 * value.lightnessF() - 1))
            total += weight
            hues[int(max(0, value.hslHueF()) * 24) % 24] += weight

    count = small.width() * small.height()
    best = max(range(24), key=lambda n: hues[n] + .5 * (hues[n - 1] + hues[(n + 1) % 24]))
    colorful = min(1, .15 + 4 * total / count)
    dark = light / count < .55 if wanted == "auto" else wanted != "light"
    return for_picture(make_theme("My picture", best * 15 + 7.5, dark, strength=colorful))


def dimmed(image):
    """A bright picture turned down, so that a dark theme has no glaring parts around the
    panels. A picture that is dark already stays as it is."""
    small = resized(resized(image, 48, 30), 12, 8)
    average = sum(qGray(small.pixel(x, y)) / 255 for x in range(small.width())
                  for y in range(small.height())) / (small.width() * small.height())
    if average > CALM:
        p = QPainter(image)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Multiply)
        p.fillRect(image.rect(), QColor(*[round(255 * CALM / average)] * 3))
        p.end()
    return image


def theme_of(key, settings):
    if key == "own_color":
        return color_theme(settings["own_color"])
    if key == "own_picture":
        image = sheet(key)
        return picture_theme(image, settings["picture_look"]) if image else DARK
    return THEMES[key]


def screen_size():
    """Big enough for the largest screen, in its real pixels, in the shape of the scenes."""
    wide = 1920
    for screen in QGuiApplication.screens():
        size = screen.size() * screen.devicePixelRatio()
        wide = max(wide, size.width(), round(size.height() * 1.6))
    wide = min(wide, 3840)
    return QSize(wide, round(wide / 1.6))


def sheet(key):
    """The picture of a theme, or None."""
    if key not in PICTURES and key != "own_picture":
        return None
    if key not in sheets:
        if key == "own_picture":
            image = QImage(str(own_file()))
            if image.isNull():
                return None
        else:
            image = scenes.paint(key, screen_size())
        sheets.clear()                 # only one is kept, they are big
        sheets[key] = image
    return sheets[key]


def layers(key):
    """The same scene in parts, from far to near."""
    if key not in parts:
        parts.clear()
        size = screen_size()
        parts[key] = scenes.paint_layers(key, size if size.width() <= 2700 else QSize(2700, 1688))
    return parts[key]


def enlarged(image):
    """A small picture at a larger size, without blocks. Needs FFmpeg."""
    data = QBuffer()
    data.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(data, "PNG")
    size = image.size().scaled(SMALL, SMALL, Qt.AspectRatioMode.KeepAspectRatio)
    try:
        result = subprocess.run(
            [str(core.engine.FFMPEG), "-hide_banner", "-loglevel", "error", "-f", "png_pipe",
             "-i", "-", "-vf", f"scale={size.width()}:{size.height()}:flags=lanczos",
             "-f", "image2pipe", "-c:v", "png", "-"],
            input=bytes(data.data()), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=60,
        )
        larger = QImage.fromData(result.stdout)
    except (OSError, subprocess.SubprocessError):
        return image
    return image if larger.isNull() else larger


def use_picture(file):
    """Keep a copy of the person's own picture, so that the file may move."""
    reader = QImageReader(str(file))
    reader.setAutoTransform(True)
    size = reader.size()
    if size.isValid() and max(size.width(), size.height()) > BIGGEST:
        reader.setScaledSize(size.scaled(BIGGEST, BIGGEST, Qt.AspectRatioMode.KeepAspectRatio))
    image = reader.read()

    if image.isNull():                 # such as WebP
        try:
            image = QImage.fromData(core.engine.ffmpeg_to_jpg(Path(file).read_bytes(), max_size=BIGGEST))
        except (RuntimeError, OSError):
            pass
    if image.isNull():
        raise ValueError("This file is not a picture that can be opened.")

    if max(image.width(), image.height()) < SMALL:
        image = enlarged(image)

    flat = QImage(image.size(), QImage.Format.Format_RGB32)
    flat.fill(QColor("#ffffff"))
    p = QPainter(flat)
    p.drawImage(0, 0, image)
    p.end()
    core.DATA.mkdir(parents=True, exist_ok=True)
    if not flat.save(str(own_file()), "JPG", 92):
        raise ValueError("The picture could not be saved.")
    sheets.pop("own_picture", None)



STYLE = Template("""
* { font-family: 'Segoe UI', 'DejaVu Sans'; font-size: 14px; color: $text; }
QMainWindow, QDialog, QMessageBox, QInputDialog { background: $window; }
QWidget#side { background: $side; border-right: 1px solid $line; }
QFrame#foot { background: $side; border-top: 1px solid $line; }
QLabel { background: transparent; }
QLabel#brand { color: $brand; font-size: 17px; font-weight: 700; }
QLabel#title { font-size: 23px; font-weight: 700; }
QLabel#dim, QLabel#dimsmall { color: $dim; }
QLabel#dimsmall { font-size: 12px; }
QLabel#bad { color: $bad; font-size: 12px; }
QLabel#name { font-weight: 600; }
QLabel#part { font-weight: 600; color: $brand; }
QLabel#head { font-size: 17px; font-weight: 700; }
QFrame#card { background: $card; border: 1px solid $line; border-radius: 10px; }
QFrame#notice { background: $notice; border: 1px solid $notice_line; border-radius: 10px; }
QPushButton { background: $button; border: 1px solid $button_line; border-radius: ${r}px; padding: 7px 15px; }
QPushButton:hover { background: $button2; }
QPushButton:focus { border-color: $accent; }
QPushButton:disabled { color: $off; background: $button_off; border-color: $line; }
QPushButton#main { background: $main; border-color: $accent; color: $on_accent; font-weight: 700; }
QPushButton#main:hover { background: $accent2; }
QPushButton#main:focus { border-color: $text; }
QPushButton#main:disabled { background: $accent_off; border-color: $accent_off; color: $on_accent_off; }
QPushButton#danger { color: $bad; }
QPushButton#danger:disabled { color: $off; }
QPushButton#nav { background: transparent; border: 1px solid transparent; text-align: left; padding: 9px 13px; }
QPushButton#nav:hover { background: $nav2; }
QPushButton#nav:checked { background: transparent; color: $accent; font-weight: 600; }
QFrame#mark { background: $nav_on; border: none; border-radius: ${r}px; }
QPushButton#nav:focus { border: 1px solid $button_line; }
QToolButton#theme { background: $button; border: 2px solid $button_line; border-radius: 14px; padding: 8px; }
QToolButton#theme:hover { background: $button2; }
QToolButton#theme:focus { border-color: $text; }
QToolButton#theme:checked { border-color: $accent; color: $accent; font-weight: 700; }
QLineEdit, QPlainTextEdit, QComboBox { background: $field; border: 1px solid $field_line;
  border-radius: ${r2}px; padding: 6px 8px; selection-background-color: $accent;
  selection-color: $on_accent; }
QLineEdit#link, QLineEdit#linkbad { padding: 6px 14px; font-size: 15px; border-radius: ${r}px; }
QLineEdit#linkbad { border-color: $bad; }
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus { border-color: $accent; }
QPlainTextEdit#log { font-family: Consolas, 'DejaVu Sans Mono'; font-size: 12px; color: $soft; }
QComboBox::drop-down { border: none; width: 26px; }
QComboBox::down-arrow { image: url("$arrow"); width: 12px; height: 12px; }
QComboBox QAbstractItemView { background: $popup; border-radius: 0; selection-background-color: $select;
  selection-color: $on_select; }
QListWidget, QTreeWidget, QTableWidget { background: $field; border: 1px solid $line;
  border-radius: ${r2}px; outline: none; alternate-background-color: $field2; gridline-color: $line; }
QListWidget::item, QTreeWidget::item { padding: 4px; }
QListWidget::item:selected, QTreeWidget::item:selected, QTableWidget::item:selected {
  background: $select; color: $on_select; }
QHeaderView { background: transparent; }
QHeaderView::section { background: $popup; border: none; border-right: 1px solid $line; padding: 6px; }
QTableCornerButton::section { background: $popup; border: none; }
QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; border: none; }
QScrollBar:vertical { background: transparent; width: 11px; }
QScrollBar::handle:vertical { background: $handle; border-radius: 5px; min-height: 30px; }
QScrollBar:horizontal { background: transparent; height: 11px; }
QScrollBar::handle:horizontal { background: $handle; border-radius: 5px; min-width: 30px; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QProgressBar { background: $track; border: none; border-radius: 4px; max-height: 8px; min-height: 8px; }
QProgressBar::chunk { background: $accent; border-radius: 4px; }
QProgressBar#low::chunk { background: $low; }
QProgressBar#done::chunk { background: $done; }
QMenu, QToolTip { background: $popup; border: 1px solid $field_line; }
QMenu::item { padding: 6px 22px; }
QMenu::item:selected { background: $select; color: $on_select; }
QListWidget::indicator, QTreeWidget::indicator, QCheckBox::indicator { width: 15px; height: 15px;
  border: 1px solid $box; border-radius: 4px; background: $popup; }
QListWidget::indicator:checked, QTreeWidget::indicator:checked, QCheckBox::indicator:checked {
  background: $accent; border-color: $accent; image: url("$tick"); }
QTreeWidget::indicator:indeterminate { background: $accent_off; border-color: $accent; }
QTreeWidget::indicator:disabled { background: transparent; border-color: $off; }
""")

GLASS_STYLE = """
QWidget#side, QFrame#foot, QFrame#card, QFrame#notice { background: transparent; border: none; }
"""      # these paint themselves, see Panel

NO_LINE = Qt.PenStyle.NoPen
now = {"theme": DARK, "key": "dark", "glass": False, "fit": False, "count": 0}


def color(name):
    return QColor(now["theme"][name])


def across(stops):
    """A gradient from the top left to the bottom right, for a style sheet."""
    if len(stops) == 1:
        return stops[0]
    parts = ", ".join(f"stop:{i / (len(stops) - 1):.2f} {c}" for i, c in enumerate(stops))
    return f"qlineargradient(x1:0, y1:0, x2:1, y2:1, {parts})"


def down(*stops):
    parts = ", ".join(f"stop:{place} {c}" for place, c in stops)
    return f"qlineargradient(x1:0, y1:0, x2:0, y2:1, {parts})"


def glassy(theme):
    """See-through colors for the parts that a style sheet paints."""
    white = "rgba(255,255,255,{})".format
    accent = QColor(theme["accent"])
    if theme["dark"]:
        values = {
            "button": down((0, white(.20)), (.5, white(.10)), (1, white(.07))),
            "button2": down((0, white(.28)), (.5, white(.17)), (1, white(.13))),
            "button_line": white(.30), "button_off": white(.05), "line": white(.16),
            "nav2": white(.10), "nav_on": down((0, white(.17)), (1, white(.08))),
            "field": "rgba(0,0,0,0.30)", "field2": white(.04), "field_line": white(.24),
            "track": "rgba(0,0,0,0.35)", "handle": white(.32),
        }
    else:
        values = {
            "button": down((0, white(.95)), (.5, white(.70)), (1, white(.55))),
            "button2": down((0, white(1)), (1, white(.85))),
            "button_line": f"rgba({accent.red()},{accent.green()},{accent.blue()},0.35)",
            "button_off": white(.35),
            "line": f"rgba({accent.red()},{accent.green()},{accent.blue()},0.20)",
            "nav2": white(.45), "nav_on": down((0, white(.95)), (1, white(.65))),
            "field": white(.62), "field2": white(.35),
            "field_line": f"rgba({accent.red()},{accent.green()},{accent.blue()},0.35)",
            "track": "rgba(0,0,0,0.12)",
        }
    return {**values, "dim": theme["glass_dim"], "bad": theme["glass_bad"],
            "brand": theme["glass_brand"],
            "main": down((0, accent.lighter(118 if theme["dark"] else 104).name()),
                         (.55, theme["accent"]), (1, theme["accent"]))}


def draw(name, key, value, points):
    """A small line drawing in the color of the theme, as a file for the style sheet."""
    core.DATA.mkdir(parents=True, exist_ok=True)
    file = core.DATA / f"{name}-{key}.png"
    picture = QPixmap(32, 32)
    picture.fill(Qt.GlobalColor.transparent)
    p = QPainter(picture)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(QColor(value), 5, Qt.PenStyle.SolidLine,
                  Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.drawPolyline([QPointF(x, y) for x, y in points])
    p.end()
    picture.save(str(file))
    return file.as_posix()


def palette(theme):
    """For the small parts that Windows draws itself, such as number boxes."""
    result = QPalette()
    part = QPalette.ColorRole
    solid = "#ffffff" if not theme["dark"] else theme["popup"]
    for role, value in (
        (part.Window, theme["bg"][len(theme["bg"]) // 2]), (part.Base, theme["field"]),
        (part.AlternateBase, theme["field2"]), (part.Button, theme["button2"]),
        (part.Text, theme["text"]), (part.WindowText, theme["text"]),
        (part.ButtonText, theme["text"]), (part.Highlight, theme["select"]),
        (part.HighlightedText, theme["on_select"]), (part.PlaceholderText, theme["dim"]),
        (part.ToolTipBase, solid), (part.ToolTipText, theme["text"]), (part.Link, theme["accent"]),
    ):
        result.setColor(role, QColor(value))
    for role in (part.Text, part.ButtonText, part.WindowText):
        result.setColor(QPalette.ColorGroup.Disabled, role, QColor(theme["off"]))
    return result


def system_theme():
    """What Windows is set to: Settings, Personalization, Colors."""
    light = QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Light
    return "light" if light else "dark"


def apply(settings):
    app = QApplication.instance()
    hints = QGuiApplication.styleHints()
    chosen = settings["theme"] if settings["theme"] in NAMES else "dark"

    # Also gives the title bar the right color
    if chosen == "system":
        hints.unsetColorScheme()
        key = system_theme()
    else:
        key = chosen
        if key == "own_picture" and not sheet(key):
            key = "dark"
        hints.setColorScheme(Qt.ColorScheme.Dark if theme_of(key, settings)["dark"]
                             else Qt.ColorScheme.Light)

    theme = theme_of(key, settings)
    glass = bool(settings["glass"])
    now.update(theme=theme, key=key, glass=glass, fit=bool(settings["picture_whole"]),
               count=now["count"] + 1)
    values = {
        **theme, "main": theme["accent"], "track": theme["field"] if theme["dark"] else theme["line"],
        "r": 7, "r2": 7, "window": across(theme["bg"]), 
        "tick": draw("tick", key, theme["on_accent"], ((7, 17), (13, 23), (25, 9))),
        "arrow": draw("arrow", key, theme["dim"], ((7, 12), (16, 21), (25, 12))),
    }

    if glass:
        values.update(glassy(theme), r=14, r2=12, window=across(theme["glass_bg"]))

    app.setPalette(palette(theme))
    app.setStyleSheet(STYLE.substitute(values) + (GLASS_STYLE if glass else ""))


def rename(widget, name):
    """Give a widget another look from the style sheet."""
    if widget.objectName() != name:
        widget.setObjectName(name)
        widget.style().unpolish(widget)
        widget.style().polish(widget)
        widget.update()


# ==========================================
# GLASS
# ==========================================

def paint_backdrop(size, theme, glass):
    """The colors behind everything. Painted small, because it is smooth anyway."""
    small = QSize(max(2, size.width() // 3), max(2, size.height() // 3))
    image = QImage(small, QImage.Format.Format_RGB32)
    p = QPainter(image)
    stops = theme["glass_bg"] if glass else theme["bg"]
    base = QLinearGradient(0, 0, small.width(), small.height())
    for number, value in enumerate(stops):
        base.setColorAt(number / max(1, len(stops) - 1), QColor(value))
    p.fillRect(image.rect(), QBrush(base) if len(stops) > 1 else QColor(stops[0]))

    if glass:
        for x, y, radius, value in theme["blobs"]:
            spot = QRadialGradient(QPointF(x * small.width(), y * small.height()),
                                   radius * small.width())
            middle, edge = QColor(value), QColor(value)
            middle.setAlpha(235)
            edge.setAlpha(0)
            spot.setColorAt(0, middle)
            spot.setColorAt(.45, QColor(middle.red(), middle.green(), middle.blue(), 170))
            spot.setColorAt(1, edge)
            p.fillRect(image.rect(), spot)
    p.end()
    return image.scaled(size, Qt.AspectRatioMode.IgnoreAspectRatio,
                        Qt.TransformationMode.SmoothTransformation)


def cover(image, size):
    """The middle of the picture, filling the whole size."""
    big = image.scaled(size, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                       Qt.TransformationMode.SmoothTransformation)
    return big.copy(QRect(QPoint((big.width() - size.width()) // 2,
                                 (big.height() - size.height()) // 2), size))


def resized(image, wide, high):
    return image.scaled(max(2, int(wide)), max(2, int(high)), Qt.AspectRatioMode.IgnoreAspectRatio,
                        Qt.TransformationMode.SmoothTransformation)


def blurred(image, size, amount):
    """Out of focus, at the given size. Enlarged in steps, so that no blocks show."""
    wide, high = size.width(), size.height()
    result = resized(image, wide / amount, high / amount)
    result.setDevicePixelRatio(1)
    while amount > 3:
        amount /= 2
        # Up, a little down and up again: every step rounds off the corners
        result = resized(resized(result, wide / amount, high / amount),
                         wide / amount / 1.5, high / amount / 1.5)
    return resized(result, wide, high)


def whole(image, size, place):
    """All of the picture in the middle of place. Around it: the same, out of focus."""
    small = cover(image, QSize(max(2, size.width() // 6), max(2, size.height() // 6)))
    result = blurred(small, size, 40).convertToFormat(QImage.Format.Format_RGB32)
    fitting = image.scaled(place.size(), Qt.AspectRatioMode.KeepAspectRatio,
                           Qt.TransformationMode.SmoothTransformation)
    fitting = fitting.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    # The edges that do not reach the end of place fade away
    beside = place.width() - fitting.width() > 8
    above = place.height() - fitting.height() > 8
    if beside or above:
        end = QPointF(fitting.width(), 0) if beside else QPointF(0, fitting.height())
        fade = QLinearGradient(QPointF(0, 0), end)
        for at, alpha in ((0, 0), (.06, 255), (.94, 255), (1, 0)):
            fade.setColorAt(at, QColor(0, 0, 0, alpha))
        p = QPainter(fitting)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        p.fillRect(fitting.rect(), fade)
        p.end()
    p = QPainter(result)
    p.drawImage(place.x() + (place.width() - fitting.width()) // 2,
                place.y() + (place.height() - fitting.height()) // 2, fitting)
    p.end()
    return result


def veil_for(image, theme, glass):
    """What makes every text readable on the picture, but no stronger than needed.
    Dark: a gray that the picture is multiplied by. Light: a see-through layer."""
    small = resized(resized(image, 48, 30), 96, 60)
    pixels = sorted((small.pixelColor(x, y) for x in range(small.width())
                     for y in range(small.height())), key=brightness)
    texts = [theme["glass_dim" if glass else "dim"], theme["glass_brand" if glass else "brand"]]

    def fits(value, wanted):
        return all(contrast(text, value) >= wanted for text in texts)

    if theme["dark"]:
        worst = pixels[int(len(pixels) * .97)]
        for part in range(80, 8, -2):
            mixed = QColor(*(value * part // 100 for value in worst.getRgb()[:3]))
            if fits(mixed, 6.4 if glass else 5.4):       # shiny panels are a little brighter
                break
        return QColor(*[255 * part // 100] * 3)

    worst = pixels[int(len(pixels) * .015)]
    base = QColor(theme["bg"][0])
    for part in range(30, 97, 2):
        mixed = QColor(*((a * part + b * (100 - part)) // 100
                         for a, b in zip(base.getRgb()[:3], worst.getRgb()[:3])))
        if fits(mixed, 5):
            break
    base.setAlphaF(part / 100)
    return base


def dress(picture, theme, glass, places, veil=None, holes=False):
    """The picture with a veil on the places where text goes: (rectangle, radius).
    holes: a layer that others show through, and that has to stay that way."""
    veil = veil or veil_for(picture, theme, glass)
    shape = picture.copy() if holes else None
    p = QPainter(picture)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    for rect, radius in places:
        area = QPainterPath()
        area.addRoundedRect(QRectF(rect), radius, radius)
        p.save()
        p.setClipPath(area)
        if theme["dark"]:
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Multiply)
        p.fillRect(QRectF(rect), veil)
        # And nothing brighter than this, such as a sun, or darker, such as a branch
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Darken if theme["dark"]
                             else QPainter.CompositionMode.CompositionMode_Lighten)
        p.fillRect(QRectF(rect), QColor(104, 98, 104) if theme["dark"] else QColor(164, 158, 164))
        p.restore()
    if holes:
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        p.drawImage(0, 0, shape)
    p.end()
    return picture


def filled_part(image, ratio, step=32):
    """Roughly where a layer is not see-through, a bit larger, as a region of the window.
    Most of a near layer is empty, and skipping that saves half of the painting."""
    alpha = image.convertToFormat(QImage.Format.Format_Alpha8)
    data, line = bytes(alpha.constBits()), alpha.bytesPerLine()
    wide, high = alpha.width(), alpha.height()
    region = QRegion()
    for top in range(0, high, step):
        rows = [data[y * line:y * line + wide] for y in range(top, min(high, top + step))]
        start = None
        for left in range(0, wide + step, step):
            some = left < wide and any(any(row[left:left + step]) for row in rows)
            if some and start is None:
                start = left
            elif not some and start is not None:
                region += QRectF(start / ratio, top / ratio, (left - start) / ratio,
                                 step / ratio).toAlignedRect().adjusted(-3, -3, 3, 3)
                start = None
    return region


class Backdrop(QWidget):
    """Behind everything: a gradient, or a picture. A picture can follow the mouse a little:
    what is near in it moves more than what is far away."""
    FAR = {1: (.8,), 2: (.45, 1), 3: (.3, .6, 1)}      # how much each layer moves
    CATCH_UP = .045            # seconds. Smaller follows the mouse more closely
    STILL = .04                # less than this part of a pixel is not worth a new picture

    def __init__(self):
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)     # nothing to paint under it
        self.moving = False
        self.margin = 0            # how far the picture reaches over the edges
        self.at = QPointF(0, 0)    # where it is now, from -1 to 1
        self.drawn = None
        self.last = 0.0            # when the last step was
        self.cost = 0.0            # milliseconds for one picture, on average
        self.plain = self.veiled = ()
        self.filled = []           # where there is something in each layer
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.step)
        self.image = None          # what is seen
        self.soft = None           # the same, blurred, for behind the glass
        self.made_for = None
        self.places = lambda: []   # where text goes, set by the window

    def follow(self, on):
        self.moving = bool(on)
        self.at = QPointF(0, 0)
        if on:
            self.last = time.monotonic()
            self.timer.start(self.frame())
        else:
            self.timer.stop()
        self.update()

    def frame(self):
        """Milliseconds between two pictures: as many as the screen shows, up to 120 a second,
        and fewer on a PC that can't paint that fast."""
        fastest = int(1000 / max(50, min(120, self.screen().refreshRate() or 60)))
        return max(fastest, min(100, int(self.cost * 1.2)))

    def step(self):
        """Closer to where the mouse is, as long as somebody looks at it. It goes by the
        clock, so the speed is the same when a picture comes a little late."""
        before, self.last = self.last, time.monotonic()
        if not self.margin or not self.isVisible() or not self.window().isActiveWindow():
            return
        mouse = QPointF(self.mapFromGlobal(QCursor.pos()))
        wide, high = max(1, self.width()), max(1, self.height())
        goal = QPointF(max(-1, min(1, 1 - 2 * mouse.x() / wide)),
                       max(-1, min(1, 1 - 2 * mouse.y() / high)))
        self.at += (goal - self.at) * (1 - math.exp(-min(.1, self.last - before) / self.CATCH_UP))
        shifts = self.shifts()
        if self.drawn and all(abs(a.x() - b.x()) + abs(a.y() - b.y()) < self.STILL
                              for a, b in zip(shifts, self.drawn)):
            return
        self.repaint(self.loose())
        self.cost += ((time.monotonic() - self.last) * 1000 - self.cost) * .15
        if abs(self.frame() - self.timer.interval()) > 2:
            self.timer.setInterval(self.frame())

    def loose(self):
        """The part of the window where the picture is seen as it is. What is behind glass is
        blurred and stands still, so the panels and all that is in them need no new painting."""
        region = QRegion(self.rect())
        if now["glass"]:
            for panel in list(Panel.all):
                if isValid(panel) and panel.isVisible() and self.isAncestorOf(panel):
                    rect, r = panel.rect(), panel.radius
                    inner = QRegion(rect.adjusted(r, 0, -r, 0)) + QRegion(rect.adjusted(0, r, 0, -r))
                    region -= (panel.visibleRegion() & inner).translated(
                        panel.mapTo(self, QPoint(0, 0)))
        return region

    def shifts(self):
        """How far every layer is moved now. Not in whole pixels: slow moves would jerk."""
        return [QPointF(self.at.x() * self.margin * part, self.at.y() * self.margin * part * .6)
                for part in self.FAR[max(1, len(self.plain))]]

    def picture(self):
        places = self.places() if sheet(now["key"]) else []
        wanted = (self.size(), self.devicePixelRatioF(), now["count"], self.moving,
                  tuple((r.getRect(), n) for r, n in places))
        if self.made_for != wanted:
            source = sheet(now["key"])
            self.margin, self.plain, self.veiled = 0, (), ()
            if source and self.moving:
                self.prepare(source, places)
            elif source:
                self.image = self.compose(source, places)
                self.soft = blurred(self.image, self.size(), 22) if now["glass"] else self.image
            else:
                self.image = self.soft = paint_backdrop(self.size(), now["theme"], now["glass"])
            self.made_for = wanted
        return self.image

    def prepare(self, source, places):
        """The layers of the picture, a bit larger than the window, with and without the
        veil for behind the text."""
        self.margin = round(max(14, min(34, self.width() * .018)))
        grown = self.size() + QSize(2 * self.margin, 2 * self.margin)
        theme, glass, ratio = now["theme"], now["glass"], self.devicePixelRatioF()
        flat = self.compose(source, [(r.translated(self.margin, self.margin), n) for r, n in places],
                            grown, False)
        veil = veil_for(flat, theme, glass)
        size = grown * ratio
        parts = [flat]
        if now["key"] in PICTURES and size.width() <= 2700:      # more would be slow
            parts = [cover(part, size) for part in layers(now["key"])]
        plain, veiled = [], []
        for number, part in enumerate(parts):
            part.setDevicePixelRatio(1)
            dark = dress(part.copy(), theme, glass, [(part.rect(), 0)], veil, number > 0)
            for image, group in ((part, plain), (dark, veiled)):
                image.setDevicePixelRatio(ratio)
                group.append(image)
        self.plain, self.veiled = plain, veiled
        self.filled = [None] + [filled_part(part, ratio) for part in plain[1:]]
        self.image = flat
        whole_one = dress(flat.copy(), theme, glass, [(QRect(QPoint(0, 0), grown), 0)], veil)
        self.soft = blurred(whole_one, grown, 22) if glass else whole_one

    def compose(self, source, places, wide=None, veil=True):
        """In the real pixels of the screen, which are smaller when Windows enlarges
        everything to 125% or more."""
        ratio = self.devicePixelRatioF()
        size = (wide or self.size()) * ratio
        if now["key"] == "own_picture" and now["fit"]:
            # In the middle of the page, where the panel on the left does not cover it
            page = places[1][0] if len(places) > 1 else self.rect()
            image = whole(source, size, QRect(page.topLeft() * ratio, page.size() * ratio))
        else:
            image = cover(source, size)
        if now["key"] == "own_picture" and now["theme"]["dark"]:
            image = dimmed(image)
        image.setDevicePixelRatio(ratio)
        return dress(image, now["theme"], now["glass"], places) if veil else image

    def behind(self, place):
        """What is behind a glass panel: the blurred picture, and where the place is in it."""
        self.picture()
        if self.margin:
            place = place.translated(QPointF(self.margin, self.margin))
        return self.soft, place

    def paintEvent(self, event):
        p = QPainter(self)
        image = self.picture()
        if not self.margin:
            p.drawImage(0, 0, image)
            return
        self.drawn = self.shifts()
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        places = self.places()
        gaps = QRegion(event.region())
        for rect, radius in places:
            gaps -= QRegion(rect.adjusted(radius, 0, -radius, 0))
        p.setClipRegion(gaps)
        self.paint_layers(p, self.plain)
        area = QPainterPath()
        for rect, radius in places:
            area.addRoundedRect(QRectF(rect), radius, radius)
        p.setClipRegion(event.region())
        p.setClipPath(area, Qt.ClipOperation.IntersectClip)
        self.paint_layers(p, self.veiled)

    def paint_layers(self, p, parts):
        for part, shift, filled in zip(parts, self.drawn, self.filled):
            p.save()
            if filled:
                p.setClipRegion(filled.translated((shift - QPointF(self.margin, self.margin)).toPoint()),
                                Qt.ClipOperation.IntersectClip)
            # Qt only paints between two pixels when a picture is not at its own size
            p.setTransform(QTransform(1.00001, 0, 0, 1.00001,
                                      shift.x() - self.margin, shift.y() - self.margin))
            p.drawImage(0, 0, part)
            p.restore()


def paint_glass(p, rect, image, place, theme, radius, tint=None):
    """rect: where to paint. place: the same part in the backdrop image."""
    shape = QPainterPath()
    shape.addRoundedRect(rect, radius, radius)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
    p.save()
    p.setClipPath(shape)

    # The middle enlarges what is behind it
    dx, dy = min(40, place.width() * .08), min(24, place.height() * .16)
    p.drawImage(rect, image, place.adjusted(dx, dy, -dx, -dy))

    # The rim bends it the other way, like the edge of a thick glass
    rim = min(9.0, rect.height() / 6)
    ring = QPainterPath(shape)
    inner = QPainterPath()
    inner.addRoundedRect(rect.adjusted(rim, rim, -rim, -rim), max(2, radius - rim), max(2, radius - rim))
    p.save()
    p.setClipPath(ring.subtracted(inner), Qt.ClipOperation.IntersectClip)
    p.drawImage(rect, image, place.adjusted(-90, -70, 90, 70).intersected(QRectF(image.rect())))
    p.fillRect(rect, QColor(255, 255, 255, 14 if theme["dark"] else 60))
    p.restore()

    dark = theme["dark"]
    shine = QLinearGradient(rect.topLeft(), rect.bottomLeft())
    shine.setColorAt(0, QColor(255, 255, 255, 34 if dark else 175))
    shine.setColorAt(min(.5, 40 / max(1, rect.height())), QColor(255, 255, 255, 15 if dark else 125))
    shine.setColorAt(1, QColor(255, 255, 255, 10 if dark else 105))
    p.fillRect(rect, shine)
    if tint:
        p.fillRect(rect, tint)
    p.restore()

    # Light falls on the top left edge and comes out at the bottom right
    edge = QLinearGradient(rect.topLeft(), rect.bottomRight())
    for where, alpha in ((0, 190 if dark else 255), (.35, 50 if dark else 150),
                         (.65, 30 if dark else 120), (1, 130 if dark else 255)):
        edge.setColorAt(where, QColor(255, 255, 255, alpha))
    p.setPen(QPen(QBrush(edge), 1.3))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(rect.adjusted(.7, .7, -.7, -.7), radius, radius)


class Panel(QFrame):
    """A card. The style sheet paints it, or this does when glass is on."""
    all = weakref.WeakSet()

    def __init__(self, name="card", radius=16):
        super().__init__()
        self.all.add(self)
        self.kept = None           # how it was painted last, and for what
        self.setObjectName(name)
        self.radius = radius

    def backdrop(self):
        widget = self.parentWidget()
        while widget and not isinstance(widget, Backdrop):
            widget = widget.parentWidget()
        return widget

    def paintEvent(self, event):
        behind = self.backdrop() if now["glass"] else None

        if not behind:
            super().paintEvent(event)
            return

        rect = QRectF(self.rect())
        place = rect.translated(QPointF(self.mapTo(behind, self.rect().topLeft())))
        tint = None
        if self.objectName() == "notice":
            tint = QColor(now["theme"]["notice_line"])
            tint.setAlpha(80)
        image, place = behind.behind(place)
        if not behind.margin:
            paint_glass(QPainter(self), rect, image, place, now["theme"], self.radius, tint)
            return
        # It is painted again and again while the picture around it moves
        wanted = behind.made_for, place.getRect()
        if not self.kept or self.kept[0] != wanted:
            ratio = self.devicePixelRatioF()
            glass = QPixmap((rect.size() * ratio).toSize())
            glass.setDevicePixelRatio(ratio)
            glass.fill(Qt.GlobalColor.transparent)
            p = QPainter(glass)
            paint_glass(p, rect, image, place, now["theme"], self.radius, tint)
            p.end()
            self.kept = wanted, glass
        QPainter(self).drawPixmap(0, 0, self.kept[1])


class Mark(QFrame):
    """The highlight of the open page in the menu. It slides to the next one."""

    def __init__(self, menu, buttons):
        super().__init__(menu)
        self.setObjectName("mark")
        self.moving = True
        self.at = None
        self.slide = QPropertyAnimation(self, b"geometry", self)
        self.slide.setDuration(240)
        self.slide.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.lower()
        for button in buttons:
            button.installEventFilter(self)

    def go_to(self, button):
        first, self.at = self.at is None, button
        self.slide.stop()
        if self.moving and not first and self.isVisible():
            self.slide.setStartValue(self.geometry())
            self.slide.setEndValue(button.geometry())
            self.slide.start()
        else:
            self.setGeometry(button.geometry())

    def eventFilter(self, button, event):
        if button is self.at and event.type() in (QEvent.Type.Move, QEvent.Type.Resize):
            self.slide.stop()                # the window changed, not the page
            self.setGeometry(button.geometry())
        return False


def preview(key, settings, size=QSize(152, 90)):
    """The little picture of a theme."""
    glass = bool(settings["glass"])
    if key == "system":
        picture = preview("light", settings, size)
        p = QPainter(picture)
        half = QPainterPath()
        half.moveTo(size.width(), 0)
        half.lineTo(size.width(), size.height())
        half.lineTo(0, size.height())
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setClipPath(half)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceAtop)
        p.drawPixmap(0, 0, preview("dark", settings, size))
        p.end()
        return picture

    ratio = QApplication.instance().devicePixelRatio()
    source = scenes.paint(key, size * 2 * ratio) if key in PICTURES else sheet(key)
    theme = theme_of(key, settings)
    if not source:
        image = paint_backdrop(size, theme, glass)
    else:
        if key == "own_picture" and settings["picture_whole"]:
            image = whole(source, size * ratio, QRect(QPoint(0, 0), size * ratio))
        else:
            image = cover(source, size * ratio)
        if key == "own_picture" and theme["dark"]:
            image = dimmed(image)
        image.setDevicePixelRatio(ratio)
    picture = QPixmap(size * ratio)
    picture.setDevicePixelRatio(ratio)
    picture.fill(Qt.GlobalColor.transparent)
    p = QPainter(picture)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    outside = QPainterPath()
    outside.addRoundedRect(QRectF(0, 0, size.width(), size.height()), 10, 10)
    p.setClipPath(outside)
    p.drawImage(0, 0, image)

    if source:                         # the picture says enough
        p.setPen(NO_LINE)
        for number, name in enumerate(("accent", "text")):
            p.setBrush(QColor(theme[name]))
            p.drawEllipse(QPointF(14 + number * 15, size.height() - 13), 6, 6)
        p.end()
        return picture

    for rect in (QRectF(7, 7, 33, 76), QRectF(47, 7, 98, 34), QRectF(47, 48, 98, 35)):
        if glass:
            paint_glass(p, rect, image, rect, theme, 8)
        else:
            p.setPen(QPen(QColor(theme["line"]), 1))
            card = theme["card"]
            fill = QColor(255, 255, 255, 168) if card.startswith("rgba(255") else (
                QColor(0, 0, 0, 100) if card.startswith("rgba") else QColor(card))
            p.setBrush(fill)
            p.drawRoundedRect(rect, 6, 6)

    p.setPen(NO_LINE)
    for name, rect in (("brand", QRectF(13, 15, 21, 5)), ("dim", QRectF(13, 28, 17, 3)),
                       ("dim", QRectF(13, 37, 17, 3)), ("text", QRectF(55, 16, 50, 5)),
                       ("dim", QRectF(55, 27, 72, 3)), ("accent", QRectF(55, 58, 38, 13))):
        p.setBrush(QColor(theme[name]))
        p.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)
    p.end()
    return picture


def small_picture(image, size, radius, ratio):
    """A square picture with round corners, for the search results."""
    picture = QPixmap(QSize(size, size) * ratio)
    picture.setDevicePixelRatio(ratio)
    picture.fill(Qt.GlobalColor.transparent)
    p = QPainter(picture)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    shape = QPainterPath()
    shape.addRoundedRect(QRectF(0, 0, size, size), radius, radius)
    p.setClipPath(shape)
    part = cover(image, QSize(size, size) * ratio)
    part.setDevicePixelRatio(ratio)
    p.drawImage(0, 0, part)
    p.end()
    return picture


def preview_icon(key, settings):
    return QIcon(preview(key, settings))


def empty_icon(size=QSize(152, 90)):
    """For My picture, as long as there is none: a plus sign."""
    picture = QPixmap(size)
    picture.fill(Qt.GlobalColor.transparent)
    p = QPainter(picture)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    value = color("dim")
    p.setPen(QPen(value, 1.5, Qt.PenStyle.DashLine))
    p.drawRoundedRect(QRectF(1, 1, size.width() - 2, size.height() - 2), 10, 10)
    p.setPen(QPen(value, 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    x, y = size.width() / 2, size.height() / 2
    p.drawLine(QPointF(x - 12, y), QPointF(x + 12, y))
    p.drawLine(QPointF(x, y - 12), QPointF(x, y + 12))
    p.end()
    return QIcon(picture)
