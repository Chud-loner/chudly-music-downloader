"""The part between the window and downloder.py.

downloder.py was made for a black window: it prints text and asks questions with
input(). Here its print, input and progress bar are pointed at the app instead,
so every command keeps working exactly the same way.
"""
import filecmp
import hashlib
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path

import requests
from about import APP_NAME, OLD_NAMES, VERSION  # noqa: F401  (also used from here)
from mutagen.id3 import TCON
from PySide6.QtCore import QObject, Signal

WINDOWS = os.name == "nt"


def data_folder():
    """Settings, themes and the downloaded programs. Those of an older name move along."""
    home = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local/share")
    new = home / APP_NAME
    if not (new / "settings.json").exists():
        for name in OLD_NAMES:
            old = home / name
            if (old / "settings.json").is_file():
                try:
                    if new.is_dir():
                        shutil.copytree(old, new, dirs_exist_ok=True)
                    else:
                        os.replace(old, new)
                except OSError:          # the old app is still open: next time
                    return old
                break
    return new


DATA = data_folder()
TOOLS = DATA / "tools"
SETTINGS_FILE = DATA / "settings.json"
SPARE_SETTINGS = DATA / "settings backup.json"
CHILDREN = set()          # programs started by the app that are still running


class QuietPopen(subprocess.Popen):
    """Starts yt-dlp and FFmpeg without a black window flashing up."""

    def __init__(self, *args, **kwargs):
        if WINDOWS:
            kwargs["creationflags"] = kwargs.get("creationflags", 0) | 0x08000000
        if kwargs.get("stdin") is None:
            kwargs["stdin"] = subprocess.DEVNULL
        super().__init__(*args, **kwargs)
        CHILDREN.add(self)

    def wait(self, timeout=None):
        code = super().wait(timeout)
        CHILDREN.discard(self)
        return code


subprocess.Popen = QuietPopen

if WINDOWS and getattr(sys, "frozen", False):
    import ctypes
    # Otherwise the programs we start look for their files inside this app
    ctypes.windll.kernel32.SetDllDirectoryW(None)

import downloder as engine  # noqa: E402  (after the changes above)

engine.ARTWORK_USER_AGENT = f"{APP_NAME.replace(' ', '')}/{VERSION.split()[0]}"

import audio  # noqa: E402
import bring  # noqa: E402
import genres  # noqa: E402
import lists  # noqa: E402
import picks  # noqa: E402
import video  # noqa: E402

SCRIPT_ROOT = engine.TEST_ROOT        # the folder written in downloder.py
SCRIPT_YT_DLP = engine.YT_DLP
SCRIPT_FFMPEG = engine.FFMPEG
engine.TAG_MENU["genre"] = ("Genre", TCON)


def stop_children():
    for process in list(CHILDREN):
        try:
            if WINDOWS:
                subprocess.run(
                    ["taskkill", "/T", "/F", "/PID", str(process.pid)],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10,
                )
            else:
                process.kill()
        except Exception:
            pass


# ==========================================
# SETTINGS
# ==========================================

DEFAULTS = {
    "folder": "", "music": "", "art": "", "videos": "", "cookies": "",
    "bitrate": 0, "covers": False, "video_height": 1080,
    "theme": "dark", "glass": True, "own_color": "#7c5cff",
    "picture_whole": False, "picture_look": "dark", "animations": True, "parallax": True,
    "video_fps": 60, "video_codec": "", "tracks_at_once": engine.TRACKS_AT_ONCE,
    "sleep_min": engine.SLEEP_MIN, "sleep_max": engine.SLEEP_MAX, "told_tray": False,
    "update_check": True, "update_skipped": [],
    "new_here": False,             # the setup saved a folder, but the app was never opened
    "changes_hidden": "",          # the version whose change log was ticked away
}


def read_settings(file):
    """What is in a settings file, or {} when it can't be read."""
    for attempt in range(4):
        try:
            saved = json.loads(file.read_text(encoding="utf-8"))
            return saved if isinstance(saved, dict) else {}
        except PermissionError:           # a virus scanner can hold it for a moment
            time.sleep(0.25)
        except (OSError, ValueError):
            break
    return {}


def fits(value, usual):
    """Is this the kind of value that the setting needs?"""
    if isinstance(usual, bool) or isinstance(value, bool):
        return isinstance(value, bool) and isinstance(usual, bool)
    if isinstance(usual, (int, float)):
        return isinstance(value, (int, float))
    return isinstance(value, type(usual))


def load_settings():
    """The choices of the user. When the file is damaged, its spare copy is used. One value
    that makes no sense does not cost the others."""
    saved = read_settings(SETTINGS_FILE)
    if not saved and SETTINGS_FILE.is_file():
        saved = read_settings(SPARE_SETTINGS)
    if saved:
        saved.setdefault("covers", True)      # on for everybody up to 0.12.3
        saved.setdefault("update_check", bool(saved.pop("update_itself", True)))
    return {**DEFAULTS, **{key: value for key, value in saved.items()
                           if key not in DEFAULTS or fits(value, DEFAULTS[key])}}


def save_settings(settings):
    DATA.mkdir(parents=True, exist_ok=True)
    text = json.dumps(settings, indent=2)
    for file in (SETTINGS_FILE, SPARE_SETTINGS):
        new = file.with_suffix(".new")
        new.write_text(text, encoding="utf-8")
        for attempt in range(8):
            try:
                os.replace(new, file)
                break
            except PermissionError:
                if attempt == 7 and file == SETTINGS_FILE:
                    raise
                time.sleep(0.25)


def music_folder(settings):
    if settings["folder"]:
        return Path(settings["folder"])
    if SCRIPT_ROOT.is_dir():
        return SCRIPT_ROOT
    for name in OLD_NAMES:                # music that is there already stays where it is
        if (Path.home() / "Music" / name).is_dir():
            return Path.home() / "Music" / name
    return Path.home() / "Music" / APP_NAME


def choose_folder(settings, folder):
    """The folder picked in the setup. Everything goes there, also what had its own place."""
    return {**settings, "folder": str(folder), "music": "", "art": "", "videos": "", "cookies": ""}


def apply_settings(settings):
    """Point downloder.py at the chosen folder and speed, and make the folders."""
    point_at(settings)
    engine.TEST_ROOT.mkdir(parents=True, exist_ok=True)
    engine.DOWNLOAD_ROOT.mkdir(parents=True, exist_ok=True)

    for folder in (engine.ARTWORK_FOLDER, video.FOLDER, engine.COOKIES_FOLDER):
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError:         # on a drive that is unplugged now. Music still works.
            pass


def point_at(settings):
    root = music_folder(settings)
    engine.TEST_ROOT = root
    engine.DOWNLOAD_ROOT = Path(settings["music"] or root / "Downloads")
    engine.ARTWORK_FOLDER = Path(settings["art"] or root / "Art Covers")
    engine.RELEASE_ARCHIVE = root / "download_archive_releases.txt"
    engine.OTHER_ARCHIVE = root / "download_archive_other.txt"
    engine.LINKS_ARCHIVE = root / "download_archive_links.txt"
    engine.UNFINISHED_FILE = root / "unfinished_links.txt"
    engine.ARTIST_STYLE_FILE = root / "artist_tag_style.txt"
    engine.COOKIES_FOLDER = Path(settings["cookies"] or root / "Cookies")
    engine.OLD_COOKIES_FILE = root / "cookies.txt"
    engine.ARTWORK_ENABLED = bool(settings["covers"])
    video.FOLDER = Path(settings["videos"] or root / "Videos")
    Bridge.bitrate = int(settings["bitrate"])
    engine.TRACKS_AT_ONCE = int(settings["tracks_at_once"])
    engine.SLEEP_MIN = int(settings["sleep_min"])
    engine.SLEEP_MAX = max(engine.SLEEP_MIN, int(settings["sleep_max"]))


def missing_places(settings):
    """Chosen folders that are gone, for example on a drive that is unplugged."""
    return [
        settings[key] for key in ("music", "art", "videos")
        if settings[key] and not Path(settings[key]).is_dir()
    ]


# ==========================================
# OTHER PLACES FOR THE MUSIC AND THE COVERS
# ==========================================

def looks_like_music(folder):
    """Does this folder hold artist folders made by downloder.py?"""
    try:
        return any(
            (artist / category).is_dir()
            for artist in folder.iterdir() if artist.is_dir()
            for category in ("Albums", "Singles & EPs", "Other")
        )
    except OSError:
        return False


def place_in(folder, kind):
    """The folder to really use. Clean up deletes covers without music, and every
    folder in the music folder counts as an artist. So in a folder with other
    things in it, the app gets a folder of its own."""
    folder = Path(folder)
    empty = folder.parent != folder and not any(folder.iterdir())

    if kind == "art":
        return folder if empty or folder.name == "Art Covers" else folder / "Art Covers"
    if kind == "videos":
        return folder if empty or folder.name == "Videos" else folder / "Videos"
    if looks_like_music(folder / "Downloads"):
        return folder / "Downloads"
    return folder if empty or looks_like_music(folder) else folder / "YouTube Music"


def inside(one, other):
    one, other = Path(one).resolve(), Path(other).resolve()
    return one == other or other in one.parents


def all_files(folder):
    return [f for f in folder.rglob("*") if f.is_file()] if folder.is_dir() else []


def move_files(old, new, switch):
    """Move everything from old to new, then call switch(). When something goes
    wrong or Stop is pressed, all files are back in the old place."""
    say = engine.print
    files = all_files(old)
    new.mkdir(parents=True, exist_ok=True)
    say("Checking the new location...")
    todo = []
    same = []        # already there, for example copied by hand
    different = []

    for file in files:
        target = new / file.relative_to(old)
        if not target.exists():
            todo.append((file, target))
        elif target.is_file() and filecmp.cmp(file, target, shallow=False):
            same.append(file)
        else:
            different.append(str(file.relative_to(old)))

    if different:
        raise ValueError(
            f"{len(different)} file(s) are already there but are not the same, such as "
            f"{different[0]}. Nothing was moved. Choose another folder."
        )

    one_drive = os.stat(old).st_dev == os.stat(new).st_dev
    size = sum(file.stat().st_size for file, _ in todo)

    if not one_drive and shutil.disk_usage(new).free < size + 200_000_000:
        raise ValueError(
            f"There is not enough room there. {engine.format_size(size)} is needed. "
            "Nothing was moved."
        )

    say(f"Moving {len(todo)} file(s), {engine.format_size(size)}...")
    done = []
    part = None

    try:
        with engine.ProgressBar(len(todo), "files moved") as bar:
            for file, target in todo:
                bar.set(len(done))
                target.parent.mkdir(parents=True, exist_ok=True)

                if one_drive:
                    os.rename(file, target)
                else:       # the old file stays until all of them are there
                    part = target.with_name(target.name + ".part")
                    shutil.copy2(file, part)
                    if part.stat().st_size != file.stat().st_size:
                        raise OSError(f"{file.name} was not copied completely")
                    os.replace(part, target)
                    part = None

                done.append((file, target))
        switch()
    except BaseException as error:
        if part:
            part.unlink(missing_ok=True)

        for file, target in reversed(done):
            if one_drive:
                os.rename(target, file)
            else:
                target.unlink()

        engine.prune_empty_folders(new)

        if isinstance(error, PermissionError):
            raise ValueError(
                "A file is in use, so nothing was moved. Close your music player and try "
                f"again. ({engine.one_line(error)})"
            ) from error
        raise

    kept = 0

    for file in same + ([] if one_drive else [file for file, _ in done]):
        try:
            file.unlink()
        except OSError:
            kept += 1

    engine.prune_empty_folders(old, remove_root=True)
    say(f"Done. Everything is in {new} now.")

    if kept:
        say(f"{kept} old file(s) could not be deleted from {old}. You can delete them yourself.")


# ==========================================
# YT-DLP, FFMPEG AND DENO
# ==========================================

class Tools(QObject):
    """Downloads the programs the app needs and keeps them up to date.
    Every file is checked against the checksum its makers publish on GitHub, and has to
    start before it replaces the one that works. What is missing is tried again until it is there."""

    changed = Signal()

    # name: (GitHub project, file, what to keep from it, days between checks)
    LIST = {
        "yt-dlp": ("yt-dlp/yt-dlp", "yt-dlp.exe", ("yt-dlp.exe",), 1),
        "FFmpeg": ("yt-dlp/FFmpeg-Builds", "ffmpeg-master-latest-win64-gpl.zip",
                   ("ffmpeg.exe", "ffprobe.exe"), 7),
        "Deno": ("denoland/deno", "deno-x86_64-pc-windows-msvc.zip", ("deno.exe",), 7),
    }
    SUMS = {"yt-dlp": "SHA2-256SUMS", "FFmpeg": "checksums.sha256",
            "Deno": "deno-x86_64-pc-windows-msvc.zip.sha256sum"}
    # The same file from the people whose builds the first one is based on
    SPARE = {"FFmpeg": "BtbN/FFmpeg-Builds"}
    WAITS = (30, 60, 180, 600, 1800)      # seconds until the next try

    def __init__(self):
        super().__init__()
        self.lock = threading.Lock()
        self.busy = False
        self.status = {name: "" for name in self.LIST}
        self.waiting = {}      # name -> info of a version that is ready to be put in place
        self.failed = set()    # missing, and could not be downloaded
        self.tries = 0
        self.next_try = None
        self.next_time = ""
        self.record_file = TOOLS / "versions.json"
        self.record = {}

        try:
            self.record = json.loads(self.record_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass

        os.environ["PATH"] = str(TOOLS) + os.pathsep + os.environ.get("PATH", "")
        self.use()

    def have(self, name):
        return all((TOOLS / file).is_file() for file in self.LIST[name][2])

    def use(self):
        """The app's own copies, or the ones that are already on this PC."""
        def find(name, other):
            own = TOOLS / f"{name}.exe"
            if own.is_file():
                return str(own)
            return str(other) if other and Path(other).is_file() else shutil.which(name)

        engine.YT_DLP = find("yt-dlp", SCRIPT_YT_DLP) or str(TOOLS / "yt-dlp.exe")
        engine.FFMPEG = find("ffmpeg", SCRIPT_FFMPEG)

        if engine.FFMPEG:   # so that yt-dlp finds it too
            folder = str(Path(engine.FFMPEG).parent)
            if folder not in os.environ["PATH"].split(os.pathsep):
                os.environ["PATH"] += os.pathsep + folder

    def ready(self):
        return Path(engine.YT_DLP).is_file() and bool(engine.FFMPEG)

    def describe(self, name):
        if self.status[name]:
            return self.status[name]
        if self.have(name):
            return "version " + str(self.record.get(name, {}).get("version", "unknown"))
        other = {"yt-dlp": engine.YT_DLP, "FFmpeg": engine.FFMPEG,
                 "Deno": shutil.which("deno")}[name]
        if other and Path(other).is_file():
            return "using the copy that was already on this PC"
        return "not downloaded yet"

    def set_status(self, name, text):
        self.status[name] = text
        self.changed.emit()

    def start(self, everything=False):
        """Check for new versions in the background."""
        with self.lock:
            if self.next_try:
                self.next_try.cancel()
                self.next_try = None
            if self.busy:
                return
            self.busy = True
        threading.Thread(target=self.check, args=(everything,), daemon=True).start()

    def check(self, everything):
        reasons = {}
        try:
            for name, (_, _, _, days) in self.LIST.items():
                checked = self.record.get(name, {}).get("checked", 0)
                due = not 0 <= time.time() - checked < days * 86400
                if name not in self.waiting and (everything or due or not self.have(name)):
                    try:
                        self.fetch(name, everything)
                    except Exception as error:
                        reasons[name] = self.plain(error)
                        self.set_status(name, f"could not be updated: {reasons[name]}")
        finally:
            self.failed = {name for name in reasons if not self.have(name)}
            if self.failed:
                self.try_later(reasons)
            else:
                self.tries = 0
            self.busy = False
            self.changed.emit()

    def try_later(self, reasons):
        wait = self.WAITS[min(self.tries, len(self.WAITS) - 1)]
        self.tries += 1
        at = self.next_time = time.strftime("%I:%M:%S %p", time.localtime(time.time() + wait)).lstrip("0")
        for name in self.failed:
            self.status[name] = (f"could not be downloaded: {reasons[name]}. "
                                 f"The app tries again by itself at {at}.")
        self.next_try = threading.Timer(wait, self.start)
        self.next_try.daemon = True
        self.next_try.start()

    @staticmethod
    def plain(error):
        if isinstance(error, (requests.ConnectionError, requests.Timeout)):
            return "no connection to GitHub"
        return engine.one_line(error)[:160].rstrip(".")

    @staticmethod
    def ask_github(project, wanted):
        """The newest release, as GitHub describes it."""
        answer = requests.get(
            f"https://api.github.com/repos/{project}/releases/latest",
            headers={"Accept": "application/vnd.github+json"}, timeout=30,
        )
        answer.raise_for_status()
        release = answer.json()
        asset = next((a for a in release["assets"] if a["name"] == wanted), None)

        # Happens for a few minutes while a new version is being uploaded
        if not asset:
            raise ValueError("a new version is just being put on GitHub")

        digest = str(asset.get("digest") or "")

        if not digest.startswith("sha256:"):
            raise ValueError("GitHub lists no checksum for it")

        version = release["tag_name"]
        if version == "latest":
            version = "of " + asset["updated_at"][:10]
        return version, digest.lower(), asset["browser_download_url"]

    @staticmethod
    def ask_makers(project, wanted, sums):
        """The same without GitHub's search, which only answers 60 questions an hour: the
        list of checksums that the makers put next to their files."""
        home = f"https://github.com/{project}/releases/latest"
        answer = requests.get(f"{home}/download/{sums}", timeout=30)
        answer.raise_for_status()
        lines = [line.split() for line in answer.text.splitlines()]
        found = [line[0] for line in lines if len(line) == 2 and line[1].lstrip("*") == wanted]
        # Deno has one list for each file, in words
        found = found or (re.findall(r"\b[0-9a-fA-F]{64}\b", answer.text) if wanted in sums else [])

        if len(found) != 1 or not re.fullmatch(r"[0-9a-fA-F]{64}", found[0]):
            raise ValueError("a new version is just being put on GitHub")

        # GitHub sends .../latest/download/ on to .../download/<version>/
        places = [re.search(r"/releases/download/([^/]+)/", reply.headers.get("Location", ""))
                  for reply in answer.history]
        version = next((place.group(1) for place in places if place), "latest")
        if version == "latest":
            version = "of " + time.strftime("%Y-%m-%d")
        return version, "sha256:" + found[0].lower(), f"{home}/download/{wanted}"

    def fetch(self, name, everything=False):
        """Tries every way to get it. A working copy is never replaced by the spare one."""
        project, wanted, _, _ = self.LIST[name]
        ways = [lambda: self.ask_github(project, wanted),
                lambda: self.ask_makers(project, wanted, self.SUMS[name])]
        if name in self.SPARE and not self.have(name):
            ways.append(lambda: self.ask_makers(self.SPARE[name], wanted, self.SUMS[name]))
        problem = None

        for way in ways:
            self.set_status(name, "looking for a new version...")
            try:
                version, digest, link = way()
                self.get(name, version, digest, link, everything)
                return
            except Exception as error:
                problem = error
        raise problem

    def get(self, name, version, digest, link, everything):
        _, wanted, keep, _ = self.LIST[name]
        info = {"version": version, "digest": digest, "checked": time.time()}
        record = self.record.get(name, {})

        if self.have(name) and record.get("digest") == digest:
            self.save_record(name, info)
            self.set_status(name, "")
            return
        if self.have(name) and record.get("broken") == digest and not everything:
            self.save_record(name, {**record, "checked": time.time()})
            self.set_status(name, "")
            return

        staging = TOOLS / "new"
        staging.mkdir(parents=True, exist_ok=True)
        package = staging / wanted
        checksum = hashlib.sha256()

        with requests.get(link, stream=True, timeout=60) as reply:
            reply.raise_for_status()
            total = int(reply.headers.get("Content-Length") or 0)
            done = 0
            shown = -1

            with open(package, "wb") as f:
                for block in reply.iter_content(1 << 18):
                    f.write(block)
                    checksum.update(block)
                    done += len(block)
                    percent = min(100, done * 100 // total) if total else 0
                    if percent != shown:
                        shown = percent
                        self.set_status(name, f"downloading {version}: {percent}%")

        if checksum.hexdigest() != digest[len("sha256:"):]:
            package.unlink(missing_ok=True)
            raise ValueError("the download was damaged, so it was thrown away")

        if wanted.endswith(".zip"):
            self.set_status(name, "unpacking...")
            with zipfile.ZipFile(package) as archive:
                for file in keep:
                    member = next((m for m in archive.namelist() if m.split("/")[-1] == file), None)
                    if not member:
                        raise ValueError(f"{file} is not in the download")
                    with archive.open(member) as source, open(staging / file, "wb") as target:
                        shutil.copyfileobj(source, target)
            package.unlink()

        self.set_status(name, "testing the new version...")
        if not all(self.starts(staging / file) for file in keep):
            if self.have(name):
                self.save_record(name, {**record, "broken": digest, "checked": time.time()})
                raise ValueError(f"{version} does not start on this PC, so the old one stays")
            raise ValueError("the downloaded program does not start on this PC")

        with self.lock:
            self.waiting[name] = info
        self.set_status(name, "ready, starts after the current download")

    @staticmethod
    def starts(program):
        """Does it run and tell its version? A slow PC gets the benefit of the doubt."""
        if not WINDOWS:
            return True
        ask = "-version" if program.name.startswith("ff") else "--version"
        for wait in (3, 0):               # a virus scanner can hold a new file for a moment
            try:
                if subprocess.run([str(program), ask], stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL, timeout=120).returncode == 0:
                    return True
            except subprocess.TimeoutExpired:
                return True
            except OSError:
                pass
            time.sleep(wait)
        return False

    def save_record(self, name, info):
        self.record[name] = info
        TOOLS.mkdir(parents=True, exist_ok=True)
        self.record_file.write_text(json.dumps(self.record, indent=2), encoding="utf-8")

    def put_in_place(self):
        """Only called while nothing is being downloaded: a program that is
        running can't be replaced."""
        with self.lock:
            waiting, self.waiting = self.waiting, {}

        for name, info in waiting.items():
            try:
                for file in self.LIST[name][2]:
                    os.replace(TOOLS / "new" / file, TOOLS / file)
                self.save_record(name, info)
                self.set_status(name, "")
            except OSError as error:
                self.set_status(name, f"could not be replaced: {error}")

        if waiting:
            self.use()
            self.changed.emit()


# ==========================================
# QUESTIONS
# ==========================================

def read_options(lines):
    """The '  1) Albums' lines above a question, as [(number, text)]."""
    options = []
    rest = []

    for line in lines:
        match = re.match(r"\s*(\d+)[).]\s+(.+)", line)

        if match and int(match.group(1)) == 0:
            continue
        if match and int(match.group(1)) == 1:
            rest += [f"  {text}" for _, text in options]   # an older list
            options = []
        if match and (options or int(match.group(1)) in (1, 2)):
            options.append((match.group(1), match.group(2).strip()))
        elif options and re.match(r"\s{3,}\S", line):
            options[-1] = (options[-1][0], options[-1][1] + "\n" + line.strip())
        else:
            rest.append(line)

    return options, rest


def make_question(prompt, lines):
    options, rest = read_options(lines)
    low = prompt.lower()
    question = {"options": [], "default": "", "back": "", "text": "\n".join(lines).strip()}

    if "(y/n" in low:
        kind = "yesno"
        question["prompt"] = re.sub(r"\s*\(y/n[^)]*\)\s*:?\s*$", "", prompt.strip())
    elif options and " or   all" in low:
        kind = "many"
        question["prompt"] = "Which ones?"
    elif options and ("select" in low or "which one" in low):
        kind = "one"
        question["prompt"] = "What would you like to do?" if "or" in low else prompt.strip()
        if "select an artist" in low or "select artist" in low:
            question["prompt"] = "Which artist?"
    else:
        kind = "text"
        default = re.search(r"\[(.*)\]:\s*$", prompt)
        question["prompt"] = re.sub(r"\s*(\(Enter[^)]*\)|\[.*\])?\s*:\s*$", "", prompt.strip())
        if default:
            question["default"] = question["back"] = default.group(1)

    if kind in ("one", "many"):
        question["options"] = options
        question["text"] = "\n".join(rest).strip()

    # The artist search has no way back, and would ask forever
    if low.strip().startswith("select artist number:"):
        question["back"] = None

    question["kind"] = kind
    return question


# ==========================================
# THE BRIDGE
# ==========================================

def plain_reason(error):
    reason = engine.one_line(error)
    if "Unable to find '" in reason:       # what ytmusicapi says for an empty page
        return "YouTube Music shows nothing at this link. Check that it still opens."
    return song_reason(reason) if reason.startswith("ERROR") else reason


REASONS = (
    ("confirm your age", "YouTube only plays this one for signed-in adults"),
    ("private video", "The video is private"),
    ("video is private", "The video is private"),
    ("in your country", "Not available in your country"),
    ("in your location", "Not available in your country"),
    ("members-only", "Only for members of the channel"),
    ("premium members", "Only for YouTube Premium members"),
    ("video unavailable", "YouTube says it is unavailable"),
    ("no longer available", "YouTube says it is no longer available"),
    ("has been removed", "It was removed from YouTube"),
    ("http error 403", "YouTube refused the download (error 403)"),
)


def song_reason(text):
    """The last words of yt-dlp, short enough to show in the list."""
    lines = [line for line in str(text or "").splitlines() if line.strip()]
    line = next((x for x in reversed(lines) if x.startswith("ERROR")), lines[-1] if lines else "")
    low = line.lower().replace("\u2019", "'")

    for words, reason in REASONS:
        if words in low:
            return reason

    line = re.sub(r"^ERROR:\s*(\[[^\]]*\]\s*)?([\w-]{11}:\s*)?", "", line).strip()
    return line[:140] or "Unknown reason"


class YTMusic(engine.RetryingYTMusic):
    def get_album(self, release_id):
        return audio.separate(self._retrying("get_album", 3)(release_id), release_id)


class Bridge(QObject):
    line = Signal(str)
    problem = Signal(str, str, object)          # title, reason, what to retry
    tool_failed = Signal(str, str)
    asked = Signal(object)                      # question
    asked_enough = Signal()                     # the question was answered by itself
    job_started = Signal(str, str)              # kind, label
    job_finished = Signal(str, str)
    bar = Signal(object, float, int, int, str)  # release, part, done, total, unit
    bar_gone = Signal(object)
    step = Signal(object, float, str)           # after the songs: release, part, what it does
    release_started = Signal(int, str, str, str, object)     # ..., artist, title, unit, item
    release_finished = Signal(int, int, int, bool, object)    # ..., {"failed", "retry"}
    pick_opened = Signal(object)                # artists with their releases
    pick_songs = Signal(str, object)            # release, its songs
    pick_closed = Signal()
    brought = Signal(object)                    # songs in another folder, see bring.py

    bitrate = 0                # kbps of new MP3s, 0 = the best variable bitrate

    def __init__(self, tools):
        super().__init__()
        self.tools = tools
        self.jobs = queue.Queue()
        self.stop = threading.Event()
        self.answers = queue.Queue()
        self.said = []             # printed since the last question
        self.script = []           # answers the window already knows
        self.kind = ""             # the job that runs now
        self.link = ""             # the last pasted link that was started
        self.release = None
        self.releases = 0
        self.yt = None
        self.file_lock = threading.RLock()
        self.capturing = threading.local()
        self.links = set()         # links that are running or waiting
        self.items = []            # the same for videos and picked releases
        self.wanted = queue.Queue()    # releases that were opened while picking
        self.video = False         # a video is being downloaded now
        self.again = False         # files were deleted to download them again
        self.recipe = None         # how to start the release that runs now once more
        self.item = None           # the item of the list that runs now
        self.connect_engine()
        self.thread = threading.Thread(target=self.work, daemon=True)
        self.thread.start()

    # ---- replacements for print, input and the bar ----

    def connect_engine(self):
        bridge = self

        class Bar:
            current = None

            def __init__(self, total, unit):
                self.total = max(1, total)
                self.count = total
                self.unit = unit
                self.finished = 0
                self.done = 0
                self.sent = 0
                self.release = bridge.release

            def __enter__(self):
                self.send()
                return self

            def __exit__(self, *error):
                bridge.bar_gone.emit(self.release)

            def send(self):
                self.sent = time.time()
                bridge.bar.emit(
                    self.release, min(1.0, self.done / self.total),
                    self.finished, self.count, self.unit,
                )

            def set(self, done, finished=None):
                bridge.check_stop()
                self.finished = int(done) if finished is None else finished
                self.done = done
                if time.time() - self.sent > 0.1 or done >= self.total:
                    self.send()

        engine.ProgressBar = Bar
        engine.print = self.say
        engine.input = self.ask
        engine.wait_for_edit = self.wait_for_edit
        engine.window_shows_colors = lambda: False
        engine.PROGRESS_COLORS = False

        download_release = engine.download_release
        process_link = engine.process_link
        add, remove = engine.add_unfinished_links, engine.remove_unfinished_links

        def shown_release(job):
            self.releases += 1
            number = self.release = self.releases
            total = sum(
                len(job["tracks_by_id"].get(engine.get_video_id(url)) or [1])
                for url in dict.fromkeys(job["urls"])
            )
            self.release_started.emit(number, str(job["album_artist"]), str(job["title"]), "song",
                                      self.item)
            skipped = len(engine.SKIPPED)
            try:
                return download_release(job)
            finally:
                self.release = None
                self.release_finished.emit(
                    number, job.get("finished", 0), total, bool(engine.FLAGS["stopped"]),
                    self.what_failed(job, engine.SKIPPED[skipped:], total),
                )

        process_album, process_other = engine.process_album, engine.process_other
        process_song = engine.process_song

        def one_song(video_id, yt):
            """A link to an official music video gives the song itself."""
            try:
                tracks = yt.get_watch_playlist(videoId=video_id, limit=1).get("tracks") or []
                found = tracks and audio.song_of_video(tracks[0], yt)
            except Exception:
                found = None
            if not found:
                return process_song(video_id, yt)

            release_id, album = found
            self.say(f"\nThat link is a music video. Getting the song from {album.get('title')}.")
            return engine.process_album(album, only_video_id=video_id, release_id=release_id)

        redownload_tracks = engine.redownload_tracks

        def tracks_again(*args, **kwargs):
            self.again = True
            try:
                return redownload_tracks(*args, **kwargs)
            finally:
                self.again = False

        def one_album(album, only_video_id=None, artist_display_name=None,
                      fallback=None, release_id=None, into=None):
            if self.again and only_video_id:     # files from before they had their own ID
                old = {only_video_id} if isinstance(only_video_id, str) else set(only_video_id)
                only_video_id = old | {track["videoId"] for track in album.get("tracks", [])
                                       if track.get("sharedId") in old}
            self.recipe = release_id and {
                "kind": "again", "release": release_id, "artist": artist_display_name,
                "artist_id": engine.CURRENT["artist_id"], "link": engine.CURRENT["link"],
                "fallback": {key: value for key, value in (fallback or {}).items()
                             if key in ("title", "type", "year", "thumbnails") and value},
                "into": str(into) if into else "",
            }
            try:
                return process_album(album, only_video_id, artist_display_name,
                                     fallback, release_id, into)
            finally:
                self.recipe = None

        def one_other(video_id, song=None, into_artist=None):
            self.recipe = {"kind": "song", "id": video_id, "into": into_artist or "",
                           "link": engine.CURRENT["link"]}
            try:
                return process_other(video_id, song, into_artist)
            finally:
                self.recipe = None

        def one_link(link, yt):
            if self.stop.is_set():
                raise KeyboardInterrupt
            self.link = link
            if lists.playlist_of(link):
                return lists.download(link, yt, self.playlist_problem)
            return process_link(link, yt)

        def add_links(links):
            with self.file_lock:
                add(links)

        def remove_links(links):
            with self.file_lock:
                remove(links)

        run_ytdlp, download_one_track = engine.run_ytdlp, engine.download_one_track

        def with_bitrate(build_command, *args, **kwargs):
            def build():
                command = build_command()
                if self.bitrate and "--audio-quality" in command:
                    command[command.index("--audio-quality") + 1] = f"{self.bitrate}K"
                return command
            return run_ytdlp(build, *args, **kwargs)

        def one_try(video_id, url, title, job):
            if "want" in job:
                return video.download_one(video_id, url, title, job)

            whole = engine.mp3_is_whole(job["folder"] / f"{video_id}.mp3")
            other = None

            try:             # the plain audio instead of the sound of the music video
                other = None if whole else audio.find(video_id, job)
            except Exception as error:
                engine.log(f"  The album's own audio was not found ({engine.one_line(error)[:120]})")
            if not other:
                return download_one_track(video_id, url, title, job)

            ok, tail, kind = download_one_track(
                other["id"], f"https://music.youtube.com/watch?v={other['id']}", title,
                {**job, "progress": lambda _, percent: job["progress"](video_id, percent)},
            )

            if not ok:       # a block still means: wait and try again
                if kind not in ("never", "other") or engine.FLAGS["stopped"]:
                    return ok, tail, kind
                engine.log(f"  {song_reason(tail)}: {title}\n"
                           "      Using the music video of this song instead...")
                return download_one_track(video_id, url, title, job)

            # From here on it is the song of the album page, also in the archive
            os.replace(job["folder"] / f"{other['id']}.mp3", job["folder"] / f"{video_id}.mp3")
            return True, "", ""

        add_release_artwork = engine.add_release_artwork

        embed_cover = engine.embed_cover
        covers = {"files": 0, "done": 0}

        # The search is a step of its own in the progress bar: 0.8 of it finds the cover
        def shown_source(index, name, get_covers):
            def search(job):
                count = len(engine.ARTWORK_SOURCES)
                text = f"Searching cover art: {name}"
                self.show_step(.8 * (index + .1) / count, text)
                for tried, urls in enumerate(get_covers(job)):
                    self.show_step(.8 * (index + min(.9, .4 + .1 * tried)) / count, text)
                    yield urls
            return search

        def shown_embed(file, jpg):
            covers["done"] += 1
            self.show_step(.8 + .1 * min(1, covers["done"] / max(1, covers["files"])),
                           "Adding the cover to the songs")
            embed_cover(file, jpg)

        def cover_and_genre(job, files):
            covers.update(files=len(files), done=0)
            try:
                add_release_artwork(job, files)
                genres.for_release(job, files, lambda: self.show_step(.92, "Looking up the genre"))
            finally:
                if self.release is None:
                    self.bar_gone.emit(None)

        engine.ARTWORK_SOURCES = tuple(
            (name, shown_source(index, name, get_covers))
            for index, (name, get_covers) in enumerate(engine.ARTWORK_SOURCES)
        )
        engine.embed_cover = shown_embed
        engine.add_release_artwork = cover_and_genre
        engine.run_ytdlp = with_bitrate
        engine.download_one_track = one_try
        engine.download_release = shown_release
        engine.process_link = one_link
        engine.process_album = one_album
        engine.process_other = one_other
        engine.process_song = one_song
        engine.redownload_tracks = tracks_again
        engine.add_unfinished_links = add_links
        engine.remove_unfinished_links = remove_links

    def show_step(self, part, text):
        self.step.emit(self.release, part, text)

    def what_failed(self, job, skipped, total):
        """The songs that failed with the reasons, and what Retry has to do."""
        missing = total - job.get("finished", 0)

        if missing <= 0 or engine.FLAGS["stopped"]:
            return {"failed": [], "retry": None}

        ids = [engine.get_video_id(link) for _, _, link in skipped]
        songs = [
            (" + ".join(track.get("title") or "" for _, track in job["tracks_by_id"].get(i) or [])
             or i, song_reason(reason))
            for i, (_, reason, _) in zip(ids, skipped)
        ]
        lost = sum(len(job["tracks_by_id"].get(i) or [1]) for i in ids)

        if lost < missing:           # downloaded, but its tags could not be written
            ids = [engine.get_video_id(url) for url in job["urls"]]
            songs.append(("Other songs", "could not be saved, see Show details"))

        retry = self.recipe and {**self.recipe, "title": str(job["title"])}
        if retry and retry["kind"] == "again":
            retry["songs"] = list(dict.fromkeys(ids))
        return {"failed": songs, "retry": retry}

    def check_stop(self):
        """Like Ctrl+C. Downloads have their own, gentler way to stop."""
        if (
            self.stop.is_set() and threading.current_thread() is self.thread
            and self.kind == "tool"
        ):
            engine.FLAGS["stopped"] = True
            raise KeyboardInterrupt

    def say(self, *parts, sep=" ", end="\n", **_):
        text = sep.join(str(part) for part in parts)

        if hasattr(self.capturing, "lines"):
            self.capturing.lines.append(text)
            return

        if text.startswith("\r"):      # a line that would be overwritten
            return

        text = (
            text.replace("Leave this window open, or press Ctrl+C to stop.",
                         "You can close the window, or press Pause to stop.")
            .replace(" Type HELP to see all commands.", "")
            .replace("The next time you start the script, it offers\nto continue them.", "")
            .replace("Paste the song link at the main prompt", "Paste the song link on the Download page")
        )
        match = re.match(r"\s*(Could not process that link|Release error): (.*)", text, re.S)

        if match:
            reason = plain_reason(match.group(2))
            retry = {"kind": "link", "title": self.link, "link": self.link} if self.link else None
            self.problem.emit(self.link or match.group(1), reason[:300], retry)

        for line in text.split("\n"):
            if set(line) and set(line) <= set("=#-") and len(line) > 20:
                continue
            self.said.append(line)
            self.line.emit(line)

        del self.said[:-600]
        self.check_stop()

    def capture(self, function):
        """What a function would print, as text."""
        self.capturing.lines = []
        try:
            function()
            return "\n".join(self.capturing.lines)
        finally:
            del self.capturing.lines

    def ask(self, prompt=""):
        self.check_stop()
        head, _, prompt_line = str(prompt).rstrip().rpartition("\n")
        lines = self.said + (head.split("\n") if head and "ALL" not in head else [])
        self.said = []
        # Two-line prompts keep the part that says how to answer
        whole = str(prompt)

        for index, (part, answer) in enumerate(self.script):
            if part in whole:
                del self.script[:index + 1]
                return answer

        question = make_question(whole.strip() if "ALL" in whole else prompt_line, lines)
        answer = self.wait_for_answer(question)

        if answer is None:
            if question["back"] is None:
                raise ValueError("no artist was chosen")
            return question["back"]
        return answer

    def wait_for_answer(self, question, seconds=None):
        while not self.answers.empty():
            self.answers.get()

        self.asked.emit(question)
        end = time.time() + seconds if seconds else None

        while True:
            try:
                return self.answers.get(timeout=0.2)
            except queue.Empty:
                late = end and time.time() > end
                if self.stop.is_set() or late:
                    self.asked_enough.emit()
                    if late:
                        return None
                    engine.FLAGS["stopped"] = True
                    raise KeyboardInterrupt from None

    def wait_for_edit(self, seconds=30):
        lines, self.said = self.said, []
        return self.wait_for_answer({
            "kind": "yesno", "options": [], "default": "", "back": "",
            "prompt": "Change the folder or title? (goes on by itself in 30 seconds)",
            "text": "\n".join(lines[-8:]).strip(),
        }, seconds) == "y"

    # ---- jobs ----

    def add_job(self, kind, label, function, needs_yt=False, script=None):
        self.jobs.put((kind, label, function, needs_yt, script or []))

    def busy(self):
        return bool(self.kind) or not self.jobs.empty()

    def work(self):
        while True:
            try:
                kind, label, function, needs_yt, script = self.jobs.get(timeout=1)
            except queue.Empty:
                self.tools.put_in_place()
                continue

            self.stop.clear()
            self.kind = kind
            self.said = []
            self.script = list(script)
            engine.FLAGS["stopped"] = False
            self.tools.put_in_place()
            self.job_started.emit(kind, label)

            try:
                self.say(f"\n{label}")
                if needs_yt:
                    self.prepare()
                    function(self.yt)
                else:
                    function()
            except KeyboardInterrupt:
                self.line.emit("Stopped.")
            except Exception as error:
                self.line.emit(f"{label} stopped because of an error: {error}")
                reason = engine.one_line(error)
                if kind == "download":
                    self.problem.emit(label, reason, None)
                else:
                    self.tool_failed.emit(label, reason)
            finally:
                self.kind = ""
                self.script = []
                self.job_finished.emit(kind, label)

    def prepare(self):
        """Wait for yt-dlp and FFmpeg on the first start, and connect."""
        said = ""

        while not self.tools.ready():
            self.tools.put_in_place()
            if self.tools.ready():
                break
            if self.stop.is_set():
                raise KeyboardInterrupt
            if not self.tools.busy and not self.tools.waiting and not self.tools.next_try:
                self.tools.start()
            news = "Getting yt-dlp and FFmpeg first. This is only needed once..."
            if not self.tools.busy:
                news = next((f"No {name} yet. Next try at {self.tools.next_time}" for name in ("yt-dlp", "FFmpeg")
                             if name in self.tools.failed), news)
            if news != said:
                self.say(news)
                said = news
            time.sleep(0.5)

        choice = engine.COOKIES_BROWSER
        engine.ACTIVE_BROWSER = engine.detect_browser() if choice == "auto" else choice

        if self.yt is None:
            self.yt = YTMusic(
                engine.YTMusic(language=engine.LANGUAGE, location=engine.LOCATION)
            )
            engine.YT_CLIENT = self.yt

    def download(self, links):
        links = [link for link in links if link not in self.links]

        if not links:
            return 0

        self.links.update(links)
        engine.add_unfinished_links(links)   # on the disk before anything else

        def run(yt):
            try:
                engine.process_links(links, yt)
            finally:
                self.links.difference_update(links)

        label = f"Downloading {len(links)} links" if len(links) > 1 else "Downloading"
        self.add_job("download", label, run, True)
        return len(links)

    def pause(self):
        """Stop what runs now. Links that are waiting stay in the list of
        unfinished links, so Resume finds them."""
        waiting = []

        while True:
            try:
                waiting.append(self.jobs.get_nowait())
            except queue.Empty:
                break

        self.links.clear()
        self.items = []
        self.stop.set()

        if self.kind == "download":
            engine.FLAGS["stopped"] = True
        if self.video:         # can take an hour, so it isn't finished first
            stop_children()
        return waiting

    def left_over(self):
        with self.file_lock:
            return [link for link in engine.read_unfinished_links() if link not in self.links]

    # ---- videos, picked releases and new music of picked artists ----

    @staticmethod
    def items_file():
        return engine.TEST_ROOT / "unfinished_app.json"

    def read_items(self):
        try:
            items = json.loads(self.items_file().read_text(encoding="utf-8"))
            return [i for i in items if isinstance(i, dict) and i.get("kind") in self.KINDS]
        except (OSError, ValueError):
            return []

    def change_items(self, add=(), remove=()):
        with self.file_lock:
            items = [i for i in self.read_items() if i not in remove]
            items += [i for i in add if i not in items]
            new = self.items_file().with_suffix(".new")
            new.write_text(json.dumps(items, indent=1, ensure_ascii=False), encoding="utf-8")
            os.replace(new, self.items_file())

    def items_left(self):
        with self.file_lock:
            return [item for item in self.read_items() if item not in self.items]

    def download_items(self, items):
        items = [item for item in items if item not in self.items]

        if not items:
            return 0

        self.items = self.items + items
        self.change_items(add=items)

        def run(yt):
            engine.SKIPPED.clear()
            engine.FLAGS["several_links"] = True       # don't stop to ask questions

            try:
                for item in items:
                    if self.stop.is_set():
                        raise KeyboardInterrupt
                    self.link, self.item = "", item
                    try:
                        self.KINDS[item["kind"]](self, item, yt)
                    except Exception as error:
                        reason = plain_reason(error)
                        self.say(f"{item['title']}: {reason}")
                        if not getattr(error, "shown", False):
                            self.problem.emit(item["title"], reason[:300], item)
                    if engine.FLAGS["stopped"]:
                        raise KeyboardInterrupt
                    self.change_items(remove=[item])
            finally:
                self.item = None
                self.items = [i for i in self.items if i not in items]

        words = {"video": "Downloading videos", "release": "Downloading",
                 "new": "Looking for new songs", "again": "Trying again",
                 "song": "Trying again", "link": "Trying again"}
        self.add_job("download", words[items[0]["kind"]], run, True)
        return len(items)

    def get_video(self, item, _):
        video_id = item["id"]
        self.video = True
        number = None
        ok = False
        reason = ""

        try:
            self.say("\nReading the video's details...")
            want = video.wanted(item)
            info = video.details(video_id, want)
            file = video.place_for(info, video_id, want)
            title = info.get("title") or video_id
            self.releases += 1
            number = self.release = self.releases
            self.release_started.emit(
                number, str(info.get("channel") or info.get("uploader") or ""),
                file.stem if file.is_file() else title, "video", item,
            )
            ok = file.is_file()

            if ok:
                self.say(f"You already have this video:\n{file}")
                return

            with engine.ProgressBar(1, "video") as bar:
                def progress(_, percent, unit="video"):
                    if engine.FLAGS["stopped"]:
                        stop_children()
                    bar.unit = unit
                    bar.set(percent / 100, 0)

                ok, problem = engine.download_until_done(
                    video_id, f"https://www.youtube.com/watch?v={video_id}", title,
                    {"want": want, "file": file, "length": info.get("duration") or 0,
                     "progress": progress},
                )

            if ok:
                self.say(f"Saved to:\n{file}")
            elif not engine.FLAGS["stopped"]:
                reason = song_reason(problem)
                error = ValueError(reason)
                error.shown = True           # in the row of this video
                raise error
        except Exception as error:
            reason = reason or plain_reason(error)
            error.shown = bool(number)
            raise
        finally:
            self.video = False
            self.release = None
            if number:
                self.release_finished.emit(
                    number, int(ok), 1, bool(engine.FLAGS["stopped"]),
                    {"failed": [("", reason)] if reason else [], "retry": None if ok else item},
                )

    def get_release(self, item, yt):
        picks.download_release(item, yt)

    def get_new(self, item, yt):
        picks.download_new(item["title"], yt)

    def get_again(self, item, yt):
        """Retry: only the songs that failed, in the same place as before."""
        shown = self.releases
        engine.CURRENT.update(link=item["link"], artist_id=item["artist_id"])

        try:
            into = Path(item["into"]) if item["into"] else None
            engine.process_album(
                yt.get_album(item["release"]), set(item["songs"]), item["artist"],
                item["fallback"], item["release"], into if into and into.is_dir() else None,
            )
        finally:
            engine.CURRENT.update(link="", artist_id="")

        if self.releases > shown or engine.FLAGS["stopped"]:
            return

        known = engine.load_release_archive()
        if not all((item["release"], song) in known for song in item["songs"]):
            raise ValueError("YouTube Music does not offer these songs right now")

        # They came in some other way in the meantime
        self.releases += 1
        count = len(item["songs"])
        self.release_started.emit(self.releases, str(item["artist"] or ""), item["title"], "song",
                                  item)
        self.release_finished.emit(self.releases, count, count, False,
                                   {"failed": [], "retry": None})

    def get_song(self, item, yt):
        engine.CURRENT.update(link=item["link"], artist_id="")
        try:
            if item["into"]:
                engine.process_other(item["id"], None, item["into"])
            else:
                engine.process_song(item["id"], yt)
        finally:
            engine.CURRENT.update(link="", artist_id="")

    def get_link(self, item, yt):
        engine.process_link(item["link"], yt)

    KINDS = {"video": get_video, "release": get_release, "new": get_new,
             "again": get_again, "song": get_song, "link": get_link}

    def add_genres(self):
        genres.add_to_library(self.check_stop)

    def fix_video_sound(self, yt):
        audio.fix_library(yt, self.check_stop)

    def playlist_problem(self, title, error, item):
        """One song or album of a playlist failed. The others go on."""
        self.say(f"{title}: {plain_reason(error)}")
        self.problem.emit(title, plain_reason(error)[:300], item)

    def look_at_music(self, folder, yt):
        """Reads the songs in another folder. The window shows what it found."""
        self.brought.emit(bring.look(folder, yt, self.check_stop))

    def pick(self, sources, yt):
        """Runs as a job while the window for picking is open, because songs are
        only looked up for the releases that are opened there."""
        while not self.wanted.empty():
            self.wanted.get()

        self.pick_opened.emit(picks.load(sources, yt))

        try:
            while True:
                try:
                    release = self.wanted.get(timeout=0.2)
                except queue.Empty:
                    self.check_stop()
                    continue
                if release is None:
                    return
                try:
                    self.pick_songs.emit(release, picks.load_songs(release, yt))
                except Exception as error:
                    self.pick_songs.emit(release, plain_reason(error))
        finally:
            self.pick_closed.emit()


def split_text(text):
    """What was pasted in one box, cut into its links when there are more of them."""
    if len(re.findall(r"(?i)https?://", text)) < 2:
        return [text]
    text = re.sub(r"(?i)(?<=\S)(?=https?://)", " ", text)
    return [part for part in re.split(r"[\s\"'<>,\u201c-\u201f\u2028\u2029\uff02]+", text) if part]


def find_links(text, videos=False):
    """All links in what was pasted, with or without quotation marks.
    videos: only links to one video, as the plain watch link."""
    text = re.sub(r"(?i)(?<=\S)(?=https?://)", " ", text)
    links = []
    bad = []

    for link in re.findall(r"(?i)https?://[^\s\"'<>,\u201c-\u201f\uff02]+", text):
        short = re.match(r"(?i)https?://youtu\.be/([\w-]{11})", link)
        if short:
            link = f"https://www.youtube.com/watch?v={short.group(1)}"

        site = re.match(r"(?i)https?://(?:[\w-]+\.)?youtube\.com/", link)
        other = site and re.search(r"/(?:shorts|live|embed)/([\w-]{11})", link)
        if other:
            link = f"https://www.youtube.com/watch?v={other.group(1)}"
        if videos:
            video_id = site and engine.get_video_id(link)
            (links if video_id else bad).append(
                f"https://www.youtube.com/watch?v={video_id}" if video_id else link
            )
            continue

        good = site and (
            engine.get_video_id(link) or engine.is_artist_link(link)
            or re.search(r"MPREb_[\w-]+|list=OLAK5uy_[\w-]+", link) or lists.playlist_of(link)
        )
        (links if good else bad).append(link)

    return list(dict.fromkeys(links)), bad
