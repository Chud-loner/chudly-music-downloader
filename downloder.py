import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.error
import urllib.request
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path
from urllib.parse import unquote, quote_plus
import requests
from mutagen.id3 import (
    ID3, ID3NoHeaderError, TIT2, TPE1, TPE2, TALB, TRCK, TDRC, TXXX, APIC, TCMP,
)
from ytmusicapi import YTMusic

try:
    import msvcrt  # Windows only (used for the countdown timer)
except ImportError:
    msvcrt = None

# ==========================================
# CONFIGURATION
# ==========================================

TEST_ROOT = Path.home() / "Music" / "PYTHON MUSIC TEST"
DOWNLOAD_ROOT = TEST_ROOT / "Downloads"

# Album covers are saved here as  Artist \ Album name.jpg  and put inside the MP3s.
ARTWORK_ENABLED = True
ARTWORK_FOLDER = TEST_ROOT / "Art Covers"
ARTWORK_MAX_SIZE = 500      # largest width/height of a cover, inside the MP3s and in
                            # Art Covers. SHRINK applies it to covers you already have.

YT_DLP = (
    shutil.which("yt-dlp.exe")
    or shutil.which("yt-dlp")
    or str(Path.home() / "Documents" / "YTDLP" / "yt-dlp.exe")
)

# A photo of each artist, saved in Downloads\Artist. Music servers use these files:
# Navidrome looks for artist.jpg and Jellyfin for folder.jpg.
ARTIST_PHOTOS = True
PHOTO_NAMES = ["artist.jpg", "folder.jpg"]

# FFmpeg: from PATH, or from the folder yt-dlp is in
FFMPEG = (
    shutil.which("ffmpeg.exe")
    or shutil.which("ffmpeg")
    or shutil.which("ffmpeg", path=str(Path(YT_DLP).parent))
)

# Albums, singles and EPs: one archive that stores RELEASE ID + SONG ID together,
# so the same song can exist in several releases without being skipped.
RELEASE_ARCHIVE = TEST_ROOT / "download_archive_releases.txt"

# Songs that are not part of a release (covers, lyric videos, uploads)
OTHER_ARCHIVE = TEST_ROOT / "download_archive_other.txt"

# Every link you pasted that downloaded something, with the artist it belongs to.
# The UPDATE command uses it to find the right artist page.
LINKS_ARCHIVE = TEST_ROOT / "download_archive_links.txt"

# Songs are downloaded here first, and only moved to Downloads when they are
# whole. So a stopped download can't leave half a song in your music folder.
WORK_FOLDER = Path(tempfile.gettempdir()) / "ytmusic_downloader"

# Folders that VARIOUS sorts (small letters). The last one is the Chinese name.
VARIOUS_NAMES = ("various artists", "various artist", "\u7fa4\u661f")
SORTED_MARK = "TXXX:SORTEDFROM"   # hidden tag of songs that VARIOUS moved

PROGRESS_COLORS = True   # False = no colors at all

# red, green, yellow, blue, pink, cyan or white
BAR_COLOR = "cyan"       # the ==== bars above and below titles
TITLE_COLOR = "pink"     # the name at the top

# Failsafe: the links that are not finished yet. If the window closes or the PC
# turns off, the script offers to continue them the next time it starts.
UNFINISHED_FILE = TEST_ROOT / "unfinished_links.txt"

SINGLE_TYPES = {"single", "ep"}

# How songs with guests are tagged. Set by the ARTISTS command, which keeps your
# choice in this file: "all" (LISA, Megan Thee Stallion) or "main" (LISA).
ARTIST_STYLE_FILE = TEST_ROOT / "artist_tag_style.txt"

COUNTDOWN_SECONDS = 5  # time to react when the artist can't be confirmed

TRACKS_AT_ONCE = 2     # how many tracks of a release download at the same time
                       # (lower = gentler on YouTube; 1 = one at a time)

# Pause (in seconds) before each track download. Longer pauses make YouTube's
# "rate-limited" block much less likely. If you still see it, raise these
# (for example 10 and 25) and keep TRACKS_AT_ONCE at 1.
SLEEP_MIN = 5
SLEEP_MAX = 15

# When a song fails or YouTube blocks the downloads, the script waits this many
# seconds and tries again by itself, until it works.
RETRY_SECONDS = 30

# A song that keeps failing while YouTube and the internet work is skipped after
# this many tries, so one broken song can't hold up everything else forever.
MAX_TRIES_PER_SONG = 5

# --- Fix for YouTube's "Sign in to confirm you're not a bot" error ---
# yt-dlp can borrow your browser's cookies so YouTube trusts it.
#   "auto"                           = use the browser found on this PC
#   "firefox", "chrome", "edge", "brave" = choose one yourself
#   ""                               = don't use cookies
COOKIES_BROWSER = "auto"

# Or use exported cookie files instead (used before the browser when they exist).
# On a bot check the script switches to the next file in this list, and after the
# last one it goes back to the first.
COOKIES_FOLDER = TEST_ROOT / "Cookies"
COOKIE_NAMES = ["cookie.txt", "cookie_backup_1.txt", "cookie_backup_2.txt"]

# The older place. Only used while the Cookies folder has none of the files above.
OLD_COOKIES_FILE = TEST_ROOT / "cookies.txt"

# Titles: keep only the English / romanized part of bilingual titles
ENGLISH_TITLES_ONLY = True

# Region used when asking YouTube Music for titles
LANGUAGE = "en"
LOCATION = "US"

# Filled in while the script runs
ACTIVE_BROWSER = ""
RUN_LOCK = None        # the open file that shows this script is running
YT_CLIENT = None       # the YouTube Music connection (set when the script starts)
ARTIST_CACHE = {}      # song ID -> all artists YouTube Music lists for it
FLAGS = {"stopped": False, "cookies_failed": False, "several_links": False}
COOKIE_STATE = {
    "name": "",        # the cookie file in use ("" = the first one)
    "failed": set(),   # files that got a bot check since the last success
    "rounds": 0,       # how often ALL files failed in a row
}
COOKIE_LOCK = threading.Lock()
COOKIE_USED = threading.local()   # the cookie file of this thread's last yt-dlp run
PHOTO_TRIED = set()    # artists whose photo could not be found in this run
CURRENT = {"link": "", "artist_id": ""}   # the pasted link being downloaded now
UPDATED = []           # (artist, new songs, release names) of each artist page
SKIPPED = []           # (song, reason, link) that could not be downloaded
RETRY_GATE = threading.Lock()   # held while one song waits and retries: the
                                # other downloads pause until it is through

# Running totals for an artist-page run
STATS = {
    "downloaded": 0,      # brand-new songs downloaded
    "new_releases": [],   # (release title, category, count)
    "restored": [],       # (release title, category, count) missing files restored
    "checked": 0,         # tracks on YouTube Music that were checked
    "in_archive": 0,      # ...of those, how many are in the archive
    "on_disk": 0,         # ...of those, how many are really in the folders
}

print_lock = threading.Lock()


def log(message=""):
    """Print a line. A progress bar on screen moves down to make room."""
    with print_lock:
        if ProgressBar.current:
            ProgressBar.current.erase()

        print(message)

        if ProgressBar.current:
            ProgressBar.current.draw()


def colors_work():
    """Turn on colors in this window. False when it can't show them: the bar
    then stays plain, instead of showing stray symbols."""
    if os.name != "nt":
        return True

    try:
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetStdHandle.restype = ctypes.c_void_p
        window = ctypes.c_void_p(kernel32.GetStdHandle(-11))
        mode = ctypes.c_uint32()

        if not kernel32.GetConsoleMode(window, ctypes.byref(mode)):
            return False

        # 4 = let the window understand color codes
        return bool(kernel32.SetConsoleMode(window, mode.value | 4))
    except Exception:
        return False


COLOR_CODES = {
    "red": 91, "green": 92, "yellow": 93, "blue": 94, "pink": 95, "cyan": 96, "white": 97,
}


def window_shows_colors():
    return (
        PROGRESS_COLORS and bool(sys.stdout) and sys.stdout.isatty()
        and "idlelib" not in sys.modules and colors_work()
    )


def paint(text, color):
    """The text in a color, or as it is when the window can't show colors."""
    code = COLOR_CODES.get(str(color).strip().lower())
    return f"\x1b[{code}m{text}\x1b[0m" if code and window_shows_colors() else text


def print_bar(character, empty_line_first=False):
    """The bar above or below a title: ===================================="""
    if empty_line_first:
        print()
    print(paint(character * 36, BAR_COLOR))


class ProgressBar:
    """[##########----------]  50%  6 of 12 songs
    Use it with 'with', and log() instead of print() while it is on screen."""

    current = None

    def __init__(self, total, unit):
        self.total = max(1, total)
        self.count = total
        self.unit = unit
        self.finished = 0
        self.done = 0       # can be a fraction: 2.5 is two and a half songs
        self.width = 0      # characters on screen now
        self.drawn = 0
        # Only in a real window: elsewhere every step would become a new line
        self.visible = (
            total > 0 and bool(sys.stdout) and sys.stdout.isatty()
            and "idlelib" not in sys.modules
        )
        self.colored = self.visible and window_shows_colors()

    def __enter__(self):
        with print_lock:
            if self.visible:
                ProgressBar.current = self
                self.draw()
        return self

    def __exit__(self, *error):
        with print_lock:
            if ProgressBar.current is self:
                self.erase()
                ProgressBar.current = None

    def text(self):
        part = min(1, self.done / self.total)
        filled = int(part * 30)
        return (
            f"  [{'#' * filled}{'-' * (30 - filled)}] {int(part * 100):3d}%"
            f"  {self.finished} of {self.count} {self.unit}"
        )

    def paint(self, text):
        """Yellow at the start, blue from one third, green from two thirds."""
        if not self.colored:
            return text

        part = self.done / self.total
        color = "93" if part < 1 / 3 else "96" if part < 2 / 3 else "92"
        text = re.sub(r"#+", lambda m: f"\x1b[{color}m{m.group()}\x1b[0m", text, count=1)
        text = re.sub(r"-+", lambda m: f"\x1b[90m{m.group()}\x1b[0m", text, count=1)
        return re.sub(r"\d+%", lambda m: f"\x1b[{color}m{m.group()}\x1b[0m", text, count=1)

    def draw(self):
        # One line only: a bar that wraps can't be erased
        text = self.text()[:max(10, shutil.get_terminal_size().columns - 1)]
        print("\r" + self.paint(text) + " " * (self.width - len(text)), end="", flush=True)
        self.width = len(text)
        self.drawn = time.time()

    def erase(self):
        print("\r" + " " * self.width + "\r", end="", flush=True)
        self.width = 0

    def set(self, done, finished=None):
        self.finished = int(done) if finished is None else finished

        if done == self.done:
            return

        self.done = done

        if self.visible and (time.time() - self.drawn > 0.1 or done >= self.total):
            with print_lock:
                if ProgressBar.current is self:
                    self.draw()


def with_progress(items, unit):
    """Go through the items while a progress bar shows how far it is."""
    items = list(items)

    with ProgressBar(len(items), unit) as bar:
        for index, item in enumerate(items):
            bar.set(index)
            yield item


# ==========================================
# COOKIES (for YouTube's bot check)
# ==========================================

def detect_browser():
    """Find a browser installed on this PC. Firefox first, because sharing
    cookies from Chrome/Edge on Windows can fail while the browser is open."""

    local = os.environ.get("LOCALAPPDATA", "")
    roaming = os.environ.get("APPDATA", "")

    candidates = [
        ("firefox", Path(roaming) / "Mozilla" / "Firefox" / "Profiles"),
        ("chrome", Path(local) / "Google" / "Chrome" / "User Data"),
        ("edge", Path(local) / "Microsoft" / "Edge" / "User Data"),
        ("brave", Path(local) / "BraveSoftware" / "Brave-Browser" / "User Data"),
    ]

    for name, path in candidates:
        if str(path) and path.is_dir():
            return name

    return ""


def cookie_files():
    """The cookie files that exist, in the order they are used."""
    files = []

    for name in COOKIE_NAMES:
        stem = name[:-len(".txt")]
        # Also accept 'cookies' for 'cookie', and the hidden double ending that
        # Windows makes when you rename a file (cookie.txt.txt)
        plural = stem.replace("cookie", "cookies", 1)

        for option in (name, f"{name}.txt", f"{plural}.txt", f"{plural}.txt.txt"):
            if (COOKIES_FOLDER / option).is_file():
                files.append(COOKIES_FOLDER / option)
                break

    if not files and OLD_COOKIES_FILE.is_file():
        files.append(OLD_COOKIES_FILE)

    return files


def current_cookie_file():
    """The cookie file to use now, or None when there are none."""
    files = cookie_files()

    for file in files:
        if file.name == COOKIE_STATE["name"]:
            return file

    return files[0] if files else None


def switch_cookies(used):
    """After a bot check: go to the next cookie file.
    Returns True to try again right away, or False when every file has failed
    and it is time to wait (the first file is then next)."""
    with COOKIE_LOCK:
        files = cookie_files()
        names = [file.name for file in files]
        now = current_cookie_file()

        # Another download already switched while this one was busy
        if now and used and used != now.name:
            return True

        if len(files) > 1:
            COOKIE_STATE["failed"].add(now.name)
            start = names.index(now.name)

            for name in names[start + 1:] + names[:start]:
                if name not in COOKIE_STATE["failed"]:
                    COOKIE_STATE["name"] = name

                    if COOKIE_STATE["rounds"] < 1:
                        log(f"  {now.name} did not get past YouTube. Switching to {name}.")

                    return True

        # All of them failed: start over with the first one after the wait
        COOKIE_STATE["failed"].clear()
        COOKIE_STATE["rounds"] += 1
        COOKIE_STATE["name"] = names[0] if names else ""
        return False


def cookies_work():
    """A download worked, so this cookie file is fine. Keep using it."""
    with COOKIE_LOCK:
        COOKIE_STATE["failed"].clear()
        COOKIE_STATE["rounds"] = 0


def show_cookie_files():
    """Startup check: which cookie files were found, and what looks wrong."""
    files = cookie_files()

    if files and files[0] != OLD_COOKIES_FILE:
        print("Cookie files, in this order: " + ", ".join(f.name for f in files))
        missing = len(COOKIE_NAMES) - len(files)

        if missing:
            print(f"Note: {missing} of the {len(COOKIE_NAMES)} cookie files were not found in\n"
                  f"{COOKIES_FOLDER}\n(expected: {', '.join(COOKIE_NAMES)})")
    else:
        print(f"Note: no cookie files were found in\n{COOKIES_FOLDER}\n"
              f"(expected: {', '.join(COOKIE_NAMES)})")

    seen = {}

    for file in files:
        try:
            text = file.read_text(encoding="utf-8", errors="replace").strip()
        except OSError as error:
            print(f"Note: {file.name} can't be read ({error}).")
            continue

        if "youtube.com" not in text:
            print(f"Note: {file.name} has no YouTube cookies in it. Export it again.")
        elif text in seen:
            print(f"Note: {file.name} is a copy of {seen[text]}, so it can't help as a backup.")

        seen.setdefault(text, file.name)


def cookie_args():
    """Extra yt-dlp options that pass the cookies along."""
    file = current_cookie_file()
    COOKIE_USED.name = file.name if file else ""

    if file:
        return ["--cookies", str(file)]

    if ACTIVE_BROWSER and not FLAGS["cookies_failed"]:
        return ["--cookies-from-browser", ACTIVE_BROWSER]

    return []


def cookie_status():
    file = current_cookie_file()

    if file:
        return f"cookie file ({file.name})"

    if ACTIVE_BROWSER and FLAGS["cookies_failed"]:
        return f"none ({ACTIVE_BROWSER} cookies could not be read)"

    if ACTIVE_BROWSER:
        return f"{ACTIVE_BROWSER} browser cookies"

    return "none"


def browser_cookies_in_use():
    """True when yt-dlp is reading cookies straight from a browser."""
    if current_cookie_file():
        return False

    return bool(ACTIVE_BROWSER) and not FLAGS["cookies_failed"]


def is_cookie_error(text):
    """Did yt-dlp fail because it could not read the browser's cookies?"""
    text = str(text or "")

    markers = (
        "DPAPI",
        "Failed to decrypt",
        "cookie database",
        "cookies database",
        "Could not copy",
    )

    return any(marker in text for marker in markers)


def disable_browser_cookies():
    """Stop using browser cookies (they can't be read) and carry on without."""
    with COOKIE_LOCK:
        if FLAGS["cookies_failed"]:
            return

        FLAGS["cookies_failed"] = True

        log(
            f"\n  Could not read the {ACTIVE_BROWSER} browser cookies "
            "(Windows blocks this for Edge and Chrome).\n"
            "  Continuing without cookies. If YouTube asks for a sign-in, "
            "use Firefox\n"
            "  or put a cookie.txt file in the Cookies folder.\n"
        )


def run_and_watch(command, on_percent, **kwargs):
    """Like subprocess.run, but tells on_percent how far the download is."""
    lines = []

    with subprocess.Popen(command, **kwargs) as process:
        for line in process.stdout:
            match = re.match(r"\[download\]\s+([\d.]+)%", line)

            if match:
                on_percent(float(match.group(1)))
            else:
                lines.append(line)

    return subprocess.CompletedProcess(command, process.returncode, "".join(lines), "")


def run_ytdlp(build_command, on_percent=None, **kwargs):
    """Run yt-dlp. If the browser cookies can't be read, retry without them."""
    def run():
        if on_percent:
            return run_and_watch(build_command(), on_percent, **kwargs)
        return subprocess.run(build_command(), **kwargs)

    result = run()

    text = (result.stdout or "") + (result.stderr or "")

    if (
        result.returncode != 0
        and browser_cookies_in_use()
        and is_cookie_error(text)
    ):
        disable_browser_cookies()
        result = run()

    return result


# ==========================================
# AUTOMATIC RETRIES
# ==========================================

# These are not the song's fault, so the script never gives up on them
KEEP_TRYING = ("rate", "bot", "cookies", "network")


def failure_kind(text):
    """Why did it fail?
    'rate' / 'bot'   YouTube is blocking: keep trying
    'cookies'        the cookie file is damaged: keep trying, like 'bot'
    'network'        the internet or YouTube is down: keep trying
    'never'          this song can't be downloaded: skip it
    'other'          anything else: try a few times, then skip it"""
    text = str(text or "")
    errors = [line for line in text.splitlines() if line.startswith("ERROR")]
    text = ("\n".join(errors) or text).lower().replace("\u2019", "'")

    kinds = (
        ("bot", ("not a bot",)),
        ("cookies", ("netscape format", "invalid netscape")),
        ("rate", (
            "rate-limited", "rate limited", "http error 429", "http 429",
            "too many requests", "try again later",
        )),
        ("never", (
            "private video", "video is private", "has been removed",
            "no longer available", "been terminated", "in your country",
            "in your location", "copyright", "members-only", "members only",
            "join this channel", "premium members", "confirm your age",
            "requires payment", "drm protected",
        )),
        ("network", (
            "getaddrinfo", "name resolution", "failed to resolve", "timed out",
            "connection reset", "connection aborted", "connection refused",
            "connection broken", "network is unreachable", "remote end closed",
            "incompleteread", "winerror 100", "unexpected_eof",
            "http error 5", "http 5",
        )),
    )

    for kind, markers in kinds:
        if any(marker in text for marker in markers):
            return kind

    return "other"


def pause_before_retry(kind, what, attempt):
    """Wait RETRY_SECONDS. After a bot check, switch to the next cookie file
    instead, and only wait when all of them have failed.
    Returns False when the user pressed Ctrl+C."""
    if kind in ("bot", "cookies"):
        if switch_cookies(getattr(COOKIE_USED, "name", "")):
            return not FLAGS["stopped"]

        # Count full rounds, not single files
        attempt = max(1, COOKIE_STATE["rounds"])

    reasons = {
        "rate": "YouTube is rate-limiting this connection",
        "bot": "YouTube asked for a sign-in (bot check)",
        "cookies": "The cookie file is not a valid cookies.txt export",
        "network": "No answer from YouTube or the internet",
    }

    # A long block means many tries, so don't fill the window with them
    if attempt <= 3 or attempt % 10 == 0:
        log(
            f"  [{time.strftime('%H:%M')}] {reasons.get(kind, 'Failed')}: {what}\n"
            f"      Try {attempt} failed. Trying again in {RETRY_SECONDS} seconds..."
        )

        if kind in ("bot", "cookies") and len(cookie_files()) > 1:
            log(f"      All cookie files failed. Going back to {current_cookie_file().name}.")

    if attempt == 1 and kind in ("rate", "bot"):
        log(
            "      The script keeps trying by itself. A block can last an hour or\n"
            "      more. Leave this window open, or press Ctrl+C to stop."
        )

    if attempt == 3 and kind in ("bot", "cookies"):
        log(
            "      Fresh cookies usually fix this. Replace the files in\n"
            f"      {COOKIES_FOLDER}\n"
            "      and the next try uses them. You don't need to restart."
        )

    end = time.time() + RETRY_SECONDS

    while time.time() < end and not FLAGS["stopped"]:
        time.sleep(min(1, max(0, end - time.time())))

    return not FLAGS["stopped"]


class RetryingYTMusic:
    """YTMusic that waits and tries again when a lookup fails."""

    def __init__(self, yt):
        self._yt = yt

    def once(self, name, *args):
        """Like a normal lookup, but an answer of 'not found' is accepted right
        away. Blocks and lost internet are still waited out."""
        return self._retrying(name, 1)(*args)

    def __getattr__(self, name):
        # Song lookups can do without an answer, so they are tried just once
        return self._retrying(name, 1 if name == "get_watch_playlist" else 3)

    def _retrying(self, name, limit):
        method = getattr(self._yt, name)

        if not callable(method):
            return method

        def call(*args, **kwargs):
            attempt = 0

            while True:
                try:
                    return method(*args, **kwargs)
                except Exception as error:
                    attempt += 1
                    kind = failure_kind(error)

                    if isinstance(error, (
                        requests.exceptions.ConnectionError,
                        requests.exceptions.Timeout,
                        requests.exceptions.ChunkedEncodingError,
                    )):
                        kind = "network"

                    # Anything else is probably permanent: only try a few times
                    if kind not in KEEP_TRYING and attempt >= limit:
                        raise

                    if not pause_before_retry(kind, "YouTube Music lookup", attempt):
                        raise KeyboardInterrupt from error

        return call


# ==========================================
# ARCHIVES
# ==========================================

def one_line(text):
    return " ".join(str(text).split())


# ---- "Other" archive: song ID only ----

def load_archive(path):
    """Return the set of video IDs in the Other archive."""
    ids = set()

    if not Path(path).is_file():
        return ids

    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            parts = line.split()
            if len(parts) >= 2 and parts[0] == "youtube":
                ids.add(parts[1])

    return ids


def archive_line(video_id, artist, album, title):
    return "youtube {} - {} - {} - {}".format(
        video_id, one_line(artist), one_line(album), one_line(title)
    )


# ---- Release archive: RELEASE ID + SONG ID ----
# Line format:
#   releaseID | playlistID | songID | Artist | Album | Title

def load_release_archive():
    """Return a set of (release_id, video_id) pairs already downloaded."""
    pairs = set()

    if not RELEASE_ARCHIVE.is_file():
        return pairs

    with open(RELEASE_ARCHIVE, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            parts = line.rstrip("\n").split(" | ", 3)
            if len(parts) >= 3:
                pairs.add((parts[0].strip(), parts[2].strip()))

    return pairs


def release_archive_line(release_id, playlist_id, video_id, artist, album, title):
    return " | ".join([
        one_line(release_id),
        one_line(playlist_id) or "-",
        one_line(video_id),
        one_line(artist),
        one_line(album),
        one_line(title),
    ])


def append_archive(path, lines):
    if not lines:
        return

    if Path(path).is_file():
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            known = {line.rstrip("\n") for line in f}
        lines = [line for line in lines if line not in known]

    with open(path, "ab+") as f:
        # A power cut can leave half a line at the end. Don't write behind it
        if f.seek(0, 2):
            f.seek(-1, 2)
            if f.read(1) != b"\n":
                f.write(b"\n")

        f.write("".join(line + "\n" for line in lines).encode("utf-8"))
        f.flush()
        os.fsync(f.fileno())   # really on the disk now, not only in memory


def replace_text_file(path, lines):
    """Write a whole list again. The old one stays until the new one is complete,
    so a crash can't leave it empty or cut in half."""
    path = Path(path)
    new = path.with_name(path.name + ".new")

    with open(new, "wb") as f:
        f.write("".join(line + "\n" for line in lines).encode("utf-8"))
        f.flush()
        os.fsync(f.fileno())

    for attempt in range(8):
        try:
            os.replace(new, path)
            return
        except PermissionError:   # open in another program for a moment
            if attempt == 7:
                raise
            time.sleep(0.5)


# ---- Unfinished links (the failsafe) ----
# Links are written here before their download starts and removed when they are
# done. Whatever closes the script, the next start knows what was left.

def read_unfinished_links():
    try:
        text = UNFINISHED_FILE.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []

    links = [line.replace("\0", "").strip() for line in text.splitlines()]
    return list(dict.fromkeys(link for link in links if link))


def add_unfinished_links(links):
    try:
        append_archive(UNFINISHED_FILE, [one_line(link) for link in links])
    except OSError as error:
        print(f"Note: the download progress could not be saved ({error}).")


def remove_unfinished_links(links):
    done = {one_line(link) for link in links}
    left = [link for link in read_unfinished_links() if link not in done]

    try:
        if left:
            replace_text_file(UNFINISHED_FILE, left)
        else:
            UNFINISHED_FILE.unlink(missing_ok=True)
    except OSError as error:
        print(f"Note: the list of unfinished links could not be updated ({error}).")


def only_window():
    """True when no other window of this script is open. The lock goes away by
    itself when the script stops, also after a crash."""
    global RUN_LOCK

    try:
        WORK_FOLDER.mkdir(parents=True, exist_ok=True)
        RUN_LOCK = open(WORK_FOLDER / "running.lock", "a+b")
        RUN_LOCK.seek(0)

        if msvcrt:
            msvcrt.locking(RUN_LOCK.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(RUN_LOCK, fcntl.LOCK_EX | fcntl.LOCK_NB)

        return True
    except OSError:
        return False


def continue_unfinished(yt):
    """At the start: were downloads cut off last time? Offer to finish them."""
    alone = only_window()   # always, so that a second window can see this one
    links = read_unfinished_links()

    # Another open window may be downloading these right now
    if not links or not alone:
        return

    folders = {link_key(entry["link"]): entry["folder"] for entry in read_saved_links()}
    names = {}
    print("\nThe script was closed before these downloads were finished:\n")

    for index, link in enumerate(links, 1):
        folder = folders.get(link_key(link))
        if folder:
            names[link] = f"{folder}  ({link})"
        if index <= 15:
            print(f"  {index}) {names.get(link, link)}")

    if len(links) > 15:
        print(f"  ... and {len(links) - 15} more")

    print("\nFinished songs are kept. Only what is missing is downloaded.")

    while True:
        answer = input("Continue these downloads? (y/n, Enter = yes): ").strip().lower()

        if answer in ("", "y", "yes"):
            process_links(links, yt, names)
            return
        if answer in ("n", "no"):
            remove_unfinished_links(links)
            print("Okay, they are taken off the list. The finished songs are kept.")
            return


# ---- Saved links ----
# Line format:
#   Artist folder | artist ID | link

def read_saved_links():
    entries = []

    if not LINKS_ARCHIVE.is_file():
        return entries

    with open(LINKS_ARCHIVE, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            raw = line.rstrip("\n")
            parts = raw.split(" | ", 2)

            if len(parts) == 3:
                entries.append({
                    "raw": raw,
                    "folder": parts[0].strip(),
                    "artist_id": parts[1].strip().strip("-") and parts[1].strip(),
                    "link": parts[2].strip(),
                })

    return entries


def link_key(link):
    """The link without the parts that change every time it is shared."""
    return re.sub(r"(?<=[?&])(?:si|drli|feature)=[^&]*&?", "", link).rstrip("?&/")


def remember_artist(artist_folder, artist_id):
    """Called when music of this artist is in the folder: keep the pasted link,
    and get the artist's photo if there is none yet."""
    save_link(artist_folder, artist_id)

    if ARTIST_PHOTOS and artist_id and artist_folder not in PHOTO_TRIED:
        PHOTO_TRIED.add(artist_folder)

        if save_artist_photo(DOWNLOAD_ROOT / artist_folder, artist_id) == "saved":
            print(f"Saved a photo of {artist_folder}.")


def save_link(artist_folder, artist_id):
    """Remember the pasted link. Called once its music is in the folder."""
    link = one_line(CURRENT["link"])

    if not link:
        return

    try:
        for entry in read_saved_links():
            if (
                entry["folder"].casefold() == artist_folder.casefold()
                and (
                    link_key(entry["link"]) == link_key(link)
                    # The same artist page, written as @name or as a channel ID
                    or (
                        artist_id and entry["artist_id"] == artist_id
                        and is_artist_link(entry["link"]) and is_artist_link(link)
                    )
                )
            ):
                return

        append_archive(
            LINKS_ARCHIVE, [" | ".join([artist_folder, artist_id or "-", link])]
        )
    except OSError as error:
        print(f"Could not save the link: {error}")


def name_for_folder(artist_id, name):
    """Keep using the folder this artist already has, even if YouTube Music
    now spells the name differently."""
    for entry in read_saved_links():
        folder = entry["folder"]

        if (
            artist_id
            and entry["artist_id"] == artist_id
            and not folder.startswith("@")
            and (DOWNLOAD_ROOT / folder).is_dir()
        ):
            same = clean_name(name).casefold() == folder.casefold()
            return name if same else folder

    return name


# ==========================================
# GENERAL HELPERS
# ==========================================

def clean_name(name):
    name = re.sub(r'[<>:"/\\|?*]', "_", str(name))
    return name.strip(" .") or "Unknown"


def clean_artist(name):
    """Remove the ' - Topic' that YouTube adds to auto-generated channels."""
    name = re.sub(r"\s*-\s*Topic\s*$", "", str(name or ""), flags=re.IGNORECASE)
    return name.strip() or "Unknown Artist"


def clean_or_blank(name):
    """Like clean_artist, but gives '' instead of 'Unknown Artist' when empty."""
    name = str(name or "").strip()
    return clean_artist(name) if name else ""


def names_from(artists):
    """Turn a list of artist dicts into 'Name1, Name2'."""
    if not artists:
        return ""
    return ", ".join(
        clean_artist(a.get("name", "")) for a in artists if a.get("name")
    )


def artist_names(track):
    """The artist names listed on a track, as a plain list."""
    return [
        clean_artist(a.get("name"))
        for a in (track.get("artists") or [])
        if a.get("name")
    ]


def merge_artists(original, *lists):
    """The original artist first, then everyone else, without repeats.
    Example: ('LISA', ['LISA', 'Megan Thee Stallion']) -> ['LISA', 'Megan Thee Stallion']"""
    result = []
    seen = set()

    for name in [original] + [n for names in lists for n in names]:
        name = str(name or "").strip()
        key = re.sub(r"\W+", "", name).lower()

        if name and key not in seen:
            seen.add(key)
            result.append(name)

    # 'Various Artists' is not a performer, so it is only used when alone
    performers = [name for name in result if name.casefold() != "various artists"]
    return performers or result


def artist_style():
    """'all' or 'main', see ARTIST_STYLE_FILE."""
    try:
        text = ARTIST_STYLE_FILE.read_text(encoding="utf-8").strip().lower()
    except OSError:
        return "all"

    return "main" if text == "main" else "all"


def artist_text(names, style=None):
    """What goes in the Artist tag of a song by these artists."""
    return names[0] if (style or artist_style()) == "main" else ", ".join(names)


def put_artists(tags, names, style=None):
    """Write the artists of a song: the normal Artist tag, plus the ARTISTS tag
    that lists them one by one. Music servers such as Navidrome use that list, so
    'LISA, Megan Thee Stallion' is not mistaken for one artist with a long name."""
    tags.setall("TPE1", [TPE1(encoding=3, text=artist_text(names, style))])
    tags.delall("TXXX:ARTISTS")
    tags.add(TXXX(encoding=3, desc="ARTISTS", text=list(names)))


def listed_artists(tags):
    """The names in the ARTISTS tag, or []."""
    frames = tags.getall("TXXX:ARTISTS") if tags is not None else []
    return [str(name) for name in frames[0].text if str(name).strip()] if frames else []


def split_artists(text, main=""):
    """'LISA, Megan Thee Stallion' -> ['LISA', 'Megan Thee Stallion'].
    A main artist with a comma in the name (Tyler, The Creator) stays whole."""
    text = str(text or "").strip()

    if main and text.casefold() == main.casefold():
        return [main]

    if main and text.casefold().startswith(main.casefold() + ", "):
        return [main] + split_artists(text[len(main) + 2:])

    parts = [p.strip() for p in re.split(r"\s*;\s*|,\s+(?!The Creator\b)", text)]
    return [part for part in parts if part]


def lookup_track_artists(video_id, yt=None):
    """All artists YouTube Music lists for a song (main artist and features).
    The album page often leaves features out, so each song is looked up."""
    yt = yt or YT_CLIENT

    if not yt or not video_id:
        return []

    if video_id in ARTIST_CACHE:
        return ARTIST_CACHE[video_id]

    names = []

    try:
        info = yt.get_watch_playlist(videoId=video_id, limit=1)
        found = info.get("tracks") or []

        if found and found[0].get("videoId") == video_id:
            names = [
                clean_artist(a.get("name"))
                for a in (found[0].get("artists") or [])
                if a.get("name")
            ]
    except Exception:
        names = []

    ARTIST_CACHE[video_id] = names
    return names


def normalize(text):
    return re.sub(r"\W+", "", str(text or "")).lower()


# ---- English titles ----

def has_latin(text):
    """Contains at least one letter from the Latin alphabet (A-Z, accents...)."""
    return any(c.isalpha() and ord(c) <= 0x024F for c in str(text))


def has_non_latin(text):
    """Contains at least one letter from another script (Japanese, Korean...)."""
    return any(c.isalpha() and ord(c) > 0x024F for c in str(text))


def english_title(title):
    """Keep only the English / romanized part of a bilingual title.

    '夜のピエロ - Yoru No Pierrot'  ->  'Yoru No Pierrot'
    '花火 (Fireworks)'              ->  'Fireworks'
    'Freedom'                       ->  'Freedom'   (unchanged)
    '狂言'                          ->  '狂言'       (nothing English to keep)
    """
    title = str(title or "").strip()

    if not ENGLISH_TITLES_ONLY or not title or not has_non_latin(title):
        return title

    # Pattern: 'native text (English text)'
    match = re.fullmatch(r"(.+?)\s*[\(（]([^\(\)（）]+)[\)）]", title)
    if match:
        native, english = match.group(1), match.group(2)
        if has_non_latin(native) and not has_latin(native) and has_latin(english):
            return english.strip()

    # Pattern: 'native text - English text' (also / and |)
    parts = [p.strip() for p in re.split(r"\s+[-–—/|]\s+", title) if p.strip()]

    # Drop the parts that are ONLY non-Latin text
    kept = [p for p in parts if has_latin(p) or not has_non_latin(p)]

    if not kept or kept == parts:
        return title

    return " - ".join(kept)


def ask(prompt, default):
    """Ask a question; pressing Enter accepts the suggested answer."""
    answer = input(f"{prompt} [{default}]: ").strip()
    return answer or default


def wait_for_edit(seconds=COUNTDOWN_SECONDS):
    """Countdown. Returns True if the user pressed a key to EDIT,
    False if time ran out or they pressed Enter to accept."""

    if msvcrt is None:
        answer = input("Press Enter to accept, or type E and Enter to edit: ")
        return answer.strip().lower() == "e"

    # Throw away any stray key presses from earlier
    while msvcrt.kbhit():
        msvcrt.getwch()

    end = time.time() + seconds

    while True:
        remaining = end - time.time()

        if remaining <= 0:
            break

        print(
            f"\r  Continuing automatically in {int(remaining) + 1}s "
            "(press any key to edit, Enter to accept now)   ",
            end="",
            flush=True,
        )

        if msvcrt.kbhit():
            key = msvcrt.getwch()

            # Special keys (arrows etc.) send a second character
            if key in ("\x00", "\xe0") and msvcrt.kbhit():
                msvcrt.getwch()

            print("\r" + " " * 90 + "\r", end="")
            return key not in ("\r", "\n")

        time.sleep(0.1)

    print("\r" + " " * 90 + "\r", end="")
    return False


def get_video_id(link):
    match = re.search(r"[?&]v=([\w-]{11})", link)
    return match.group(1) if match else None


def get_album_browse_id(link, yt):
    """Turn an album/single/EP link into a YouTube Music album ID (or None)."""

    match = re.search(r"(MPREb_[\w-]+)", link)
    if match:
        return match.group(1)

    match = re.search(r"list=(OLAK5uy_[\w-]+)", link)
    if match:
        browse_id = yt.get_album_browse_id(match.group(1))
        if browse_id:
            return browse_id
        raise ValueError("Could not find that album from the link.")

    return None


def is_artist_link(link):
    return bool(re.search(r"UC[\w-]{20,}", link) or re.search(r"/@[^/]+", link))


# ==========================================
# ARTIST LOOKUP
# ==========================================

def handle_to_channel_id(handle):
    """Turn an @handle into a channel ID (UC...) by loading its page.
    Returns (channel ID or None, error text)."""

    patterns = (
        r'<link rel="canonical" href="https://www\.youtube\.com/channel/(UC[\w-]{22})"',
        r'"externalId":"(UC[\w-]{22})"',
        r'"channelId":"(UC[\w-]{22})"',
    )
    problems = []

    for base in ("https://www.youtube.com/@", "https://music.youtube.com/@"):
        try:
            request = urllib.request.Request(
                base + handle,
                headers={
                    "User-Agent": (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/120.0 Safari/537.36"
                    ),
                    "Accept-Language": "en-US,en;q=0.9",
                },
            )
            with urllib.request.urlopen(request, timeout=20) as response:
                html = response.read().decode("utf-8", errors="replace")

            for pattern in patterns:
                match = re.search(pattern, html)
                if match:
                    return match.group(1), ""

        except Exception as error:
            problems.append(str(error))

    # Backup method: ask yt-dlp
    try:
        result = run_ytdlp(
            lambda: [
                str(YT_DLP),
                "--flat-playlist",
                "--playlist-items", "1",
                "--print", "%(channel_id)s",
            ] + cookie_args() + [
                f"https://www.youtube.com/@{handle}",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
        match = re.search(r"(UC[\w-]{22})", result.stdout)
        if match:
            return match.group(1), ""
        problems.append(result.stderr or "")
    except Exception as error:
        problems.append(str(error))

    return None, "\n".join(problems)


def search_artist_by_name(yt, name):
    results = yt.search(name, filter="artists", limit=10)

    if not results:
        raise ValueError(f'No artists found for "{name}".')

    print("\nMatching artists:\n")
    for i, result in enumerate(results, 1):
        print(f"{i}. {result.get('artist', result.get('title', 'Unknown Artist'))}")

    while True:
        choice = input("\nSelect artist number: ").strip()
        if choice.isdigit() and 1 <= int(choice) <= len(results):
            return results[int(choice) - 1]["browseId"]
        print("Invalid selection.")


def find_artist(url, yt):
    url = url.strip().split("?")[0].rstrip("/")

    match = re.search(r"(UC[\w-]{20,})", url)
    if match:
        return match.group(1)

    match = re.search(r"/@([^/]+)", url)
    if match:
        handle = match.group(1)
        print(f"\nLooking up @{handle}...")

        attempt = 0

        while True:
            attempt += 1
            channel_id, problem = handle_to_channel_id(handle)

            if channel_id:
                return channel_id

            kind = failure_kind(problem)

            if kind not in KEEP_TRYING and attempt >= 3:
                break

            if not pause_before_retry(kind, f"looking up @{handle}", attempt):
                raise KeyboardInterrupt

        # Don't hold up the other links with a question nobody may see
        if FLAGS["several_links"]:
            raise ValueError(f"@{handle} was not found.")

        print("\nCould not find that handle automatically.")
        name = input("Type the artist's name to search instead: ").strip()
        if not name:
            raise ValueError("No artist name entered.")
        return search_artist_by_name(yt, name)

    raise ValueError("Unsupported artist link.")


def get_section_releases(yt, artist, key):
    """Releases from ONE section of the artist page ('albums' or 'singles').
    Nothing else on the page (videos, appears-on, etc.) is ever scanned."""
    section = artist.get(key) or {}
    inline = section.get("results") or []

    if section.get("browseId"):
        try:
            full = yt.get_artist_albums(
                section["browseId"], section.get("params"), limit=None
            )
            if full:
                return full
        except Exception as error:
            print(f"Could not load full {key} list ({error}). Using inline results.")

    return inline


# ==========================================
# ALBUM ARTWORK
# Every release gets one picture:  Art Covers \ Artist \ Album name.jpg
# Sources, in this order:
#   1. MusicBrainz / Cover Art Archive  (the original front cover)
#   2. Apple / iTunes                   (the largest size available)
#   3. YouTube thumbnail                (last resort)
# The same picture is then put inside the MP3 files of that release.
# ==========================================

ARTWORK_USER_AGENT = "YTMusicDownloader/1.0 (personal music library)"
ARTWORK_LAST_REQUEST = {}   # website -> time of the last search


def artwork_fetch(url, timeout=25):
    """Download a URL and return its bytes."""
    request = urllib.request.Request(
        url, headers={"User-Agent": ARTWORK_USER_AGENT}
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def artwork_search(url, seconds_apart):
    """Search MusicBrainz or Apple. Both refuse searches that come too quickly
    (errors 403, 429 and 503), so this keeps a pause between them and retries."""
    site = url.split("/")[2]

    for attempt in (1, 2, 3, 4):
        wait = ARTWORK_LAST_REQUEST.get(site, 0) + seconds_apart - time.time()
        if wait > 0:
            time.sleep(wait)

        try:
            return json.loads(artwork_fetch(url))
        except urllib.error.HTTPError as error:
            if error.code not in (403, 429, 503) or attempt == 4:
                raise
            time.sleep(2 * attempt * seconds_apart)
        finally:
            ARTWORK_LAST_REQUEST[site] = time.time()


def image_extension(data):
    """'.jpg', '.png', '.webp' or '.gif' for a real picture, otherwise ''."""
    if len(data) < 1024:
        return ""
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return ".gif"
    return ""


def image_size(data):
    """(width, height) of a JPG, PNG or GIF, or None when it can't be read."""
    kind = image_extension(data)

    if kind == ".png":
        return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")

    if kind == ".gif":
        return int.from_bytes(data[6:8], "little"), int.from_bytes(data[8:10], "little")

    if kind != ".jpg":
        return None

    # Walk through the JPG's blocks until the one that holds the size
    pos = 2

    while pos + 9 < len(data):
        if data[pos] != 0xFF:
            return None

        marker = data[pos + 1]

        if marker == 0xFF:
            pos += 1
        elif 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            return (
                int.from_bytes(data[pos + 7:pos + 9], "big"),
                int.from_bytes(data[pos + 5:pos + 7], "big"),
            )
        else:
            pos += 2 + int.from_bytes(data[pos + 2:pos + 4], "big")

    return None


def cover_too_big(data):
    size = image_size(data)

    if size:
        return max(size) > ARTWORK_MAX_SIZE

    # A picture type whose size isn't read here (WebP): let FFmpeg handle it
    return bool(image_extension(data))


def limit_cover(data):
    """The same picture, at most ARTWORK_MAX_SIZE wide and high. The whole picture
    is kept (scaled, not cropped). Smaller pictures are not changed."""
    return ffmpeg_to_jpg(data, max_size=ARTWORK_MAX_SIZE) if cover_too_big(data) else data


def ffmpeg_to_jpg(data, square=False, max_size=None):
    """Convert picture bytes to JPG bytes with FFmpeg.
    square crops the sides off a wide thumbnail; max_size shrinks big pictures."""
    filters = []

    if square:
        filters.append("crop='min(iw,ih)':'min(iw,ih)'")
    if max_size:
        filters.append(
            f"scale='min({max_size},iw)':'min({max_size},ih)'"
            ":force_original_aspect_ratio=decrease"
        )
    filters.append("format=yuvj420p")

    # Work in the Windows temp folder, so nothing half-made lands in Art Covers
    with tempfile.TemporaryDirectory() as temp:
        source = Path(temp) / f"source{image_extension(data) or '.jpg'}"
        output = Path(temp) / "cover.jpg"
        source.write_bytes(data)

        result = subprocess.run(
            [
                str(FFMPEG), "-hide_banner", "-loglevel", "error", "-y",
                "-i", str(source), "-vf", ",".join(filters),
                "-frames:v", "1", "-q:v", "2", str(output),
            ],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", timeout=120,
        )

        if result.returncode != 0 or not output.is_file():
            raise RuntimeError(f"FFmpeg could not convert it: {result.stdout.strip()[-300:]}")

        return output.read_bytes()


def artwork_title_key(title):
    """Title used for comparing: ignores case, symbols, '(feat. ...)' and
    Apple's '- Single'."""
    title = re.sub(r"\s+-\s+(single|ep)\s*$", "", str(title or ""), flags=re.IGNORECASE)
    title = re.sub(r"\s*[\(\[]\s*(?:feat|ft)\b[^\)\]]*[\)\]]", "", title, flags=re.IGNORECASE)
    return normalize(title)


def artwork_titles(job):
    """The names this release can be listed under (English and original)."""
    raw = str(job.get("raw_title") or "").strip()
    titles = [str(job.get("album_title") or "").strip(), raw]

    # '夜のピエロ - Yoru No Pierrot' is often listed as just '夜のピエロ'
    if has_non_latin(raw):
        titles += re.split(r"\s+[-–—/|]\s+", raw)
        match = re.fullmatch(r"(.+?)\s*[\(（][^\(\)（）]+[\)）]", raw)
        if match and not has_latin(match.group(1)):
            titles.append(match.group(1))

    return [t for t in dict.fromkeys(t.strip() for t in titles) if artwork_title_key(t)]


def same_artwork_artist(wanted, listed):
    """Is the wanted artist (one of) the listed artists?"""
    wanted_key = normalize(wanted)
    parts = re.split(r"\s*(?:,|&|/|;|\bfeat\.?|\bft\.?|\band\b|\bwith\b|\bx\b)\s*",
                     str(listed or ""), flags=re.IGNORECASE)
    return bool(wanted_key) and wanted_key in {normalize(p) for p in [listed] + parts}


def artwork_type_conflict(wanted, listed):
    """An album and a single can share a name but have different covers."""
    return {str(wanted or "").lower(), str(listed or "").lower()} == {"album", "single"}


def musicbrainz_covers(job):
    """Original front covers of the matching releases on MusicBrainz."""
    def quoted(text):
        return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'

    titles = artwork_titles(job)
    query = (
        "(" + " OR ".join(f"release:{quoted(t)}" for t in titles) + ")"
        + f" AND artist:{quoted(job['album_artist'])}"
    )
    data = artwork_search(
        "https://musicbrainz.org/ws/2/release/?fmt=json&limit=25&query="
        + quote_plus(query),
        seconds_apart=1.1,
    )

    keys = {artwork_title_key(t) for t in titles}
    releases = []
    groups = []

    for release in data.get("releases", []):
        credits = release.get("artist-credit") or []
        names = [c.get("name") for c in credits if isinstance(c, dict)]
        names += [
            (c.get("artist") or {}).get("name") for c in credits if isinstance(c, dict)
        ]
        group = release.get("release-group") or {}

        if (
            artwork_title_key(release.get("title")) not in keys
            or not any(same_artwork_artist(job["album_artist"], n) for n in names if n)
            or artwork_type_conflict(job.get("release_type"), group.get("primary-type"))
        ):
            continue

        releases.append(release["id"])
        if group.get("id") and group["id"] not in groups:
            groups.append(group["id"])

    # The release group knows which of its releases has a front cover
    for group_id in groups[:3]:
        yield [f"https://coverartarchive.org/release-group/{group_id}/front"]
    for release_id in releases[:3]:
        yield [f"https://coverartarchive.org/release/{release_id}/front"]


def itunes_covers(job):
    """Large covers of the matching albums on Apple / iTunes."""
    titles = artwork_titles(job)
    keys = {artwork_title_key(t) for t in titles}

    for title in titles[:2]:
        data = artwork_search(
            "https://itunes.apple.com/search?media=music&entity=album&limit=25&term="
            + quote_plus(f"{job['album_artist']} {title}"),
            seconds_apart=3,
        )

        for album in data.get("results", []):
            name = str(album.get("collectionName") or "")
            cover = album.get("artworkUrl100") or album.get("artworkUrl60")
            listed_type = "single" if re.search(r" - Single\s*$", name, re.IGNORECASE) else (
                "ep" if re.search(r" - EP\s*$", name, re.IGNORECASE) else "album"
            )

            if (
                not cover
                or artwork_title_key(name) not in keys
                or not same_artwork_artist(job["album_artist"], album.get("artistName"))
                or artwork_type_conflict(job.get("release_type"), listed_type)
            ):
                continue

            # Same picture, biggest size first
            yield [
                re.sub(r"/\d+x\d+[a-z]*(?:-\d+)?\.(\w+)$", rf"/{size}x{size}bb.\1", cover)
                for size in (3000, 1200, 600)
            ]


def youtube_covers(job):
    """The cover YouTube Music shows, then the video thumbnail."""
    thumbnails = [t for t in (job.get("thumbnails") or []) if t.get("url")]

    if thumbnails:
        best = max(thumbnails, key=lambda t: t.get("width") or 0)["url"]
        bigger = re.sub(r"=w\d+-h\d+", "=w1200-h1200", best)
        yield list(dict.fromkeys([bigger, best]))

    for video_id in (job.get("video_ids") or [])[:1]:
        yield [
            f"https://i.ytimg.com/vi/{video_id}/{size}.jpg"
            for size in ("maxresdefault", "sddefault", "hqdefault")
        ]


ARTWORK_SOURCES = (
    ("MusicBrainz / Cover Art Archive", musicbrainz_covers),
    ("Apple / iTunes", itunes_covers),
    ("YouTube thumbnail", youtube_covers),
)


def find_artwork(job):
    """Try the sources in order. Returns JPG bytes, or None."""
    for source, get_covers in ARTWORK_SOURCES:
        problem = "no matching cover"

        try:
            for urls in get_covers(job):
                for url in urls:
                    try:
                        data = artwork_fetch(url)
                        kind = image_extension(data)

                        if not kind:
                            problem = "the download was not a picture"
                            continue

                        wide = "i.ytimg.com" in url

                        # JPGs are kept exactly as downloaded
                        if kind != ".jpg" or wide:
                            data = ffmpeg_to_jpg(data, square=wide)

                        print(f"  {source}: cover found.")
                        return data

                    except urllib.error.HTTPError as error:
                        if error.code != 404:   # 404 = this one has no cover
                            problem = str(error)
                    except Exception as error:
                        problem = str(error)
        except Exception as error:
            problem = f"lookup failed ({error})"

        print(f"  {source}: {problem}.")

    return None


def artwork_path(job):
    """Art Covers / Artist / Album name.jpg
    Singles, EPs and loose songs say so in the name, because they often have the
    same name as an album but a different cover."""
    label = {"single": " (Single)", "ep": " (EP)", "other": " (Other)"}.get(
        str(job.get("release_type") or "").lower(), ""
    )
    return (
        ARTWORK_FOLDER
        / clean_name(job["album_artist"])
        / f"{clean_name(job['album_title'])}{label}.jpg"
    )


def has_embedded_cover(mp3_path):
    """Return True when the MP3 already contains a picture."""
    tags = open_tags(mp3_path)
    return tags is not None and bool(tags.getall("APIC"))


def embed_cover(mp3_path, jpg):
    """Put the cover inside the MP3. The audio and other tags stay the same."""
    try:
        tags = ID3(mp3_path)
    except ID3NoHeaderError:
        tags = ID3()

    # Latin-1 text and the name 'Cover' are what most players understand
    tags.add(APIC(encoding=0, mime="image/jpeg", type=3, desc="Cover", data=jpg))
    tags.save(mp3_path, v2_version=3, v23_sep=None)


def cover_paths(files, artist, category, names=()):
    """Where the cover(s) of these songs are saved in Art Covers, whether or not
    the picture exists. names: extra album names, such as the release folder's."""
    labels = {"Singles & EPs": (" (Single)", " (EP)"), "Other": (" (Other)",)}.get(
        category, ("",)
    )
    pairs = [(artist, name) for name in names]

    for file in files:
        tags = open_tags(file)
        album = first_text(tags, "TALB")

        if album:
            pairs.append((artist, clean_name(album)))
            # Songs in Other can be in a folder named after the @handle
            if first_text(tags, "TPE2"):
                pairs.append((clean_name(first_text(tags, "TPE2")), clean_name(album)))

    return list(dict.fromkeys(
        ARTWORK_FOLDER / folder / f"{name}{label}.jpg"
        for folder, name in pairs for label in labels
    ))


def move_song_cover(old_covers, new_covers):
    """After the tags of a song in Other changed, rename its cover to match."""
    new = new_covers[-1] if new_covers else None

    for old in old_covers:
        if new and old.is_file() and old not in new_covers and not new.exists():
            new.parent.mkdir(parents=True, exist_ok=True)
            old.rename(new)


def path_key(path):
    """Windows ignores upper/lower case in names, so compare without it."""
    return str(path).casefold()


def covers_in_use():
    """The cover paths of everything that is in the Downloads folder now."""
    used = set()

    for artist in DOWNLOAD_ROOT.iterdir():
        if not artist.is_dir():
            continue

        for category in ("Albums", "Singles & EPs"):
            folder = artist / category
            for release in (folder.iterdir() if folder.is_dir() else ()):
                files = list(release.glob("*.mp3")) if release.is_dir() else []
                if files:
                    used.update(cover_paths(files, artist.name, category, [release.name]))

        used.update(cover_paths((artist / "Other").glob("*.mp3"), artist.name, "Other"))

    return {path_key(path) for path in used}


def delete_covers(paths, show=True):
    """Delete these covers, unless music that is still there uses them.
    Call it AFTER the music is deleted. Returns how many were deleted."""
    deleted = 0

    try:
        paths = [path for path in paths if path.is_file()]
        used = covers_in_use() if paths else set()
    except Exception as error:
        print(f"  Could not check the cover art: {error}")
        return 0

    for path in paths:
        if path_key(path) in used:
            continue

        try:
            path.unlink()
            deleted += 1

            if show:
                print(f"Deleted the cover art: {path.parent.name} > {path.name}")

            if not any(path.parent.iterdir()):
                path.parent.rmdir()
        except Exception as error:
            print(f"  Could not delete the cover {path.name}: {error}")

    return deleted


def add_release_artwork(job, files):
    """Save the release's cover in the Art Covers folder, and put it inside every
    file that has no cover yet. Never stops the music download."""
    if not ARTWORK_ENABLED or not files:
        return

    try:
        path = artwork_path(job)
        have_cover = path.is_file() and path.stat().st_size > 1024
        missing = [f for f in files if not has_embedded_cover(f)]

        if have_cover and not missing:
            return

        if not FFMPEG:
            print("Artwork skipped: FFmpeg was not found. Install it or add it to PATH.")
            return

        if have_cover:
            jpg = limit_cover(path.read_bytes())
        else:
            print(f"Searching cover art for: {job['album_artist']} - {job['album_title']}")
            jpg = find_artwork(job)

            if not jpg:
                print("  No cover art found. It will be tried again next time.")
                return

            jpg = limit_cover(jpg)

            # Written straight to its final name: no temporary file to rename
            path.parent.mkdir(parents=True, exist_ok=True)
            try:
                path.write_bytes(jpg)
                print(f"  Saved: {path}")
            except OSError as error:
                print(f"  Could not save {path}: {error}")
                path.unlink(missing_ok=True)

        if missing:
            done = 0

            for file in missing:
                try:
                    embed_cover(file, jpg)
                    done += 1
                except Exception as error:
                    print(f"  Could not add the cover to {file.name}: {error}")

            print(f"  Cover added to {done} of {len(missing)} MP3 file(s).")

    except Exception as error:
        print(f"  Artwork problem: {error}")


# ==========================================
# TAGGING (each song gets its tags and name as soon as it is downloaded)
# ==========================================

def write_tags(path, track, job, number, video_id):
    try:
        tags = ID3(path)
    except ID3NoHeaderError:
        tags = ID3()

    title = track.get("title") or "Unknown Track"

    tags.add(TIT2(encoding=3, text=title))
    put_artists(tags, merge_artists("", artist_names(track)) or [job["album_artist"]])
    tags.add(TPE2(encoding=3, text=job["album_artist"]))
    tags.add(TALB(encoding=3, text=job["album_title"]))
    # Plain number (1, 2, 3). The "1/9" form confuses some MP3 players.
    tags.add(TRCK(encoding=3, text=str(number)))

    if job["year"]:
        tags.add(TDRC(encoding=3, text=str(job["year"])))

    # Hidden tags: lets the script find this song's archive line exactly
    tags.add(TXXX(encoding=3, desc="YTID", text=video_id))

    if job.get("release_id"):
        tags.add(TXXX(encoding=3, desc="YTREL", text=job["release_id"]))

    tags.save(path, v2_version=3, v23_sep=None)


def rename_song(source, target):
    """Rename a file. A music server or virus scanner can hold a new file for a
    moment, so try for a few seconds."""
    for attempt in range(8):
        try:
            source.rename(target)
            return
        except PermissionError:
            if attempt == 7:
                raise
            time.sleep(0.5)


def tag_and_rename(job, video_ids):
    """Tag these downloaded files, then give them their final names.
    If several tracks share one YouTube ID, the first track uses the downloaded
    file and every other track gets its own copy of it.
    Returns the archive lines of the finished tracks."""

    folder = job["folder"]
    lines = []

    for video_id in video_ids:
        file = folder / f"{video_id}.mp3"
        entries = job["tracks_by_id"].get(video_id)

        if not entries or not file.is_file():
            continue

        # Make the copies FIRST, before the original is renamed
        sources = [file]

        for index in range(1, len(entries)):
            copy_path = folder / f"{video_id}__copy{index}.mp3"

            try:
                shutil.copy2(file, copy_path)
                sources.append(copy_path)
            except Exception as error:
                log(
                    f"  Could not copy {file.name} for track "
                    f"{entries[index][0]:02d}: {error}"
                )
                sources.append(None)

        for index, ((number, track), source) in enumerate(zip(entries, sources)):
            if source is None:
                continue

            try:
                write_tags(source, track, job, number, video_id)
            except Exception as error:
                log(f"  Could not tag {source.name}: {error}")
                continue

            title = clean_name(track.get("title", "Unknown Track"))
            final_name = f"{number:02d} - {title}" if job["numbered"] else title

            target = folder / f"{final_name}.mp3"

            if target.exists() and target != source:
                suffix = video_id if index == 0 else f"{video_id}-{index}"
                target = folder / f"{final_name} ({suffix}).mp3"

            try:
                rename_song(source, target)
                job.setdefault("finished_files", []).append(target)
            except Exception as error:
                log(f"  Could not rename {source.name}: {error}")

            track_artist = names_from(track.get("artists")) or job["album_artist"]
            track_title = track.get("title") or "Unknown Track"

            if job.get("release_id"):
                lines.append(
                    release_archive_line(
                        job["release_id"],
                        job.get("playlist_id", ""),
                        video_id,
                        track_artist,
                        job["album_title"],
                        track_title,
                    )
                )
            else:
                lines.append(
                    archive_line(video_id, track_artist, job["album_title"], track_title)
                )

            # Remember which songs finished (used for the end-of-run summary)
            job.setdefault("finished_ids", set()).add(video_id)
            counts = job.setdefault("finished_count", {})
            counts[video_id] = counts.get(video_id, 0) + 1

    return lines


# ==========================================
# DOWNLOAD (queue: several tracks at once)
# ==========================================

def clean_partial_files(video_id):
    """Delete half-finished download files left over from an interrupted or
    failed attempt. Trying to resume them is what causes HTTP Error 416."""
    for file in WORK_FOLDER.glob(f"{video_id}*"):
        try:
            file.unlink()
        except OSError:
            pass


def mp3_is_whole(path):
    """True when FFmpeg finished writing this MP3. It writes the number of
    frames and bytes at the start of the file as its very last step."""
    try:
        with open(path, "rb") as f:
            head = f.read(10)
            start = 0

            if head[:3] == b"ID3":
                for byte in head[6:10]:
                    start = (start << 7) | (byte & 0x7F)
                start += 10

            size = f.seek(0, 2) - start
            f.seek(start)
            data = f.read(2048)
    except OSError:
        return False

    places = [data.find(mark) for mark in (b"Xing", b"Info") if mark in data]

    if not places:
        return False

    info = data[min(places) + 4:min(places) + 16]

    if len(info) < 12 or info[3] & 3 != 3:   # it must hold both numbers
        return False

    frames = int.from_bytes(info[4:8], "big")
    length = int.from_bytes(info[8:12], "big")
    return frames > 0 and 0 < length <= size + 2048


def download_one_track(video_id, url, title, job):
    """One try at ONE track. Runs inside a worker thread.
    Returns (ok, error text, kind of failure)."""

    final_file = job["folder"] / f"{video_id}.mp3"

    # Downloaded earlier, but the script was closed before it got its tags
    if mp3_is_whole(final_file):
        log(f"  Already downloaded, only needs its tags: {title}")
        return True, "", ""

    # Start clean: remove leftovers from an earlier attempt
    WORK_FOLDER.mkdir(parents=True, exist_ok=True)
    clean_partial_files(video_id)

    base_command = [
        str(YT_DLP),
        "-f", "bestaudio/best",
        "-x",
        "--audio-format", "mp3",
        "--audio-quality", "0",
        "--no-embed-thumbnail",
        "--no-overwrites",
        "--no-continue",          # never try to resume a half-finished file
        "--concurrent-fragments", "4",
        "--sleep-interval", str(SLEEP_MIN),
        "--max-sleep-interval", str(SLEEP_MAX),
        "--sleep-requests", "0.75",
        "--no-playlist",
        "--no-colors",
        "--newline",              # one line per step, for the progress bar
        "-P", str(WORK_FOLDER),
        # Temporary name = video ID. Real names are set after tagging.
        "-o", "%(id)s.%(ext)s",
    ]

    def build_command():
        # Cookies are added each time, so they can be switched off mid-run
        return base_command + cookie_args() + [url]

    ok = False
    output = ""

    for attempt in (1, 2):
        result = run_ytdlp(
            build_command,
            on_percent=lambda percent: job["progress"](video_id, percent),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )

        output = result.stdout
        ok = result.returncode == 0

        if ok:
            break

        # HTTP 416: a leftover half-file confused the download.
        # Clean up and try one more time.
        if attempt == 1 and ("416" in output or "Requested range" in output):
            clean_partial_files(video_id)
            log(f"  Retrying: {title}")
            continue

        break

    if ok:
        cookies_work()

        try:
            shutil.move(WORK_FOLDER / f"{video_id}.mp3", final_file)
            return True, "", ""
        except OSError as error:
            return False, f"The song could not be saved: {error}", "other"

    clean_partial_files(video_id)
    tail = "\n".join(output.strip().splitlines()[-6:])
    return False, tail, failure_kind(output)


def download_until_done(video_id, url, title, job):
    """Download one track, waiting and trying again until it works.
    Gives up only on songs that can't be downloaded, or after Ctrl+C.
    Returns (ok, error text)."""

    # If another song is waiting out a block, wait here with it
    with RETRY_GATE:
        pass

    if FLAGS["stopped"]:
        return False, ""

    log(f"  Starting: {title}")
    ok, tail, kind = download_one_track(video_id, url, title, job)

    if ok or kind == "never" or FLAGS["stopped"]:
        return ok, tail

    with RETRY_GATE:
        attempt = 1
        song_failures = 0

        while True:
            if kind == "other":
                song_failures += 1

                if song_failures >= MAX_TRIES_PER_SONG:
                    return False, tail

            if not pause_before_retry(kind, title, attempt):
                return False, tail

            attempt += 1
            ok, tail, kind = download_one_track(video_id, url, title, job)

            if ok:
                log(f"  [{time.strftime('%H:%M')}] It works again (try {attempt}). Continuing.")

            if ok or kind == "never" or FLAGS["stopped"]:
                return ok, tail


def download_release(job):
    """Download all tracks of the job from a queue. Each one gets its tags and
    name right away, so nothing is left unfinished when the PC turns off."""

    # Each song only once, even if a release lists the same video twice
    urls = list(dict.fromkeys(job["urls"]))
    total = len(urls)
    workers = max(1, min(TRACKS_AT_ONCE, total))

    track_total = sum(
        len(job["tracks_by_id"].get(get_video_id(u)) or [1]) for u in urls
    )

    if track_total != total:
        print(
            f"Downloading {total} file(s) for {track_total} tracks "
            f"(some tracks share the same audio), {workers} at a time...\n"
        )
    else:
        print(f"Downloading {total} track(s), {workers} at a time...\n")

    def title_of(video_id):
        entries = job["tracks_by_id"].get(video_id) or []
        titles = [t.get("title") or video_id for _, t in entries]
        return " + ".join(titles) if titles else video_id

    failed_ids = []
    ready = []          # downloaded, still needs its tags
    done = 0
    parts = {}          # song ID -> how much of it is downloaded (0 to 1)
    job["finished"] = 0

    def finish_songs():
        """Tag what is downloaded. Runs in the main thread only."""
        while ready:
            try:
                lines = tag_and_rename(job, ready[:1])
                append_archive(job["archive"], lines)
                job["finished"] += len(lines)
            except Exception as error:
                log(f"Tagging error in {job['title']}: {error}")

            ready.pop(0)

    with ProgressBar(total, "song(s)") as bar:
        def progress(video_id, percent):
            # The last bit is for the conversion to MP3
            parts[video_id] = max(parts.get(video_id, 0), percent / 100 * 0.95)
            bar.set(sum(list(parts.values())), done)

        job["progress"] = progress

        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {}

            for url in urls:
                video_id = get_video_id(url)
                future = pool.submit(
                    download_until_done, video_id, url, title_of(video_id), job
                )
                futures[future] = video_id

            pending = set(futures)

            while pending:
                try:
                    # The short timeout keeps Ctrl+C working on Windows
                    finished, pending = wait(
                        pending, timeout=1, return_when=FIRST_COMPLETED
                    )
                except KeyboardInterrupt:
                    FLAGS["stopped"] = True
                    log("\nStopping. Songs that are finished are kept...")
                    continue

                for future in finished:
                    video_id = futures[future]
                    done += 1

                    try:
                        ok, tail = future.result()
                    except Exception as error:
                        ok, tail = False, str(error)

                    if ok:
                        ready.append(video_id)
                        progress(video_id, 100 / 0.95)
                        log(f"[{done}/{total}] Downloaded: {title_of(video_id)}")
                        continue

                    failed_ids.append(video_id)

                    if FLAGS["stopped"]:
                        continue

                    progress(video_id, 100 / 0.95)
                    log(f"[{done}/{total}] SKIPPED: {title_of(video_id)}\n{tail}\n")
                    reason = (tail.strip().splitlines() or ["unknown error"])[-1]
                    SKIPPED.append((
                        f"{job['album_artist']} - {title_of(video_id)}",
                        reason,
                        f"https://music.youtube.com/watch?v={video_id}",
                    ))

                try:
                    finish_songs()
                except KeyboardInterrupt:
                    FLAGS["stopped"] = True
                    log("\nStopping. Songs that are finished are kept...")

        finish_songs()   # only if Ctrl+C was pressed during the last one

    print(f"\nFinished {job['finished']} of {track_total} track(s) of {job['title']}.")

    if job["finished"] < track_total:
        print(
            "Some tracks were not finished. They may have been unavailable or "
            "failed to download. They are not in the archive, so they will be "
            "tried again next time."
        )

    # A release folder holds one release, so older tracks get the cover too.
    # The Other folder holds unrelated songs, so only the new song gets it.
    if job.get("shared_folder"):
        cover_files = job.get("finished_files", [])
    else:
        cover_files = sorted(job["folder"].glob("*.mp3"))

    add_release_artwork(job, cover_files)

    return not failed_ids


# ==========================================
# FOLDER CHECK (what is really on disk?)
# ==========================================

def scan_release_folder(folder):
    """List what is really on disk in a release folder."""
    found = []

    if not folder.is_dir():
        return found

    for file in folder.glob("*.mp3"):
        tags = open_tags(file)

        video_id = ""
        if tags is not None:
            video_id, _ = read_ytid(tags)

        stem = re.sub(r"^\d{2} - ", "", file.stem)

        forms = set()
        for text in (first_text(tags, "TIT2"), stem):
            if text:
                forms.add(normalize(text))
                forms.add(normalize(english_title(text)))
        forms.discard("")

        number_match = re.match(r"^(\d{2}) - ", file.stem)

        found.append({
            "file": file,
            "video_id": video_id,
            "forms": forms,
            "number": int(number_match.group(1)) if number_match else None,
        })

    return found


def scan_sorted_songs(release_folder, release_key):
    """Songs of a Various Artists release that VARIOUS moved into the folders of
    their own artists. They still count, so they are not downloaded again."""
    category = release_folder.parent.name
    pattern = f"*/{glob.escape(category)}/{glob.escape(release_folder.name)}"
    found = []

    for folder in DOWNLOAD_ROOT.glob(pattern):
        if folder == release_folder:
            continue

        for item in scan_release_folder(folder):
            tags = open_tags(item["file"])

            if first_text(tags, SORTED_MARK) and read_ytid(tags)[1] in ("", release_key):
                found.append(item)

    return found


def track_on_disk(video_id, title, number, numbered, found, use_id=True):
    """Is this track really in the folder?
    Yes if: its hidden song ID is in a file, OR a file has the same title,
    OR (albums) an untagged file has its track number."""

    wanted = {normalize(title), normalize(english_title(title))} - {""}

    for item in found:
        if use_id and item["video_id"] and item["video_id"] == video_id:
            return True

        if wanted & item["forms"]:
            return True

        if numbered and item["number"] == number and not item["video_id"]:
            return True

    return False


def find_release_folder(category_folder, names, release_key):
    """The folder this release already lives in. Handles releases that were
    saved earlier under an older (for example bilingual) folder name."""

    for name in names:
        candidate = category_folder / name

        if candidate.is_dir():
            return candidate

    if category_folder.is_dir():
        for sub in category_folder.iterdir():
            if not sub.is_dir():
                continue

            # Look at the first file only: new downloads store the release ID
            for mp3 in sub.glob("*.mp3"):
                tags = open_tags(mp3)

                if tags is not None:
                    _, rel = read_ytid(tags)

                    if rel and rel == release_key:
                        return sub

                break

    return category_folder / names[0]


# ==========================================
# PATH 1: ALBUM / SINGLE / EP (also used by the artist page and by songs
# that belong to a release)
# ==========================================

def process_album(album, only_video_id=None, artist_display_name=None,
                  fallback=None, release_id=None, into=None):
    """Compare YouTube Music, the archive and the folder for this release,
    then download whatever is new or missing.
    If only_video_id is given (one ID or a set of them), only that is considered.
    into: use this release folder instead of looking for it.
    Returns True if it finished without problems."""

    fallback = fallback or {}
    tracks = album.get("tracks", [])

    if isinstance(only_video_id, str):
        only_video_id = {only_video_id}

    if not tracks:
        print("No tracks found.")
        return True

    artists = album.get("artists") or []

    artist_id = CURRENT["artist_id"]

    if not artist_display_name:
        artist_display_name = "Unknown Artist"

        if artists:
            artist_id = artists[0].get("id") or ""
            artist_display_name = name_for_folder(
                artist_id, clean_artist(artists[0].get("name"))
            )

    artist_name = clean_name(artist_display_name)

    raw_title = album.get("title") or fallback.get("title") or "Unknown Release"
    release_title_raw = english_title(raw_title)
    release_title = clean_name(release_title_raw)

    release_type = str(
        album.get("type") or fallback.get("type") or ""
    ).strip().lower()
    is_single_or_ep = release_type in SINGLE_TYPES
    numbered = not is_single_or_ep

    category = "Singles & EPs" if is_single_or_ep else "Albums"

    # IDs that identify THIS release in the archive
    playlist_id = album.get("audioPlaylistId") or ""
    release_key = (
        release_id
        or playlist_id
        or f"{artist_name}|{release_title_raw}"
    )

    category_folder = DOWNLOAD_ROOT / artist_name / category

    release_folder = into or find_release_folder(
        category_folder,
        [release_title, clean_name(raw_title)],
        release_key,
    )

    # ONE album artist: the artist this was downloaded from (the artist page,
    # or the release's first artist). Each track keeps its own contributing
    # artists in its Artist tag.
    album_artist = artist_display_name

    print(f"\nArtist:  {artist_name}")
    print(f"Release: {release_title}")
    print(f"Type:    {release_type or 'unknown'} -> {category}")

    # What the archive says, and what is really in the folder
    known = load_release_archive()
    found = scan_release_folder(release_folder)

    if is_various(artist_name):
        found += scan_sorted_songs(release_folder, release_key)

    # Tracks that share one YouTube ID (the same audio listed twice or more)
    id_counts = {}

    for t in tracks:
        vid = t.get("videoId")

        if (
            vid
            and t.get("isAvailable") is not False
            and (not only_video_id or vid in only_video_id)
        ):
            id_counts[vid] = id_counts.get(vid, 0) + 1

    shared_ids = {vid for vid, n in id_counts.items() if n > 1}

    new_tracks = []       # (video_id, number, track)
    restore_ids = set()   # in the archive, but the file is missing
    restore_names = []
    backfill_lines = []   # in the folder, but missing from the archive

    considered = 0
    in_archive = 0
    on_disk = 0
    unavailable = 0

    for position, track in enumerate(tracks, 1):
        video_id = track.get("videoId")

        if not video_id:
            continue
        if only_video_id and video_id not in only_video_id:
            continue

        # Work with the English version of the title from here on
        track = dict(track)
        track["title"] = english_title(track.get("title") or "Unknown Track")

        if track.get("isAvailable") is False:
            print(f"Unavailable, skipping: {track.get('title')}")
            unavailable += 1
            continue

        number = int(track.get("trackNumber") or position)
        title_text = track["title"]

        archived = (release_key, video_id) in known
        present = track_on_disk(
            video_id, title_text, number, numbered, found,
            use_id=(video_id not in shared_ids),
        )

        considered += 1
        in_archive += 1 if archived else 0
        on_disk += 1 if present else 0

        if present and archived:
            continue

        if present and not archived:
            # File is there but missing from the archive: record it
            track_artist = names_from(track.get("artists")) or album_artist
            backfill_lines.append(
                release_archive_line(
                    release_key, playlist_id, video_id, track_artist,
                    release_title_raw, title_text,
                )
            )
            continue

        if archived and not present:
            # The archive says it was downloaded, but the file is gone
            restore_ids.add(video_id)
            restore_names.append(f"{number:02d} - {title_text}")

        new_tracks.append((video_id, number, track))

    # ---- The check ----
    line = (
        f"Check:   {considered} track(s) on YouTube Music | "
        f"{in_archive} in the archive | {on_disk} in the folder"
    )

    if unavailable:
        line += f" | {unavailable} unavailable"

    print(line)

    STATS["checked"] += considered
    STATS["in_archive"] += in_archive
    STATS["on_disk"] += on_disk

    if backfill_lines:
        append_archive(RELEASE_ARCHIVE, backfill_lines)
        print(f"Added {len(backfill_lines)} file(s) from the folder to the archive.")

    if restore_names:
        print("In the archive, but the file is missing from the folder:")
        for name in restore_names:
            print(f"  - {name}")
        print("These will be downloaded again.")

        # Remove the stale archive lines so they can be written fresh
        stale = [
            e["raw"] for e in read_release_entries()
            if e["release_id"] == release_key and e["video_id"] in restore_ids
        ]
        remove_archive_lines(RELEASE_ARCHIVE, stale)

    # What the cover search needs to know about this release
    artwork_info = {
        "album_title": release_title_raw,
        "raw_title": raw_title,
        "album_artist": album_artist,
        "release_type": release_type or "album",
        "thumbnails": album.get("thumbnails") or fallback.get("thumbnails") or [],
        "video_ids": [t["videoId"] for t in tracks if t.get("videoId")],
    }

    if not new_tracks:
        print("Up to date. The archive and the folder match.")
        if on_disk:
            remember_artist(artist_name, artist_id)
        # Songs downloaded earlier without a cover still get one
        add_release_artwork(artwork_info, sorted(release_folder.glob("*.mp3")))
        return True

    print(f"To download: {len(new_tracks)}")

    for vid, number, track in new_tracks:
        label = "RESTORE" if vid in restore_ids else "NEW"
        print(f"  {label}: {number:02d} - {track.get('title')}")

    # Contributing artists: the original artist first, then everyone else
    # YouTube Music lists for that song (features included)
    print("Reading the artists of each track...")
    enriched = []

    for vid, number, track in new_tracks:
        track = dict(track)

        names = merge_artists(
            album_artist,
            lookup_track_artists(vid),
            artist_names(track),
        )

        track["artists"] = [{"name": n} for n in names]
        enriched.append((vid, number, track))

    new_tracks = enriched

    # Group the tracks by YouTube ID (usually one track each)
    tracks_by_id = {}

    for vid, number, track in new_tracks:
        tracks_by_id.setdefault(vid, []).append((number, track))

    for entries in tracks_by_id.values():
        if len(entries) > 1:
            numbers = ", ".join(f"{n:02d}" for n, _ in entries)
            print(
                f"Note: tracks {numbers} share one YouTube ID, so the same "
                "audio is saved for each of them."
            )

    # Only create the folder when there is something to put in it
    release_folder.mkdir(parents=True, exist_ok=True)
    print(f"Folder:  {release_folder}")

    job = {
        **artwork_info,
        "title": release_title,
        "album_title": release_title_raw,
        "album_artist": album_artist,
        "year": album.get("year") or fallback.get("year") or "",
        "folder": release_folder,
        "archive": RELEASE_ARCHIVE,
        "release_id": release_key,
        "playlist_id": playlist_id,
        "urls": [f"https://music.youtube.com/watch?v={vid}" for vid, _, _ in new_tracks],
        "numbered": numbered,
        "total_tracks": len(tracks),
        "tracks_by_id": tracks_by_id,
    }

    ok = download_release(job)

    if job.get("finished_count") or on_disk:
        remember_artist(artist_name, artist_id)

    finished_count = job.get("finished_count", {})
    restored_done = sum(
        count for vid, count in finished_count.items() if vid in restore_ids
    )
    new_done = sum(finished_count.values()) - restored_done

    # Remember this release for the end-of-run summary
    if new_done > 0:
        STATS["downloaded"] += new_done
        STATS["new_releases"].append((release_title_raw, category, new_done))

    if restored_done > 0:
        STATS["restored"].append((release_title_raw, category, restored_done))

    print(f"\nSaved to:\n{release_folder}")

    if is_various(artist_name):
        print("Type VARIOUS to move these songs into the folders of their own artists.")

    return ok


# ==========================================
# PATH 2: NOT A RELEASE (lyric videos, covers, uploads)
# Works from the video link itself, no YouTube Music release needed.
# ==========================================

def fetch_video_info(video_id):
    """Ask yt-dlp for the video's details (title, channel, handle, etc.).
    Waits and tries again while YouTube blocks or the internet is down."""
    attempt = 0

    while True:
        attempt += 1
        info, error = fetch_video_info_once(video_id)

        if info:
            return info

        kind = failure_kind(error)

        if kind not in KEEP_TRYING:
            print(f"Could not read the video's details ({error.strip()[-300:]}).")
            return {}

        if not pause_before_retry(kind, "reading the video's details", attempt):
            raise KeyboardInterrupt


def fetch_video_info_once(video_id):
    """Returns (details, error text)."""
    try:
        result = run_ytdlp(
            lambda: [
                str(YT_DLP),
                "--dump-single-json",
                "--no-playlist",
                "--skip-download",
                "--no-warnings",
                "--extractor-args", f"youtube:lang={LANGUAGE}",
            ] + cookie_args() + [
                f"https://www.youtube.com/watch?v={video_id}",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=90,
        )
        info = json.loads(result.stdout) if result.stdout.strip() else None
        return info or {}, result.stderr or ""
    except Exception as error:
        return {}, str(error)


def get_handle(info):
    """The uploader's @handle (without the @), or '' if there isn't one."""
    for key in ("uploader_id", "uploader_url", "channel_url"):
        value = info.get(key)

        if not value:
            continue

        match = re.search(r"@([^/?&#\s]+)", str(value))
        if match:
            return unquote(match.group(1))

    return ""


def artist_of_channel(channel_id, handle):
    """The YouTube Music artist a YouTube channel belongs to, or ''.
    Example: the channel @ado1024 is the artist Ado."""
    if channel_id and YT_CLIENT:
        try:
            page = YT_CLIENT.once("get_artist", channel_id)
        except Exception:
            page = {}   # an ordinary channel has no artist page

        # Someone who only uploads videos has no songs, albums or singles there
        has_music = any(
            (page.get(part) or {}).get("results") or (page.get(part) or {}).get("browseId")
            for part in ("songs", "albums", "singles")
        )

        if has_music and page.get("name"):
            return name_for_folder(channel_id, clean_artist(page["name"]))

    # An artist link pasted earlier also tells which folder the channel has
    for entry in read_saved_links():
        folder = entry["folder"]
        in_link = re.search(r"/@([^/?&#\s]+)", unquote(entry["link"]))

        if (
            is_artist_link(entry["link"])
            and not folder.startswith("@")
            and (DOWNLOAD_ROOT / folder).is_dir()
            and (
                (channel_id and entry["artist_id"] == channel_id)
                or (handle and in_link and in_link.group(1).lower() == handle.lower())
            )
        ):
            return folder

    return ""


def artists_match(artist_name, artist_id, channel_name, channel_id, handle):
    """Is the YouTube Music artist the same as the YouTube channel?
    Returns (True/False, reason)."""

    if not artist_name:
        return False, ""

    if artist_id and channel_id and artist_id == channel_id:
        return True, "same channel"

    wanted = normalize(artist_name)

    if wanted and wanted == normalize(channel_name):
        return True, "same name as the YouTube channel"

    # '@ado1024' and '@AdoOfficial' both count as 'Ado'
    short = re.sub(
        r"(?:official|channel|music|vevo|\d|_)+$", "", str(handle or ""),
        flags=re.IGNORECASE,
    )

    if wanted and wanted in (normalize(handle), normalize(short)):
        return True, "same name as the channel handle"

    return False, ""


def clean_video_title(title, names):
    """Tidy up titles like 'Ado - Song (Lyric Video)'."""
    title = str(title or "").strip()

    # Remove brackets that mention lyric / audio / official / mv etc.
    title = re.sub(
        r"\s*[\(\[【（][^\)\]】）]*(?:lyric|audio|official|music video|visualizer|\bmv\b)"
        r"[^\)\]】）]*[\)\]】）]",
        "",
        title,
        flags=re.IGNORECASE,
    )

    # Remove a leading 'Artist - '
    for name in names:
        if not name:
            continue
        prefix = f"{name} - ".lower()
        if title.lower().startswith(prefix):
            title = title[len(prefix):]
            break

    return title.strip(" -|") or "Unknown Track"


def process_other(video_id, song=None, into_artist=None):
    """Save a song that is not part of a release into Artist/Other.
    into_artist: the artist folder to use, instead of working it out."""

    print("\nThis song is not part of a release. Saving it in the Other folder.")

    if not into_artist and video_id in load_archive(OTHER_ARCHIVE):
        print("Already in the Other archive. Nothing new to download.")
        return True

    print("Reading the video's details...")
    info = fetch_video_info(video_id)
    song = song or {}

    # ---- What YouTube Music says ----
    ytm_artists = song.get("artists") or []
    ytm_name = ""
    ytm_id = ""

    if ytm_artists:
        ytm_name = clean_or_blank(ytm_artists[0].get("name"))
        ytm_id = ytm_artists[0].get("id") or ""

    # ---- What YouTube says ----
    info_artist = clean_or_blank(str(info.get("artist") or "").split(",")[0])
    channel_name = clean_or_blank(info.get("channel") or info.get("uploader"))
    channel_id = info.get("channel_id") or ""
    handle = get_handle(info)

    # Artist name to use in the tags, and the name we compare with the channel
    reference_name = ytm_name or info_artist
    tag_artist = reference_name or channel_name or "Unknown Artist"

    matched, reason = artists_match(
        reference_name, ytm_id, channel_name, channel_id, handle
    )

    # Best proof: the channel has its own artist page on YouTube Music
    channel_artist = artist_of_channel(channel_id, handle)

    if channel_artist:
        matched, reason = True, f"the channel is the artist {channel_artist}"
        tag_artist = channel_artist

    # Folder used when the artist can't be confirmed: the handle
    if handle:
        handle_folder = f"@{handle}"
    else:
        handle_folder = ytm_name or channel_name or "Unknown Artist"

    raw_title = info.get("track") or info.get("title") or song.get("title") or ""

    if into_artist and not raw_title:
        print("YouTube gives no details about this song, so its title is not known.")
        return False

    song_title = english_title(
        clean_video_title(raw_title, [tag_artist, channel_name, ytm_name])
    )

    if into_artist:
        folder_artist = into_artist

        # A folder name you typed yourself is also the artist
        if not matched and into_artist != clean_name(handle_folder):
            tag_artist = into_artist

    elif matched:
        folder_artist = tag_artist
        print(f"\nYouTube Music artist and YouTube channel match ({reason}).")
        print(f"Sorting automatically into: {clean_name(folder_artist)}")

    else:
        folder_artist = handle_folder

        print("\nCould not confirm the YouTube Music artist and the YouTube channel are the same.")
        print(f"  YouTube Music artist: {ytm_name or '(none found)'}")
        print(
            f"  YouTube channel:      {channel_name or '(unknown)'}"
            + (f"  (@{handle})" if handle else "")
        )
        print(f"\nProposed folder: {clean_name(folder_artist)} > Other")
        print(f"Proposed title:  {song_title}\n")

        if wait_for_edit():
            typed_artist = ask("Artist folder name", folder_artist)
            song_title = ask("Song title", song_title)

            if typed_artist != folder_artist:
                tag_artist = typed_artist

            folder_artist = typed_artist
        else:
            print("No changes. Using the proposed folder.")

    artist_folder_name = clean_name(folder_artist)
    title = clean_name(song_title)

    folder = DOWNLOAD_ROOT / artist_folder_name / "Other"
    folder.mkdir(parents=True, exist_ok=True)

    print(f"\nArtist folder: {artist_folder_name}")
    print(f"Song:          {title}")
    print(f"Folder:        {folder}")

    upload_date = str(info.get("upload_date") or "")
    year = upload_date[:4] if len(upload_date) >= 4 else ""

    track = {
        "title": song_title,
        "artists": [{"name": tag_artist}],
        "videoId": video_id,
    }

    job = {
        "title": title,
        "album_title": song_title,
        "raw_title": raw_title,
        "release_type": "other",
        "video_ids": [video_id],
        "album_artist": tag_artist,
        "year": year,
        "folder": folder,
        "archive": OTHER_ARCHIVE,
        "urls": [f"https://www.youtube.com/watch?v={video_id}"],
        "numbered": False,
        "total_tracks": 1,
        "tracks_by_id": {video_id: [(1, track)]},
        "shared_folder": True,
    }

    ok = download_release(job)

    if job.get("finished_count"):
        if channel_artist:
            remember_artist(artist_folder_name, channel_id)
        else:
            remember_artist(artist_folder_name, ytm_id if matched else "")

    print(f"\nSaved to:\n{folder}")
    return ok


# ==========================================
# SONG LINK (decides: release or Other)
# ==========================================

def process_song(video_id, yt):
    print("\nLooking up the song...")

    song = None

    try:
        info = yt.get_watch_playlist(videoId=video_id, limit=1)
        found = info.get("tracks") or []
        if found:
            song = found[0]
    except Exception as error:
        print(f"YouTube Music lookup failed ({error}).")

    if song:
        release = song.get("album") or {}

        if release.get("id"):
            try:
                album = yt.get_album(release["id"])
                tracks = album.get("tracks", [])

                match_id = None

                for track in tracks:
                    if track.get("videoId") == video_id:
                        match_id = video_id
                        break

                if not match_id:
                    wanted = normalize(song.get("title"))
                    for track in tracks:
                        if normalize(track.get("title")) == wanted:
                            match_id = track.get("videoId")
                            break

                if match_id:
                    print(f"Found release: {album.get('title')}")
                    process_album(
                        album,
                        only_video_id=match_id,
                        release_id=release["id"],
                    )
                    return

            except Exception as error:
                print(f"Could not load the release ({error}).")

    # No release found: use the separate "Other" path
    process_other(video_id, song)


# ==========================================
# ARTIST PAGE
# ==========================================

def process_artist(link, yt):
    artist_id = find_artist(link, yt)

    print("\nRetrieving artist information...")
    artist = yt.get_artist(artist_id)

    artist_display_name = name_for_folder(
        artist_id, clean_artist(artist.get("name", "Unknown Artist"))
    )
    artist_name = clean_name(artist_display_name)
    CURRENT["artist_id"] = artist_id
    print(f"\nSelected artist: {artist_name}")

    artist_folder = DOWNLOAD_ROOT / artist_name

    # Only the Albums and Singles sections are scanned. No duplicates.
    releases = {}
    for key in ("albums", "singles"):
        found = get_section_releases(yt, artist, key)
        print(f"{key.capitalize()} section: {len(found)} releases")
        for r in found:
            if r.get("browseId"):
                releases.setdefault(r["browseId"], r)

    if not releases:
        print("No releases found.")
        return

    # Fresh totals for this run
    STATS["downloaded"] = 0
    STATS["new_releases"] = []
    STATS["restored"] = []
    STATS["checked"] = 0
    STATS["in_archive"] = 0
    STATS["on_disk"] = 0

    total = len(releases)
    failed = 0
    stopped_early = False

    for index, (release_id, release) in enumerate(releases.items(), 1):
        title = english_title(release.get("title", "Unknown Release"))

        print_bar("-", True)
        print(f"[{index}/{total}] {title}")
        print_bar("-")

        try:
            album = yt.get_album(release_id)

            ok = process_album(
                album,
                artist_display_name=artist_display_name,
                fallback=release,
                release_id=release_id,
            )

            if not ok:
                failed += 1

        except Exception as error:
            failed += 1
            print(f"Release error: {error}")

        # Ctrl+C was pressed
        if FLAGS["stopped"]:
            stopped_early = True
            break

    UPDATED.append((
        artist_name,
        STATS["downloaded"],
        [title for title, _, _ in STATS["new_releases"]],
    ))

    print_bar("=", True)
    print("          ARTIST FINISHED")
    print_bar("=")
    print(f"\nArtist folder:\n{artist_folder}")

    print("\nArchive check (before any downloads):")
    print(f"  Tracks on YouTube Music: {STATS['checked']}")
    print(f"  In the archive:          {STATS['in_archive']}")
    print(f"  Found in your folders:   {STATS['on_disk']}")

    if STATS["new_releases"]:
        print(f"\nNew songs downloaded: {STATS['downloaded']}")
        print(f"Newly added releases ({len(STATS['new_releases'])}):")

        for title, category, count in STATS["new_releases"]:
            word = "track" if count == 1 else "tracks"
            print(f"  - {title} ({category}, {count} new {word})")

    if STATS["restored"]:
        total_restored = sum(count for _, _, count in STATS["restored"])
        print(f"\nMissing files restored: {total_restored}")
        print("(They were in the archive, but the file was gone from the folder.)")

        for title, category, count in STATS["restored"]:
            word = "track" if count == 1 else "tracks"
            print(f"  - {title} ({category}, {count} {word})")

    if not STATS["new_releases"] and not STATS["restored"]:
        if failed == 0 and not stopped_early:
            print("\nNo new releases or songs. Everything is up to date.")
        else:
            print("\nNothing new was downloaded because of the errors above.")

    if stopped_early:
        print(
            f"\nYou stopped it at release {index} of {total}."
        )

    if failed:
        print(f"\n{failed} release(s) are not complete.")


# ==========================================
# FIX EXISTING FILES (type FIX at the link prompt)
# ==========================================

# ---- FIX, part 1: downloads that were never finished ----

def looks_unfinished(file):
    """Files that are still named by their YouTube ID.
    Returns (song ID, kind) or None. Kinds:
    'name'   a song with tags that only needs its real name
    'ready'  a whole MP3 that only needs its tags and name
    'again'  half a song, or never turned into an MP3: download it again"""
    match = re.fullmatch(r"([\w-]{11})(?:__copy\d+)?((?:\.[\w-]+)+)", file.name)

    if not match:
        return None

    video_id, ending = match.group(1), match.group(2).lower()

    if ending == ".mp3":
        tags = open_tags(file)
        title = first_text(tags, "TIT2")

        if title:
            # A real song title can look like an ID, too
            if clean_name(title) == file.stem or read_ytid(tags)[0] != video_id:
                return None
            return video_id, "name"

        if not looks_like_video_id(video_id):
            return None

        whole = file.stem == video_id and mp3_is_whole(file)
        return video_id, "ready" if whole else "again"

    if looks_like_video_id(video_id) and (
        re.search(r"\.(webm|m4a|opus|mp4|mkv|ogg|temp|tmp|ytdl|part)$", ending)
        or ".part-frag" in ending or ending == ".temp.mp3"
    ):
        return video_id, "again"

    return None


def finished_copy(folder, video_id, title):
    """The finished song in this folder, or None."""
    wanted = {normalize(title), normalize(english_title(title))} - {""}

    for item in scan_release_folder(folder):
        if not looks_unfinished(item["file"]) and (
            item["video_id"] == video_id or wanted & item["forms"]
        ):
            return item["file"]

    return None


def give_real_name(file, category):
    """Rename a song that has its tags but is still named by its ID."""
    tags = open_tags(file)
    name = clean_name(first_text(tags, "TIT2"))
    number = first_text(tags, "TRCK").split("/")[0].strip()

    if category == "Albums" and number.isdigit():
        name = f"{int(number):02d} - {name}"

    target = file.with_name(f"{name}.mp3")

    if target.exists():
        if audio_fingerprint(target) == audio_fingerprint(file):
            file.unlink()
            return target
        target = file.with_name(f"{name} ({file.stem}).mp3")

    rename_song(file, target)
    return target


def find_unfinished_release(folder, artist_folder, video_ids, yt):
    """Which release do these songs of this release folder belong to?
    Returns (album, release ID, {song ID: title}). The release must have the
    folder's name and contain the song, so nothing is guessed."""
    single = folder.parent.name == "Singles & EPs"
    songs = {}     # song ID -> what YouTube Music says about it
    looked_at = set()

    def fits_folder(title):
        names = {clean_name(title or ""), clean_name(english_title(title or ""))}
        return folder.name.casefold() in {name.casefold() for name in names}

    def check(release_id):
        if not release_id or release_id in looked_at:
            return None

        looked_at.add(release_id)

        try:
            album = yt.get_album(release_id)
        except Exception:
            return None

        is_single = str(album.get("type") or "").strip().lower() in SINGLE_TYPES

        if is_single != single or not fits_folder(album.get("title")):
            return None

        tracks = [dict(track) for track in album.get("tracks") or []]
        titles = {}

        for video_id in video_ids:
            for track in tracks:
                if track.get("videoId") == video_id:
                    titles[video_id] = english_title(track.get("title") or "")

        # The same song can have a second ID (its music video)
        for video_id in video_ids:
            title = normalize((songs.get(video_id) or {}).get("title"))

            for track in tracks:
                if (
                    video_id not in titles and title
                    and track.get("videoId") not in titles
                    and normalize(track.get("title")) == title
                ):
                    track["videoId"] = video_id
                    track["isAvailable"] = True
                    titles[video_id] = english_title(track.get("title") or "")

        return ({**album, "tracks": tracks}, release_id, titles) if titles else None

    # 1) Finished songs in the same folder know their release
    for item in folder.glob("*.mp3"):
        tags = open_tags(item)

        if tags is not None:
            found = check(read_ytid(tags)[1])
            if found:
                return found

    for entry in read_release_entries():
        if entry["video_id"] in video_ids:
            found = check(entry["release_id"])
            if found:
                return found

    # 2) Ask YouTube Music about the songs
    artist_ids = []

    for video_id in video_ids:
        try:
            tracks = yt.get_watch_playlist(videoId=video_id, limit=1).get("tracks") or []
        except Exception:
            tracks = []

        if tracks:
            songs[video_id] = tracks[0]
            artist_ids += [a.get("id") for a in tracks[0].get("artists") or []]

    for song in songs.values():
        found = check((song.get("album") or {}).get("id"))
        if found:
            return found

    # 3) Look for the folder's name on the artist page
    for artist_id in dict.fromkeys([artist_id_for_folder(artist_folder, yt)] + artist_ids):
        if not artist_id:
            continue

        try:
            page = yt.once("get_artist", artist_id)
        except Exception:
            continue

        for release in get_section_releases(yt, page, "singles" if single else "albums"):
            if fits_folder(release.get("title")):
                found = check(release.get("browseId"))
                if found:
                    return found

    return None


def fix_unfinished_downloads(yt):
    """Find songs still named by their YouTube ID, like dQw4w9WgXcQ.mp3, and
    finish them. Shows what it found and asks first."""

    print("\nLooking for unfinished downloads (files named with random letters and numbers)...")

    if not DOWNLOAD_ROOT.is_dir():
        print("Downloads folder not found.")
        return

    backups = redownload_backup_roots()
    items = {}     # (folder, song ID) -> {"kind", "files"}
    order = ("name", "ready", "again")

    for file in with_progress(
        [p for p in sorted(DOWNLOAD_ROOT.rglob("*")) if p.is_file()], "files checked"
    ):
        if any(root in file.parents for root in backups):
            continue

        found = looks_unfinished(file)

        if found:
            video_id, kind = found
            item = items.setdefault((file.parent, video_id), {"kind": kind, "files": []})
            item["files"].append(file)
            item["kind"] = min(item["kind"], kind, key=order.index)

    if not items:
        print("Nothing to finish. Every song has its real name.")
        return

    explain = {
        "name": "have their tags and only need their real name",
        "ready": "are downloaded and only need their tags, name and cover",
        "again": "are only half downloaded and will be downloaded again",
    }

    print(f"\nFound {len(items)} unfinished song(s):")

    for kind in order:
        group = [key for key in items if items[key]["kind"] == kind]

        if not group:
            continue

        print(f"\n  {len(group)} {explain[kind]}:")

        for folder, video_id in group[:8]:
            print(f"      {folder.relative_to(DOWNLOAD_ROOT)} > {video_id}")
        if len(group) > 8:
            print(f"      ... and {len(group) - 8} more")

    print("\nIf a folder already has the finished song, the unfinished copy is deleted.")

    if input("Finish these songs now? (y/n): ").strip().lower() != "y":
        print("No changes made.")
        return

    FLAGS["stopped"] = False
    SKIPPED.clear()
    several = FLAGS["several_links"]
    FLAGS["several_links"] = True   # don't stop to ask questions
    finished = 0
    problems = []      # (folder, song ID, reason)

    def close(folder, video_id, title=""):
        """Is the song finished now? Then its leftovers can go."""
        nonlocal finished

        if not finished_copy(folder, video_id, title):
            if not FLAGS["stopped"]:
                problems.append((folder, video_id, "it could not be finished"))
            return

        finished += 1

        for file in items[(folder, video_id)]["files"]:
            try:
                file.unlink(missing_ok=True)
            except OSError as error:
                print(f"  Could not delete {file.name}: {error}")

    try:
        releases = {}   # release folder -> song IDs

        for (folder, video_id), item in items.items():
            parts = folder.relative_to(DOWNLOAD_ROOT).parts
            category = parts[1] if len(parts) > 1 else ""

            if item["kind"] == "name":
                for file in item["files"]:
                    try:
                        if (looks_unfinished(file) or ("", ""))[1] == "name":
                            print(f"  Renamed: {give_real_name(file, category).name}")
                        else:
                            file.unlink()
                    except OSError as error:
                        problems.append((folder, video_id, one_line(error)))
                        break
                else:
                    finished += 1
            elif len(parts) == 3 and category in ("Albums", "Singles & EPs"):
                releases.setdefault(folder, []).append(video_id)
            elif not (len(parts) == 2 and category == "Other"):
                problems.append((folder, video_id, "it is not inside an artist's folder"))

        for folder, video_ids in releases.items():
            artist_folder = folder.parent.parent
            left = []
            print(f"\n---- {artist_folder.name} > {folder.name} ----")

            for video_id in video_ids:
                if finished_copy(folder, video_id, ""):
                    print("  The finished song is already here. Deleting the unfinished copy.")
                    close(folder, video_id)
                else:
                    left.append(video_id)

            while left and not FLAGS["stopped"]:
                found = find_unfinished_release(folder, artist_folder, left, yt)

                if not found:
                    problems += [
                        (folder, v, "its release was not found on YouTube Music") for v in left
                    ]
                    break

                album, release_id, titles = found
                artist = clean_artist(((album.get("artists") or [{}])[0]).get("name"))

                if clean_name(artist) != artist_folder.name:
                    artist = artist_folder.name

                process_album(
                    album, only_video_id=set(titles), artist_display_name=artist,
                    release_id=release_id, into=folder,
                )

                for video_id, title in titles.items():
                    close(folder, video_id, title)
                    left.remove(video_id)

            if FLAGS["stopped"]:
                break

        for (folder, video_id), item in items.items():
            if FLAGS["stopped"]:
                break

            parts = folder.relative_to(DOWNLOAD_ROOT).parts

            if item["kind"] == "name" or len(parts) != 2 or parts[1] != "Other":
                continue

            if not finished_copy(folder, video_id, ""):
                try:
                    tracks = yt.get_watch_playlist(videoId=video_id, limit=1).get("tracks")
                except Exception:
                    tracks = None

                process_other(video_id, (tracks or [None])[0], into_artist=parts[0])

            close(folder, video_id)

    except KeyboardInterrupt:
        FLAGS["stopped"] = True
    finally:
        FLAGS["several_links"] = several

    print(f"\nFinished {finished} of {len(items)} song(s).")

    if problems:
        print(f"\nNot finished ({len(problems)}):")
        for folder, video_id, reason in problems[:20]:
            print(f"  - {folder.relative_to(DOWNLOAD_ROOT)} > {video_id}: {reason}")
        if len(problems) > 20:
            print(f"  ... and {len(problems) - 20} more")
        print("To see which song one is, open  https://music.youtube.com/watch?v=  with")
        print("those letters behind it. CLEAN can delete the ones you don't want.")

    if SKIPPED:
        print("\nWhy songs could not be downloaded:")
        for song, reason, _ in SKIPPED:
            print(f"  - {song}\n      {reason}")

    if FLAGS["stopped"]:
        print("\nYou stopped it. Type FIX again to do the rest.")
    elif finished:
        print("If an album still misses songs, paste its link: only those are downloaded.")
        print("Scan the library again on your music server to see the real names.")


def fix_existing_titles():
    """Rename files and release folders that still have bilingual titles,
    and fix their tags. Shows a preview first and asks before changing anything."""

    print("\nScanning your downloads for bilingual titles...")

    if not ENGLISH_TITLES_ONLY:
        print("ENGLISH_TITLES_ONLY is turned off at the top of the script.")
        return

    if not DOWNLOAD_ROOT.is_dir():
        print("Downloads folder not found.")
        return

    file_changes = []    # (path, new_path, new_title, new_album)
    folder_changes = []  # (folder, new_folder)

    # ---- Files (song names + tags) ----
    for mp3 in with_progress(sorted(DOWNLOAD_ROOT.rglob("*.mp3")), "songs checked"):
        try:
            tags = ID3(mp3)
        except Exception:
            continue

        old_title = ""
        old_album = ""

        if "TIT2" in tags and tags["TIT2"].text:
            old_title = str(tags["TIT2"].text[0])
        if "TALB" in tags and tags["TALB"].text:
            old_album = str(tags["TALB"].text[0])

        new_title = english_title(old_title)
        new_album = english_title(old_album)

        if new_title == old_title and new_album == old_album:
            continue

        new_path = mp3

        # Only rename the file when the song title itself changes.
        # Keep the "01 - " track number at the start, if there is one.
        if new_title != old_title and new_title:
            prefix_match = re.match(r"^(\d{2} - )", mp3.stem)
            prefix = prefix_match.group(1) if prefix_match else ""
            new_path = mp3.with_name(prefix + clean_name(new_title) + ".mp3")

        file_changes.append((mp3, new_path, new_title, new_album))

    # ---- Release folders: Downloads/Artist/Albums|Singles & EPs/Release ----
    for folder in sorted(DOWNLOAD_ROOT.rglob("*")):
        if not folder.is_dir():
            continue

        parts = folder.relative_to(DOWNLOAD_ROOT).parts

        if len(parts) != 3 or parts[1] not in ("Albums", "Singles & EPs"):
            continue

        new_name = clean_name(english_title(folder.name))

        if new_name != folder.name:
            folder_changes.append((folder, folder.with_name(new_name)))

    if not file_changes and not folder_changes:
        print("Nothing to change. All titles are already in English.")
        return

    print(
        f"\n{len(file_changes)} file(s) and {len(folder_changes)} folder(s) "
        "would be changed.\n"
    )

    for path, new_path, _, _ in file_changes[:15]:
        if new_path != path:
            print(f"  {path.name}\n    -> {new_path.name}")
        else:
            print(f"  {path.name}  (album tag only)")

    if len(file_changes) > 15:
        print(f"  ... and {len(file_changes) - 15} more file(s)")

    for folder, new_folder in folder_changes[:15]:
        print(f"  [folder] {folder.name}\n    -> {new_folder.name}")

    if len(folder_changes) > 15:
        print(f"  ... and {len(folder_changes) - 15} more folder(s)")

    answer = input("\nApply these changes? (y/n): ").strip().lower()

    if answer != "y":
        print("No changes made.")
        return

    changed_files = 0

    for path, new_path, new_title, new_album in with_progress(file_changes, "songs changed"):
        try:
            tags = ID3(path)

            if new_title:
                tags.add(TIT2(encoding=3, text=new_title))
            if new_album:
                tags.add(TALB(encoding=3, text=new_album))

            tags.save(path, v2_version=3, v23_sep=None)

            if new_path != path:
                if new_path.exists():
                    log(f"  Skipped rename (name already exists): {new_path.name}")
                else:
                    path.rename(new_path)

            changed_files += 1

        except Exception as error:
            log(f"  Could not change {path.name}: {error}")

    changed_folders = 0

    for folder, new_folder in folder_changes:
        try:
            if new_folder.exists():
                print(f"  Skipped folder (already exists): {new_folder.name}")
                continue

            folder.rename(new_folder)
            changed_folders += 1

        except Exception as error:
            print(f"  Could not rename folder {folder.name}: {error}")

    print(f"\nDone. Updated {changed_files} file(s) and {changed_folders} folder(s).")


def fix_track_numbers():
    """Change track-number tags like '3/11' into plain '3'.
    Shows what it found first and asks before changing anything."""

    print("\nScanning your downloads for track numbers written like 3/11...")

    if not DOWNLOAD_ROOT.is_dir():
        print("Downloads folder not found.")
        return

    changes = []  # (path, old value, new value)

    for mp3 in with_progress(sorted(DOWNLOAD_ROOT.rglob("*.mp3")), "songs checked"):
        tags = open_tags(mp3)
        old = first_text(tags, "TRCK")

        match = re.fullmatch(r"\s*(\d+)\s*/\s*\d+\s*", old)

        if match:
            changes.append((mp3, old, str(int(match.group(1)))))

    if not changes:
        print("Nothing to change. All track numbers are already plain numbers.")
        return

    print(f"\n{len(changes)} file(s) have a track number like 3/11.\n")

    for path, old, new in changes[:10]:
        print(f"  {path.name}:  {old}  ->  {new}")

    if len(changes) > 10:
        print(f"  ... and {len(changes) - 10} more file(s)")

    answer = input("\nChange them to plain numbers? (y/n): ").strip().lower()

    if answer != "y":
        print("No changes made.")
        return

    changed = 0

    for path, _, new in with_progress(changes, "songs changed"):
        try:
            tags = ID3(path)
            tags.add(TRCK(encoding=3, text=new))
            tags.save(path, v2_version=3, v23_sep=None)
            changed += 1
        except Exception as error:
            log(f"  Could not change {path.name}: {error}")

    print(f"\nDone. Updated {changed} file(s).")


def single_album_artist(old, folder_name):
    """Turn an album artist like 'Arcane, League of Legends' into ONE artist:
    the one that matches the artist folder the song is saved in."""
    old = (old or "").strip()

    # Already a single artist (this also keeps names like 'Tyler, The Creator')
    if old and clean_name(old).lower() == folder_name.lower():
        return old

    # One of several listed artists is the folder's artist: keep its exact spelling
    for part in re.split(r"\s*[;,]\s*", old):
        if part and clean_name(part).lower() == folder_name.lower():
            return part

    return folder_name


def fix_album_artists():
    """Make the album artist ONE artist in files you already have.
    Songs in Albums and Singles & EPs get the artist of the folder they are in.
    Each song keeps its own contributing artists. Shows a preview first."""

    print("\nScanning your downloads for albums with several album artists...")

    if not DOWNLOAD_ROOT.is_dir():
        print("Downloads folder not found.")
        return

    changes = []  # (path, old album artist, new album artist)

    for mp3 in with_progress(sorted(DOWNLOAD_ROOT.rglob("*.mp3")), "songs checked"):
        try:
            parts = mp3.relative_to(DOWNLOAD_ROOT).parts
        except ValueError:
            continue

        # Artist / Albums or Singles & EPs / release / file
        if len(parts) < 4 or parts[1] not in ("Albums", "Singles & EPs"):
            continue

        tags = open_tags(mp3)

        if tags is None:
            continue

        old = first_text(tags, "TPE2")
        new = single_album_artist(old, parts[0])

        if new != old:
            changes.append((mp3, old, new))

    if not changes:
        print("Nothing to change. Every album already has a single album artist.")
        return

    print(f"\n{len(changes)} file(s) would get a single album artist.\n")

    for path, old, new in changes[:10]:
        print(f"  {path.name}:  '{old or '(none)'}'  ->  '{new}'")

    if len(changes) > 10:
        print(f"  ... and {len(changes) - 10} more file(s)")

    print("\nSongs under Other are left alone. Contributing artists are not changed.")

    answer = input("\nApply these changes? (y/n): ").strip().lower()

    if answer != "y":
        print("No changes made.")
        return

    changed = 0

    for path, _, new in with_progress(changes, "songs changed"):
        try:
            tags = ID3(path)
            tags.add(TPE2(encoding=3, text=new))
            tags.save(path, v2_version=3, v23_sep=None)
            changed += 1
        except Exception as error:
            log(f"  Could not change {path.name}: {error}")

    print(f"\nDone. Updated {changed} file(s).")


def fix_handle_folders():
    """Move songs out of folders like @ado1024 into the artist's own folder
    (Ado > Other), when that channel is an artist on YouTube Music."""

    print("\nLooking for @handle folders that belong to an artist...")

    if not DOWNLOAD_ROOT.is_dir():
        print("Downloads folder not found.")
        return

    moves = []   # (old folder, artist, channel ID, files)

    for folder in with_progress(sorted(DOWNLOAD_ROOT.glob("@*")), "folders checked"):
        files = sorted((folder / "Other").glob("*.mp3"))

        if not files:
            continue

        handle = folder.name[1:]
        channel_id, _ = handle_to_channel_id(handle)
        artist = artist_of_channel(channel_id, handle)

        if artist and clean_name(artist).casefold() != folder.name.casefold():
            moves.append((folder, artist, channel_id or "", files))
        else:
            log(f"  {folder.name}: no artist page found, so it stays as it is.")

    if not moves:
        print("Nothing to move.")
        return

    print()

    for folder, artist, _, files in moves:
        print(f"  {folder.name} > Other   ->   {clean_name(artist)} > Other   ({len(files)} song(s))")
        for file in files[:5]:
            print(f"      {file.name}")
        if len(files) > 5:
            print(f"      ... and {len(files) - 5} more")

    print("\nThe album artist and artist of these songs become the artist's name.")

    if input("Move these songs? (y/n): ").strip().lower() != "y":
        print("No changes made.")
        return

    moved = 0

    for folder, artist, channel_id, files in moves:
        name = clean_name(artist)
        target_folder = DOWNLOAD_ROOT / name / "Other"
        target_folder.mkdir(parents=True, exist_ok=True)

        for file in files:
            target = target_folder / file.name

            if target.exists():
                print(f"  Not moved, {name} already has a song with this name: {file.name}")
                continue

            try:
                tags = ID3(file)
                old_covers = cover_paths([file], folder.name, "Other")
                put_artists(tags, [artist])
                tags.add(TPE2(encoding=3, text=artist))
                tags.save(file, v2_version=3, v23_sep=None)
                file.rename(target)
                moved += 1

                # Its cover goes along
                new_cover = cover_paths([target], name, "Other")[0]

                for cover in old_covers:
                    if cover.is_file() and not new_cover.exists():
                        new_cover.parent.mkdir(parents=True, exist_ok=True)
                        cover.rename(new_cover)
            except Exception as error:
                print(f"  Could not move {file.name}: {error}")

        # Saved links follow the songs, once the old folder is empty
        if not any(folder.rglob("*.mp3")):
            old = [
                e for e in read_saved_links()
                if e["folder"].casefold() == folder.name.casefold()
            ]
            remove_archive_lines(LINKS_ARCHIVE, [e["raw"] for e in old])
            append_archive(LINKS_ARCHIVE, [
                " | ".join([name, channel_id or e["artist_id"] or "-", e["link"]])
                for e in old
            ])

        prune_empty_folders(folder)
        remove_lonely_photos(folder)
        prune_empty_folders(folder, remove_root=True)

    prune_empty_folders(ARTWORK_FOLDER)
    print(f"\nDone. Moved {moved} song(s).")


# ==========================================
# MANAGE LIBRARY (type MANAGE at the link prompt)
# Browse: Artist > Albums / Singles & EPs / Other > release > tracks,
# then DELETE or FIX the tracks you pick.
# ==========================================

CATEGORY_MENU = {"1": "Albums", "2": "Singles & EPs", "3": "Other"}


# ---- small helpers ----

def pick_number(prompt, count):
    """Ask for a number from 1 to count. Returns None for 0 / Enter (go back)."""
    while True:
        answer = input(prompt).strip()

        if answer in ("", "0"):
            return None

        if answer.isdigit() and 1 <= int(answer) <= count:
            return int(answer)

        print(f"Please type a number from 1 to {count} (or 0 to go back).")


def parse_selection(text, count):
    """'3'  '1,4,6'  '2-5'  'all'  ->  sorted list of numbers, or None."""
    text = text.strip().lower()

    if text in ("all", "a", "*"):
        return list(range(1, count + 1))

    chosen = set()

    for part in text.replace(" ", "").split(","):
        if not part:
            continue

        if "-" in part:
            first, _, last = part.partition("-")

            if not (first.isdigit() and last.isdigit()):
                return None

            low, high = sorted((int(first), int(last)))
            chosen.update(range(low, high + 1))

        elif part.isdigit():
            chosen.add(int(part))

        else:
            return None

    if not chosen or any(n < 1 or n > count for n in chosen):
        return None

    return sorted(chosen)


def open_tags(path):
    try:
        return ID3(path)
    except Exception:
        return None


def first_text(tags, key):
    """Text of a tag frame (like TIT2), or ''."""
    if tags is not None and key in tags and tags[key].text:
        return str(tags[key].text[0])
    return ""


def read_ytid(tags):
    """Song ID and release ID stored inside the file's tags (new downloads)."""
    video_id = ""
    release_id = ""

    for frame in tags.getall("TXXX"):
        if frame.desc == "YTID" and frame.text:
            video_id = str(frame.text[0])
        elif frame.desc == "YTREL" and frame.text:
            release_id = str(frame.text[0])

    return video_id, release_id


# ---- archive lookups ----

def read_release_entries():
    entries = []

    if not RELEASE_ARCHIVE.is_file():
        return entries

    with open(RELEASE_ARCHIVE, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            raw = line.rstrip("\n")
            parts = raw.split(" | ", 3)

            if len(parts) < 3:
                continue

            rest = parts[3].split(" | ", 2) if len(parts) > 3 else []

            entries.append({
                "archive": "release",
                "raw": raw,
                "release_id": parts[0].strip(),
                "video_id": parts[2].strip(),
                "album": rest[1] if len(rest) == 3 else "",
                "title": rest[2] if len(rest) == 3 else "",
            })

    return entries


def read_other_entries():
    entries = []

    if not OTHER_ARCHIVE.is_file():
        return entries

    with open(OTHER_ARCHIVE, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            raw = line.rstrip("\n")
            match = re.match(r"^youtube\s+(\S+)(?:\s+-\s+(.*))?$", raw)

            if match:
                entries.append({
                    "archive": "other",
                    "raw": raw,
                    "release_id": "",
                    "video_id": match.group(1),
                    "rest": match.group(2) or "",
                })

    return entries


def find_archive_entries(mp3, category, folder_name):
    """Find the archive line(s) that belong to this file.
    New downloads: exact match using the ID stored in the file's tags.
    Older files: matched by title and album."""

    tags = open_tags(mp3)

    video_id = ""
    release_id = ""

    if tags is not None:
        video_id, release_id = read_ytid(tags)

    title = first_text(tags, "TIT2") or re.sub(r"^\d{2} - ", "", mp3.stem)
    album = first_text(tags, "TALB")

    title_forms = {normalize(title), normalize(english_title(title))} - {""}

    # ---- Other ----
    if category == "Other":
        entries = read_other_entries()

        if video_id:
            return [e for e in entries if e["video_id"] == video_id]

        hits = []

        for e in entries:
            rest = normalize(e["rest"])

            if any(rest.endswith(form + form) for form in title_forms):
                hits.append(e)

        return hits

    # ---- Albums / Singles & EPs ----
    entries = read_release_entries()

    if video_id:
        hits = [
            e for e in entries
            if e["video_id"] == video_id
            and (not release_id or e["release_id"] == release_id)
        ]

        if hits:
            return hits

    album_forms = {
        normalize(album),
        normalize(english_title(album)),
        normalize(folder_name),
    } - {""}

    hits = []

    for e in entries:
        entry_titles = {
            normalize(e["title"]), normalize(english_title(e["title"]))
        } - {""}
        entry_albums = {
            normalize(e["album"]), normalize(english_title(e["album"]))
        } - {""}

        if (title_forms & entry_titles) and (album_forms & entry_albums):
            hits.append(e)

    return hits


def remove_archive_lines(path, raw_lines):
    """Remove these exact lines from an archive file (a .bak copy is kept)."""
    path = Path(path)

    if not raw_lines or not path.is_file():
        return 0

    remove = set(raw_lines)

    with open(path, "r", encoding="utf-8", errors="replace") as f:
        lines = [line.rstrip("\n") for line in f]

    kept = [line for line in lines if line not in remove]
    removed = len(lines) - len(kept)

    if removed:
        shutil.copyfile(path, path.with_name(path.name + ".bak"))

        replace_text_file(path, kept)

    return removed


# ---- actions ----

def delete_files_and_archive(files, category, folder_name):
    """Delete the files and remove their archive lines.
    Returns (deleted count, archive lines removed, files with no archive entry,
    release IDs that were involved)."""

    release_lines = []
    other_lines = []
    release_ids = set()
    no_entry = []
    deleted = 0

    for file in files:
        # Find the archive lines BEFORE the file is gone (needs its tags)
        entries = find_archive_entries(file, category, folder_name)

        try:
            file.unlink()
            deleted += 1
        except Exception as error:
            print(f"  Could not delete {file.name}: {error}")
            continue

        if not entries:
            no_entry.append(file.name)
            continue

        for e in entries:
            if e["archive"] == "release":
                release_lines.append(e["raw"])
                release_ids.add(e["release_id"])
            else:
                other_lines.append(e["raw"])

    removed = remove_archive_lines(RELEASE_ARCHIVE, release_lines)
    removed += remove_archive_lines(OTHER_ARCHIVE, other_lines)

    return deleted, removed, no_entry, release_ids


def delete_tracks(files, category, folder):
    print("\nThese track(s) will be deleted from your computer AND removed from the archive:")

    for file in files:
        print(f"  - {file.name}")

    print("\nThis is permanent. Files are not sent to the Recycle Bin.")
    answer = input(f"Delete {len(files)} track(s)? (y/n): ").strip().lower()

    if answer != "y":
        print("Nothing was deleted.")
        return

    # Downloads/Artist/Other, or Downloads/Artist/Albums/Release
    if category == "Other":
        covers = cover_paths(files, folder.parent.name, category)
    else:
        covers = cover_paths(files, folder.parent.parent.name, category, [folder.name])

    deleted, removed, no_entry, _ = delete_files_and_archive(
        files, category, folder.name
    )

    print(f"\nDeleted {deleted} file(s). Removed {removed} line(s) from the archive.")

    if removed:
        print("(A backup copy of the archive was saved with a .bak ending.)")

    if no_entry:
        print("These files had no matching archive entry (they were still deleted):")
        for name in no_entry:
            print(f"  - {name}")

    # Covers are kept while the release still has other tracks
    delete_covers(covers)

    # Remove the folder if nothing is left in it
    try:
        if folder.is_dir() and not any(folder.iterdir()):
            folder.rmdir()
            print("The folder is empty now, so it was removed.")
    except Exception:
        pass


def rename_tracks(files, category, folder):
    """Change the title of the selected tracks (tag + file name)."""

    changed = 0

    for file in files:
        tags = open_tags(file)

        current = first_text(tags, "TIT2") or re.sub(r"^\d{2} - ", "", file.stem)

        new_title = input(f'\nNew title for "{current}" (Enter to keep): ').strip()

        if not new_title or new_title == current:
            continue

        # Remember which archive entry this file belongs to, so deleting
        # it later still works after the rename
        entries = find_archive_entries(file, category, folder.name)
        old_covers = []

        if category == "Other":
            old_covers = cover_paths([file], folder.parent.name, category)

        try:
            try:
                tags = ID3(file)
            except ID3NoHeaderError:
                tags = ID3()

            tags.add(TIT2(encoding=3, text=new_title))

            if category == "Other":
                tags.add(TALB(encoding=3, text=new_title))

            if entries:
                first = entries[0]
                tags.add(TXXX(encoding=3, desc="YTID", text=first["video_id"]))

                if first["release_id"]:
                    tags.add(TXXX(encoding=3, desc="YTREL", text=first["release_id"]))

            tags.save(file, v2_version=3, v23_sep=None)

            if old_covers:
                move_song_cover(
                    old_covers, cover_paths([file], folder.parent.name, category)
                )

            # Keep the "01 - " track number in front of the file name
            prefix_match = re.match(r"^(\d{2} - )", file.stem)
            prefix = prefix_match.group(1) if prefix_match else ""
            target = file.with_name(prefix + clean_name(new_title) + ".mp3")

            if target != file:
                if target.exists():
                    print(f"  Tag updated, but a file named {target.name} already exists.")
                else:
                    file.rename(target)

            print(f"  Changed to: {new_title}")
            changed += 1

        except Exception as error:
            print(f"  Could not change {file.name}: {error}")

    print(f"\nChanged {changed} title(s).")


def redownload_tracks(files, category, artist_name, folder, yt):
    """Delete the tracks, remove them from the archive, download them again."""

    # Make sure we know where each one came from BEFORE deleting anything
    if category != "Other":
        unknown = [
            f.name for f in files
            if not find_archive_entries(f, category, folder.name)
        ]

        if unknown:
            print(
                "\nI can't find the archive entry for these track(s), so I can't "
                "re-download them automatically:"
            )
            for name in unknown:
                print(f"  - {name}")
            print("Nothing was changed. Paste the release link to download it again.")
            return

    print("\nThese track(s) will be deleted, removed from the archive, and downloaded again:")

    for file in files:
        print(f"  - {file.name}")

    answer = input(f"\nRe-download {len(files)} track(s)? (y/n): ").strip().lower()

    if answer != "y":
        print("Nothing was changed.")
        return

    # Songs from a Various Artists release: get only these, not all its artists
    only = None
    tags_of_folder = [open_tags(file) for file in folder.glob("*.mp3")]

    if any(first_text(tags, SORTED_MARK) for tags in tags_of_folder):
        only = {
            entry["video_id"] for file in files
            for entry in find_archive_entries(file, category, folder.name)
        }

    deleted, removed, _, release_ids = delete_files_and_archive(
        files, category, folder.name
    )

    print(f"\nDeleted {deleted} file(s). Removed {removed} line(s) from the archive.")

    if category == "Other":
        print("Paste the song link at the main prompt to download it again.")
        return

    # In case the PC turns off now: the old files are gone already
    again = [
        f"https://music.youtube.com/browse/{rid}"
        for rid in sorted(release_ids) if rid.startswith("MPREb_") and not only
    ] + [f"https://music.youtube.com/watch?v={video_id}" for video_id in sorted(only or ())]

    add_unfinished_links(again)

    for rid in sorted(release_ids):
        if not rid.startswith("MPREb_"):
            print(f"Could not reload release {rid}. Paste its link to download again.")
            continue

        try:
            print("\nLoading the release...")
            album = yt.get_album(rid)
            process_album(
                album, only_video_id=only, artist_display_name=artist_name, release_id=rid
            )

            if only:
                mark_sorted_songs(folder, only)

        except Exception as error:
            print(f"Could not re-download release {rid}: {error}")

    if not FLAGS["stopped"]:
        remove_unfinished_links(again)


def fix_tracks(files, category, artist_name, folder, yt):
    print("\nWhat do you want to fix?")
    print("  1) Change the title")
    print("  2) Re-download (delete and download again)")
    print("  0) Back")

    choice = input("Select 1 or 2 (0 or Enter to go back): ").strip()

    if choice == "1":
        rename_tracks(files, category, folder)
    elif choice == "2":
        redownload_tracks(files, category, artist_name, folder, yt)


# ---- menus ----

def manage_tracks(artist_folder, category, folder, yt):
    label = f"{artist_folder.name} > {category}"

    if category != "Other":
        label += f" > {folder.name}"

    while True:
        if not folder.is_dir():
            return

        files = sorted(folder.glob("*.mp3"), key=lambda p: p.name.lower())

        if not files:
            print("\nNo tracks here.")
            return

        print(f"\n{label}\n")

        for i, file in enumerate(files, 1):
            print(f"  {i}) {file.stem}")

        print("\nWhat would you like to do?")
        print("  1) Delete")
        print("  2) Fix")
        print("  0) Back")

        action = input("Select 1 or 2 (0 or Enter to go back): ").strip()

        if action in ("", "0"):
            return

        if action not in ("1", "2"):
            print("Please type 1, 2 or 0.")
            continue

        selection = input(
            "Which track(s)? Examples: 3   or   1,4,6   or   2-5   or   ALL: "
        )

        chosen = parse_selection(selection, len(files))

        if not chosen:
            print(f"I couldn't read that. Use numbers from 1 to {len(files)}.")
            continue

        selected = [files[n - 1] for n in chosen]

        if action == "1":
            delete_tracks(selected, category, folder)
        else:
            fix_tracks(selected, category, artist_folder.name, folder, yt)


def release_archive_lines(folder, category):
    """Every archive line that belongs to this release folder."""
    lines = set()
    release_ids = set()

    for file in folder.glob("*.mp3"):
        for e in find_archive_entries(file, category, folder.name):
            lines.add(e["raw"])

            if e["release_id"]:
                release_ids.add(e["release_id"])

    # Also the lines of tracks that are no longer in the folder
    if release_ids:
        for e in read_release_entries():
            if e["release_id"] in release_ids:
                lines.add(e["raw"])

    return lines


def delete_releases(releases, artist_folder, category, category_folder):
    """Delete whole releases: every file, the folder itself, and the
    archive lines. No need to open the release first."""

    print("\nThese release(s) will be deleted COMPLETELY:")
    print("every track, anything else in the folder, the folder itself,")
    print("their cover in Art Covers, and their lines in the archive.\n")

    for release in releases:
        count = len(list(release.glob("*.mp3")))
        word = "track" if count == 1 else "tracks"
        print(f"  - {release.name}  ({count} {word})")

    print("\nThis is permanent. Files are not sent to the Recycle Bin.")
    answer = input(f"Delete {len(releases)} release(s)? (y/n): ").strip().lower()

    if answer != "y":
        print("Nothing was deleted.")
        return

    archive_lines = set()
    covers = []
    deleted_releases = 0
    deleted_tracks = 0

    for release in releases:
        files = list(release.glob("*.mp3"))
        count = len(files)

        # Work out the archive lines and the cover BEFORE the files are gone
        lines = release_archive_lines(release, category)
        release_covers = cover_paths(files, artist_folder.name, category, [release.name])

        try:
            shutil.rmtree(release)
        except Exception as error:
            print(
                f"  Could not delete {release.name}: {error}\n"
                "  (Close any music player that is using these files and try again.)"
            )
            continue

        deleted_releases += 1
        deleted_tracks += count
        archive_lines |= lines
        covers += release_covers

    removed = remove_archive_lines(RELEASE_ARCHIVE, list(archive_lines))

    print(
        f"\nDeleted {deleted_releases} release(s) ({deleted_tracks} track(s)). "
        f"Removed {removed} line(s) from the archive."
    )

    if removed:
        print("(A backup copy of the archive was saved with a .bak ending.)")

    delete_covers(covers)

    # Tidy up: remove the category / artist folder if nothing is left in it
    try:
        if category_folder.is_dir() and not any(category_folder.iterdir()):
            category_folder.rmdir()
    except OSError:
        pass

    remove_lonely_photos(artist_folder)

    for parent in (category_folder, artist_folder):
        try:
            if parent.is_dir() and not any(parent.iterdir()):
                parent.rmdir()
                print(f"The {parent.name} folder was empty, so it was removed.")
        except Exception:
            pass


def redownload_release(folder, artist_folder, category, yt):
    """Delete a whole release and download it again."""
    files = sorted(folder.glob("*.mp3"), key=lambda p: p.name.lower())

    if not files:
        print("There are no tracks in this folder. Paste the release link instead.")
        return

    redownload_tracks(files, category, artist_folder.name, folder, yt)


def refresh_release_artists(folder, artist_folder, category, yt):
    """Update the artist tags of a release you already have (no re-download):
    album artist = the original artist, artist = original + everyone else."""

    files = sorted(folder.glob("*.mp3"), key=lambda p: p.name.lower())

    if not files:
        print("There are no tracks in this folder.")
        return

    print("\nReading the artists from YouTube Music...")

    changes = []  # (path, old artist, new artist, old album artist, new album artist)

    for file in files:
        tags = open_tags(file)

        if tags is None:
            continue

        video_id, _ = read_ytid(tags)

        if not video_id:
            entries = find_archive_entries(file, category, folder.name)
            video_id = entries[0]["video_id"] if entries else ""

        if not video_id:
            print(f"  Skipped (can't tell which song this is): {file.name}")
            continue

        found = lookup_track_artists(video_id, yt)

        if not found:
            print(f"  Skipped (YouTube Music gave no artists): {file.name}")
            continue

        old_artist = first_text(tags, "TPE1")
        old_album_artist = first_text(tags, "TPE2")

        original = single_album_artist(old_album_artist, artist_folder.name)
        names = merge_artists(original, found)

        if (
            artist_text(names) != old_artist
            or listed_artists(tags) != names
            or original != old_album_artist
        ):
            changes.append((file, old_artist, names, old_album_artist, original))

    if not changes:
        print("Nothing to change. The artist tags are already right.")
        return

    print(f"\n{len(changes)} file(s) would be updated.\n")

    for path, old_artist, names, old_album_artist, new_album_artist in changes[:8]:
        print(f"  {path.name}")
        print(f"      artist:        '{old_artist}'  ->  '{artist_text(names)}'")
        print(f"      album artist:  '{old_album_artist}'  ->  '{new_album_artist}'")

    if len(changes) > 8:
        print(f"  ... and {len(changes) - 8} more file(s)")

    answer = input("\nApply these changes? (y/n): ").strip().lower()

    if answer != "y":
        print("No changes made.")
        return

    changed = 0

    for path, _, names, _, new_album_artist in changes:
        try:
            tags = ID3(path)
            put_artists(tags, names)
            tags.add(TPE2(encoding=3, text=new_album_artist))
            tags.save(path, v2_version=3, v23_sep=None)
            changed += 1
        except Exception as error:
            print(f"  Could not change {path.name}: {error}")

    print(f"\nDone. Updated {changed} file(s).")


def release_actions(selected, artist_folder, category, category_folder, yt):
    """What to do with the release(s) that were picked from the list."""
    single = len(selected) == 1

    print("\nSelected:")

    for release in selected:
        count = len(list(release.glob("*.mp3")))
        word = "track" if count == 1 else "tracks"
        print(f"  - {release.name}  ({count} {word})")

    print("\nWhat would you like to do?")

    if single:
        print("  1) Open it (see the tracks)")
        print("  2) Delete the whole release")
        print("  3) Re-download the whole release")
        print("  4) Refresh the artist tags (keeps the files)")
        question = "Select 1, 2, 3 or 4 (0 or Enter to go back): "
    else:
        print("  2) Delete all of the selected releases")
        question = "Select 2 (0 or Enter to go back): "

    print("  0) Back")

    choice = input(question).strip()

    if choice in ("", "0"):
        return

    if choice == "1" and single:
        manage_tracks(artist_folder, category, selected[0], yt)

    elif choice == "2":
        delete_releases(selected, artist_folder, category, category_folder)

    elif choice == "3" and single:
        redownload_release(selected[0], artist_folder, category, yt)

    elif choice == "4" and single:
        refresh_release_artists(selected[0], artist_folder, category, yt)

    else:
        print("Please choose one of the numbers shown.")


def manage_releases(artist_folder, category, category_folder, yt):
    while True:
        if not artist_folder.is_dir() or not category_folder.is_dir():
            return

        releases = sorted(
            [p for p in category_folder.iterdir() if p.is_dir()],
            key=lambda p: p.name.lower(),
        )

        if not releases:
            print(f"\nNo releases found in {category}.")
            return

        print(f"\n{artist_folder.name} > {category}\n")

        for i, release in enumerate(releases, 1):
            count = len(list(release.glob("*.mp3")))
            word = "track" if count == 1 else "tracks"
            print(f"  {i}) {release.name}  ({count} {word})")

        selection = input(
            "\nSelect release number(s). Examples: 2   or   1,3   or   2-4   or   ALL\n"
            "(0 or Enter to go back): "
        ).strip()

        if selection in ("", "0"):
            return

        chosen = parse_selection(selection, len(releases))

        if not chosen:
            print(f"I couldn't read that. Use numbers from 1 to {len(releases)}.")
            continue

        selected = [releases[n - 1] for n in chosen]

        release_actions(selected, artist_folder, category, category_folder, yt)


def other_lines_of(artist):
    """Lines in the Other archive that name this artist, except songs that are
    still saved in another artist's folder."""
    lines = [
        e for e in read_other_entries()
        if e["rest"].casefold().startswith(artist.casefold() + " - ")
    ]

    if not lines:
        return []

    elsewhere = set()

    for file in DOWNLOAD_ROOT.glob("*/Other/*.mp3"):
        tags = open_tags(file)
        if file.parent.parent.name.casefold() != artist.casefold() and tags is not None:
            elsewhere.add(read_ytid(tags)[0])

    return [e["raw"] for e in lines if e["video_id"] not in elsewhere]


def release_lines_of(artist):
    """Lines in the release archive of releases that are by this artist."""
    by_release = {}

    for e in read_release_entries():
        listed = e["raw"].split(" | ")[3:4] or [""]
        key = clean_name(listed[0]).casefold()
        mine = key == artist.casefold() or key.startswith(artist.casefold() + ", ")
        by_release.setdefault(e["release_id"], []).append((mine, e["raw"]))

    return [
        raw for lines in by_release.values()
        if all(mine for mine, _ in lines) for _, raw in lines
    ]


def delete_artist(artist_folder):
    """Delete an artist completely: all music, covers, archive lines and links."""
    name = artist_folder.name
    files = [
        (file, category, file.parent.name)
        for category in ("Albums", "Singles & EPs", "Other")
        for file in sorted((artist_folder / category).rglob("*.mp3"))
    ]
    releases = [
        p for category in ("Albums", "Singles & EPs")
        for p in (artist_folder / category).glob("*/")
    ]
    size = sum(f.stat().st_size for f in artist_folder.rglob("*") if f.is_file())

    print(f"\nThis deletes EVERYTHING of {name}:")
    print(f"  - {len(files)} song(s) in {len(releases)} album(s), single(s) and EP(s)")
    print("    and in Other, and anything else in the artist's folder")
    print("  - their cover art")
    print("  - their lines in the archives, and the saved links")
    print(f"\n{format_size(size)} will be freed.")
    print("This is permanent. Files are not sent to the Recycle Bin.")
    answer = input(f"Delete {name} completely? (y/n): ").strip().lower()

    if answer != "y":
        print("Nothing was deleted.")
        return

    print("Deleting...")

    # Work out what belongs to the music BEFORE the files are gone
    entries = {file: find_archive_entries(file, c, folder) for file, c, folder in files}
    covers = []

    for release in releases:
        covers += cover_paths(
            release.glob("*.mp3"), name, release.parent.name, [release.name]
        )

    covers += cover_paths((artist_folder / "Other").glob("*.mp3"), name, "Other")
    covers += (ARTWORK_FOLDER / name).glob("*.jpg")

    # Deletes all it can, also when one song is open in a music player
    shutil.rmtree(artist_folder, ignore_errors=True)

    gone = [e for file, found in entries.items() if not file.exists() for e in found]
    lines = {e["raw"] for e in gone}
    finished = not artist_folder.exists()

    if finished:
        # Also songs that were already missing from the folders
        release_ids = {e["release_id"] for e in gone if e["release_id"]}

        for e in read_release_entries():
            if e["release_id"] in release_ids:
                lines.add(e["raw"])

        lines.update(release_lines_of(name))
        lines.update(other_lines_of(name))

    removed = remove_archive_lines(RELEASE_ARCHIVE, lines)
    removed += remove_archive_lines(OTHER_ARCHIVE, lines)

    deleted = sum(not file.exists() for file in entries)
    print(f"\nDeleted {deleted} song(s). Removed {removed} line(s) from the archives.")

    if not finished:
        print(
            "Some files could not be deleted. Close any music player or File Explorer\n"
            "window that is using them, then delete the artist again to finish."
        )
        return

    count = delete_covers(list(dict.fromkeys(covers)), show=False)
    print(f"Deleted {count} cover(s).")

    links = remove_archive_lines(LINKS_ARCHIVE, [
        e["raw"] for e in read_saved_links() if e["folder"].casefold() == name.casefold()
    ])
    print(f"Removed {links} saved link(s).")
    print(f"{name} is gone. UPDATE will not look for this artist anymore.")


def manage_artist(artist_folder, yt):
    while True:
        if not artist_folder.is_dir():
            return

        print(f"\n{artist_folder.name}\n")
        print("  1) Albums")
        print("  2) Singles & EPs")
        print("  3) Other")
        print("  4) Delete the entire artist")

        choice = input("\nSelect 1, 2, 3 or 4 (0 or Enter to go back): ").strip()

        if choice in ("", "0"):
            return

        if choice == "4":
            delete_artist(artist_folder)
            continue

        if choice not in CATEGORY_MENU:
            print("Please type 1, 2, 3 or 4.")
            continue

        category = CATEGORY_MENU[choice]
        category_folder = artist_folder / category

        if not category_folder.is_dir():
            print(f"\nThere is no {category} folder for {artist_folder.name}.")
            continue

        if category == "Other":
            manage_tracks(artist_folder, category, category_folder, yt)
        else:
            manage_releases(artist_folder, category, category_folder, yt)


def manage_library(yt):
    if not DOWNLOAD_ROOT.is_dir():
        print("\nDownloads folder not found.")
        return

    while True:
        artists = sorted(
            [p for p in DOWNLOAD_ROOT.iterdir() if p.is_dir()],
            key=lambda p: p.name.lower(),
        )

        if not artists:
            print("\nNo artist folders yet.")
            return

        print("\nArtists:\n")

        for i, artist in enumerate(artists, 1):
            print(f"  {i}) {artist.name}")

        number = pick_number(
            "\nSelect an artist number (0 or Enter to leave MANAGE): ", len(artists)
        )

        if number is None:
            return

        manage_artist(artists[number - 1], yt)


# ==========================================
# TAG (type TAG at the link prompt)
# Browse: Artist > Albums / Singles & EPs / Other / everything > release(s),
# then pick a tag and change it for all of those songs at once.
# ==========================================

TAG_MENU = {
    "1": ("Album artist", TPE2),
    "2": ("Artist", TPE1),
    "3": ("Album", TALB),
    "4": ("Year", TDRC),
    "5": ("Track number", TRCK),
}


def tag_value(file, frame):
    """The whole text of a tag, or ''."""
    tags = open_tags(file)

    if tags is None or frame.__name__ not in tags:
        return ""

    return ", ".join(str(text) for text in tags[frame.__name__].text)


def tag_values(files, frame):
    """The different values these songs have: {value: number of songs}."""
    values = {}

    for file in files:
        value = tag_value(file, frame)
        values[value] = values.get(value, 0) + 1

    return dict(sorted(values.items(), key=lambda item: -item[1]))


def ask_new_value(name, frame, files, artist):
    """Let the user pick or type the new value. Returns None to go back."""
    values = tag_values(files, frame)

    if frame in (TDRC, TRCK):
        value = input(f"\nNew {name.lower()} (Enter to go back): ").strip()
        pattern = r"\d{4}" if frame is TDRC else r"\d{1,3}"

        if value and not re.fullmatch(pattern, value):
            print("Please type 4 numbers, like 2024." if frame is TDRC
                  else "Please type a plain number, like 3.")
            return None

        return value or None

    choices = [value for value in values if value]

    # The artist folder's name is nearly always the right album artist
    if frame is TPE2:
        proper = next(
            (v for v in choices if clean_name(v).casefold() == artist.casefold()), artist
        )
        choices = [proper] + [v for v in choices if v != proper]

    choices = choices[:9]
    print(f"\nNew {name.lower()}:")

    for i, value in enumerate(choices, 1):
        print(f"  {i}) {value}")

    print(f"  {len(choices) + 1}) Type something else")
    number = pick_number("Select a number (0 or Enter to go back): ", len(choices) + 1)

    if number is None:
        return None

    if number <= len(choices):
        return choices[number - 1]

    return input(f"Type the new {name.lower()} (Enter to go back): ").strip() or None


def change_tag(name, frame, files, value):
    """Show what changes, ask, and write the tag."""
    changes = [
        (file, tag_value(file, frame)) for file in files
        if tag_value(file, frame) != value
        # A 'compilation' mark makes players show Various Artists
        or (frame is TPE2 and tag_value(file, TCMP) not in ("", "0"))
    ]

    if not changes:
        print(f"Nothing to change. The {name.lower()} is already '{value}'.")
        return

    print(f"\n{name} of {len(changes)} song(s):\n")

    for file, old in changes[:15]:
        print(f"  {file.name}:  '{old or '(empty)'}'  ->  '{value}'")

    if len(changes) > 15:
        print(f"  ... and {len(changes) - 15} more")

    if input("\nApply this change? (y/n): ").strip().lower() != "y":
        print("Nothing was changed.")
        return

    changed = 0

    for file, _ in changes:
        in_other = file.parent.name == "Other"
        artist = file.parent.parent.name

        try:
            old_covers = cover_paths([file], artist, "Other") if in_other else []

            try:
                tags = ID3(file)
            except ID3NoHeaderError:
                tags = ID3()

            tags.setall(frame.__name__, [frame(encoding=3, text=value)])

            if frame is TPE1:
                # Keep the one-by-one list the same as what was typed
                names = split_artists(value, first_text(tags, "TPE2"))
                tags.delall("TXXX:ARTISTS")
                tags.add(TXXX(encoding=3, desc="ARTISTS", text=names))

            if frame is TPE2:
                tags.delall("TCMP")

            tags.save(file, v2_version=3, v23_sep=None)
            changed += 1

            if in_other:
                move_song_cover(old_covers, cover_paths([file], artist, "Other"))
        except Exception as error:
            print(f"  Could not change {file.name}: {error}")

    print(f"\nChanged the {name.lower()} of {changed} song(s).")

    if changed < len(changes):
        print("If a song is open in a music player, close it and try again.")


def tag_songs(files, artist):
    """The tag menu for these songs."""
    while True:
        files = [file for file in files if file.is_file()]

        if not files:
            return

        print(f"\n{len(files)} song(s) selected. Their tags now:\n")

        for key, (name, frame) in TAG_MENU.items():
            values = tag_values(files, frame)
            shown = [f"{v or '(empty)'}" for v in list(values)[:3]]

            if len(values) == 1:
                text = shown[0]
            elif frame is TRCK:
                text = "(different for each song)"
            else:
                text = f"{len(values)} different: " + " | ".join(shown)
                text += " | ..." if len(values) > 3 else ""

            print(f"  {key}) {name + ':':<14} {text}")

        print("  6) Choose only some of these songs")
        print("  0) Back")

        choice = input("\nWhich one do you want to change? (0 or Enter to go back): ").strip()

        if choice in ("", "0"):
            return

        if choice == "6":
            print()
            for i, file in enumerate(files, 1):
                print(f"  {i}) {file.stem}")

            chosen = parse_selection(
                input("Which song(s)? Examples: 3   or   1,4,6   or   2-5   or   ALL: "),
                len(files),
            )

            if chosen:
                tag_songs([files[n - 1] for n in chosen], artist)
            else:
                print(f"I couldn't read that. Use numbers from 1 to {len(files)}.")
            continue

        if choice not in TAG_MENU:
            print("Please choose one of the numbers shown.")
            continue

        name, frame = TAG_MENU[choice]

        if frame is TRCK and len(files) > 1:
            print("Every song needs its own number. Pick one song with 6 first.")
            continue

        value = ask_new_value(name, frame, files, artist)

        if value:
            change_tag(name, frame, files, value)


def tag_artist_menu(artist_folder):
    """Pick which music of this artist to change."""
    artist = artist_folder.name

    while True:
        print(f"\n{artist}\n")
        print("  1) Albums")
        print("  2) Singles & EPs")
        print("  3) Other")
        print("  4) Every song of this artist")

        choice = input("\nSelect 1, 2, 3 or 4 (0 or Enter to go back): ").strip()

        if choice in ("", "0"):
            return

        if choice == "4":
            folders = [artist_folder]
        elif choice in CATEGORY_MENU:
            category = CATEGORY_MENU[choice]
            folder = artist_folder / category

            if category == "Other":
                folders = [folder]
            else:
                folders = pick_releases(artist, category, folder)
        else:
            print("Please type 1, 2, 3 or 4.")
            continue

        if not folders:
            continue

        files = sorted(
            (file for folder in folders for file in folder.rglob("*.mp3")),
            key=lambda p: str(p).lower(),
        )

        if files:
            tag_songs(files, artist)
        else:
            print("\nNo songs here.")


def pick_releases(artist, category, category_folder):
    """Let the user pick one or more releases. Returns their folders."""
    releases = sorted(
        [p for p in category_folder.glob("*/") if any(p.glob("*.mp3"))],
        key=lambda p: p.name.lower(),
    )

    if not releases:
        print(f"\nNo releases found in {category}.")
        return []

    print(f"\n{artist} > {category}\n")

    for i, release in enumerate(releases, 1):
        files = list(release.glob("*.mp3"))
        artists = [v or "(empty)" for v in tag_values(files, TPE2)]
        print(f"  {i}) {release.name}  (album artist: {' | '.join(artists[:3])})")

    while True:
        selection = input(
            "\nSelect release number(s). Examples: 2   or   1,3   or   2-4   or   ALL\n"
            "(0 or Enter to go back): "
        ).strip()

        if selection in ("", "0"):
            return []

        chosen = parse_selection(selection, len(releases))

        if chosen:
            return [releases[n - 1] for n in chosen]

        print(f"I couldn't read that. Use numbers from 1 to {len(releases)}.")


def tag_library():
    while True:
        artists = []

        if DOWNLOAD_ROOT.is_dir():
            artists = sorted(
                [p for p in DOWNLOAD_ROOT.iterdir() if p.is_dir()],
                key=lambda p: p.name.lower(),
            )

        if not artists:
            print("\nNo artist folders yet.")
            return

        print("\nArtists:\n")

        for i, artist in enumerate(artists, 1):
            print(f"  {i}) {artist.name}")

        number = pick_number(
            "\nSelect an artist number (0 or Enter to leave TAG): ", len(artists)
        )

        if number is None:
            return

        tag_artist_menu(artists[number - 1])


# ==========================================
# ARTISTS (type ARTISTS at the link prompt)
# For music servers and apps (Navidrome, Amperfy...) that show
# 'LISA, Megan Thee Stallion' as a separate artist next to 'LISA'.
# ==========================================

def song_artists(tags, file):
    """All artists of a song you already have, the main artist first."""
    parts = file.relative_to(DOWNLOAD_ROOT).parts
    album_artist = first_text(tags, "TPE2")

    if len(parts) > 2 and parts[1] in ("Albums", "Singles & EPs"):
        main = single_album_artist(album_artist, parts[0])
    else:
        main = album_artist

    names = listed_artists(tags) or split_artists(first_text(tags, "TPE1"), main)

    # Written by older versions: 'Various Artists, Gorilla Attack'
    return merge_artists(main, names)


def fix_artist_entries():
    if not DOWNLOAD_ROOT.is_dir():
        print("\nDownloads folder not found.")
        return

    print("""
For music apps that show 'LISA, Megan Thee Stallion' as a separate artist.
How should songs with guests be tagged?

  1) Keep the guests:   artist = LISA, Megan Thee Stallion
     Adds a hidden list so the server knows these are two artists.
     Works with Navidrome 0.55 or newer. Try this one first.
  2) Main artist only:  artist = LISA
     Works with every server and app. The guests are no longer shown, but stay
     in the hidden list, so you can switch back to 1 later.
  0) Back
""")
    now = artist_style()
    choice = input(f"Select 1 or 2 (now: {'2' if now == 'main' else '1'}): ").strip()

    if choice not in ("1", "2"):
        print("Nothing was changed.")
        return

    style = "main" if choice == "2" else "all"
    print("\nReading your songs...")
    changes = []   # (file, old artist, names)

    for file in sorted(DOWNLOAD_ROOT.rglob("*.mp3")):
        tags = open_tags(file)
        names = song_artists(tags, file) if tags is not None else []
        old = first_text(tags, "TPE1")

        if names and (artist_text(names, style) != old or listed_artists(tags) != names):
            changes.append((file, old, names))

    if changes:
        # The most telling examples first: songs with more than one artist
        shown = sorted(changes, key=lambda change: len(change[2]) < 2)[:12]
        print(f"\n{len(changes)} song(s) will be updated. Examples:\n")

        for file, old, names in shown:
            print(f"  {file.name}")
            print(f"      artist:       '{old}'  ->  '{artist_text(names, style)}'")
            print(f"      hidden list:  {' | '.join(names)}")

        if len(changes) > len(shown):
            print(f"  ... and {len(changes) - len(shown)} more")
    else:
        print("All your songs are already tagged this way.")

    print("\nNew downloads will be tagged the same way. Album artists don't change.")

    if input("Apply this? (y/n): ").strip().lower() != "y":
        print("Nothing was changed.")
        return

    ARTIST_STYLE_FILE.write_text(style + "\n", encoding="utf-8")
    changed = 0

    for file, _, names in changes:
        try:
            tags = ID3(file)
            put_artists(tags, names, style)
            tags.save(file, v2_version=3, v23_sep=None)
            changed += 1
        except Exception as error:
            print(f"  Could not change {file.name}: {error}")

    print(f"\nUpdated {changed} song(s).")

    if changed < len(changes):
        print("Close your music player and type ARTISTS again for the rest.")

    print("Now scan the library again on your music server. Then, in Amperfy, go to")
    print("Settings, open your account and choose Resync Library.")


# ==========================================
# CLEAN (type CLEAN at the link prompt)
# Finds leftover files that waste space, shows them, asks, then deletes.
# ==========================================

def format_size(num_bytes):
    size = float(num_bytes)

    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{int(size)} B" if unit == "B" else f"{size:.1f} {unit}"

        size /= 1024

    return f"{num_bytes} B"


def looks_like_video_id(text):
    """YouTube IDs are 11 random characters (letters, digits, _ and -).
    A normal 11-letter word like 'Electronica' does not count."""
    text = str(text)

    if not re.fullmatch(r"[\w-]{11}", text):
        return False

    return any(c.isdigit() or c in "_-" for c in text) or any(
        c.isupper() for c in text[1:]
    )


def redownload_backup_roots():
    """The _redownload_backup folders that exist (next to Downloads, or inside it)."""
    roots = []

    for base in (TEST_ROOT, DOWNLOAD_ROOT):
        folder = base / "_redownload_backup"

        if folder.is_dir() and folder not in roots:
            roots.append(folder)

    return roots


def prune_empty_folders(root, remove_root=False):
    """Remove empty folders inside root (and root itself if asked)."""
    removed = 0

    if not root.is_dir():
        return removed

    folders = [p for p in root.rglob("*") if p.is_dir()]

    # Deepest folders first, so parents become empty as children go
    for folder in sorted(folders, key=lambda p: len(p.parts), reverse=True):
        try:
            if not any(folder.iterdir()):
                folder.rmdir()
                removed += 1
        except Exception:
            pass

    if remove_root:
        try:
            if not any(root.iterdir()):
                root.rmdir()
                removed += 1
        except Exception:
            pass

    return removed


def find_cleanup_candidates():
    """Return a dict: group name -> list of files that can be deleted."""

    partial = []
    leftover = []
    duplicates = []
    backups = []
    redownload_backups = []

    # Folders named _redownload_backup (older copies of songs)
    backup_roots = redownload_backup_roots()

    for root in backup_roots:
        for file in sorted(root.rglob("*")):
            if file.is_file():
                redownload_backups.append(file)

    if DOWNLOAD_ROOT.is_dir():
        for file in sorted(DOWNLOAD_ROOT.rglob("*")):
            if not file.is_file():
                continue

            # Files inside a _redownload_backup folder are handled above
            if any(root in file.parents for root in backup_roots):
                continue

            low = file.name.lower()
            suffix = file.suffix.lower()
            stem = file.stem

            # 1) Half-finished downloads
            if low.endswith((".part", ".ytdl", ".temp", ".tmp")) or ".part-frag" in low:
                partial.append(file)
                continue

            # 2) Audio that was downloaded but never converted
            if suffix in (".webm", ".m4a", ".opus", ".mp4", ".mkv") and looks_like_video_id(stem):
                leftover.append(file)
                continue

            if suffix != ".mp3":
                continue

            # 3) Copies made for shared IDs that never got tagged
            if re.fullmatch(r"[\w-]{11}__copy\d+", stem):
                leftover.append(file)
                continue

            # 4) A file named only by its YouTube ID that has no tags
            if looks_like_video_id(stem):
                tags = open_tags(file)

                if not first_text(tags, "TIT2"):
                    leftover.append(file)
                    continue

            # 5) 'Song (YouTubeID).mp3' next to 'Song.mp3' = duplicate from a re-download
            match = re.fullmatch(r"(.+) \(([\w-]{11}(?:-\d+)?)\)", stem)

            if match and looks_like_video_id(match.group(2)[:11]):
                original = file.with_name(match.group(1) + ".mp3")

                if original.exists():
                    duplicates.append(file)

    # Pictures that SHRINK was working on when the PC turned off
    if ARTWORK_FOLDER.is_dir():
        partial += sorted(ARTWORK_FOLDER.rglob("*.tmp"))

    # 6) Archive backups made when lines were removed
    if TEST_ROOT.is_dir():
        for file in sorted(TEST_ROOT.glob("download_archive*.bak")):
            if file.is_file():
                backups.append(file)

    # 7) Covers of music that is gone (for example deleted in File Explorer)
    unused_covers = []

    if DOWNLOAD_ROOT.is_dir() and ARTWORK_FOLDER.is_dir():
        used = covers_in_use()
        unused_covers = [
            file for file in sorted(ARTWORK_FOLDER.glob("*/*.jpg"))
            if path_key(file) not in used
        ]

    return {
        "Re-download backups (the _redownload_backup folder)": redownload_backups,
        "Half-finished downloads (.part and similar)": partial,
        "Leftover audio that was never finished or tagged": leftover,
        "Duplicate copies of songs (name ends with a YouTube ID)": duplicates,
        "Archive backups (.bak)": backups,
        "Cover art of music you no longer have": unused_covers,
    }


def remove_empty_folders():
    """Remove folders inside Downloads that have nothing in them."""
    removed = 0

    if not DOWNLOAD_ROOT.is_dir():
        return removed

    folders = [p for p in DOWNLOAD_ROOT.rglob("*") if p.is_dir()]

    # Deepest folders first, so parents become empty as children go
    for folder in sorted(folders, key=lambda p: len(p.parts), reverse=True):
        try:
            if not any(folder.iterdir()):
                folder.rmdir()
                removed += 1
        except Exception:
            pass

    return removed


def clean_library():
    clean_leftovers()
    clean_nfo_files()


def clean_nfo_files():
    """Ask separately about .nfo files (info files made by media players).
    Looks in every folder inside TEST_ROOT, not only in Downloads."""
    files = [
        file for file in sorted(TEST_ROOT.rglob("*"))
        if file.suffix.lower() == ".nfo" and file.is_file()
    ]

    if not files:
        print(f"\nNo .nfo files were found in {TEST_ROOT}.")
        return

    size = sum(file.stat().st_size for file in files)
    print(f"\n.nfo files in all folders of {TEST_ROOT}:")
    print(f"{len(files)} file(s), {format_size(size)}")

    for file in files[:8]:
        print(f"    {file.relative_to(TEST_ROOT)}  ({format_size(file.stat().st_size)})")

    if len(files) > 8:
        print(f"    ... and {len(files) - 8} more")

    print("This is permanent. Your songs and covers are not touched.")

    if input("Delete the .nfo files too? (y/n): ").strip().lower() != "y":
        print("The .nfo files were kept.")
        return

    deleted = 0

    for file in files:
        try:
            file.unlink()
            deleted += 1
        except Exception as error:
            print(f"  Could not delete {file.name}: {error}")

    print(f"\nDeleted {deleted} .nfo file(s).")
    removed_folders = remove_empty_folders()

    if removed_folders:
        print(f"Removed {removed_folders} empty folder(s).")


def clean_leftovers():
    print("\nScanning for leftover files...")

    # How much space the music itself uses
    library_size = 0

    if DOWNLOAD_ROOT.is_dir():
        for file in DOWNLOAD_ROOT.rglob("*"):
            try:
                if file.is_file():
                    library_size += file.stat().st_size
            except Exception:
                pass

    print(f"Your music folder uses {format_size(library_size)} in total.")

    groups = find_cleanup_candidates()

    total_files = 0
    total_size = 0

    for name, files in groups.items():
        if not files:
            continue

        size = sum(f.stat().st_size for f in files if f.exists())
        total_files += len(files)
        total_size += size

        print(f"\n{name}: {len(files)} file(s), {format_size(size)}")

        for file in files[:8]:
            try:
                shown = file.relative_to(DOWNLOAD_ROOT)
            except ValueError:
                try:
                    shown = file.relative_to(TEST_ROOT)
                except ValueError:
                    shown = file.name

            print(f"    {shown}  ({format_size(file.stat().st_size)})")

        if len(files) > 8:
            print(f"    ... and {len(files) - 8} more")

    if total_files == 0:
        print("\nNothing to clean. No leftover files were found.")
        removed_folders = remove_empty_folders()

        for root in redownload_backup_roots():
            removed_folders += prune_empty_folders(root, remove_root=True)

        if removed_folders:
            print(f"Removed {removed_folders} empty folder(s).")

        return

    print(f"\nTotal: {total_files} file(s), {format_size(total_size)} can be freed.")
    print("Your songs in the Downloads folder are not touched. Empty folders")
    print("will be removed too.")

    if groups["Re-download backups (the _redownload_backup folder)"]:
        print(
            "\nThe _redownload_backup files are older copies of songs. Check that "
            "the\nalbum in your Downloads folder is complete before you delete them."
        )

    if groups["Leftover audio that was never finished or tagged"]:
        print(
            "\nThe leftover audio may be songs you want: type FIX to finish them "
            "instead."
        )

    print("This is permanent. Files are not sent to the Recycle Bin.")

    answer = input("Delete these files? (y/n): ").strip().lower()

    if answer != "y":
        print("Nothing was deleted.")
        return

    deleted = 0
    freed = 0

    for files in groups.values():
        for file in files:
            try:
                size = file.stat().st_size
                file.unlink()
                deleted += 1
                freed += size
            except Exception as error:
                print(f"  Could not delete {file.name}: {error}")

    removed_folders = remove_empty_folders()
    removed_folders += prune_empty_folders(ARTWORK_FOLDER)

    for root in redownload_backup_roots():
        removed_folders += prune_empty_folders(root, remove_root=True)

    print(f"\nDeleted {deleted} file(s) and freed {format_size(freed)}.")

    if removed_folders:
        print(f"Removed {removed_folders} empty folder(s).")


# ==========================================
# SHRINK (type SHRINK at the link prompt)
# Makes every cover you already have at most ARTWORK_MAX_SIZE pixels, inside
# the MP3s and in Art Covers.
# ==========================================

def audio_fingerprint(path):
    """Checksum of the sound in an MP3: everything except its tags."""
    with open(path, "rb") as f:
        head = f.read(10)
        start = 0

        if head[:3] == b"ID3":
            size = 0
            for byte in head[6:10]:
                size = (size << 7) | (byte & 0x7F)
            start = 10 + size + (10 if head[5] & 0x10 else 0)

        end = f.seek(0, 2)

        if end - start >= 128:
            f.seek(end - 128)
            if f.read(3) == b"TAG":   # old-style tag at the end of the file
                end -= 128

        f.seek(start)
        digest = hashlib.sha1()
        left = end - start

        while left > 0:
            block = f.read(min(left, 1 << 20))
            if not block:
                break
            digest.update(block)
            left -= len(block)

        return digest.hexdigest(), end - start


def shrink_song_cover(path, shrink):
    """Replace the big pictures inside one MP3. All work is done on a copy, which
    only takes the song's place after its sound was checked to be identical.
    If anything goes wrong the song stays as it was. Returns the bytes saved."""
    # CLEAN removes .tmp files, in case the PC turns off right here
    temp = path.with_name("~cover.tmp")

    try:
        before = path.stat().st_size
        shutil.copy2(path, temp)
        tags = ID3(temp)

        for picture in tags.getall("APIC"):
            if cover_too_big(picture.data):
                picture.data = shrink(picture.data)
                picture.mime = "image/jpeg"

        # Little padding: otherwise the file keeps its size and nothing is saved
        tags.save(temp, v2_version=3, v23_sep=None, padding=lambda info: 1024)

        sound = audio_fingerprint(path)

        if sound[1] <= 0 or audio_fingerprint(temp) != sound:
            raise RuntimeError("the check of the new file failed, so it was not used")

        os.replace(temp, path)
        return before - path.stat().st_size
    finally:
        temp.unlink(missing_ok=True)


def shrink_covers():
    if not FFMPEG:
        print("\nFFmpeg was not found. Install it or add it to PATH.")
        return

    size = f"{ARTWORK_MAX_SIZE}x{ARTWORK_MAX_SIZE}"
    print(f"\nLooking for covers larger than {size}...")

    songs = []
    pictures = []
    unreadable = []
    total_songs = 0
    cover_bytes = 0

    for file in with_progress(sorted(DOWNLOAD_ROOT.rglob("*.mp3")), "songs checked"):
        total_songs += 1

        try:
            big = [p for p in ID3(file).getall("APIC") if cover_too_big(p.data)]
        except ID3NoHeaderError:
            continue
        except Exception as error:
            unreadable.append(f"{file.name}: {error}")
            continue

        if big:
            songs.append(file)
            cover_bytes += sum(len(p.data) for p in big)

    for file in sorted(ARTWORK_FOLDER.rglob("*")):
        if file.suffix.lower() not in (".jpg", ".jpeg"):
            continue

        try:
            data = file.read_bytes()
        except OSError as error:
            unreadable.append(f"{file.name}: {error}")
            continue

        if cover_too_big(data):
            pictures.append(file)
            cover_bytes += len(data)

    for line in unreadable:
        print(f"  Could not read {line}")

    if not songs and not pictures:
        print(f"Nothing to do. No cover is larger than {size}.")
        return

    print(f"\nSongs with a larger cover inside:  {len(songs)} of {total_songs}")
    print(f"Larger pictures in Art Covers:     {len(pictures)}")
    print(f"Space these covers use now:        {format_size(cover_bytes)}")
    print(f"\nThey are replaced by the same picture at {size} or less. The sound and")
    print("the other tags are not changed. The large covers are gone afterwards.")
    print("Close your music player first, because open songs can't be changed.")

    if input("Shrink these covers? (y/n): ").strip().lower() != "y":
        print("Nothing was changed.")
        return

    done = {}   # large picture -> small one, so an album's cover is made once

    def shrink(data):
        key = hashlib.sha1(data).digest()
        if key not in done:
            done[key] = limit_cover(data)
        return done[key]

    saved = 0
    changed_songs = 0
    changed_pictures = 0
    failed = []

    try:
        for file in with_progress(songs, "songs changed"):
            try:
                saved += shrink_song_cover(file, shrink)
                changed_songs += 1
            except Exception as error:
                failed.append(f"{file.name}: {one_line(error)[:120]}")

        for file in with_progress(pictures, "pictures changed"):
            temp = file.with_name("~cover.tmp")

            try:
                data = file.read_bytes()
                small = shrink(data)
                temp.write_bytes(small)
                os.replace(temp, file)
                saved += len(data) - len(small)
                changed_pictures += 1
            except Exception as error:
                failed.append(f"{file.name}: {one_line(error)[:120]}")
            finally:
                temp.unlink(missing_ok=True)

    except KeyboardInterrupt:
        print("\nStopped. Type SHRINK again to do the rest.")

    print(f"\nChanged {changed_songs} song(s) and {changed_pictures} picture(s).")
    print(f"Freed {format_size(max(0, saved))}.")

    if failed:
        print(f"\nNot changed ({len(failed)}), these are still as they were:")
        for line in failed[:20]:
            print(f"  - {line}")
        if len(failed) > 20:
            print(f"  ... and {len(failed) - 20} more")
        print("If a song was open in a player, close it and type SHRINK again.")


# ==========================================
# HELP (type HELP at the link prompt)
# ==========================================

def show_help():
    print_bar("=", True)
    print("          AVAILABLE COMMANDS")
    print_bar("=")

    print("""
PASTE A LINK
  Artist page link
      Downloads every album, single and EP. It compares YouTube Music, the
      archive and your folders, then downloads what is new or missing.
  Album / single / EP link
      Downloads that release the same way.
  Song link (a link with watch?v=)
      Downloads that one song. If it belongs to a release it goes into that
      release's folder, otherwise it goes into the artist's Other folder.
  Several links at once
      Put quotation marks around each one, with a space between them:
        "first link" "second link" "third link"
      They can be of any kind and are downloaded one after the other.
      A single link does not need quotation marks.

IF SOMETHING FAILS (automatic)
  When a song fails or YouTube blocks the downloads, everything pauses for
  RETRY_SECONDS and tries again, until it works. You can leave it running.
  On a bot check it first switches to the next file in the Cookies folder
  (cookie.txt, then cookie_backup_1.txt, then cookie_backup_2.txt). When all
  have failed it waits, then starts again with cookie.txt.
  Songs that can never be downloaded (removed, private, blocked in your
  country...) are skipped and listed at the end.
  Ctrl+C stops the downloads and keeps the finished songs.
  A song only appears in Downloads when it is whole, and gets its tags and name
  right away. A progress bar shows how far the release is.

IF THE WINDOW CLOSES OR THE PC TURNS OFF (automatic)
  The links you are downloading are saved in unfinished_links.txt until they are
  done. Start the script again and it offers to continue. Finished songs are
  kept, and a song that was only half downloaded starts over.

COVER ART (automatic)
  Each release gets a picture in Art Covers > Artist > Album name.jpg, and the
  same cover goes inside its MP3s. Sources: MusicBrainz, then Apple / iTunes,
  then the YouTube thumbnail. To add covers to music you already have, paste
  its link again: the songs are not downloaded again.
  To use your own picture, save it over the .jpg before the MP3s get a cover.

TYPE A COMMAND
  HELP  (or ?)
      Shows this list.
  UPDATE
      Lists your artists by number. Pick one or more (2, or 1,3, or 2-4, or
      ALL) and it looks for new songs on their artist page and downloads them.
  MANAGE  (or DELETE)
      Browse your library with number keys:
        Artist > Albums / Singles & EPs / Other > release > tracks
      At the release list, pick one or more albums/singles (2, or 1,3, or 2-4,
      or ALL) and choose: open it, delete the whole release (all tracks, the
      folder, its cover art and the archive lines), re-download it, or refresh its artist
      tags (keeps the files).
      Inside a release, pick tracks and choose Delete (removes the files and
      their archive lines) or Fix (change a title, or re-download a track).
      After picking an artist, 4 deletes the entire artist: all music, cover
      art, archive lines and saved links.
      While browsing: 0 or Enter goes back one step.
      When picking tracks you can type 3, or 1,4,6, or 2-5, or ALL.
  TAG
      Change the tags of songs with number keys: album artist, artist, album,
      year or track number. Use it when your music player splits an album or
      shows it under Various Artists. Pick an artist, then one or more
      releases, then the tag. It shows a preview and asks before changing.
      To change a song's title, use MANAGE > Fix.
  VARIOUS
      Goes through every song in the Various Artists folder, finds who made it,
      and moves it into that artist's own folder. Missing artist folders are
      created. It shows what it found first, and you choose whether albums with
      several artists are split up or stay together.
  PHOTOS
      Saves a photo of each artist in their folder (artist.jpg and folder.jpg)
      for music servers such as Navidrome and Jellyfin. It comes from the
      artist's own YouTube Music page. New downloads get one by themselves.
  ARTISTS
      For music servers and apps such as Navidrome and Amperfy that show
      'LISA, Megan Thee Stallion' as a separate artist next to 'LISA'. Updates
      the songs you have and sets how new downloads are tagged.
  FIX
      First it looks for unfinished downloads: songs still named with random
      letters and numbers. It gives them their tags, name and cover, and
      downloads the ones that are broken again.
      Then it cleans up files you already have: bilingual titles (like
      夜のピエロ - Yoru No Pierrot) in files, tags and folders, track
      numbers written like 3/11 (changed to plain 3), and albums with
      several album artists (changed to ONE album artist, the artist folder
      they are in). It also moves songs from folders like @ado1024 into the
      artist's own folder (Ado > Other) when that channel is an artist on
      YouTube Music. It shows a preview first and asks before changing.
  SHRINK
      Makes the covers you already have at most ARTWORK_MAX_SIZE pixels, inside
      the songs and in Art Covers, to save space. It shows what it found and
      asks first. New covers are saved at this size by themselves.
  CLEAN
      Finds leftover files that waste space: the _redownload_backup folder,
      half-finished downloads, untagged leftovers, duplicate copies of songs
      (names ending in a YouTube ID), archive backups (.bak) and cover art of
      music you deleted yourself in File Explorer. It shows
      what it found and how much space it uses, then asks before deleting.
      Then it asks separately about .nfo files, in all folders inside
      PYTHON MUSIC TEST.
  (press Enter on an empty line)
      Quits the program.
""")

    print("YOUR FILES")
    print(f"  Music:             {DOWNLOAD_ROOT}")
    print(f"  Cover art:         {ARTWORK_FOLDER}")
    print(f"  Release archive:   {RELEASE_ARCHIVE.name}")
    print(f"  Other archive:     {OTHER_ARCHIVE.name}")
    print(f"  Saved links:       {LINKS_ARCHIVE.name}")
    print(f"  Unfinished links:  {UNFINISHED_FILE.name}")
    print(f"  Cookies in use:    {cookie_status()}")

    print("\nSETTINGS (at the top of the script)")
    print(f"  TRACKS_AT_ONCE      = {TRACKS_AT_ONCE}   (tracks downloaded at the same time)")
    print(f"  ARTWORK_MAX_SIZE    = {ARTWORK_MAX_SIZE}   (largest width/height of cover art)")
    print(f"  RETRY_SECONDS       = {RETRY_SECONDS}   (pause before trying again)")
    print(f"  ENGLISH_TITLES_ONLY = {ENGLISH_TITLES_ONLY}   (keep only the English part of titles)")
    print(f"  COOKIES_BROWSER     = \"{COOKIES_BROWSER}\"   (browser used for YouTube's bot check)")
    print(f"  COUNTDOWN_SECONDS   = {COUNTDOWN_SECONDS}   (time to react for songs in Other)")


# ==========================================
# PROCESS ONE LINK
# ==========================================

def process_link(link, yt):
    link = link.strip()
    CURRENT["link"] = link
    CURRENT["artist_id"] = ""

    try:
        process_one_link(link, yt)
    finally:
        CURRENT["link"] = ""
        CURRENT["artist_id"] = ""


def process_one_link(link, yt):

    # 1) Song link (watch?v=...)
    video_id = get_video_id(link)
    if video_id:
        process_song(video_id, yt)
        return

    # 2) Album / single / EP link
    browse_id = get_album_browse_id(link, yt)
    if browse_id:
        print("\nRetrieving release information...")
        album = yt.get_album(browse_id)
        process_album(album, release_id=browse_id)
        return

    # 3) Artist page link
    if is_artist_link(link):
        process_artist(link, yt)
        return

    raise ValueError(
        "That doesn't look like a song, album, single, EP or artist link. "
        "Open it on YouTube Music and copy the link from the address bar or Share. "
        "Type HELP to see all commands."
    )


# ==========================================
# SEVERAL LINKS AT ONCE:  "link one" "link two" "link three"
# ==========================================

def split_links(text):
    """Turn what was typed into a list of links.
    Without quotation marks it is one link, used exactly as typed.
    Raises ValueError when the quotation marks are not right."""

    # Curly quotes (from Word, Discord, phones) count as normal ones
    text = re.sub(r"[\u201c\u201d\u201e\u201f\uff02]", '"', text).strip()

    if '"' not in text:
        if len(re.findall(r"https?://", text, flags=re.IGNORECASE)) > 1:
            raise ValueError(
                "That looks like more than one link. Put quotation marks around "
                'each one:\n  "link one" "link two"'
            )
        return [text]

    if text.count('"') % 2:
        raise ValueError(
            "A quotation mark is missing. Every link needs one before and one "
            'after it:\n  "link one" "link two"'
        )

    links = [link.strip() for link in re.findall(r'"([^"]*)"', text)]
    outside = re.sub(r'"[^"]*"', " ", text).strip(" ,;\t")

    if re.search(r"[^\s,;]", outside):
        raise ValueError(
            f"This part is not inside quotation marks: {outside}\n"
            'Every link needs them:  "link one" "link two"'
        )

    for link in links:
        if len(re.findall(r"https?://", link, flags=re.IGNORECASE)) > 1:
            raise ValueError(
                "Two links are inside the same quotation marks. Give each link "
                'its own:\n  "link one" "link two"'
            )

    links = list(dict.fromkeys(link for link in links if link))

    if not links:
        raise ValueError("There is no link between the quotation marks.")

    return links


def process_links(links, yt, names=None):
    """Download the links one after the other. A link that fails does not stop
    the rest. Only Ctrl+C does. names: what to call a link on screen."""
    names = names or {}
    UPDATED.clear()
    FLAGS["stopped"] = False
    FLAGS["several_links"] = len(links) > 1
    SKIPPED.clear()
    failed = []
    waiting = []
    add_unfinished_links(links)

    for index, link in enumerate(links, 1):
        if len(links) > 1:
            print_bar("#", True)
            print(f"{index} of {len(links)}: {names.get(link, link)}")
            print_bar("#")

        try:
            process_link(link, yt)
        except Exception as error:
            print(f"\nCould not process that link: {error}")
            failed.append(link)
        except KeyboardInterrupt:
            FLAGS["stopped"] = True

        if FLAGS["stopped"]:
            # The link it stopped at is not complete, so it is listed again too
            waiting = [link] + links[index:]
            failed = [f for f in failed if f != link]
            break

        remove_unfinished_links([link])

    if len(links) > 1:
        print_bar("#", True)
        print(f"ALL LINKS: {len(links) - len(waiting) - len(failed)} of {len(links)} done")
        print_bar("#")

        if failed:
            print("\nThese links could not be processed:")
            for link in failed:
                print(f"  {names.get(link, link)}")

    if SKIPPED:
        print(f"\nSongs that could not be downloaded ({len(SKIPPED)}):")
        for song, reason, link in SKIPPED:
            print(f"  - {song}\n      {reason}\n      {link}")

    if waiting:
        print("\nYou stopped the downloads. The next time you start the script, it offers")
        print("to continue them. To continue without restarting, paste this line:\n")
        print(" ".join(f'"{link}"' for link in waiting))


# ==========================================
# ARTIST PHOTOS (automatic, or type PHOTOS at the link prompt)
# The photo comes from the artist's own YouTube Music page, found by ID and not
# by name, so two artists called Eve are not mixed up.
# ==========================================

def find_photo(folder, stem):
    """The artist.* or folder.* picture in this folder, or None."""
    for ending in (".jpg", ".jpeg", ".png", ".webp"):
        if (folder / f"{stem}{ending}").is_file():
            return folder / f"{stem}{ending}"

    return None


def save_artist_photo(folder, artist_id, replace=False):
    """Save the artist's photo in the artist folder. Pictures that are already
    there are only replaced when replace is True.
    Returns 'saved', 'kept', or the reason there is no photo."""
    try:
        if not folder.is_dir():
            return "the artist folder does not exist"

        mine = find_photo(folder, "artist")

        if mine and not replace:
            # Give the other kind of server the same picture
            if not find_photo(folder, "folder"):
                shutil.copyfile(mine, folder / f"folder{mine.suffix.lower()}")
            return "kept"

        if not FFMPEG:
            return "FFmpeg was not found"

        if not artist_id or not YT_CLIENT:
            return "the artist page is not known"

        try:
            page = YT_CLIENT.once("get_artist", artist_id)
        except Exception:
            return "there is no artist page on YouTube Music"

        pictures = [p for p in (page.get("thumbnails") or []) if p.get("url")]

        if not pictures:
            return "the artist page has no photo"

        best = max(pictures, key=lambda p: p.get("width") or 0)["url"]
        size = ARTWORK_MAX_SIZE
        # Ask for a square: YouTube then crops the wide photo around the face
        square = re.sub(r"=w\d+-h\d+.*$", f"=w{size}-h{size}-p-l90-rj", best)
        photo = None

        for url in dict.fromkeys((square, best)):
            try:
                data = artwork_fetch(url)
                if image_extension(data):
                    photo = ffmpeg_to_jpg(data, square=True, max_size=size)
                    break
            except Exception:
                continue

        if not photo:
            return "the photo could not be downloaded"

        for name in PHOTO_NAMES:
            old = find_photo(folder, Path(name).stem)

            if old and not replace:
                continue
            if old:
                old.unlink()

            (folder / name).write_bytes(photo)

        return "saved"

    except Exception as error:
        return one_line(error)


def remove_lonely_photos(artist_folder):
    """Delete the photos of an artist folder when nothing else is left in it."""
    try:
        left = list(artist_folder.iterdir())

        if left and all(p.is_file() and p.name.lower() in PHOTO_NAMES for p in left):
            for photo in left:
                photo.unlink()
    except OSError:
        pass


def get_artist_photos(yt):
    folders = []

    if DOWNLOAD_ROOT.is_dir():
        folders = sorted(
            [p for p in DOWNLOAD_ROOT.iterdir() if p.is_dir() and any(p.rglob("*.mp3"))],
            key=lambda p: p.name.lower(),
        )

    if not folders:
        print("\nThere are no artists yet.")
        return

    print("\nArtists:\n")

    for i, folder in enumerate(folders, 1):
        print(f"  {i}) {folder.name}" + ("  (has a photo)" if find_photo(folder, "artist") else ""))

    print("\nALL gets a photo for every artist that has none. To replace a photo, pick")
    print("that artist's number.")

    while True:
        selection = input(
            "\nSelect artist number(s). Examples: 2   or   1,3   or   2-4   or   ALL\n"
            "(0 or Enter to go back): "
        ).strip()

        if selection in ("", "0"):
            return

        chosen = parse_selection(selection, len(folders))

        if chosen:
            break

        print(f"I couldn't read that. Use numbers from 1 to {len(folders)}.")

    everyone = selection.lower() in ("all", "a", "*")
    selected = [folders[n - 1] for n in chosen]
    existing = [f for f in selected if find_photo(f, "artist")]
    replace = False

    if existing and not everyone:
        names = ", ".join(f.name for f in existing[:5]) + (", ..." if len(existing) > 5 else "")
        answer = input(f"Replace the photo you have now of {names}? (y/n): ")
        replace = answer.strip().lower() == "y"

    print()
    FLAGS["stopped"] = False
    several = FLAGS["several_links"]
    FLAGS["several_links"] = True   # don't stop to ask questions
    saved = 0
    kept = 0

    try:
        for folder in selected:
            has_photo = folder in existing

            if has_photo and not replace:
                save_artist_photo(folder, "")   # only adds a missing folder.jpg
                kept += 1
                continue

            result = save_artist_photo(folder, artist_id_for_folder(folder, yt), replace)

            if result == "saved":
                saved += 1
                print(f"  {folder.name}: photo saved")
            else:
                print(f"  {folder.name}: no photo, {result}")
    finally:
        FLAGS["several_links"] = several

    print(f"\nSaved {saved} photo(s). Kept {kept} that you already had.")

    if saved:
        print("Scan the library again on your music server to see them.")


# ==========================================
# VARIOUS ARTISTS (type VARIOUS at the link prompt)
# Moves the songs of the Various Artists folder into the folders of the artists
# who made them. A missing artist folder is created.
# ==========================================

def is_various(folder_name):
    return folder_name.strip().casefold() in VARIOUS_NAMES


def mark_sorted_songs(folder, video_ids):
    """Mark songs that came from a Various Artists release."""
    for file in folder.glob("*.mp3"):
        tags = open_tags(file)

        if (
            tags is not None and read_ytid(tags)[0] in video_ids
            and not first_text(tags, SORTED_MARK)
        ):
            tags.add(TXXX(encoding=3, desc="SORTEDFROM", text="Various Artists"))
            tags.save(file, v2_version=3, v23_sep=None)


class ArtistFinder:
    """Finds the main artist of songs in a Various Artists folder."""

    def __init__(self, yt):
        self.yt = yt
        self.albums = {}    # release ID -> its tracks
        self.names = {}     # artist ID -> artist name

    def tracks_of(self, release_id):
        if release_id not in self.albums:
            try:
                self.albums[release_id] = self.yt.get_album(release_id).get("tracks") or []
            except Exception:
                self.albums[release_id] = []

        return self.albums[release_id]

    def name_of(self, artist_id, name):
        """The name on the artist's own page. One artist can be written in two
        ways (Yousa Ling and its Chinese name), and this makes them the same."""
        if not artist_id:
            return name

        if artist_id not in self.names:
            try:
                page_name = clean_artist(self.yt.once("get_artist", artist_id).get("name"))
            except Exception:
                page_name = ""

            self.names[artist_id] = name_for_folder(
                artist_id, page_name if clean_or_blank(page_name) else name
            )

        return self.names[artist_id]

    def find(self, file, category):
        """Returns (all artists with the main one first, ID of the main one).
        No artists when it is not known."""
        tags = open_tags(file)

        if tags is None:
            return [], ""

        # An album artist you set yourself with TAG
        chosen = first_text(tags, "TPE2").strip()
        tagged = listed_artists(tags) or split_artists(first_text(tags, "TPE1"), chosen)
        tagged = [name for name in tagged if not is_various(name)]

        if chosen.casefold() in [name.casefold() for name in tagged]:
            return merge_artists(chosen, tagged), ""

        # The release's own track list is the most reliable. The song page can
        # leave artists out or put them in another order.
        video_id, release_id = read_ytid(tags)
        entries = find_archive_entries(file, category, file.parent.name)

        if entries:
            video_id = video_id or entries[0]["video_id"]
            release_id = release_id or entries[0]["release_id"]

        artists = []

        if release_id.startswith("MPREb_"):
            tracks = self.tracks_of(release_id)
            title = normalize(first_text(tags, "TIT2"))
            match = [t for t in tracks if t.get("videoId") == video_id] or [
                t for t in tracks
                if title and normalize(english_title(t.get("title") or "")) == title
            ]
            artists = (match[0].get("artists") or []) if match else []

        def performers(items):
            return [
                a for a in items
                if clean_or_blank(a.get("name")) and not is_various(clean_artist(a["name"]))
            ]

        artists = performers(artists)

        if not artists and video_id:
            try:
                songs = self.yt.get_watch_playlist(videoId=video_id, limit=1).get("tracks")
            except Exception:
                songs = None

            if songs and songs[0].get("videoId") == video_id:
                artists = performers(songs[0].get("artists") or [])

        if not artists:
            return tagged, ""

        # Use the names on the artists' own pages, not a second spelling of them
        listed = [clean_artist(a["name"]) for a in artists]
        names = [self.name_of(a.get("id"), name) for a, name in zip(artists, listed)]
        spellings = {normalize(name) for name in listed}
        others = [name for name in tagged if normalize(name) not in spellings]
        return merge_artists(names[0], names, others), artists[0].get("id") or ""


def move_to_artist(file, names, category):
    """Move one song out of Various Artists. Returns its new path, or None when
    the artist already has a file with that name."""
    source = file.parent
    artist = names[0]
    target = DOWNLOAD_ROOT / clean_name(artist) / category

    if category != "Other":
        target = target / source.name

    target = target / file.name

    if target.exists():
        return None

    old_covers = [
        cover for cover in cover_paths(
            [file], source.relative_to(DOWNLOAD_ROOT).parts[0], category,
            [] if category == "Other" else [source.name],
        ) if cover.is_file()
    ]

    tags = ID3(file)
    put_artists(tags, names)
    tags.setall("TPE2", [TPE2(encoding=3, text=artist)])
    tags.delall("TCMP")   # the 'compilation' mark makes players say Various Artists
    tags.add(TXXX(encoding=3, desc="SORTEDFROM", text="Various Artists"))

    target.parent.mkdir(parents=True, exist_ok=True)
    rename_song(file, target)

    try:
        tags.save(target, v2_version=3, v23_sep=None)
    except Exception:
        rename_song(target, file)   # all or nothing
        raise

    # Each artist gets a copy of the cover
    for cover in old_covers:
        copy = ARTWORK_FOLDER / clean_name(artist) / cover.name

        if not copy.exists():
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(cover, copy)

    return target


def sort_various_artists(yt):
    sources = [
        folder for folder in sorted(DOWNLOAD_ROOT.glob("*"))
        if folder.is_dir() and is_various(folder.name)
    ]
    files = []   # (file, category)

    for source in sources:
        for category in CATEGORY_MENU.values():
            pattern = "*.mp3" if category == "Other" else "*/*.mp3"
            files += [(file, category) for file in sorted((source / category).glob(pattern))]

    if not files:
        print("\nThere are no songs in a Various Artists folder.")
        return

    print(f"\nFinding the artist of {len(files)} song(s) in Various Artists...")

    FLAGS["stopped"] = False
    finder = ArtistFinder(yt)
    existing = {p.name.casefold() for p in DOWNLOAD_ROOT.iterdir() if p.is_dir()}
    songs = []      # (file, category, artists)
    unknown = []
    artist_ids = {}

    for file, category in with_progress(files, "songs checked"):
        if looks_unfinished(file):
            unknown.append((file, "not finished, type FIX first"))
            continue

        names, artist_id = finder.find(file, category)

        if names:
            songs.append((file, category, names))
            if artist_id:
                artist_ids.setdefault(clean_name(names[0]), artist_id)
        else:
            unknown.append((file, "the artist is not known"))

    by_artist = {}
    by_release = {}

    for song in songs:
        file, category, names = song
        by_artist.setdefault(clean_name(names[0]).casefold(), []).append(song)

        if category != "Other":
            by_release.setdefault(file.parent, set()).add(clean_name(names[0]).casefold())

    if by_artist:
        print(f"\nFound {len(by_artist)} artist(s):\n")

        for key in sorted(by_artist):
            group = by_artist[key]
            note = "" if key in existing else "  (new folder)"
            print(f"  {clean_name(group[0][2][0])}: {len(group)} song(s){note}")
            for file, _, _ in group[:3]:
                print(f"      {file.stem}")
            if len(group) > 3:
                print(f"      ... and {len(group) - 3} more")

    if unknown:
        print(f"\nThese {len(unknown)} stay where they are:")
        for file, reason in unknown[:10]:
            print(f"  - {file.stem}: {reason}")
        if len(unknown) > 10:
            print(f"  ... and {len(unknown) - 10} more")

    if not songs:
        return

    mixed = {folder for folder, artists in by_release.items() if len(artists) > 1}

    if mixed:
        print(f"\n{len(mixed)} album(s) have songs by several artists:\n")
        for folder in sorted(mixed)[:15]:
            print(f"  - {folder.name} ({len(by_release[folder])} artists)")
        if len(mixed) > 15:
            print(f"  ... and {len(mixed) - 15} more")

        print("\n1) Move every song to its own artist. These albums are split up: each")
        print("   artist gets a folder of the album with only their own songs.")
        print("2) Keep these albums together in Various Artists, and move the rest")

        while True:
            choice = input("\nSelect 1 or 2 (0 or Enter to go back): ").strip()

            if choice in ("", "0"):
                print("Nothing was changed.")
                return
            if choice in ("1", "2"):
                break

        if choice == "2":
            songs = [song for song in songs if song[0].parent not in mixed]

        if not songs:
            print("There is nothing else to move.")
            return
    elif input("\nMove these songs? (y/n): ").strip().lower() != "y":
        print("Nothing was changed.")
        return

    moved = 0
    problems = []
    artists_done = {}

    try:
        for file, category, names in with_progress(songs, "songs moved"):
            try:
                target = move_to_artist(file, names, category)
            except Exception as error:
                problems.append(f"{file.stem}: {one_line(error)}")
                continue

            if target:
                moved += 1
                artists_done[clean_name(names[0])] = True
            else:
                problems.append(f"{file.stem}: {names[0]} already has a song with this file name")
    except KeyboardInterrupt:
        FLAGS["stopped"] = True

    # The old covers and empty folders. Every artist has a copy of the cover now
    used = covers_in_use()

    for source in sources:
        folder = ARTWORK_FOLDER / source.name

        for cover in folder.glob("*.jpg"):
            if path_key(cover) not in used and any(
                (ARTWORK_FOLDER / artist / cover.name).is_file() for artist in artists_done
            ):
                cover.unlink()

        prune_empty_folders(folder, remove_root=True)
        prune_empty_folders(source)
        remove_lonely_photos(source)
        prune_empty_folders(source, remove_root=True)

    if ARTIST_PHOTOS and artists_done and not FLAGS["stopped"]:
        photos = 0

        try:
            for artist in with_progress(artists_done, "artist photos"):
                if artist in artist_ids:
                    result = save_artist_photo(DOWNLOAD_ROOT / artist, artist_ids[artist])
                    photos += result == "saved"
        except KeyboardInterrupt:
            FLAGS["stopped"] = True

        if photos:
            print(f"\nSaved {photos} artist photo(s).")

    print(f"\nMoved {moved} song(s) to {len(artists_done)} artist(s).")

    if problems:
        print(f"\nNot moved ({len(problems)}):")
        for line in problems[:20]:
            print(f"  - {line}")
        if len(problems) > 20:
            print(f"  ... and {len(problems) - 20} more")

    if FLAGS["stopped"]:
        print("You stopped it. Type VARIOUS again to do the rest.")

    if moved:
        print("Scan the library again on your music server to see the change.")


# ==========================================
# UPDATE (type UPDATE at the link prompt)
# Pick artists by number, then look for songs you don't have yet.
# ==========================================

def artist_id_for_folder(folder, yt):
    """The YouTube Music artist of an artist folder, or ''.
    Music from before links were saved is recognized by its albums."""
    for entry in read_saved_links():
        if entry["folder"].casefold() == folder.name.casefold() and entry["artist_id"]:
            return entry["artist_id"]

    if folder.name.startswith("@"):
        try:
            return find_artist(f"https://www.youtube.com/{folder.name}", yt)
        except ValueError:
            return ""

    release_ids = []

    for category in ("Albums", "Singles & EPs"):
        for release in sorted((folder / category).glob("*/")):
            first = next(iter(sorted(release.glob("*.mp3"))), None)

            if first:
                release_ids += [
                    e["release_id"]
                    for e in find_archive_entries(first, category, release.name)
                ]

    # Only an artist with exactly the folder's name counts, never a guess
    for release_id in list(dict.fromkeys(release_ids))[:8]:
        try:
            browse_id = get_album_browse_id(f"list={release_id}", yt)
            artists = (yt.get_album(browse_id).get("artists") or []) if browse_id else []
        except Exception:
            continue

        for artist in artists:
            name = clean_name(clean_artist(artist.get("name")))

            if artist.get("id") and name.casefold() == folder.name.casefold():
                return artist["id"]

    return ""


def update_library(yt):
    folders = []

    if DOWNLOAD_ROOT.is_dir():
        folders = sorted(
            [p for p in DOWNLOAD_ROOT.iterdir() if p.is_dir() and any(p.rglob("*.mp3"))],
            key=lambda p: p.name.lower(),
        )

    if not folders:
        print("\nThere is no music to update yet. Paste a link first.")
        return

    print("\nWhich artist do you want to update?\n")

    for i, folder in enumerate(folders, 1):
        print(f"  {i}) {folder.name}")

    while True:
        selection = input(
            "\nSelect artist number(s). Examples: 2   or   1,3   or   2-4   or   ALL\n"
            "(0 or Enter to go back): "
        ).strip()

        if selection in ("", "0"):
            return

        chosen = parse_selection(selection, len(folders))

        if chosen:
            break

        print(f"I couldn't read that. Use numbers from 1 to {len(folders)}.")

    selected = [folders[n - 1] for n in chosen]

    # Artists you only took some albums or songs from: say what will happen
    whole = {
        e["folder"].casefold() for e in read_saved_links() if is_artist_link(e["link"])
    }
    partial = [f.name for f in selected if f.name.casefold() not in whole]

    print("\nThis looks at each artist's page and downloads every album, single and")
    print("EP song you don't have yet.")

    if partial:
        print("\nNo artist page link is saved for these, so if you only wanted some of")
        print("their music, this will download the rest too:")
        for name in partial:
            print(f"  - {name}")

    word = "this artist" if len(selected) == 1 else f"these {len(selected)} artists"
    answer = input(f"\nSearch for new songs from {word}? (y/n): ").strip().lower()

    if answer != "y":
        print("Nothing was downloaded.")
        return

    FLAGS["stopped"] = False
    FLAGS["several_links"] = True   # don't stop to ask questions
    names = {}
    unknown = []

    print("\nFinding the artist pages...")

    for folder in selected:
        artist_id = artist_id_for_folder(folder, yt)

        if not artist_id:
            unknown.append(folder.name)
            continue

        link = f"https://music.youtube.com/channel/{artist_id}"
        names[link] = folder.name

        # Tie the page to this folder, so new songs land in the same place
        CURRENT["link"] = link
        save_link(folder.name, artist_id)
        CURRENT["link"] = ""

    if names:
        process_links(list(names), yt, names)

        print_bar("=", True)
        print("          UPDATE FINISHED")
        print_bar("=")

        for artist, count, releases in UPDATED:
            if count:
                print(f"  {artist}: {count} new song(s)  ({', '.join(releases)})")
            else:
                print(f"  {artist}: no new songs")

    if unknown:
        print("\nI could not find the artist page of:")
        for name in unknown:
            print(f"  - {name}")
        print("Paste the artist's YouTube Music link once. After that UPDATE knows it.")


# ==========================================
# MAIN
# ==========================================

def main():
    global ACTIVE_BROWSER, YT_CLIENT

    print_bar("=", True)
    print(paint("      Music downloader", TITLE_COLOR))
    print_bar("=")

    if not Path(YT_DLP).is_file():
        print("\nERROR: yt-dlp.exe not found.")
        return

    DOWNLOAD_ROOT.mkdir(parents=True, exist_ok=True)

    # Work out which cookies to use for YouTube's bot check
    ACTIVE_BROWSER = detect_browser() if COOKIES_BROWSER == "auto" else COOKIES_BROWSER
    print(f"\nCookies: {cookie_status()}")
    show_cookie_files()

    if browser_cookies_in_use() and ACTIVE_BROWSER in ("edge", "chrome", "brave"):
        print(
            f"Note: {ACTIVE_BROWSER} cookies often can't be read on Windows. "
            "If that happens the script\ncontinues without them. "
            "Firefox or a cookie.txt file works more reliably."
        )

    print("Type HELP to see all commands.")

    yt = RetryingYTMusic(YTMusic(language=LANGUAGE, location=LOCATION))
    YT_CLIENT = yt

    try:
        continue_unfinished(yt)
    except Exception as error:
        print(f"\nCould not continue the unfinished downloads: {error}")
    except KeyboardInterrupt:
        print("\nStopped.")

    while True:
        link = input(
            "\nPaste an artist / album / single / EP / song link\n"
            'For several at once, put each in quotation marks: "link" "link"\n'
            "(or type HELP for all commands, or press Enter to quit): "
        ).strip()

        if not link:
            break

        command = link.lower()

        if command in ("help", "?", "commands"):
            show_help()
            continue

        if command == "fix":
            FLAGS["stopped"] = False

            try:
                fix_unfinished_downloads(yt)

                if FLAGS["stopped"]:
                    continue

                fix_existing_titles()
                fix_track_numbers()
                fix_album_artists()
                fix_handle_folders()
            except KeyboardInterrupt:
                print("\nStopped.")
            except Exception as error:
                print(f"\nCould not finish the cleanup: {error}")
            continue

        if command == "update":
            try:
                update_library(yt)
            except Exception as error:
                print(f"\nUPDATE stopped because of an error: {error}")
            except KeyboardInterrupt:
                print("\nStopped.")
            continue

        if command in ("tag", "tags"):
            try:
                tag_library()
            except Exception as error:
                print(f"\nTAG stopped because of an error: {error}")
            except KeyboardInterrupt:
                print("\nStopped.")
            continue

        if command in ("artists", "artist"):
            try:
                fix_artist_entries()
            except Exception as error:
                print(f"\nARTISTS stopped because of an error: {error}")
            except KeyboardInterrupt:
                print("\nStopped. Type ARTISTS again to do the rest.")
            continue

        if command in ("various", "various artists", "various artist"):
            try:
                sort_various_artists(yt)
            except Exception as error:
                print(f"\nVARIOUS stopped because of an error: {error}")
            except KeyboardInterrupt:
                print("\nStopped.")
            continue

        if command in ("photos", "photo"):
            try:
                get_artist_photos(yt)
            except Exception as error:
                print(f"\nPHOTOS stopped because of an error: {error}")
            except KeyboardInterrupt:
                print("\nStopped.")
            continue

        if command in ("shrink", "covers"):
            try:
                shrink_covers()
            except Exception as error:
                print(f"\nSHRINK stopped because of an error: {error}")
            except KeyboardInterrupt:
                print("\nStopped. Nothing was damaged. Type SHRINK to continue.")
            continue

        if command in ("clean", "cleanup"):
            try:
                clean_library()
            except Exception as error:
                print(f"\nCould not finish the cleanup: {error}")
            continue

        if command in ("manage", "delete"):
            FLAGS["stopped"] = False

            try:
                manage_library(yt)
            except Exception as error:
                print(f"\nMANAGE stopped because of an error: {error}")
            except KeyboardInterrupt:
                print("\nStopped.")

            continue

        try:
            links = split_links(link)
        except ValueError as error:
            print(f"\n{error}\nNothing was downloaded.")
            continue

        process_links(links, yt)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        print("\nUNEXPECTED ERROR:\n")
        traceback.print_exc()

    input("\nPress Enter to close...")
