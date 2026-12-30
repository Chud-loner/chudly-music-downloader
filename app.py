"""The window."""
import os
import shutil
import sys
import time
from pathlib import Path

from PySide6.QtCore import QEvent, QSettings, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import (
    QAction, QColor, QDesktopServices, QIcon, QKeySequence, QPixmap, QShortcut,
)
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QColorDialog, QComboBox, QDialog, QFileDialog,
    QGridLayout, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QProgressBar, QProgressDialog,
    QPushButton, QScrollArea, QSpinBox, QStackedWidget, QSystemTrayIcon, QTableWidget,
    QTableWidgetItem, QToolButton, QTreeWidget, QTreeWidgetItem,
    QTreeWidgetItemIterator, QVBoxLayout, QWidget,
)

import bring
import core
import leave
import look
import picks
import search
import update
import video
from about import LICENSE, NOTE, REPO
from changes import CHANGES, GUIDE, WELCOME, WELCOME_TEXT
from core import APP_NAME, VERSION, engine

CHANNEL = APP_NAME.lower().replace(" ", "-")      # lets a second start show this window
CATEGORIES = ("Albums", "Singles & EPs", "Other")
COOKIES_ADDON = ("https://chromewebstore.google.com/detail/get-cookiestxt-locally/"
                 "cclelndahbckbenkjhflpdbgdldlbecc")
RUN_KEY = r"HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Run"
ROLE = Qt.ItemDataRole.UserRole

def app_file(name):
    """A file that comes with the app."""
    return Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / name


def make_icon():
    return QIcon(str(app_file("icon.ico")))




def label(text="", name="", wrap=False):
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setObjectName(name)
    widget.setWordWrap(wrap)
    return widget


def button(text, clicked, name=""):
    widget = QPushButton(text)
    widget.setObjectName(name)
    widget.clicked.connect(lambda: clicked())
    return widget


def row(*widgets, stretch=True):
    layout = QHBoxLayout()
    layout.setSpacing(8)
    for widget in widgets:
        layout.addWidget(widget)
    if stretch:
        layout.addStretch()
    return layout


def songs_in(folder):
    return sorted(folder.rglob("*.mp3"), key=lambda p: str(p).lower())


def artist_folders():
    try:
        return sorted(
            (p for p in engine.DOWNLOAD_ROOT.iterdir()
             if p.is_dir() and next(p.rglob("*.mp3"), None)),
            key=lambda p: p.name.lower(),
        )
    except OSError:
        return []


# ==========================================
# QUESTIONS
# ==========================================

class QuestionDialog(QDialog):
    """Shows what downloder.py asks, with buttons instead of typing."""

    def __init__(self, parent, title, question):
        super().__init__(parent)
        self.question = question
        self.answer = None
        self.setWindowTitle(title)
        self.setMinimumWidth(660)
        box = QVBoxLayout(self)
        box.setSpacing(12)
        kind = question["kind"]

        if question["text"]:
            text = QPlainTextEdit(question["text"])
            text.setObjectName("log")
            text.setReadOnly(True)
            lines = question["text"].count("\n") + 1
            text.setMinimumHeight(min(360, 40 + lines * 17))
            text.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
            box.addWidget(text)

        box.addWidget(label(question["prompt"], "name", True))

        if kind == "yesno":
            yes = button("Yes", lambda: self.finish("y"), "main")
            no = button("No", lambda: self.finish("n"))
            line = row(yes, no)
            no.setDefault(True)       # Enter never deletes anything by accident
            no.setFocus()
        elif kind == "one":
            for number, text in question["options"]:
                choice = button(text, lambda n=number: self.finish(n))
                choice.setStyleSheet("text-align: left; padding: 9px 14px;")
                box.addWidget(choice)
            line = row(button("Back", self.reject))
        elif kind == "many":
            self.list = QListWidget()
            for number, text in question["options"]:
                item = QListWidgetItem("  " + text)
                item.setData(ROLE, number)
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Unchecked)
                self.list.addItem(item)
            self.list.setMinimumHeight(260)
            box.addWidget(self.list)
            line = row(button("Continue", self.finish_many, "main"),
                       button("All of them", lambda: self.finish("ALL")),
                       button("Back", self.reject))
        else:
            self.edit = QLineEdit(question["default"])
            self.edit.returnPressed.connect(lambda: self.finish(self.edit.text()))
            box.addWidget(self.edit)
            line = row(button("OK", lambda: self.finish(self.edit.text()), "main"),
                       button("Skip", self.reject))

        box.addLayout(line)

    def finish(self, answer):
        self.answer = answer
        self.accept()

    def finish_many(self):
        chosen = [
            self.list.item(i).data(ROLE) for i in range(self.list.count())
            if self.list.item(i).checkState() == Qt.CheckState.Checked
        ]
        if chosen:
            self.finish(",".join(chosen))


# ==========================================
# PICKING SONGS OR ALBUMS
# ==========================================

class PickDialog(QDialog):
    """Every release of the artist. The songs are looked up when one is opened."""

    def __init__(self, window, artists):
        super().__init__(window)
        self.window_ = window
        self.bridge = window.bridge
        self.artists = artists
        self.waiting = set()       # releases whose songs are being looked up
        self.changing = False
        self.items = {}            # release ID -> its lines
        self.releases = []         # (artist, release); the lines hold the number
        self.setWindowTitle("Pick songs")
        self.resize(760, 620)
        box = QVBoxLayout(self)
        box.setSpacing(12)
        box.addWidget(label(", ".join(a["name"] for a in artists), "title", True))
        box.addWidget(label("Tick whole albums, or click the arrow next to one to tick only "
                            "certain songs.", "dim", True))
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search for an album, single or EP")
        self.search.textChanged.connect(self.filter)
        box.addWidget(self.search)
        self.tree = QTreeWidget()
        self.tree.setColumnCount(2)
        self.tree.setHeaderHidden(True)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        box.addWidget(self.tree, 1)

        for artist in artists:
            for section in dict.fromkeys(r["section"] for r in artist["releases"]):
                top = QTreeWidgetItem(
                    [section if len(artists) == 1 else f"{artist['name']}: {section}"]
                )
                top.setFlags(Qt.ItemFlag.ItemIsEnabled)
                self.tree.addTopLevelItem(top)
                for release in artist["releases"]:
                    if release["section"] == section:
                        self.add_release(top, artist, release)
                top.setExpanded(True)

        self.go = button("Download", self.accept, "main")
        self.go.setDefault(True)
        self.count = label("", "dim")
        line = row(self.go, button("Clear", self.clear), button("Close", self.reject),
                   stretch=False)
        line.addWidget(self.count, 1)
        box.addLayout(line)
        self.tree.itemExpanded.connect(self.opened)
        self.tree.itemChanged.connect(self.changed)
        self.bridge.pick_songs.connect(self.show_songs)

        if sum(len(a["releases"]) for a in artists) == 1:
            next(iter(self.items.values()))[0].setExpanded(True)
        self.show_count()

    def add_release(self, top, artist, release):
        have = release["have"]
        note = release["year"]
        if have:
            note += f"   you have {have} song{'' if have == 1 else 's'}"
        item = QTreeWidgetItem(["  " + release["title"], note.strip()])
        item.setData(0, ROLE, len(self.releases))
        self.releases.append((artist, release))
        item.setForeground(1, look.color("dim"))
        item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
        item.setCheckState(0, Qt.CheckState.Unchecked)
        item.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
        top.addChild(item)
        self.items.setdefault(release["id"], []).append(item)

    def opened(self, item):
        number = item.data(0, ROLE)
        if not isinstance(number, int) or item.childCount():
            return
        release_id = self.releases[number][1]["id"]
        if release_id in self.waiting:
            return
        self.waiting.add(release_id)
        wait = QTreeWidgetItem(["Looking up the songs..."])
        wait.setFlags(Qt.ItemFlag.ItemIsEnabled)
        item.addChild(wait)
        self.bridge.wanted.put(release_id)

    def show_songs(self, release_id, songs):
        self.waiting.discard(release_id)
        self.changing = True

        for item in self.items.get(release_id, []):
            item.takeChildren()

            if isinstance(songs, str) or not songs:
                item.setExpanded(False)       # opening it again tries again
                item.setText(1, "the songs could not be loaded")
                continue

            for number, song in enumerate(songs, 1):
                note = song["length"]
                if song["have"]:
                    note += "   you have it"
                if not song["ok"]:
                    note = "not available"
                line = QTreeWidgetItem([f"  {number}. {song['title']}", note.strip()])
                line.setData(0, ROLE, song["id"] if song["ok"] else "")
                line.setForeground(1, look.color("dim"))
                line.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable
                              if song["ok"] else Qt.ItemFlag.NoItemFlags)
                line.setCheckState(0, item.checkState(0) if song["ok"] else Qt.CheckState.Unchecked)
                item.addChild(line)

        self.changing = False
        self.show_count()

    @staticmethod
    def songs_of(item):
        """The lines of the songs that can be downloaded, if they are shown."""
        lines = [item.child(i) for i in range(item.childCount())]
        return [line for line in lines if isinstance(line.data(0, ROLE), str) and line.data(0, ROLE)]

    def changed(self, item, _):
        if self.changing:
            return
        self.changing = True
        release = item if isinstance(item.data(0, ROLE), int) else item.parent()
        songs = self.songs_of(release)

        if release is item:
            for line in songs:
                line.setCheckState(0, item.checkState(0))
        elif songs:
            ticked = sum(line.checkState(0) == Qt.CheckState.Checked for line in songs)
            release.setCheckState(
                0, Qt.CheckState.Checked if ticked == len(songs)
                else Qt.CheckState.PartiallyChecked if ticked else Qt.CheckState.Unchecked
            )

        self.changing = False
        self.show_count()

    def clear(self):
        for lines in self.items.values():
            for item in lines:
                item.setCheckState(0, Qt.CheckState.Unchecked)

    def filter(self):
        text = self.search.text().strip().lower()
        for lines in self.items.values():
            for item in lines:
                item.setHidden(text not in item.text(0).lower())

    def picked(self):
        """What to download, in the order of the page."""
        result = []
        walk = QTreeWidgetItemIterator(self.tree)

        while walk.value():
            item = walk.value()
            walk += 1
            number = item.data(0, ROLE)
            if not isinstance(number, int) or item.checkState(0) == Qt.CheckState.Unchecked:
                continue
            artist, release = self.releases[number]
            songs = None
            if item.checkState(0) == Qt.CheckState.PartiallyChecked:
                songs = [line.data(0, ROLE) for line in self.songs_of(item)
                         if line.checkState(0) == Qt.CheckState.Checked]
            result.append({
                "kind": "release", "title": release["title"], "release": release["id"],
                "songs": songs, "artist": artist["name"], "artist_id": artist["artist_id"],
                "fallback": release["fallback"],
            })
        return result

    def show_count(self):
        items = self.picked()
        songs = sum(len(i["songs"]) for i in items if i["songs"])
        whole = sum(1 for i in items if not i["songs"])
        parts = []
        if whole:
            parts.append(f"{whole} release{'' if whole == 1 else 's'}")
        if songs:
            parts.append(f"{songs} song{'' if songs == 1 else 's'}")
        self.count.setText(" and ".join(parts) + " picked" if parts else "Nothing picked yet")
        self.go.setEnabled(bool(items))


class BringDialog(QDialog):
    """The songs of another folder, before anything happens to them."""
    GROUPS = ((bring.READY, "Ready", ""),
              (bring.CHECK, "Please check these", "Tick the ones that are right. Double-click a name to "
                                                  "correct it."),
              (bring.HAVE, "Not needed", "These stay where they are."),
              (bring.CANT, "Can't be read", "These stay where they are."))

    def __init__(self, window, found):
        super().__init__(window)
        self.window_ = window
        self.found = found
        self.move = True
        self.changing = True
        self.setWindowTitle("Add my own music")
        self.resize(900, 640)
        box = QVBoxLayout(self)
        box.setSpacing(12)
        box.addWidget(label("Add my own music", "title"))
        about = (f"{found['folder']}\nNothing has changed yet. Double-click a title, artist or album to "
                 "correct it.")
        if found["others"]:
            count = found["others"]
            about += (f" {count} other sound file{' is' if count == 1 else 's are'} not an MP3 and "
                      f"stay{'s' if count == 1 else ''} where {'it is' if count == 1 else 'they are'}.")
        if found["offline"]:
            about += " YouTube Music did not answer, so only the tags and file names were used."
        box.addWidget(label(about, "dim", True))
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Title", "Artist", "Album", "Where it is from", "File"])
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tree.setExpandsOnDoubleClick(False)
        self.tree.setIconSize(QSize(3, 16))
        space = QPixmap(3, 16)                # between the box and the title
        space.fill(Qt.GlobalColor.transparent)
        self.tree.itemDoubleClicked.connect(
            lambda item, column: column < 3 and item.parent() and not item.isDisabled()
            and self.tree.editItem(item, column))
        for column, width in enumerate((235, 135, 160, 215)):
            self.tree.setColumnWidth(column, width)
        box.addWidget(self.tree, 1)
        self.items = []

        for state, title, tip in self.GROUPS:
            songs = [song for song in found["songs"] if song["state"] == state]
            if not songs:
                continue
            top = QTreeWidgetItem([f"{title} ({len(songs)})" + (f".  {tip}" if tip else "")])
            self.tree.addTopLevelItem(top)
            top.setFirstColumnSpanned(True)
            can = state in (bring.READY, bring.CHECK)
            top.setFlags(Qt.ItemFlag.ItemIsEnabled)
            if can:
                top.setFlags(top.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsAutoTristate)
            for song in songs:
                item = QTreeWidgetItem([*bring.shown(song), song["note"], song["file"].name])
                item.setData(0, ROLE, len(self.items))
                item.setToolTip(4, str(song["file"]))
                item.setIcon(0, QIcon(space))
                for column in (3, 4):
                    item.setForeground(column, look.color("dim"))
                if can:
                    item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
                                  | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEditable)
                    item.setCheckState(0, Qt.CheckState.Checked if state == bring.READY
                                       else Qt.CheckState.Unchecked)
                else:
                    item.setFlags(Qt.ItemFlag.NoItemFlags)
                self.items.append((item, song))
                top.addChild(item)
            top.setExpanded(can)

        self.go = button("Move", lambda: self.done_with(True), "main")
        self.copy = button("Copy", lambda: self.done_with(False))
        self.go.setToolTip("Moves the ticked songs into the music folder of the app")
        self.copy.setToolTip("The same, but the old files stay too")
        self.count = label("", "dim")
        line = row(self.go, self.copy, button("Cancel", self.reject), stretch=False)
        line.addWidget(self.count, 1)
        box.addLayout(line)
        self.tree.itemChanged.connect(self.changed)
        self.changing = False
        self.show_count()

    def changed(self, item, column):
        if self.changing:
            return
        if item.parent() and column in (1, 0, 2):
            song = self.items[item.data(0, ROLE)][1]
            texts = tuple(item.text(i).strip() for i in range(3))
            if texts != bring.shown(song):        # corrected, so it is wanted too
                self.changing = True
                item.setText(3, "typed by you")
                item.setCheckState(0, Qt.CheckState.Checked)
                self.changing = False
        self.show_count()

    def picked(self):
        songs = []
        for item, song in self.items:
            title, artist, album = (item.text(i).strip() for i in range(3))
            if (song["state"] in (bring.READY, bring.CHECK) and title and artist
                    and item.checkState(0) == Qt.CheckState.Checked):
                songs.append(bring.change(song, title, artist, album))
        return songs

    def show_count(self):
        ticked = sum(item.checkState(0) == Qt.CheckState.Checked for item, song in self.items
                     if song["state"] in (bring.READY, bring.CHECK))
        count = len(self.picked())
        text = f"{count} song{'' if count == 1 else 's'} ticked"
        if ticked > count:
            text = f"{count} of {ticked} ticked songs can be added. The others need a title and an artist"
        self.count.setText(text)
        self.go.setEnabled(bool(count))
        self.copy.setEnabled(bool(count))

    def done_with(self, move):
        self.move = move
        self.accept()


# ==========================================
# PAGES
# ==========================================

class Page(QWidget):
    def __init__(self, window, title, about=""):
        super().__init__()
        self.window_ = window
        self.bridge = window.bridge
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(26, 22, 26, 16)
        self.box.setSpacing(12)
        self.box.addWidget(label(title, "title"))
        if about:
            self.box.addWidget(label(about, "dim", True))

    def refresh(self):
        """Called when the page is opened and after every job."""


class ReleaseRow(look.Panel):
    """over: "" while it runs, then "done", "failed" or "paused", and "waiting"
    after Retry was pressed."""

    def __init__(self, title, artist, unit="song"):
        super().__init__()
        self.unit = unit
        self.key = (artist, title)
        self.over = ""
        self.retry = None              # what the bridge needs to try it again
        self.failed_text = ""
        grid = QGridLayout(self)
        grid.setContentsMargins(14, 10, 14, 12)
        self.title = label(title, "name", True)
        self.artist = label(artist, "dimsmall", True)
        self.state = label("Starting", "dimsmall")
        self.notes = label("", "dimsmall", True)
        self.notes.hide()
        self.again = QPushButton("Retry")
        self.again.hide()
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        grid.addWidget(self.title, 0, 0)
        grid.addWidget(self.state, 0, 1, Qt.AlignmentFlag.AlignRight)
        grid.addWidget(self.artist, 1, 0, 1, 2)
        grid.addWidget(self.again, 0, 2, 2, 1, Qt.AlignmentFlag.AlignVCenter)
        grid.addWidget(self.bar, 2, 0, 1, 3)
        grid.addWidget(self.notes, 3, 0, 1, 3)
        grid.setColumnStretch(0, 1)

    def show_part(self, part, done, total, unit=""):
        self.bar.setValue(int(part * 1000))
        count = f"{done} of {total} songs   " if self.unit == "song" else ""
        if unit == "converting":
            count = "Converting   "
        self.state.setText(f"{count}{int(part * 100)}%")
        look.rename(self.bar, "low" if part < 1 / 3 else "mid" if part < 2 / 3 else "done")

    def show_step(self, part, text):
        """The songs are there. The bar starts again for the cover art and the genre."""
        self.bar.setValue(int(part * 1000))
        self.state.setText(f"{text}   {int(part * 100)}%")
        look.rename(self.bar, "low" if part < 1 / 3 else "mid" if part < 2 / 3 else "done")

    def finish(self, done, total, stopped, info):
        if done >= total:
            self.over = "done"
            self.show_part(1, done, total)
            self.state.setText(f"Done, 1 {self.unit}" if total == 1 else f"Done, {total} songs")
        elif stopped:
            self.over = "paused"
            self.state.setText(f"Paused, {done} of {total} songs" if self.unit == "song" else "Paused")
        else:
            self.bar.setValue(int(done / total * 1000))
            look.rename(self.bar, "low")
            self.show_failed(
                f"{total - done} of {total} songs could not be downloaded"
                if self.unit == "song" else "Could not be downloaded", info["failed"], info["retry"],
            )

    def show_failed(self, text, reasons=(), retry=None):
        self.over = "failed"
        self.failed_text = text
        self.retry = retry
        self.state.setText(text)
        look.rename(self.state, "bad")
        lines = [f"{song}: {reason}" if song else reason for song, reason in reasons]
        if len(lines) > 6:
            lines[5:] = [f"and {len(lines) - 5} more, see Show details"]
        if lines:
            self.notes.setText("\n".join(lines))
        self.notes.setVisible(bool(self.notes.text()))
        self.again.setVisible(bool(retry))

    def wait(self):
        self.over = "waiting"
        self.state.setText("Trying again soon")
        look.rename(self.state, "dimsmall")
        self.again.hide()


class LinkBoxes(QWidget):
    """One box for each link. There is always an empty one at the end, and several
    links that are pasted at once are spread over the boxes."""
    START = 2

    def __init__(self):
        super().__init__()
        self.layout_ = QVBoxLayout(self)
        self.layout_.setContentsMargins(0, 0, 0, 4)
        self.layout_.setSpacing(10)
        self.boxes = []
        self.filling = False
        self.fill([])

    def add(self, text=""):
        box = QLineEdit(text)
        box.setObjectName("link")
        box.setPlaceholderText(f"Link {len(self.boxes) + 1}")
        box.setFixedHeight(52)
        box.setClearButtonEnabled(True)
        box.textChanged.connect(lambda _, b=box: self.changed(b))
        box.returnPressed.connect(lambda b=box: self.boxes[
            min(self.boxes.index(b) + 1, len(self.boxes) - 1)].setFocus())
        self.boxes.append(box)
        self.layout_.addWidget(box)

    def fill(self, texts, bad=False):
        self.filling = True
        for number in range(max(self.START, len(texts) + 1)):
            if number == len(self.boxes):
                self.add()
            text = texts[number] if number < len(texts) else ""
            self.boxes[number].setText(text)
            self.boxes[number].setCursorPosition(0)
            self.mark(self.boxes[number], bad and bool(text))

        for box in self.boxes[max(self.START, len(texts) + 1):]:
            self.layout_.removeWidget(box)
            box.hide()
            box.deleteLater()
        del self.boxes[max(self.START, len(texts) + 1):]
        self.filling = False

    @staticmethod
    def mark(box, bad):
        look.rename(box, "linkbad" if bad else "link")

    def changed(self, box):
        if self.filling:
            return
        self.mark(box, False)
        parts = core.split_text(box.text())

        if len(parts) > 1:
            place = self.boxes.index(box)
            texts = [b.text().strip() for b in self.boxes]
            texts[place:place + 1] = parts
            last = place + len(parts)
            self.fill([text for text in texts if text])
            self.boxes[min(last, len(self.boxes) - 1)].setFocus()
        elif self.boxes[-1].text().strip():
            self.add()

    def text(self):
        """All boxes as text. A link may be typed without https:// too."""
        texts = [box.text().strip() for box in self.boxes if box.text().strip()]
        return "\n".join(
            f"https://{text}" if text.lower().startswith(
                ("youtu.be/", "youtube.com/", "www.youtube.com/", "music.youtube.com/",
                 "m.youtube.com/")
            ) else text for text in texts
        )

    def not_links(self):
        return [text for text in self.text().split("\n") if text and "://" not in text]


class DownloadPage(Page):
    def __init__(self, window):
        super().__init__(window, "Download",
                         "Paste links of songs, albums, artists or playlists from YouTube Music, "
                         "or video links from YouTube. No link? Use Search.")
        self.links = LinkBoxes()
        self.start = button("Download", self.download, "main")
        self.pick = button("Pick songs", self.pick_songs)
        self.pick.setToolTip("Choose which albums or songs of an artist to download")
        self.pause = button("Pause", window.pause)
        self.kind = QComboBox()
        self.kind.addItems(["Music (MP3)", "Video (MP4)"])
        self.kind.currentIndexChanged.connect(lambda _: self.show_quality())
        self.quality = label("", "dimsmall")
        self.message = label("", "dim", True)
        line = row(self.start, self.pick, self.pause, stretch=False)
        line.addWidget(self.message, 1)
        self.box.addLayout(line)

        self.notice = look.Panel("notice")
        inside = QHBoxLayout(self.notice)
        self.notice_text = label("", "", True)
        inside.addWidget(self.notice_text, 1)
        inside.addWidget(button("Resume", self.resume, "main"))
        inside.addWidget(button("Take off the list", self.forget))
        self.box.addWidget(self.notice)

        holder = QWidget()
        self.rows_box = QVBoxLayout(holder)
        self.rows_box.setContentsMargins(0, 0, 6, 0)
        self.rows_box.setSpacing(8)
        self.rows_box.addWidget(self.links)
        self.over_rows = QWidget()
        line = QHBoxLayout(self.over_rows)
        line.setContentsMargins(0, 0, 0, 0)
        line.addWidget(label("Downloads", "name"))
        line.addStretch()
        self.retry_all = button("Retry all failed", self.retry_failed)
        self.clear = button("Clear finished", self.clear_rows)
        self.clear.setToolTip("Only empties this list. Your songs and videos are kept.")
        line.addWidget(self.retry_all)
        line.addWidget(self.clear)
        self.over_rows.hide()
        self.rows_box.addWidget(self.over_rows)
        self.empty = label("Your downloads show up here.", "dim")
        self.rows_box.addWidget(self.empty)
        self.rows_box.addStretch()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(holder)
        self.box.addWidget(scroll, 3)

        self.toggle = button("Show details", self.toggle_log)
        line = row(self.toggle, stretch=False)
        line.addSpacing(14)
        for widget in (label("Save as", "name"), self.kind):
            line.addWidget(widget)
        line.addWidget(self.quality, 1)
        self.quality.setMinimumWidth(10)
        self.box.addLayout(line)
        self.log = window.new_log()
        self.log.hide()
        self.box.addWidget(self.log, 2)
        self.rows = {}
        self.shown = []

        self.bridge.release_started.connect(self.add_release)
        self.bridge.release_finished.connect(
            lambda n, done, total, stopped, info: n in self.rows
            and (self.rows[n].finish(done, total, stopped, info), self.show_list_buttons())
        )
        self.bridge.bar.connect(
            lambda n, part, done, total, unit: n in self.rows
            and self.rows[n].show_part(part, done, total, unit)
        )
        self.bridge.step.connect(
            lambda n, part, text: n in self.rows and self.rows[n].show_step(part, text)
        )
        self.bridge.problem.connect(self.add_problem)
        self.refresh()

    def toggle_log(self):
        self.log.setVisible(self.log.isHidden())
        self.toggle.setText("Show details" if self.log.isHidden() else "Hide details")

    def add_row(self, widget):
        self.rows_box.insertWidget(2, widget)      # below the links and the buttons
        self.shown.append(widget)
        widget.again.clicked.connect(lambda: self.retry([widget]))

        if len(self.shown) > 150:      # an old one makes room
            self.take_away(self.shown[0])
        self.show_list_buttons()

    def take_away(self, widget):
        self.shown.remove(widget)
        self.rows = {n: w for n, w in self.rows.items() if w is not widget}
        widget.hide()
        widget.deleteLater()

    def add_release(self, number, artist, title, unit, item):
        for widget in list(self.shown):     # paused or failed before, goes on now
            if (widget.over in ("paused", "waiting") and widget.key == (artist, title)
                    or widget.over == "waiting" and widget.retry == item):
                self.take_away(widget)

        self.rows[number] = ReleaseRow(title, artist, unit)
        self.add_row(self.rows[number])

    def add_problem(self, title, reason, retry):
        for widget in self.shown:           # Retry did not help
            if retry and widget.over == "waiting" and widget.retry == retry:
                widget.show_failed(widget.failed_text, [("", reason)], retry)
                self.show_list_buttons()
                return

        widget = ReleaseRow(title, "")
        widget.artist.hide()
        widget.bar.hide()
        widget.show_failed("Problem", [("", reason)], retry)
        self.add_row(widget)

    def retry(self, widgets):
        items = []

        for widget in widgets:
            if widget.over == "failed" and widget.retry:
                widget.wait()
                if widget.retry not in items:
                    items.append(widget.retry)

        self.bridge.download_items(items)
        self.window_.refresh_state()

    def retry_failed(self):
        self.retry(list(self.shown))

    def clear_rows(self):
        """The finished ones first. What failed stays until it is pressed again,
        so that Retry is not lost by accident."""
        over = [w for w in self.shown if w.over in ("done", "paused")]
        for widget in over or [w for w in self.shown if w.over == "failed"]:
            self.take_away(widget)
        self.show_list_buttons()

    def show_list_buttons(self):
        over = any(w.over in ("done", "paused") for w in self.shown)
        failed = [w for w in self.shown if w.over == "failed"]
        self.empty.setVisible(not self.shown)
        self.over_rows.setVisible(bool(self.shown))
        self.clear.setEnabled(over or bool(failed))
        self.clear.setText("Clear failed" if failed and not over else "Clear finished")
        self.retry_all.setVisible(sum(bool(w.retry) for w in failed) > 1)

    def show_quality(self):
        settings = self.window_.settings
        videos = self.kind.currentIndex() == 1
        self.pick.setEnabled(not videos)

        if videos:
            text = QualityPage.height_name(settings["video_height"])
            if settings["video_fps"] < 60:
                text += f", up to {settings['video_fps']} fps"
            if settings["video_codec"]:
                text += f", {video.CODECS[settings['video_codec']][0]}"
        else:
            text = QualityPage.bitrate_name(settings["bitrate"]) + (
                ", with cover art" if settings["covers"] else ", without cover art"
            )
        self.quality.setText(text + ". Change it in Quality.")

    def pick_songs(self):
        links, _ = core.find_links(self.links.text())

        if len(links) != 1 or engine.get_video_id(links[0]):
            self.message.setText("Paste one artist or album link to pick songs from.")
        elif self.window_.pick(links):
            self.links.fill([])
            self.message.setText("")

    def download(self):
        videos = self.kind.currentIndex() == 1
        links, bad = core.find_links(self.links.text(), videos)
        bad += self.links.not_links()

        if not links and len(bad) == 1 and "://" not in bad[0] and not videos:
            self.links.fill([])
            self.window_.pages[self.window_.SEARCH].look_for(bad[0])      # words, not a link
            return

        if not links:
            self.message.setText(
                "Paste a link first." if not bad
                else "That is not a link to one YouTube video." if videos
                else "That is not a YouTube Music artist, album, song or playlist link."
            )
            self.links.fill(bad, True)
            return

        if videos:
            count = self.bridge.download_items([
                {"kind": "video", "title": link, "id": engine.get_video_id(link),
                 "height": self.window_.settings["video_height"],
                 "fps": self.window_.settings["video_fps"],
                 "codec": self.window_.settings["video_codec"]} for link in links
            ])
        else:
            count = self.bridge.download(links)
        self.links.fill(bad, True)
        text = f"Added {count} link{'' if count == 1 else 's'}."

        if count < len(links):
            text += f" {len(links) - count} already in the list."
        if bad:
            text += " The links with a red edge can't be used."
        self.message.setText(text)
        self.window_.refresh_state()

    def resume(self):
        self.bridge.download(self.bridge.left_over())
        self.bridge.download_items(self.bridge.items_left())
        self.window_.refresh_state()

    def forget(self):
        links = self.bridge.left_over()
        items = self.bridge.items_left()
        names = links + [item["title"] for item in items]
        if QMessageBox.question(
            self, APP_NAME, "Take these off the list? What you already have is kept.\n\n"
            + "\n".join(names[:10]) + ("\n..." if len(names) > 10 else ""),
        ) == QMessageBox.StandardButton.Yes:
            engine.remove_unfinished_links(links)
            self.bridge.change_items(remove=items)
            self.refresh()

    def refresh(self):
        items = self.bridge.items_left()
        left = len(self.bridge.left_over()) + len(items)
        self.show_quality()

        for widget in self.shown:       # taken off the list, or nothing came of it
            if (widget.over == "waiting" and widget.retry not in items
                    and widget.retry not in self.bridge.items):
                widget.show_failed(widget.failed_text, retry=widget.retry)
        self.show_list_buttons()
        stopping = self.bridge.stop.is_set() and self.bridge.kind == "download"
        self.notice.setVisible(bool(left) and not stopping)
        self.notice_text.setText(
            f"{left} download{' is' if left == 1 else 's are'} not finished yet. "
            "What you already have is not downloaded again."
        )
        self.pause.setEnabled(self.bridge.kind == "download" and not stopping)


class SearchPage(Page):
    """Finds music on YouTube Music, so that no link has to be copied."""

    def __init__(self, window):
        super().__init__(window, "Search", "Type an artist, album, song or playlist, and press Download "
                                           "next to the one you want.")
        self.finder = search.Finder()
        self.finder.found.connect(self.show_results)
        self.finder.picture.connect(self.show_picture)
        self.words = QLineEdit()
        self.words.setObjectName("link")
        self.words.setPlaceholderText("Search YouTube Music")
        self.words.setFixedHeight(46)
        self.words.setClearButtonEnabled(True)
        self.words.returnPressed.connect(self.start)
        self.what = Choice()
        for name in search.KINDS:
            self.what.addItem(name)
        self.what.currentIndexChanged.connect(lambda _: self.words.text().strip() and self.start())
        line = row(stretch=False)
        line.addWidget(self.words, 1)
        line.addWidget(self.what)
        line.addWidget(button("Search", self.start, "main"))
        self.box.addLayout(line)
        self.message = label("", "dim", True)
        self.box.addWidget(self.message)
        self.message.hide()
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.box.addWidget(self.scroll, 1)
        self.pictures = {}
        self.fill([])

    def look_for(self, words):
        """Also used by the Download page, when it gets words instead of a link."""
        self.window_.open_page(self.window_.SEARCH)
        self.words.setText(words)
        self.start()

    def start(self):
        words = self.words.text().strip()
        links, _ = core.find_links(words)
        if links:                         # a link was pasted here
            self.words.clear()
            self.download(links[0], None)
            self.say("That is a link, so it was added to your downloads.")
        elif words:
            self.say("Searching...")
            self.finder.start(words, self.what.currentText())

    def say(self, text):
        self.message.setText(text)
        self.message.setVisible(bool(text))

    def show_results(self, groups, problem):
        self.fill(groups)
        self.say(problem or ("" if groups else "Nothing was found. Try other words."))

    def fill(self, groups):
        holder = QWidget()
        inside = QVBoxLayout(holder)
        inside.setContentsMargins(0, 0, 6, 0)
        inside.setSpacing(8)
        self.pictures = {}
        for title, results in groups:
            inside.addWidget(label(title, "name"))
            for result in results:
                inside.addWidget(self.card(result))
        inside.addStretch()
        self.scroll.setWidget(holder)     # the old results are deleted with their widget

    def card(self, result):
        card = look.Panel()
        inside = QHBoxLayout(card)
        inside.setContentsMargins(10, 8, 14, 8)
        inside.setSpacing(12)
        picture = QLabel()
        picture.setFixedSize(48, 48)
        inside.addWidget(picture)
        if result["picture"]:
            self.pictures.setdefault(result["picture"], []).append((picture, result["kind"] == "artist"))
        words = QVBoxLayout()
        words.setSpacing(1)
        words.addWidget(label(result["title"], "name", True))
        if result["about"]:
            words.addWidget(label(result["about"], "dimsmall", True))
        inside.addLayout(words, 1)
        if result["kind"] in ("artist", "album"):
            inside.addWidget(button("Pick songs", lambda: self.window_.pick([result["link"]])))
        name = "Download all" if result["kind"] == "artist" else "Download"
        go = button(name, lambda: self.get(result, go))
        inside.addWidget(go)
        return card

    def get(self, result, go):
        if result["kind"] == "artist" and QMessageBox.question(
            self, APP_NAME, f"Download every album, single and EP by {result['title']}?\n\nTo choose only "
            "some of them, use Pick songs.",
        ) != QMessageBox.StandardButton.Yes:
            return
        self.download(result["link"], go)

    def download(self, link, go):
        self.bridge.download([link])
        if go:
            go.setText("Added")
            go.setEnabled(False)
        self.window_.refresh_state()

    def show_picture(self, link, image):
        for picture, person in self.pictures.get(link, ()):
            picture.setPixmap(look.small_picture(image, 48, 24 if person else 7,
                                                 self.devicePixelRatioF()))

    def refresh(self):
        self.words.setFocus()


class ArtistsPage(Page):
    def __init__(self, window):
        super().__init__(window, "Artists")
        body = QHBoxLayout()
        body.setSpacing(16)
        self.box.addLayout(body, 1)
        left = QVBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search")
        self.search.textChanged.connect(self.filter)
        self.list = QListWidget()
        self.list.setIconSize(QSize(40, 40))
        self.list.currentItemChanged.connect(lambda *_: self.show_artist())
        left.addWidget(self.search)
        left.addWidget(self.list, 1)
        body.addLayout(left, 2)

        right = QVBoxLayout()
        right.setSpacing(10)
        body.addLayout(right, 5)
        self.photo = QLabel()
        self.photo.setFixedSize(84, 84)
        self.name = label("", "title", True)
        self.count = label("", "dim")
        names = QVBoxLayout()
        names.addWidget(self.name)
        names.addWidget(self.count)
        head = QHBoxLayout()
        head.addWidget(self.photo)
        head.addLayout(names, 1)
        right.addLayout(head)
        self.update_ = button("Look for new songs", self.update_artist)
        self.pick = button("Pick songs", lambda: self.window_.pick([self.current().name]))
        self.pick.setToolTip("Choose which albums or songs to download")
        self.folder = button("Open folder", self.open_folder)
        self.remove = button("Delete artist", self.delete_artist, "danger")
        right.addLayout(row(self.update_, self.pick, self.folder, self.remove))
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setIconSize(QSize(34, 34))
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.itemSelectionChanged.connect(self.show_buttons)
        right.addWidget(self.tree, 1)
        self.delete = button("Delete", self.delete_selected, "danger")
        self.again = button("Download again", self.download_again)
        self.rename = button("Change title", self.rename_song)
        self.tags = button("Refresh artist tags", self.refresh_tags)
        self.actions = (self.delete, self.again, self.rename, self.tags)
        right.addLayout(row(*self.actions))
        self.show_artist()

    def current(self):
        item = self.list.currentItem()
        return item.data(ROLE) if item else None

    def refresh(self):
        chosen = self.current()
        self.list.blockSignals(True)
        self.list.clear()

        for folder in artist_folders():
            photo = engine.find_photo(folder, "artist")
            item = QListWidgetItem(QIcon(str(photo)) if photo else QIcon(), folder.name)
            item.setData(ROLE, folder)
            item.setSizeHint(QSize(100, 48))
            self.list.addItem(item)
            if folder == chosen:
                self.list.setCurrentItem(item)

        if not self.current() and self.list.count():
            self.list.setCurrentRow(0)

        self.list.blockSignals(False)
        self.filter()
        self.show_artist()

    def filter(self):
        text = self.search.text().strip().lower()
        for i in range(self.list.count()):
            self.list.item(i).setHidden(text not in self.list.item(i).text().lower())

    def show_artist(self):
        folder = self.current()
        self.tree.clear()

        for widget in (self.update_, self.pick, self.folder, self.remove):
            widget.setEnabled(bool(folder))

        if not folder:
            self.name.setText("No artists yet")
            self.count.setText("Artists show up here after your first download.")
            self.photo.clear()
            self.show_buttons()
            return

        photo = engine.find_photo(folder, "artist")
        picture = QPixmap(str(photo)) if photo else QPixmap()
        self.photo.setPixmap(picture.scaled(
            84, 84, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        ) if not picture.isNull() else QPixmap())
        self.photo.setVisible(not picture.isNull())
        releases = songs = 0

        for category in CATEGORIES:
            place = folder / category
            if not place.is_dir():
                continue

            top = QTreeWidgetItem([category])
            top.setFlags(Qt.ItemFlag.ItemIsEnabled)

            if category == "Other":
                files = songs_in(place)
                self.add_songs(top, files, category, place)
                songs += len(files)
            else:
                for release in sorted((p for p in place.iterdir() if p.is_dir()),
                                      key=lambda p: p.name.lower()):
                    files = songs_in(release)
                    word = "song" if len(files) == 1 else "songs"
                    item = QTreeWidgetItem([f"{release.name}   ({len(files)} {word})"])
                    item.setData(0, ROLE, ("release", category, release, None))
                    for ending in ("", " (Single)", " (EP)"):
                        cover = engine.ARTWORK_FOLDER / folder.name / f"{release.name}{ending}.jpg"
                        if cover.is_file():
                            item.setIcon(0, QIcon(str(cover)))
                            break
                    self.add_songs(item, files, category, release)
                    top.addChild(item)
                    songs += len(files)
                    releases += 1

            if top.childCount():
                self.tree.addTopLevelItem(top)
                top.setExpanded(True)

        self.name.setText(folder.name)
        self.count.setText(
            f"{releases} release{'' if releases == 1 else 's'}, "
            f"{songs} song{'' if songs == 1 else 's'}"
        )
        self.show_buttons()

    @staticmethod
    def add_songs(parent, files, category, folder):
        for file in files:
            item = QTreeWidgetItem([file.stem])
            item.setData(0, ROLE, ("song", category, folder, file))
            parent.addChild(item)

    def selected(self):
        """The selected releases, and the songs that are not inside one of them."""
        picked = [i.data(0, ROLE) for i in self.tree.selectedItems()]
        releases = [p for p in picked if p and p[0] == "release"]
        inside = {p[2] for p in releases}
        return releases, [p for p in picked if p and p[0] == "song" and p[2] not in inside]

    def show_buttons(self):
        releases, songs = self.selected()
        self.delete.setEnabled(bool(releases or songs))
        self.again.setEnabled(
            bool(releases or songs) and all(p[1] != "Other" for p in songs)
        )
        self.rename.setEnabled(len(songs) == 1 and not releases)
        self.tags.setEnabled(len(releases) == 1 and not songs)

    def each_folder(self, songs):
        groups = {}
        for _, category, folder, file in songs:
            groups.setdefault((category, folder), []).append(file)
        return groups.items()

    def update_artist(self):
        self.window_.look_for_new([self.current().name])

    def open_folder(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.current())))

    def delete_artist(self):
        folder = self.current()
        self.window_.run_tool(f"Delete {folder.name}", lambda: engine.delete_artist(folder))

    def delete_selected(self):
        artist = self.current()
        releases, songs = self.selected()

        def run():
            for category in CATEGORIES:
                folders = [p[2] for p in releases if p[1] == category]
                if folders:
                    engine.delete_releases(folders, artist, category, artist / category)
            for (category, folder), files in self.each_folder(songs):
                engine.delete_tracks(files, category, folder)

        self.window_.run_tool("Delete", run)

    def download_again(self):
        artist = self.current()
        releases, songs = self.selected()

        def run(yt):
            for _, category, folder, _ in releases:
                engine.redownload_release(folder, artist, category, yt)
            for (category, folder), files in self.each_folder(songs):
                engine.redownload_tracks(files, category, artist.name, folder, yt)

        self.window_.run_tool("Download again", run, True, kind="download")

    def rename_song(self):
        _, category, folder, file = self.selected()[1][0]
        now = engine.first_text(engine.open_tags(file), "TIT2") or file.stem
        title, ok = QInputDialog.getText(self, "Change title", "New title:", text=now)

        if ok and title.strip():
            self.window_.run_tool(
                "Change title", lambda: engine.rename_tracks([file], category, folder),
                script=[("New title for", title.strip())],
            )

    def refresh_tags(self):
        artist = self.current()
        _, category, folder, _ = self.selected()[0][0]
        self.window_.run_tool(
            "Refresh artist tags",
            lambda yt: engine.refresh_release_artists(folder, artist, category, yt), True,
        )


class UpdatePage(Page):
    def __init__(self, window):
        super().__init__(
            window, "Update",
            "Looks at each artist's page and downloads the albums, singles and EPs you "
            "don't have yet. If you picked an artist's songs yourself, it only gets what "
            "they brought out after that.",
        )
        self.list = QListWidget()
        self.list.itemChanged.connect(lambda _: self.count())
        self.box.addWidget(self.list, 1)
        self.go = button("Look for new songs", self.start, "main")
        self.pick = button("Pick songs", lambda: window.pick(self.chosen()))
        self.pick.setToolTip("Choose which albums or songs of these artists to download")
        self.box.addLayout(row(
            self.go, self.pick, button("Select all", lambda: self.select(Qt.CheckState.Checked)),
            button("Select none", lambda: self.select(Qt.CheckState.Unchecked)),
        ))
        self.partial = set()       # only some of their music, never picked in the app
        self.picked = set()        # picked in the app, so only new releases

    def refresh(self):
        chosen = set(self.chosen())
        whole = picks.whole_artists()
        seen = {name.casefold() for name in picks.read_seen()}
        self.partial = set()
        self.picked = set()
        self.list.blockSignals(True)
        self.list.clear()

        for folder in artist_folders():
            text = folder.name
            if folder.name.casefold() in whole:
                pass
            elif folder.name.casefold() in seen:
                self.picked.add(folder.name)
                text += "   (only new releases)"
            else:
                self.partial.add(folder.name)
                text += "   (you only took some of their music)"
            item = QListWidgetItem("  " + text)
            item.setData(ROLE, folder.name)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(
                Qt.CheckState.Checked if folder.name in chosen else Qt.CheckState.Unchecked
            )
            self.list.addItem(item)

        self.list.blockSignals(False)
        self.count()

    def chosen(self):
        items = (self.list.item(i) for i in range(self.list.count()))
        return [i.data(ROLE) for i in items if i.checkState() == Qt.CheckState.Checked]

    def count(self):
        number = len(self.chosen())
        self.go.setEnabled(bool(number))
        self.pick.setEnabled(bool(number))
        self.go.setText(f"Look for new songs ({number})" if number else "Look for new songs")

    def select(self, state):
        for i in range(self.list.count()):
            self.list.item(i).setCheckState(state)

    def start(self):
        self.window_.look_for_new(self.chosen())


class TagsPage(Page):
    COLUMNS = ("Title", "Album artist", "Artist", "Album", "Genre", "Year", "Track number")
    HEADS = COLUMNS[:-1] + ("Track",)

    def __init__(self, window):
        super().__init__(
            window, "Edit tags",
            "Select one or more songs, pick a tag and type the new value.",
        )
        self.artist = QComboBox()
        self.artist.setMinimumWidth(260)
        self.artist.currentIndexChanged.connect(lambda _: self.show_songs())
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search in these songs")
        self.search.textChanged.connect(self.filter)
        line = row(self.artist, stretch=False)
        line.addWidget(self.search, 1)
        self.box.addLayout(line)
        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.HEADS)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table.horizontalHeader().setStretchLastSection(True)
        for column, width in enumerate((185, 115, 120, 125, 85, 45)):
            self.table.setColumnWidth(column, width)
        self.table.itemSelectionChanged.connect(self.suggest)
        self.box.addWidget(self.table, 1)
        self.tag = QComboBox()
        self.tag.addItems([name for name in self.COLUMNS if name != "Title"])
        self.tag.currentIndexChanged.connect(lambda _: self.suggest())
        self.value = QComboBox()
        self.value.setEditable(True)
        self.value.lineEdit().setPlaceholderText("New value")
        self.go = button("Change", self.change, "main")
        line = row(self.tag, stretch=False)
        line.addWidget(self.value, 1)
        line.addWidget(self.go)
        self.box.addLayout(line)
        self.message = label("", "dim")
        self.box.addWidget(self.message)

    def refresh(self):
        now = self.artist.currentText()
        self.artist.blockSignals(True)
        self.artist.clear()
        for folder in artist_folders():
            self.artist.addItem(folder.name, folder)
        self.artist.setCurrentIndex(max(0, self.artist.findText(now)))
        self.artist.blockSignals(False)
        self.show_songs()

    def show_songs(self):
        folder = self.artist.currentData()
        files = songs_in(folder) if folder else []
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        self.table.setRowCount(len(files))

        for line, file in enumerate(files):
            tags = engine.open_tags(file)
            for column, frame in enumerate(("TIT2", "TPE2", "TPE1", "TALB", "TCON", "TDRC", "TRCK")):
                text = engine.first_text(tags, frame)
                item = QTableWidgetItem(text or (file.stem if not column else ""))
                item.setData(ROLE, file)
                item.setToolTip(str(file))
                self.table.setItem(line, column, item)

        QApplication.restoreOverrideCursor()
        self.filter()
        self.suggest()

    def filter(self):
        text = self.search.text().strip().lower()
        for line in range(self.table.rowCount()):
            self.table.setRowHidden(line, not any(
                text in self.table.item(line, c).text().lower() for c in range(len(self.COLUMNS))
            ))

    def files(self):
        lines = sorted({i.row() for i in self.table.selectedIndexes()})
        return [self.table.item(n, 0).data(ROLE) for n in lines if not self.table.isRowHidden(n)]

    def suggest(self):
        lines = {i.row() for i in self.table.selectedIndexes()}
        column = self.tag.currentIndex() + 1
        values = [self.table.item(n, column).text() for n in sorted(lines)]
        if column == 1 and self.artist.currentText():
            values.insert(0, self.artist.currentText())
        self.value.clear()
        self.value.addItems(list(dict.fromkeys(v for v in values if v))[:12])
        count = len(self.files())
        self.go.setEnabled(bool(count))
        self.message.setText(
            f"{count} song{'' if count == 1 else 's'} selected" if count else "No songs selected"
        )

    def change(self):
        files = self.files()
        value = self.value.currentText().strip()
        name = self.tag.currentText()
        name, frame = next(v for v in engine.TAG_MENU.values() if v[0] == name)

        if not value:
            problem = "Type the new value first."
        elif name == "Year" and not (value.isdigit() and len(value) == 4):
            problem = "A year is 4 numbers, like 2024."
        elif name == "Track number" and not (value.isdigit() and len(value) < 4):
            problem = "A track number is a plain number, like 3."
        elif name == "Track number" and len(files) > 1:
            problem = "Every song needs its own number, so select one song."
        else:
            self.window_.run_tool(
                f"Change {name.lower()}", lambda: engine.change_tag(name, frame, files, value)
            )
            return

        self.message.setText(problem)


class ToolsPage(Page):
    def __init__(self, window):
        super().__init__(window, "Tools", "Each one shows what it found and asks before it "
                                          "changes your music.")
        holder = QWidget()                # scrolls when the window is small
        inside_all = QVBoxLayout(holder)
        inside_all.setContentsMargins(0, 0, 6, 0)
        inside_all.setSpacing(12)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(holder)
        self.box.addWidget(scroll, 1)
        grid = QGridLayout()
        grid.setSpacing(10)
        inside_all.addLayout(grid)
        tools = (
            ("Add my own music", "Brings in MP3s from another folder, tags them and sorts them "
             "like the rest.", None, False),
            ("Fix songs", "Finishes half-done downloads and repairs names, track numbers "
             "and album artists.", window.fix, True),
            ("Fix video sound", "Finds songs that have the sound of their music video, and "
             "replaces it with the real song.", window.bridge.fix_video_sound, True),
            ("Add genres", "Finds songs without a genre and looks it up at Apple Music and "
             "MusicBrainz. Can also redo the genres you have.", window.bridge.add_genres, False),
            ("Artist photos", "Gets each artist's photo from their own YouTube Music page.",
             engine.get_artist_photos, True),
            ("Shrink covers", f"Makes covers bigger than {engine.ARTWORK_MAX_SIZE} x "
             f"{engine.ARTWORK_MAX_SIZE} smaller to save space.", engine.shrink_covers, False),
            ("Sort Various Artists", "Moves songs from Various Artists to the artists who "
             "made them.", engine.sort_various_artists, True),
            ("Guest artists", "Stops music apps from showing 'LISA, Megan Thee Stallion' as "
             "one artist.", engine.fix_artist_entries, False),
            ("Clean up", "Finds leftover files, empty folders and .nfo files.",
             window.clean, False),
        )

        for index, (title, about, function, needs_yt) in enumerate(tools):
            card = look.Panel()
            inside = QHBoxLayout(card)
            inside.setContentsMargins(14, 12, 14, 12)
            words = QVBoxLayout()
            words.addWidget(label(title, "name"))
            words.addWidget(label(about, "dimsmall", True))
            inside.addLayout(words, 1)
            inside.addWidget(button("Start", (lambda t=title, f=function, y=needs_yt:
                                              window.run_tool(t, f, y)) if function else window.bring_music))
            grid.addWidget(card, index // 2, index % 2)

        inside_all.addWidget(label("What happened", "name"))
        log = window.new_log()
        log.setMinimumHeight(100)
        inside_all.addWidget(log, 1)


class Choice(QComboBox):
    def wheelEvent(self, event):
        event.ignore()            # scrolls the page, and never changes a setting


class QualityPage(Page):
    BITRATES = (0, 320, 256, 192, 160, 128, 96)

    def __init__(self, window):
        super().__init__(window, "Quality", "For everything you download from now on. Music and "
                                            "videos you already have stay as they are.")
        holder = QWidget()
        inside = QVBoxLayout(holder)
        inside.setContentsMargins(0, 6, 6, 0)
        inside.setSpacing(12)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(holder)
        self.box.addWidget(scroll, 1)
        self.box = inside
        self.bitrate = self.choice("bitrate", self.BITRATES, self.bitrate_name)
        self.covers = QCheckBox("Add cover art to new songs")
        self.covers.setChecked(bool(window.settings["covers"]))
        self.covers.toggled.connect(lambda on: self.keep("covers", on))
        self.height_ = self.choice("video_height", video.HEIGHTS, self.height_name)
        self.card(
            "Music (MP3)", "Bitrate", self.bitrate,
            "A lower bitrate makes smaller files, but you hear less detail. A 4-minute song is "
            "about 8 MB at 256 kbps, 4 MB at 128 kbps and 3 MB at 96 kbps. YouTube's own sound "
            "is usually under 160 kbps, so 320 makes the file bigger but not better.",
            self.covers,
            "Without cover art, songs are a bit smaller, and no pictures are saved in the Art "
            "covers folder.",
        )
        self.fps = self.choice("video_fps", (60, 30, 24), self.fps_name)
        self.codec = self.choice("video_codec", ("", *video.CODECS), self.codec_name)
        self.card(
            "Video (MP4)", "Resolution", self.height_,
            "If a video doesn't have this resolution, you get the closest one below it. Above "
            "1080p, videos are much bigger, and some players can't play them.",
            ("Frame rate", self.fps), ("Encoding", self.codec),
            "H.264 plays on everything. H.265, VP9 and AV1 usually make smaller files, but older devices "
            "can't play them. If YouTube doesn't have the frame rate or encoding you chose, the "
            "app converts the video. That can take longer than the video itself.",
        )
        self.box.addWidget(label(
            "To change songs you already have, select them on the Artists page and press "
            "Download again.", "dim", True,
        ))
        self.box.addStretch()

    @staticmethod
    def bitrate_name(value):
        return f"{value} kbps" if value else "Best quality (about 245 kbps)"

    @staticmethod
    def height_name(value):
        return f"Up to {value}p" + (" (4K)" if value == 2160 else "") if value else "Best available"

    @staticmethod
    def fps_name(value):
        return "Same as the video (up to 60 fps)" if value == 60 else f"Up to {value} fps"

    @staticmethod
    def codec_name(value):
        return video.CODECS[value][0] if value else "Automatic (never converts for this)"

    def keep(self, key, value):
        self.window_.settings[key] = value
        self.window_.keep_settings()

    def choice(self, key, values, name):
        box = Choice()
        box.setFixedWidth(300)
        for value in values:
            box.addItem(name(value), value)
        box.setCurrentIndex(max(0, box.findData(self.window_.settings[key])))
        box.currentIndexChanged.connect(lambda _: self.keep(key, box.currentData()))
        return box

    def card(self, title, name, choice, about, *more):
        card = look.Panel()
        inside = QVBoxLayout(card)
        inside.setContentsMargins(18, 14, 18, 16)
        inside.setSpacing(10)
        heading = label(title, "name")
        heading.setStyleSheet("font-size: 16px;")
        inside.addWidget(heading)
        def add(name, choice):
            words = label(name)
            words.setFixedWidth(90)
            inside.addLayout(row(words, choice))

        add(name, choice)
        inside.addWidget(label(about, "dimsmall", True))
        for part in more:
            if isinstance(part, tuple):
                add(*part)
                continue
            if isinstance(part, str):
                part = label(part, "dimsmall", True)
            else:
                inside.addSpacing(6)
            inside.addWidget(part)
        self.box.addWidget(card)


class ThemesPage(Page):
    GROUPS = (("Basic", ("system", "dark", "light")), ("Colors", look.COLORS),
              ("Anime scenes", tuple(look.PICTURES)), ("Your own", ("own_color", "own_picture")))
    TILE = 172

    def __init__(self, window):
        super().__init__(window, "Themes", "Pick how the app looks. System follows the light or "
                                           "dark mode of Windows.")
        self.glass = QCheckBox("Liquid glass: see-through panels with shiny, rounded edges")
        self.glass.setChecked(bool(window.settings["glass"]))
        self.glass.toggled.connect(lambda on: window.change_look(glass=on))
        self.box.addWidget(self.glass)
        self.slide = QCheckBox("Slide the highlight in the menu")
        self.slide.setChecked(bool(window.settings["animations"]))
        self.slide.toggled.connect(lambda on: window.change_motion(animations=on))
        self.parallax = QCheckBox("Pictures move with the mouse")
        self.parallax.setToolTip("Only the themes with a picture: Anime scenes and My picture")
        self.parallax.setChecked(bool(window.settings["parallax"]))
        self.parallax.toggled.connect(lambda on: window.change_motion(parallax=on))
        line = row(self.slide, stretch=False)
        line.addSpacing(16)
        line.addWidget(self.parallax)
        line.addStretch()
        full = button("Full screen", lambda: window.full_screen())
        full.setToolTip("Or press F11 or Alt+Enter")
        line.addWidget(full)
        self.box.addLayout(line)
        holder = QWidget()
        inside = QVBoxLayout(holder)
        inside.setContentsMargins(0, 0, 6, 0)
        inside.setSpacing(8)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setWidget(holder)
        self.box.addWidget(self.scroll, 1)
        self.choices = QButtonGroup(self)
        self.tiles = {}
        self.grids = []

        for title, keys in self.GROUPS:
            inside.addWidget(label(title, "name"))
            grid = QGridLayout()
            grid.setSpacing(10)
            grid.setAlignment(Qt.AlignmentFlag.AlignLeft)
            for key in keys:
                tile = self.tiles[key] = QToolButton()
                tile.setObjectName("theme")
                tile.setText(look.NAMES[key])
                tile.setIconSize(QSize(152, 90))
                tile.setFixedWidth(self.TILE)
                tile.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
                tile.setCheckable(True)
                tile.clicked.connect(lambda _=False, k=key: self.choose(k))
                self.choices.addButton(tile)
            self.grids.append((grid, keys))
            inside.addLayout(grid)
            inside.addSpacing(8)

        self.fit = Choice()
        self.fit.addItems(["Fill the window, cuts off the edges", "Show the whole picture"])
        self.fit.setCurrentIndex(1 if window.settings["picture_whole"] else 0)
        self.fit.currentIndexChanged.connect(lambda i: window.change_look(picture_whole=i == 1))
        looks = ("dark", "light", "auto")
        self.look = Choice()
        self.look.addItems(["Dark", "Light", "Match the picture"])
        chosen = window.settings["picture_look"]
        self.look.setCurrentIndex(looks.index(chosen) if chosen in looks else 0)
        self.look.currentIndexChanged.connect(lambda i: window.change_look(picture_look=looks[i]))
        inside.addLayout(row(label("My picture:"), self.look, self.fit))
        inside.addWidget(label("My color makes a theme from any color you pick. My picture uses a "
                               "picture from this PC, such as a wallpaper, and picks colors that "
                               "go with it. Click them again to change them.", "dimsmall", True))
        inside.addStretch()
        self.columns = 0
        self.shown = {}
        self.arrange()

    def arrange(self):
        """As many tiles next to each other as fit."""
        columns = max(2, (self.width() - 70 + 10) // (self.TILE + 10))
        if columns != self.columns:
            self.columns = columns
            for grid, keys in self.grids:
                for number, key in enumerate(keys):
                    grid.addWidget(self.tiles[key], number // columns, number % columns)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.arrange()

    def choose(self, key):
        window = self.window_

        if key == "own_color":
            value = QColorDialog.getColor(
                QColor(window.settings["own_color"]), self, "Pick a color",
                QColorDialog.ColorDialogOption.DontUseNativeDialog,
            )
            if value.isValid():
                window.change_look(theme=key, own_color=value.name())
        elif key == "own_picture":
            # The first click uses the picture that is there already
            if look.own_file().is_file() and window.settings["theme"] != key:
                window.change_look(theme=key)
            else:
                file, _ = QFileDialog.getOpenFileName(
                    self, "Pick a picture", str(Path.home() / "Pictures"),
                    "Pictures (*.jpg *.jpeg *.jfif *.png *.webp *.bmp *.gif)",
                )
                if file:
                    try:
                        look.use_picture(file)
                    except Exception as error:
                        QMessageBox.warning(self, APP_NAME, f"That picture can't be used:\n{error}")
                    else:
                        self.shown.pop(key, None)
                        window.change_look(theme=key)
        else:
            window.change_look(theme=key)

        self.refresh()                # a cancelled choice goes back to the old one

    def refresh(self):
        settings = self.window_.settings
        self.tiles.get(settings["theme"], self.tiles["dark"]).setChecked(True)

        for key, tile in self.tiles.items():
            empty = key == "own_picture" and not look.own_file().is_file()
            state = (settings["glass"], settings["own_color"] if key == "own_color" else "",
                     (settings["picture_whole"], settings["picture_look"])
                     if key == "own_picture" else "",
                     look.now["key"] if empty else "")
            if self.shown.get(key) != state:
                self.shown[key] = state
                if empty:
                    tile.setIcon(look.empty_icon())
                else:
                    tile.setIcon(look.preview_icon(key, settings))


class SettingsPage(Page):
    def __init__(self, window):
        super().__init__(window, "Settings")
        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(12)
        grid.setColumnStretch(1, 1)
        self.box.addLayout(grid)
        self.places = {}
        self.choosers = []

        for line_number, (key, name) in enumerate(
            (("music", "Music"), ("art", "Art covers"), ("videos", "Videos"),
             ("cookies", "Cookies"))
        ):
            path = self.places[key] = label("", "", True)
            choose = button("Choose location", lambda k=key: self.choose_place(k))
            self.choosers.append(choose)
            line = row(path, stretch=False)
            line.setStretch(0, 1)
            line.addWidget(button("Open", lambda k=key: self.open_place(k)))
            line.addWidget(choose)
            grid.addWidget(label(name, "name"), line_number, 0)
            grid.addLayout(line, line_number, 1)

        self.cookies = label("", "dimsmall", True)
        grid.addWidget(self.cookies, 4, 1)

        self.tracks = self.number(1, 4, "tracks_at_once")
        self.low = self.number(0, 120, "sleep_min")
        self.high = self.number(0, 300, "sleep_max")
        grid.addWidget(label("Songs at the same time", "name"), 5, 0)
        grid.addLayout(row(self.tracks), 5, 1)
        grid.addWidget(label("Pause before each song", "name"), 6, 0)
        grid.addLayout(row(self.low, label("to"), self.high,
                           label("seconds. Longer pauses mean fewer blocks by YouTube.", "dim")), 6, 1)

        self.auto = QCheckBox("Start with Windows, quietly by the clock")
        self.auto.setEnabled(core.WINDOWS and getattr(sys, "frozen", False))
        self.auto.setChecked(self.starts_with_windows())
        self.auto.toggled.connect(self.set_start)
        grid.addWidget(label("Background", "name"), 7, 0)
        grid.addWidget(self.auto, 7, 1)

        self.tools = {}
        about = {"yt-dlp": "downloads the songs", "FFmpeg": "makes the MP3s and covers",
                 "Deno": "helps yt-dlp with YouTube"}
        for index, name in enumerate(core.Tools.LIST):
            self.tools[name] = label("", "dim", True)
            words = label(name, "name")
            words.setToolTip(about[name])
            grid.addWidget(words, 8 + index, 0)
            grid.addWidget(self.tools[name], 8 + index, 1)

        self.check = button("Check for new versions", self.check_all)
        grid.addLayout(row(self.check, label("These three update by themselves.", "dim")), 11, 1)
        self.own = QCheckBox("Tell me when there is a new version of this app")
        self.own.setChecked(bool(window.settings["update_check"]))
        self.own.toggled.connect(self.set_update)
        self.own_about = label("", "dimsmall", True)
        grid.addWidget(label("Updates", "name"), 12, 0)
        grid.addWidget(self.own, 12, 1)
        grid.addWidget(self.own_about, 13, 1)
        grid.addWidget(label("Help", "name"), 14, 0)
        grid.addLayout(row(button("What's new", lambda: window.show_changes()),
                           button("Guide", lambda: window.show_changes(guide=True)),
                           button("Tutorial", lambda: window.open_page(window.TUTORIAL)),
                           button("About", lambda: AboutDialog(window).open())), 14, 1)
        self.box.addStretch()
        self.history = label("", "dimsmall", True)
        self.box.addWidget(self.history)
        window.tools.changed.connect(self.show_tools)

    def check_all(self):
        self.window_.tools.start(True)
        self.window_.check_app()

    def set_update(self, on):
        self.window_.settings["update_check"] = on
        self.window_.keep_settings()
        if on:
            self.window_.look_for_app()

    def show_update(self):
        updater = self.window_.updater
        self.own.setEnabled(updater.on)
        self.own_about.setText(updater.text or f"This is version {VERSION}.")

    def number(self, low, high, key):
        box = QSpinBox()
        box.setRange(low, high)
        box.setValue(int(self.window_.settings[key]))
        box.setFixedWidth(80)

        def changed(value):
            self.window_.settings[key] = value
            self.window_.keep_settings()

        box.valueChanged.connect(changed)
        return box

    def show_tools(self):
        for name, widget in self.tools.items():
            widget.setText(self.window_.tools.describe(name))
        self.check.setEnabled(not self.window_.tools.busy)
        self.check.setText("Try again now" if self.window_.tools.failed else "Check for new versions")

    def refresh(self):
        for key, path in self.now().items():
            self.places[key].setText(str(path))
        for choose in self.choosers:
            choose.setEnabled(not self.bridge.busy())
        found = [file.name for file in engine.cookie_files()]
        self.cookies.setText(
            "Found: " + ", ".join(found) if found
            else "No cookie files here. Expected: " + ", ".join(engine.COOKIE_NAMES)
        )
        self.cookies.setToolTip(self.bridge.capture(engine.show_cookie_files).strip())
        self.history.setText(
            f"The lists of what you already downloaded stay in {engine.TEST_ROOT}"
        )
        self.show_tools()
        self.show_update()

    @staticmethod
    def now():
        return {"music": engine.DOWNLOAD_ROOT, "art": engine.ARTWORK_FOLDER,
                "videos": video.FOLDER, "cookies": engine.COOKIES_FOLDER}

    def open_place(self, key):
        folder = self.now()[key]
        while not folder.is_dir() and folder.parent != folder:
            folder = folder.parent
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def set_place(self, key, folder):
        """Also called by a job, so it doesn't touch the window."""
        settings = {**self.window_.settings, key: str(folder)}
        core.apply_settings(settings)
        core.save_settings(settings)
        self.window_.settings[key] = str(folder)

    def choose_place(self, key):
        old = self.now()[key]
        titles = {"music": "Where should your music go?", "art": "Where should the covers go?",
                  "videos": "Where should your videos go?",
                  "cookies": "Which folder has your cookie files?"}
        chosen = QFileDialog.getExistingDirectory(self, titles[key], str(old))

        if not chosen or self.bridge.busy():
            return

        try:
            if key == "cookies":
                self.use_cookies(old, Path(chosen))
            else:
                self.use_place(key, old, core.place_in(chosen, key))
        except OSError as error:
            QMessageBox.warning(self, APP_NAME, f"That folder can't be used:\n{error}")

        self.refresh()

    def use_cookies(self, old, new):
        files = [] if old == new else [f for f in engine.cookie_files() if f.parent == old]
        self.set_place("cookies", new)

        if files and not engine.cookie_files() and QMessageBox.question(
            self, APP_NAME, "There are no cookie files in that folder. Copy the ones you use "
            "now to it?\n\n" + "\n".join(f.name for f in files),
        ) == QMessageBox.StandardButton.Yes:
            for file in files:
                shutil.copy2(file, new / file.name)

    def use_place(self, key, old, new):
        others = [path for name, path in self.now().items() if name not in (key, "cookies")]

        if new.resolve() == old.resolve():
            QMessageBox.information(self, APP_NAME, f"That is the folder it uses now:\n{old}")
            return
        if any(core.inside(a, b) or core.inside(b, a) for a, b in [(new, p) for p in (old, *others)]):
            QMessageBox.warning(
                self, APP_NAME, "The music, the covers and the videos each need a folder of their own, not "
                f"inside one another.\n\nChosen: {new}",
            )
            return

        files = core.all_files(old)
        what = {"music": "music", "art": "covers", "videos": "videos"}[key]

        if not files:
            new.mkdir(parents=True, exist_ok=True)
            self.set_place(key, new)
            return

        size = engine.format_size(sum(f.stat().st_size for f in files))
        text = f"Move your {what} ({len(files)} files, {size}) to this folder?\n\n{new}"
        if key == "music":
            text += ("\n\nNew songs go there too. If a music server such as Navidrome reads the "
                     "old folder, change the folder there as well.")
        if QMessageBox.question(self, APP_NAME, text) == QMessageBox.StandardButton.Yes:
            self.window_.run_tool(
                f"Move {what}",
                lambda: core.move_files(old, new, lambda: self.set_place(key, new)),
            )

    @staticmethod
    def starts_with_windows():
        if not core.WINDOWS:
            return False
        return QSettings(RUN_KEY, QSettings.Format.NativeFormat).contains(APP_NAME)

    @staticmethod
    def set_start(on):
        keys = QSettings(RUN_KEY, QSettings.Format.NativeFormat)
        if on:
            keys.setValue(APP_NAME, f'"{Path(sys.executable)}" --quiet')
        else:
            keys.remove(APP_NAME)


# ==========================================
# HELP: THE TUTORIAL AND THE CHANGE LOG
# ==========================================

class TutorialPage(Page):
    def __init__(self, window):
        super().__init__(window, "Tutorial", "Four steps to your first song. You can always open "
                                             "this page again.")
        holder = QWidget()
        self.steps = QVBoxLayout(holder)
        self.steps.setContentsMargins(0, 0, 6, 0)
        self.steps.setSpacing(10)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setWidget(holder)
        self.box.addWidget(self.scroll, 1)

        self.found = label("", "dimsmall", True)
        self.step(
            "1. Get your cookies file",
            "Important: you need a cookies .txt file. YouTube often blocks downloads until it "
            "sees that you are signed in, and this file shows it. You get it with a free "
            "extension from the Chrome Web Store, Get cookies.txt LOCALLY.\n\n"
            "\u2022  Click the button below and add the extension to Chrome.\n"
            "\u2022  Open youtube.com in Chrome and sign in.\n"
            "\u2022  Stay on that page, click the extension and choose Export.",
            button("Get cookies.txt LOCALLY", lambda: self.browse(COOKIES_ADDON), "main"),
            button("Open YouTube", lambda: self.browse("https://www.youtube.com")),
        )
        self.step(
            "2. Put it in the Cookies folder",
            "The app made this folder for you, so you don't have to make one.\n\n"
            "\u2022  Click Open Cookies folder.\n"
            "\u2022  Move the exported file from your Downloads folder into it.\n"
            "\u2022  Rename the file to cookie.txt\n\n"
            "Never share this file. Whoever has it can use your YouTube account.",
            button("Open Cookies folder", self.open_cookies, "main"),
            button("Check again", self.refresh), below=self.found,
        )
        self.step(
            "3. Find a song",
            "Type an artist, album or song on the Search page and press Download next to it. Or "
            "copy a link from YouTube Music, also of a playlist, and paste it on the "
            "Download page. There you choose Music (MP3) or a video next to Save as. "
            "The first time, the app also gets yt-dlp and FFmpeg, which takes a few minutes.",
            button("Go to Search", lambda: window.open_page(window.SEARCH), "main"),
            button("Go to Download", lambda: window.open_page(window.DOWNLOAD)),
        )
        self.step(
            "4. Find your music",
            "Your songs are sorted by artist and album, with tags and genres. Cover art is off at "
            "first, to save space. You can turn it on under Quality. Settings shows the folders and lets you choose others. Closing the window keeps the app "
            "running by the clock. Right-click its icon there and choose Quit to stop it.",
            button("Open music folder", lambda: window.pages[window.SETTINGS].open_place("music")),
            button("Settings", lambda: window.open_page(window.SETTINGS)),
        )
        self.steps.addStretch()

    def step(self, title, text, *buttons, below=None):
        card = look.Panel()
        inside = QVBoxLayout(card)
        inside.setContentsMargins(18, 14, 18, 16)
        inside.setSpacing(9)
        inside.addWidget(label(title, "name"))
        inside.addWidget(label(text, "", True))
        inside.addLayout(row(*buttons))
        if below:
            inside.addWidget(below)
        self.steps.addWidget(card)

    @staticmethod
    def browse(link):
        QDesktopServices.openUrl(QUrl(link))

    def open_cookies(self):
        self.window_.pages[self.window_.SETTINGS].open_place("cookies")

    def refresh(self):
        found = [file.name for file in engine.cookie_files()]
        self.found.setText(
            f"Found: {', '.join(found)}. You are ready." if found
            else f"No cookies file yet in {engine.COOKIES_FOLDER}"
        )


class AboutDialog(QDialog):
    """Who made it, the licenses, and that it is not from YouTube."""

    def __init__(self, window):
        super().__init__(window)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle(f"About {APP_NAME}")
        self.setMinimumWidth(560)
        box = QVBoxLayout(self)
        box.setSpacing(12)
        box.addWidget(label(f"{APP_NAME} {VERSION}", "title"))
        for text in (NOTE, LICENSE,
                     "It is made with yt-dlp, FFmpeg, Deno, ytmusicapi, mutagen, Qt and others. "
                     "Their licenses are in the licenses folder."):
            box.addWidget(label(text, "", True))
        close = button("Close", self.accept, "main")
        close.setDefault(True)
        line = row(button("Licenses", self.licenses),
                   button("Source code", lambda: QDesktopServices.openUrl(
                       QUrl(f"https://github.com/{REPO}"))))
        line.addWidget(close)
        box.addLayout(line)

    @staticmethod
    def licenses():
        folder = app_file("licenses")
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))


def show_points(box, lines):
    """What is new in one version: points, and groups of points under a heading."""
    for line in lines:
        if line.startswith("\u2022"):
            box.addLayout(row_ := QHBoxLayout())
            row_.setSpacing(8)
            row_.addWidget(label("\u2022"), 0, Qt.AlignmentFlag.AlignTop)
            row_.addWidget(label(line[1:].strip(), "", True), 1)
        elif line.strip():
            box.addSpacing(4)
            box.addWidget(label(line.strip(), "part", True))


def news_list():
    """A list that scrolls, and the layout inside it."""
    holder = QWidget()
    inside = QVBoxLayout(holder)
    inside.setContentsMargins(0, 0, 8, 0)
    inside.setSpacing(4)
    text = QScrollArea()
    text.setWidgetResizable(True)
    text.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    text.setWidget(holder)
    return text, inside


class ChangesDialog(QDialog):
    """What is new. Comes back every time the app opens, until the box is ticked.
    first: somebody who is new gets the welcome and the guide, then what is new, then the tutorial.
    guide: the same guide, for somebody who asked for it.
    after: the text of the button, when something comes after it."""

    def __init__(self, window, first=False, guide=False, after=""):
        super().__init__(window)
        self.window_ = window
        title = (WELCOME if first else f"What {APP_NAME} can do" if guide
                 else f"What's new in {VERSION}")
        self.setWindowTitle(APP_NAME if first or guide else f"What's new in {APP_NAME}")
        self.setMinimumWidth(620)
        self.resize(700, 580)
        box = QVBoxLayout(self)
        box.setSpacing(12)
        text, inside = news_list()
        if first:
            inside.addWidget(label(WELCOME_TEXT, "", True))
            inside.addSpacing(12)
        if first or guide:
            for head, parts in GUIDE:
                inside.addWidget(label(head, "head"))
                inside.addSpacing(4)
                for name, words in parts:
                    if name:
                        inside.addWidget(label(name, "name"))
                        inside.addWidget(label(words, "", True))
                        inside.addSpacing(8)
                    else:
                        show_points(inside, ["\u2022" + words])
                inside.addSpacing(14)
        if not guide and not first:
            for version, lines in CHANGES:
                inside.addWidget(label(version, "name"))
                show_points(inside, update.as_lines(lines))
                inside.addSpacing(12)
        inside.addStretch()
        box.addWidget(label(title, "title", True))
        box.addWidget(text, 1)
        self.hide_it = QCheckBox("Don't show this again until the next update")
        self.hide_it.setChecked(window.settings["changes_hidden"] == VERSION)
        self.hide_it.toggled.connect(self.keep)
        self.hide_it.setVisible(not guide and not first)
        line = row(self.hide_it)
        close = button(after or "Close", self.accept, "main")
        close.setDefault(True)
        line.addWidget(close)
        box.addLayout(line)

    def keep(self, on):
        self.window_.settings["changes_hidden"] = VERSION if on else ""
        core.save_settings(self.window_.settings)


class UpdateDialog(QDialog):
    """There is a new version. Nothing is downloaded or changed without a yes."""
    CHOICES = ("The app closes, installs it and opens again by itself. If you install it later, "
               "you are asked again the next time the app opens.")

    def __init__(self, window):
        super().__init__(window)
        self.window_ = window
        self.updater = window.updater
        self.name, _, news = self.updater.offer
        self.setWindowTitle(f"New version of {APP_NAME}")
        self.setMinimumWidth(560)
        self.resize(640, 520)
        box = QVBoxLayout(self)
        box.setSpacing(12)
        box.addWidget(label(f"Version {self.name} is here", "title"))
        box.addWidget(label(
            f"You have {VERSION}. Your music, settings and cookies stay as they are.", "", True))
        box.addWidget(label("What's new", "head"))
        text, inside = news_list()
        for name, words in news:
            if len(news) > 1:
                inside.addWidget(label(f"Version {name}", "name"))
            show_points(inside, (words or "This version doesn't say what changed.").splitlines())
            inside.addSpacing(12)
        inside.addStretch()
        box.addWidget(text, 1)
        self.message = label(self.CHOICES, "dim", True)
        box.addWidget(self.message)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.hide()
        box.addWidget(self.bar)
        self.skip = button("Skip this version", self.skip_it)
        self.later = button("Install later", self.reject)
        self.go = button("Install and restart", self.start, "main")
        line = row(self.skip)
        line.addWidget(self.later)
        line.addWidget(self.go)
        box.addLayout(line)
        self.later.setDefault(True)
        self.loading = False
        self.updater.changed.connect(self.show_state)

    def start(self):
        self.loading = True
        self.skip.setEnabled(False)
        self.go.setEnabled(False)
        self.later.setText("Cancel")
        self.bar.setValue(0)
        self.bar.show()
        self.updater.get()
        self.show_state()

    def show_state(self):
        if not self.loading:
            return
        part = self.updater.part
        if part is not None:
            self.bar.setValue(part)
            self.message.setText(f"Downloading: {part}%. The app closes and opens again by itself.")
        elif self.updater.ready and self.window_.install_update():
            return
        elif self.updater.problem:
            self.loading = False
            self.bar.hide()
            self.message.setText(f"The update did not work: {self.updater.problem}. "
                                 "Nothing was changed.")
            self.skip.setEnabled(True)
            self.go.setEnabled(True)
            self.later.setText("Install later")

    def skip_it(self):
        settings = self.window_.settings
        settings["update_skipped"] = sorted({*settings["update_skipped"], self.name})
        core.save_settings(settings)
        self.updater.offer = None
        self.updater.say(f"You skipped version {self.name}. Check for new versions shows it again.")
        self.accept()

    def reject(self):
        """Later, Cancel, or the cross: asks again when the app opens the next time, or after
        a day when it stays open."""
        self.updater.stop = True
        self.loading = False
        self.window_.ask_after = time.time() + 24 * 3600
        super().reject()


# ==========================================
# THE WINDOW
# ==========================================

class Window(QMainWindow):
    (DOWNLOAD, SEARCH, ARTISTS, UPDATE, TAGS, TOOLS, QUALITY, THEMES, SETTINGS,
     TUTORIAL) = range(10)
    HINT = "Progress is saved. Closing the window keeps it running by the clock."

    def __init__(self, settings, icon):
        super().__init__()
        self.settings = settings
        self.tools = core.Tools()
        self.bridge = core.Bridge(self.tools)
        self.logs = []
        self.dialog = None
        self.picker = None
        self.news = None
        self.offered = None
        self.ask_after = 0             # the pop-up for a new version waits until then
        self.greeted = False
        self.quitting = False
        self.failed = False
        self.setWindowTitle(f"{APP_NAME} {VERSION}")
        self.setWindowIcon(icon)
        self.resize(1080, 740)
        self.setMinimumSize(860, 600)

        self.side = side = look.Panel("side", 20)
        side.setFixedWidth(196)
        menu = QVBoxLayout(side)
        menu.setContentsMargins(10, 20, 10, 14)
        brand = label(APP_NAME, "brand", True)
        brand.setContentsMargins(14, 0, 0, 14)
        menu.addWidget(brand)

        self.stack = QStackedWidget()
        self.pages = [DownloadPage(self), SearchPage(self), ArtistsPage(self), UpdatePage(self),
                      TagsPage(self), ToolsPage(self), QualityPage(self), ThemesPage(self),
                      SettingsPage(self), TutorialPage(self)]
        self.nav = []
        for index, name in enumerate(
            ("Download", "Search", "Artists", "Update", "Edit tags", "Tools", "Quality", "Themes", "Settings",
             "Tutorial")
        ):
            choice = button(name, lambda i=index: self.open_page(i), "nav")
            choice.setCheckable(True)
            choice.setAutoExclusive(True)
            menu.addWidget(choice)
            self.nav.append(choice)
            self.stack.addWidget(self.pages[index])
        menu.addStretch()
        self.mark = look.Mark(side, self.nav)
        self.mark.moving = bool(settings["animations"])

        self.foot = foot = look.Panel("foot", 20)
        line = QHBoxLayout(foot)
        line.setContentsMargins(16, 8, 16, 8)
        self.status = label("Ready", "name")
        self.status.setMinimumWidth(10)
        self.hint = label(self.HINT, "dimsmall")
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.bar.setFixedWidth(150)
        self.stop = button("Stop", self.pause)
        words = QVBoxLayout()
        words.setSpacing(1)
        words.addWidget(self.status)
        words.addWidget(self.hint)
        line.addLayout(words, 1)
        line.addWidget(self.bar)
        line.addWidget(self.stop)
        line.addSpacing(10)
        self.update_now = button("Update available", self.offer_update)
        self.update_now.hide()
        line.addWidget(self.update_now)
        line.addWidget(label(f"Version {VERSION}", "dimsmall"))

        self.body = body = look.Backdrop()
        body.places = self.text_places
        self.outer = outer = QGridLayout(body)
        self.fit_panels()
        outer.addWidget(side, 0, 0)
        outer.addWidget(self.stack, 0, 1)
        outer.addWidget(foot, 1, 0, 1, 2)
        self.setCentralWidget(body)
        body.follow(settings["parallax"])
        for keys in ("F11", "Alt+Return", "Alt+Enter"):
            shortcut = QShortcut(QKeySequence(keys), self, self.full_screen)
            shortcut.setAutoRepeat(False)
        self.escape = QShortcut(QKeySequence("Esc"), self, self.full_screen)
        self.escape.setEnabled(False)

        self.bridge.line.connect(self.add_line)
        self.bridge.asked.connect(self.show_question)
        self.bridge.asked_enough.connect(self.close_question)
        self.bridge.job_started.connect(lambda *_: self.refresh_state())
        self.bridge.job_finished.connect(self.job_finished)
        self.bridge.tool_failed.connect(self.tool_failed)
        self.bridge.pick_opened.connect(self.show_picker)
        self.bridge.pick_closed.connect(self.close_picker)
        self.bridge.brought.connect(self.show_brought)
        self.bridge.bar.connect(self.show_bar)
        self.bridge.step.connect(self.show_step)
        self.bridge.bar_gone.connect(lambda _: self.hide_bar())
        self.bridge.release_finished.connect(lambda *_: self.hide_bar())

        self.tray = QSystemTrayIcon(icon, self)
        self.tray.setToolTip(APP_NAME)
        tray_menu = QMenu(self)
        for text, action in (("Open", self.show_window), ("Quit", self.quit)):
            entry = QAction(text, self)
            entry.triggered.connect(lambda _=False, a=action: a())
            tray_menu.addAction(entry)
        self.tray.setContextMenu(tray_menu)
        self.tray.activated.connect(self.tray_clicked)
        self.tray.messageClicked.connect(self.show_window)
        self.tray.show()

        self.updater = update.Updater(VERSION, core.DATA)
        self.updater.changed.connect(self.show_update)
        self.timer = QTimer(self)               # yt-dlp is checked once a day
        self.timer.timeout.connect(self.look_for_versions)
        self.timer.start(6 * 3600 * 1000)
        self.update_timer = QTimer(self)        # the pop-up waits until nobody is busy
        self.update_timer.timeout.connect(self.offer_when_free)
        self.update_timer.start(60 * 1000)
        QApplication.styleHints().colorSchemeChanged.connect(self.system_changed)
        self.open_page(self.DOWNLOAD)
        self.refresh_state()

    # ---- themes ----

    def text_places(self):
        """Where a picture in the background gets a veil, so that text can be read."""
        radius = 20 if self.settings["glass"] else 0
        return [(part.geometry(), radius) for part in (self.side, self.stack, self.foot)]

    def fit_panels(self):
        """Glass panels float, the others fill the window up to its edges."""
        room = 10 if self.settings["glass"] else 0
        self.outer.setContentsMargins(room, room, room, room)
        self.outer.setSpacing(room)

    def change_look(self, **new):
        self.settings.update(new)
        core.save_settings(self.settings)
        look.apply(self.settings)
        self.fit_panels()
        self.pages[self.THEMES].refresh()

    def change_motion(self, **new):
        self.settings.update(new)
        core.save_settings(self.settings)
        self.mark.moving = bool(self.settings["animations"])
        self.body.follow(self.settings["parallax"])

    def full_screen(self):
        """F11 or Alt+Enter, and again to go back to the window it was."""
        self.setWindowState(self.windowState() ^ Qt.WindowState.WindowFullScreen)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and hasattr(self, "escape"):
            self.escape.setEnabled(self.isFullScreen())

    def system_changed(self, *_):
        if self.settings["theme"] == "system" and look.now["key"] != look.system_theme():
            look.apply(self.settings)
            self.pages[self.THEMES].refresh()

    # ---- pages and text ----

    def new_log(self):
        log = QPlainTextEdit()
        log.setObjectName("log")
        log.setReadOnly(True)
        log.setMaximumBlockCount(4000)
        self.logs.append(log)
        return log

    def add_line(self, text):
        for log in self.logs:
            log.appendPlainText(text)
        if text.strip() and self.bridge.kind:
            self.set_status(text.strip())

    # ---- new versions of the app ----

    def look_for_versions(self):
        self.tools.start()
        self.look_for_app()

    def look_for_app(self):
        if self.settings["update_check"]:
            self.updater.start(self.settings["update_skipped"])

    def check_app(self):
        """Asked for with the button, so versions that were skipped count too."""
        self.ask_after = 0
        self.updater.start()

    def show_update(self):
        self.update_now.setVisible(bool(self.updater.offer))
        if self.updater.offer:
            self.update_now.setToolTip(f"Version {self.updater.offer[0]}")
        self.pages[self.SETTINGS].show_update()
        self.offer_when_free()

    def offer_when_free(self):
        """The pop-up never comes up in the middle of something, or while the app is only
        running by the clock."""
        if (self.updater.offer and time.time() > self.ask_after
                and self.isVisible() and not self.isMinimized() and not self.bridge.busy()
                and QApplication.activeModalWidget() is None):
            self.offer_update()

    def offer_update(self):
        if self.quitting or not self.updater.offer or self.offered:
            return
        if self.bridge.busy():
            QMessageBox.information(
                self, APP_NAME, "The app is still busy. You can update when it is done.")
            return
        self.offered = UpdateDialog(self)
        self.offered.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.offered.destroyed.connect(lambda: setattr(self, "offered", None))
        self.offered.open()

    def install_update(self):
        if self.quitting or not self.updater.install():
            return False
        self.leave()
        return True

    def set_status(self, text):
        room = max(200, self.width() - 540)
        self.status.setText(self.status.fontMetrics().elidedText(
            text, Qt.TextElideMode.ElideRight, room
        ))

    def open_page(self, index):
        self.stack.setCurrentIndex(index)
        self.nav[index].setChecked(True)
        self.mark.go_to(self.nav[index])
        self.pages[index].refresh()

    def refresh_state(self):
        busy = self.bridge.busy()
        stopping = self.bridge.stop.is_set() and bool(self.bridge.kind)
        self.stop.setVisible(busy)
        self.stop.setEnabled(not stopping)
        self.stop.setText("Pause" if self.bridge.kind == "download" else "Stop")
        if stopping:
            self.set_status("Pausing. Songs that are being downloaded are finished first...")
        elif not busy:
            self.set_status("Ready")
            self.bar.hide()
        self.pages[self.DOWNLOAD].refresh()
        self.tray.setToolTip(f"{APP_NAME}: {'working' if busy else 'ready'}")

    def show_bar(self, release, part, done, total, unit):
        self.bar.show()
        self.bar.setValue(int(part * 1000))
        self.bar.setToolTip(f"{done} of {total} {unit}")

    def show_step(self, _, part, text):
        self.bar.show()
        self.bar.setValue(int(part * 1000))
        self.bar.setToolTip(text)
        self.hint.setText(text)

    def hide_bar(self):
        self.bar.hide()
        self.hint.setText(self.HINT)

    def keep_settings(self):
        core.save_settings(self.settings)
        core.apply_settings(self.settings)

    # ---- jobs ----

    def run_tool(self, name, function, needs_yt=False, script=None, kind="tool"):
        if self.bridge.busy():
            QMessageBox.information(
                self, APP_NAME,
                "The app is still busy. Wait until it is done, or press "
                f"{self.stop.text()} at the bottom first.",
            )
            return
        self.bridge.add_job(kind, name, function, needs_yt, script)
        self.set_status(name)

    def look_for_new(self, names):
        page = self.pages[self.UPDATE]
        partial = [n for n in names if n in page.partial]
        only_new = [n for n in names if n in page.picked]

        if self.bridge.busy():
            self.run_tool("", None)        # says that the app is still busy
            return

        if partial:
            box = QMessageBox(
                QMessageBox.Icon.Question, "Update",
                "You only took some of the music of these artists:\n\n  "
                + "\n  ".join(partial[:12]) + ("\n  ..." if len(partial) > 12 else "")
                + "\n\nWhat should Update get for them? To choose older music yourself, use "
                "Pick songs.", parent=self,
            )
            new = box.addButton("Only new music from now on", QMessageBox.ButtonRole.AcceptRole)
            everything = box.addButton("Everything they have", QMessageBox.ButtonRole.ActionRole)
            box.addButton(QMessageBox.StandardButton.Cancel)
            box.setDefaultButton(new)
            box.exec()

            if box.clickedButton() is new:
                only_new += partial
            elif box.clickedButton() is not everything:
                return

        whole = [n for n in names if n not in only_new]

        def run(yt):
            # The numbers are looked up now, because the list may have changed
            listed = [folder.name for folder in artist_folders()]
            numbers = [str(listed.index(n) + 1) for n in whole if n in listed]
            if not numbers:
                return
            self.bridge.script = [("Select artist number", ",".join(numbers)),
                                  ("Search for new songs", "y")]
            engine.update_library(yt)

        if whole:
            self.run_tool("Looking for new songs", run, True, kind="download")
        self.bridge.download_items([{"kind": "new", "title": name} for name in only_new])

    # ---- picking songs ----

    def pick(self, sources):
        """sources: artist folders, or one link. Returns False when the app is busy."""
        free = not self.bridge.busy()
        self.run_tool("Getting the list of songs", lambda yt: self.bridge.pick(sources, yt), True)
        return free

    def bring_music(self):
        """Music from another folder. First only a look, then the list, then the work."""
        if self.bridge.busy():
            self.run_tool("", None)        # says that the app is still busy
            return
        folder = QFileDialog.getExistingDirectory(
            self, "Which folder has your music?", str(Path.home() / "Music"))
        if folder:
            self.run_tool("Looking at your music",
                          lambda yt: self.bridge.look_at_music(folder, yt), True)

    def show_brought(self, found):
        if not found["songs"]:
            QMessageBox.information(
                self, APP_NAME, f"There are no MP3s in this folder:\n{found['folder']}" + (
                    f"\n\nIt has {found['others']} other sound file(s), but the app only works with MP3."
                    if found["others"] else ""))
            return
        if self.isHidden():
            self.show_window()
        dialog = BringDialog(self, found)

        def closed(result):
            songs = dialog.picked() if result == QDialog.DialogCode.Accepted else []
            dialog.deleteLater()
            if songs:
                self.run_tool("Adding your music", lambda: bring.add(
                    songs, dialog.move, found["folder"], self.bridge.check_stop))

        dialog.finished.connect(closed)
        dialog.open()

    def show_picker(self, artists):
        if not any(artist["releases"] for artist in artists):
            self.bridge.wanted.put(None)
            QMessageBox.information(self, APP_NAME, "No albums, singles or EPs were found there.")
            return
        if self.isHidden():
            self.show_window()
        self.picker = PickDialog(self, artists)
        self.picker.finished.connect(self.picked)
        self.set_status("Pick the songs you want")
        self.picker.open()

    def picked(self, result):
        picker, self.picker = self.picker, None
        self.bridge.wanted.put(None)

        if not picker:
            return

        items = picker.picked() if result == QDialog.DialogCode.Accepted else []
        picker.deleteLater()

        if not items:
            return

        whole = picks.whole_artists()
        for artist in picker.artists:
            folder = engine.clean_name(artist["name"])
            if (artist["artist_id"] and folder.casefold() not in whole
                    and any(i["artist_id"] == artist["artist_id"] for i in items)):
                picks.write_seen(folder, artist["artist_id"], [r["id"] for r in artist["releases"]])

        self.bridge.download_items(items)
        self.open_page(self.DOWNLOAD)

    def close_picker(self):
        picker, self.picker = self.picker, None
        if picker:                   # Stop was pressed
            picker.close()
            picker.deleteLater()

    @staticmethod
    def clean():
        engine.clean_library()

        # Clean up looks for .nfo files next to the lists, so a music folder in
        # another place needs its own look
        root = engine.TEST_ROOT
        if not core.inside(engine.DOWNLOAD_ROOT, root):
            engine.TEST_ROOT = engine.DOWNLOAD_ROOT
            try:
                engine.clean_nfo_files()
            finally:
                engine.TEST_ROOT = root

    @staticmethod
    def fix(yt):
        """The same steps, in the same order, as the FIX command."""
        engine.fix_unfinished_downloads(yt)
        if engine.FLAGS["stopped"]:
            return
        engine.fix_existing_titles()
        engine.fix_track_numbers()
        engine.fix_album_artists()
        engine.fix_handle_folders()

    def pause(self):
        self.bridge.pause()
        self.refresh_state()

    def tool_failed(self, name, reason):
        self.failed = True
        box = QMessageBox(QMessageBox.Icon.Warning, name, reason, parent=self)
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        if self.isHidden():
            self.show_window()
        box.open()

    def job_finished(self, kind, name):
        self.close_question()
        stopped = self.bridge.stop.is_set()
        self.refresh_state()
        self.pages[self.stack.currentIndex()].refresh()

        if not self.bridge.busy():
            end = "finished" if not stopped else "paused" if kind == "download" else "stopped"
            if self.failed:
                end, self.failed = "not finished", False
            self.set_status(f"{name}: {end}")
            if self.isHidden() and not stopped:
                self.tray.showMessage(APP_NAME, "All downloads are finished."
                                      if kind == "download" else f"{name} is finished.")

    def show_question(self, question):
        self.close_question()
        if self.isHidden():
            self.show_window()
        self.dialog = QuestionDialog(self, APP_NAME, question)
        self.dialog.finished.connect(self.answered)
        self.dialog.open()

    def answered(self, _):
        dialog, self.dialog = self.dialog, None
        if dialog:
            answer = dialog.answer
            dialog.deleteLater()
            self.bridge.answers.put(answer)

    def close_question(self):
        dialog, self.dialog = self.dialog, None
        if dialog:
            dialog.close()
            dialog.deleteLater()

    # ---- closing ----

    def greet(self):
        """Once, when the window opens for the first time: what is new. Only somebody who never
        had the app gets the welcome, with the tutorial behind it."""
        if self.greeted:
            return
        self.greeted = True

        if self.settings["new_here"] or not core.SETTINGS_FILE.is_file():
            self.settings["new_here"] = False
            core.save_settings(self.settings)
            self.open_page(self.TUTORIAL)
            self.show_changes(first=True, after="Next: What's new")
            self.news.finished.connect(lambda: QTimer.singleShot(0, self.after_welcome))
        elif self.settings["changes_hidden"] != VERSION:
            self.show_changes()

    def after_welcome(self):
        if not self.quitting:
            self.show_changes(after="Next: Tutorial")

    def show_changes(self, first=False, guide=False, after=""):
        if self.news:
            self.news.close()
        news = self.news = ChangesDialog(self, first, guide, after)
        news.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        news.destroyed.connect(lambda: self.news is news and setattr(self, "news", None))
        news.open()

    def show_window(self):
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.show()                       # as large as it was, also full screen
        self.greet()
        self.raise_()
        self.activateWindow()
        QTimer.singleShot(1000, self.offer_when_free)

    def tray_clicked(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger,
                      QSystemTrayIcon.ActivationReason.DoubleClick):
            self.show_window()

    def closeEvent(self, event):
        event.ignore()

        if not QSystemTrayIcon.isSystemTrayAvailable():
            self.quit()
            return

        self.hide()

        if not self.settings["told_tray"]:
            self.settings["told_tray"] = True
            core.save_settings(self.settings)
            self.tray.showMessage(
                APP_NAME, "Still running here. Right-click this icon and choose Quit to stop it."
            )

    def quit(self):
        if self.quitting:
            return

        if self.bridge.kind and QMessageBox.question(
            self if self.isVisible() else None, APP_NAME,
            "The app is still busy. Quit anyway?\n\nProgress is saved, so you can go on later.",
        ) != QMessageBox.StandardButton.Yes:
            return

        self.hide()
        self.leave()

    def leave(self):
        self.quitting = True
        self.hide()
        self.bridge.pause()
        end = time.time() + 15

        while self.bridge.kind and time.time() < end:
            core.stop_children()         # half a song is thrown away, not kept
            QApplication.processEvents()
            time.sleep(0.1)

        self.tray.hide()
        QApplication.processEvents()
        os._exit(0)


def leave_files(kinds):
    """For the uninstaller, when somebody ticked that their files should go too. Asks once
    more, with the numbers. Closing the question keeps everything."""
    settings = core.load_settings()
    look.apply(settings)
    core.point_at(settings)
    wait = QProgressDialog("Looking for your files...", "", 0, 0)
    wait.setCancelButton(None)
    wait.setWindowTitle(APP_NAME)
    wait.show()
    QApplication.processEvents()
    found = leave.find(kinds)
    wait.hide()

    if not found:
        QMessageBox.information(None, APP_NAME, "The app found none of the files you ticked, so "
                                "nothing was deleted.")
        return
    lines = []
    for kind, (folder, files) in found.items():
        size = engine.format_size(sum(f.stat().st_size for f in files))
        lines.append(f"{len(files):,} {leave.KINDS[kind]}{'' if len(files) == 1 else 's'}, {size}\n"
                     f"    in {folder}")
    box = QMessageBox(QMessageBox.Icon.Warning, APP_NAME, "Move these to the Recycle Bin?\n\n"
                      + "\n\n".join(lines))
    box.setInformativeText("Files that the app didn't make stay where they are, also music you "
                           "brought in yourself.")
    go = box.addButton("Move to Recycle Bin", QMessageBox.ButtonRole.DestructiveRole)
    keep = box.addButton("Keep my files", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(keep)
    box.setEscapeButton(keep)
    box.exec()

    if box.clickedButton() is not go:
        return
    wait.setLabelText("Moving your files to the Recycle Bin...")
    wait.show()
    left = leave.remove(found, QApplication.processEvents)
    wait.hide()
    if left:
        QMessageBox.warning(None, APP_NAME, f"{len(left):,} file(s) could not be moved to the Recycle "
                            f"Bin, so they are still there, such as:\n\n{left[0]}")


def main():
    if words := [w for w in sys.argv if w.startswith("--delete=")]:
        app = QApplication(sys.argv)
        app.setApplicationName(APP_NAME)
        app.setStyle("Fusion")
        app.setWindowIcon(make_icon())
        app.setQuitOnLastWindowClosed(False)
        leave_files(set(words[0].partition("=")[2].split(",")) & set(leave.KINDS))
        return 0

    if "--folders" in sys.argv:           # for the installer: only make the folders
        settings = core.load_settings()
        for word in sys.argv:
            if word.startswith("--folder="):
                chosen = core.choose_folder(settings, word.partition("=")[2])
                if chosen != settings:
                    if not core.SETTINGS_FILE.is_file():
                        chosen["new_here"] = True
                    core.save_settings(chosen)
                    settings = chosen
        try:
            core.apply_settings(settings)
        except OSError:                   # an unplugged drive. The app asks when it opens
            return 1
        return 0

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setQuitOnLastWindowClosed(False)
    app.setStyle("Fusion")
    look.apply(core.load_settings())
    icon = make_icon()
    app.setWindowIcon(icon)

    # Already open? Then show that window instead
    socket = QLocalSocket()
    socket.connectToServer(CHANNEL)
    if socket.waitForConnected(500):
        socket.write(b"show")
        socket.waitForBytesWritten(1000)
        return 0

    core.DATA.mkdir(parents=True, exist_ok=True)

    if not engine.only_window():
        QMessageBox.warning(
            None, APP_NAME,
            "downloder.py is still open in another window.\n\nClose it first, so they don't "
            "both change the same files.",
        )
        return 1

    settings = core.load_settings()

    while core.missing_places(settings):
        box = QMessageBox(
            QMessageBox.Icon.Warning, APP_NAME, "This folder can't be found:\n\n"
            + "\n".join(core.missing_places(settings))
            + "\n\nIf it is on another drive, plug it in and try again.",
        )
        again = box.addButton("Try again", QMessageBox.ButtonRole.AcceptRole)
        choose = box.addButton("Choose another folder", QMessageBox.ButtonRole.ActionRole)
        box.addButton("Quit", QMessageBox.ButtonRole.RejectRole)
        box.exec()

        if box.clickedButton() == choose:
            key = next(k for k in ("music", "art", "videos")
                       if settings[k] and not Path(settings[k]).is_dir())
            folder = QFileDialog.getExistingDirectory(None, "Choose the folder")
            if folder:
                settings[key] = str(core.place_in(folder, key))
                Path(settings[key]).mkdir(parents=True, exist_ok=True)
                core.save_settings(settings)
        elif box.clickedButton() != again:
            return 1

    try:
        core.apply_settings(settings)
    except (OSError, ValueError, TypeError) as error:
        QMessageBox.warning(
            None, APP_NAME, f"The music folder can't be used:\n{error}\n\nChoose another one."
        )
        folder = QFileDialog.getExistingDirectory(None, "Choose your music folder")
        if not folder:
            return 1
        settings = core.choose_folder(settings, folder)      # the other choices stay
        core.save_settings(settings)
        core.apply_settings(settings)

    window = Window(settings, icon)
    QLocalServer.removeServer(CHANNEL)
    server = QLocalServer()
    server.newConnection.connect(
        lambda: (server.nextPendingConnection(), window.show_window())
    )
    server.listen(CHANNEL)

    if "--quiet" not in sys.argv:
        window.show()
        window.greet()

    window.look_for_versions()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
