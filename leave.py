"""For the uninstaller: moves the files of the user to the Recycle Bin, and only those that were
ticked. Only what the app made counts. Everything else in the same folders stays where it is."""
import os
from pathlib import Path

from mutagen.id3 import ID3
from mutagen.mp4 import MP4
from PySide6.QtCore import QFile

import core
import lists
import picks
import video

engine = core.engine
KINDS = {"music": "music file", "videos": "video", "art": "cover", "cookies": "cookies file"}
CATEGORIES = ("Albums", "Singles & EPs", "Other")


def is_link(path):
    """A link to a folder somewhere else. What is in there is not looked at."""
    return path.is_symlink() or path.is_junction()


def walk(folder):
    """All files in a folder, without going through links."""
    if not folder.is_dir() or is_link(folder):
        return
    for path in sorted(folder.iterdir()):
        if is_link(path):
            continue
        if path.is_dir():
            yield from walk(path)
        elif path.is_file():
            yield path


def is_our_song(file):
    """Songs get their number at YouTube in a hidden tag. Music that somebody brought in has
    another tag, and stays."""
    try:
        tags = ID3(file)
    except Exception:
        return False
    return bool(tags.getall("TXXX:YTID")) and not tags.getall("TXXX:OWNFILE")


def usual(folder):
    """Next to the music, where the app made it, or a place that somebody picked? In a picked
    folder there can be files of their own that look the same."""
    return folder.parent == engine.TEST_ROOT


def is_our_video(file):
    try:
        notes = (MP4(file).tags or {}).get("\xa9cmt", [])
    except Exception:
        return False
    return any("youtube.com/" in str(note) or "youtu.be/" in str(note) for note in notes)


def music():
    """The songs, the playlist files, and photos of artists of whom nothing else is left."""
    root = engine.DOWNLOAD_ROOT
    found = []
    if not root.is_dir() or is_link(root):
        return found
    for artist in sorted(p for p in root.iterdir() if p.is_dir() and not is_link(p)):
        files = list(walk(artist))
        mine = [f for f in files if f.suffix.lower() == ".mp3"
                and f.relative_to(artist).parts[0] in CATEGORIES and is_our_song(f)]
        photos = [f for f in files if f.parent == artist and f.name in engine.PHOTO_NAMES]
        if mine and len(mine) + len(photos) == len(files):
            mine += photos
        found += mine
    names = {str(entry.get("file")) for entry in lists.read_known().values()
             if isinstance(entry, dict)}
    return found + [f for f in walk(lists.folder()) if f.suffix == ".m3u8" and f.name in names]


def videos():
    root = video.FOLDER
    made = video.read_made()
    return [f for f in walk(root) if f.suffix.lower() == ".mp4"
            and len(f.relative_to(root).parts) == 2 and is_our_video(f)
            and (usual(root) or f.relative_to(root).as_posix().casefold() in made)]


def art():
    root = engine.ARTWORK_FOLDER
    used = set()
    if not usual(root) and engine.DOWNLOAD_ROOT.is_dir():
        used = engine.covers_in_use()
    return [f for f in walk(root) if f.suffix.lower() == ".jpg"
            and len(f.relative_to(root).parts) == 2
            and (usual(root) or engine.path_key(f) in used)]


def cookies():
    files = [engine.COOKIES_FOLDER / name for name in engine.COOKIE_NAMES]
    return [f for f in [*files, engine.OLD_COOKIES_FILE] if f.is_file() and not is_link(f)]


def notes():
    """The lists of what was downloaded. Without the music they would only make the app skip
    songs when it is installed again."""
    files = [engine.RELEASE_ARCHIVE, engine.OTHER_ARCHIVE, engine.LINKS_ARCHIVE,
             engine.UNFINISHED_FILE, engine.ARTIST_STYLE_FILE, lists.list_file(), picks.seen_file()]
    return [f for f in files if f.is_file()]


def find(kinds):
    """{kind: (folder, files)}, without the kinds that have nothing."""
    look = {"music": (engine.DOWNLOAD_ROOT, music), "videos": (video.FOLDER, videos),
            "art": (engine.ARTWORK_FOLDER, art), "cookies": (engine.COOKIES_FOLDER, cookies)}
    found = {}
    for kind in KINDS:
        if kind in kinds:
            folder, search = look[kind]
            try:
                files = search()
            except OSError:              # a drive that is not there now
                files = []
            if files:
                found[kind] = folder, files
    return found


def to_bin(path):
    """False when Windows has no Recycle Bin there. The file stays then."""
    if path.exists():
        QFile.moveToTrash(str(path))
    return not path.exists()


def empty_folders(folder, files):
    """Removes the folders these files were in, when nothing else is in them: os.rmdir never
    removes a folder that has something. A folder that somebody picked stays."""
    inside = {p for f in files for p in f.parents if folder in p.parents}
    for path in sorted(inside, key=lambda p: -len(p.parts)) + [folder] * usual(folder):
        try:
            os.rmdir(path)
        except OSError:
            pass


def remove(found, on_step=lambda: None):
    """Returns the files that could not be moved to the Recycle Bin."""
    left = []

    def sweep(folder, files):
        """A folder with nothing else in it goes as a whole, which is a lot faster."""
        on_step()
        everything = {f for f in walk(folder)}
        links = any(is_link(Path(base) / name) for base, folders, names in os.walk(folder)
                    for name in folders + names)
        if everything <= files and not links:
            if not to_bin(folder):
                left.extend(sorted(everything))
            return
        for path in sorted(folder.iterdir()):
            if is_link(path):
                continue
            if path.is_dir():
                if any(path in f.parents for f in files):
                    sweep(path, files)
            elif path in files and not to_bin(path):
                left.append(path)

    for kind, (folder, files) in found.items():
        if kind == "cookies":
            left += [f for f in files if not to_bin(f)]
        else:
            wanted = set(files)
            for part in sorted({folder / f.relative_to(folder).parts[0] for f in files}):
                sweep(part, wanted)
        empty_folders(folder, files)
    if "videos" in found and not left and video.made_file().is_file():
        to_bin(video.made_file())
    if "music" in found and not left:
        for file in notes():
            to_bin(file)
    try:
        os.rmdir(engine.TEST_ROOT)       # only when nothing is left in it
    except OSError:
        pass
    return left
