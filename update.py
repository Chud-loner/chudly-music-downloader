"""New versions of the app itself, from the releases of its GitHub project.

A release needs one file with "setup" in its name that ends in .exe. The version is read
from the tag, such as v0.12.0 or 0.12.0-beta, and what is new from the text of the release, or
from changes.py in the source code when the release has no text.
Nothing is sent and nobody signs in. Nothing is downloaded or installed until somebody says yes."""
import ast
import hashlib
import os
import re
import subprocess
import sys
import threading
from pathlib import Path
from urllib.parse import quote

import requests
from PySide6.QtCore import QObject, Signal

from about import REPO

API = "https://api.github.com"
SITE = "https://github.com"
FILES = "https://raw.githubusercontent.com"
BIGGEST = 400 * 1024 * 1024


def numbers(text):
    """(0, 12, 0) from v0.12.0-beta, or None."""
    found = re.search(r"(\d+)\.(\d+)\.(\d+)", str(text or ""))
    return tuple(map(int, found.groups())) if found else None


def plain(text):
    """What is new, without the marks that GitHub uses for headings, lists and links."""
    text = re.sub(r"<!--.*?-->", "", str(text or ""), flags=re.S)
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"(?m)^\s*[-*+]\s+", "\u2022 ", text)
    text = re.sub(r"(?m)^#+\s*|\*\*|__|`", "", text).replace("\r", "").strip()
    return text[:4000]


def as_name(version):
    return ".".join(map(str, version))


def from_source(code, version):
    """What is new in one version, from the text of changes.py. It is only read, never run."""
    for part in ast.parse(code).body:
        if isinstance(part, ast.Assign) and getattr(part.targets[0], "id", "") == "CHANGES":
            for title, lines in ast.literal_eval(part.value):
                if numbers(title) == version:
                    return "\n".join(as_lines(lines))
    return ""


def as_lines(lines):
    """The points of a version. A group is a heading with points of its own."""
    for line in lines:
        if isinstance(line, str):
            yield "\u2022 " + line
        else:
            yield line[0]
            yield from as_lines(line[1])


def newest(releases, current, skipped=()):
    """(version, file, [(version, tag, what is new)]) of the highest version that is newer, or None. GitHub's own
    "latest release" leaves out betas, so all releases are looked at. Somebody with a full
    version gets no betas. What is new covers all versions that somebody missed."""
    beta = numbers(current) < (1, 0, 0) or "beta" in current
    best, news = None, {}
    for release in releases:
        version = numbers(release.get("tag_name"))
        if (not version or release.get("draft") or version <= numbers(current)
                or (release.get("prerelease") and not beta)):
            continue
        for asset in release.get("assets") or []:
            name = str(asset.get("name") or "").lower()
            if (name.endswith(".exe") and "setup" in name
                    and asset.get("state", "uploaded") == "uploaded"
                    and str(asset.get("digest") or "").startswith("sha256:")
                    and str(asset.get("browser_download_url")).startswith(
                        f"{SITE}/{REPO}/releases/download/")
                    and 0 < int(asset.get("size") or 0) < BIGGEST):
                news[version] = version, release["tag_name"], plain(release.get("body"))
                if as_name(version) not in skipped and (best is None or version > best[0]):
                    best = version, asset
    if best:
        return *best, [news[version] for version in sorted(news, reverse=True) if version <= best[0]]
    return None


def checksum(file):
    found = hashlib.sha256()
    with open(file, "rb") as f:
        while block := f.read(1 << 20):
            found.update(block)
    return found.hexdigest()


class Updater(QObject):
    changed = Signal()

    def __init__(self, version, folder):
        super().__init__()
        self.version = version
        self.folder = Path(folder) / "update"
        self.lock = threading.Lock()
        self.busy = False
        self.text = ""
        self.skipped = ()              # versions that nobody wants to hear of again
        self.offer = None              # (version, file on GitHub, [(version, what is new)])
        self.part = None               # how much of it is here: 0 to 100
        self.ready = None              # (installer, its checksum)
        self.problem = ""
        self.stop = False
        program = Path(sys.executable)
        # Only a copy that the installer made can be replaced by the installer
        self.installed = (os.name == "nt" and getattr(sys, "frozen", False)
                          and (program.parent / "Uninstall.exe").is_file())

    @property
    def on(self):
        return bool(REPO)

    def say(self, text):
        self.text = text
        self.changed.emit()

    def run(self, job):
        with self.lock:
            if not self.on or self.busy:
                return False
            self.busy = True
        threading.Thread(target=job, daemon=True).start()
        return True

    # ---- looking ----

    def start(self, skipped=()):
        self.run(lambda: self.check(skipped))

    def check(self, skipped):
        try:
            self.look(skipped)
        except Exception as error:
            self.say(f"No update check: {self.reason(error)}. It is tried again later.")
        finally:
            self.busy = False
            self.changed.emit()

    @staticmethod
    def reason(error):
        if isinstance(error, (requests.ConnectionError, requests.Timeout)):
            return "GitHub can't be reached"
        return " ".join(str(error).split())[:120].rstrip(".")

    def look(self, skipped):
        self.say("Looking for a new version...")
        answer = requests.get(f"{API}/repos/{REPO}/releases", params={"per_page": 30}, timeout=30,
                              headers={"Accept": "application/vnd.github+json"})
        releases = []
        if answer.status_code != 404:          # nothing was published there yet
            answer.raise_for_status()
            releases = answer.json()
        found = newest(releases, self.version, skipped)
        self.offer = self.ready = None
        if not found:
            self.clean()
            self.say("This is the newest version.")
            return

        version, asset, news = found
        name = as_name(version)
        if not self.installed:
            self.say(f"Version {name} is there. This copy was not installed, so it can't update "
                     "itself. Get the new installer.")
            return
        self.offer = name, asset, [(as_name(number), text or self.from_code(number, tag))
                                   for number, tag, text in news[:10]]
        self.say(f"Version {name} is there. Nothing changes until you choose to install it.")

    @staticmethod
    def from_code(version, tag):
        """For a release without a text. It is not worth missing an update for."""
        try:
            answer = requests.get(f"{FILES}/{REPO}/{quote(tag)}/changes.py", timeout=15)
            answer.raise_for_status()
            return from_source(answer.text, version)
        except (requests.RequestException, SyntaxError, ValueError, TypeError, IndexError):
            return ""

    # ---- after a yes ----

    def get(self):
        """Downloads the version that was offered. ready is set when it can be installed."""
        self.problem, self.part, self.stop = "", 0, False
        if not self.run(self.download):
            self.part, self.problem = None, "It is still looking for new versions. Try again"

    def download(self):
        name, asset, _ = self.offer
        try:
            digest = asset["digest"].split(":", 1)[1].lower()
            file = self.folder / f"setup {name}.exe"
            if not (file.is_file() and checksum(file) == digest):
                self.clean()
                self.fetch(asset, file, digest)
            if not self.stop:
                self.ready = file, digest
        except Exception as error:
            self.problem = self.reason(error)
        finally:
            self.part = None
            self.busy = False
            self.changed.emit()

    def fetch(self, asset, file, digest):
        self.folder.mkdir(parents=True, exist_ok=True)
        part = file.with_suffix(".part")
        size, done = int(asset["size"]), 0
        with requests.get(asset["browser_download_url"], stream=True, timeout=60) as reply:
            reply.raise_for_status()
            with open(part, "wb") as f:
                for block in reply.iter_content(1 << 18):
                    f.write(block)
                    done += len(block)
                    if done > size or self.stop:
                        break
                    if done * 100 // size != self.part:
                        self.part = done * 100 // size
                        self.changed.emit()
        if self.stop:
            part.unlink(missing_ok=True)
            return
        if done != size or checksum(part) != digest:
            part.unlink(missing_ok=True)
            raise ValueError("the download was damaged, so it was thrown away")
        os.replace(part, file)

    def clean(self):
        """Installers that are not needed anymore."""
        for old in self.folder.glob("setup *"):
            try:
                old.unlink()
            except OSError:
                pass

    def install(self):
        """Starts the installer, which waits until this app is closed, and opens the new
        version after it. Returns False when it was not started."""
        file, digest = self.ready
        self.ready = None
        try:
            if checksum(file) != digest:
                raise OSError("the file was changed")
            # The new version must not think that it is a part of this one
            clean = {key: value for key, value in os.environ.items()
                     if not key.upper().startswith(("_PYI", "_MEI"))}
            clean["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
            subprocess.Popen([str(file), "/S", "/UPDATE", "/REOPEN=window"],
                             cwd=str(self.folder), env=clean, close_fds=True)
            return True
        except OSError as error:
            self.problem = self.reason(error)
            return False
