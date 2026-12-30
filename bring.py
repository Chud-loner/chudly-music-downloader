"""Brings in music that is already on the PC. The tags in the MP3 come first. What is missing
there is looked up on YouTube Music, by the name of the file. Nothing is changed or moved before
the window has shown the list."""
import collections
import os
import re
import shutil
import time
from pathlib import Path

from mutagen.id3 import ID3, TALB, TDRC, TIT2, TPE2, TRCK, TXXX, ID3NoHeaderError
from mutagen.mp3 import MP3

import audio
import downloder as engine

OTHER_KINDS = {".flac", ".m4a", ".aac", ".wav", ".ogg", ".opus", ".wma", ".aif", ".aiff", ".alac"}
EMPTY = re.compile(r"(?i)|(?:<?unknown>?|no|unbekannte[rs]?)(?: (?:artist|album|title|interpret|titel))?|"
                   r"artist|album|title|(?:audio ?)?track\s*\d*|\d{1,2}|n/a|various|videoplayback")
JUNK = re.compile(r"(?i)\s*[(\[](?:[^)\]]*\b(?:official|video|audio|lyrics?|visuali[sz]er|m/?v|hd|hq|4k|"
                  r"kbps|download|mp3)\b[^)\]]*|\d{2,4}\s?k(?:bps)?|[\w-]{11}(?<=[\d_A-Z-]))[)\]]")
GUEST = re.compile(r"(?i)\s*[(\[]?\s*\b(?:feat|ft|featuring)\b\.?\s+([^)\]]+)[)\]]?")
SINGLE = re.compile(r"(?i)\s*[-(\[]\s*(single|ep)\s*[)\]]?\s*$")

# The plain album comes before these, when a song is on several
LATER = re.compile(r"(?i)\b(edition|deluxe|expanded|remaster\w*|anniversary|live|karaoke|greatest|best of|"
                   r"hits|collection|essential|version|tour|soundtrack)\b")

READY, CHECK, HAVE, CANT = "ready", "check", "have", "cant"


def useful(text):
    text = engine.one_line(text)
    return "" if EMPTY.fullmatch(text) else text


def names_in(text, whole=""):
    """'Ado feat. Hikaru' -> ['Ado', 'Hikaru']"""
    text = str(text or "").strip()
    guests = GUEST.search(text)
    main = GUEST.sub("", text).strip()
    return engine.merge_artists("", engine.split_artists(main, whole),
                                engine.split_artists(guests.group(1)) if guests else [])


def parse_name(name):
    """[(artist, title)] that a file name can mean. The most likely one first."""
    name = str(name)
    if " " not in name.strip():
        name = name.replace("_", " ")
    name = re.sub(r"\s*[\[(]?(?:www\.)?[\w-]+\.(?:com|net|org|ru|cc|io)\b[\])]?", "", name)
    name = re.sub(r"\s*\(\d\)$", "", JUNK.sub("", name)).strip()      # Song (1).mp3 is a copy
    # 01 - Song, 01. Song, 1) Song, 01 Song, but not 99 Problems
    name = re.sub(r"^\s*(?:[(\[]\d{1,3}[)\]]\s*|\d{1,3}\s*[-._)]+\s*|0\d\s+)(?=\S)", "", name)
    parts = [part.strip() for part in re.split(r"\s+[-\u2013\u2014~|]\s+|\s+-(?=\S)|(?<=\S{2})-\s+", name)
             if part.strip()]
    parts = [part for part in parts if not re.fullmatch(r"\d{1,3}", part)] or parts
    if not parts:
        return []
    if len(parts) == 1:
        return [("", parts[0])]
    return [(parts[0], " - ".join(parts[1:])), (parts[0], parts[-1]), (parts[-1], parts[0])]


def read(file):
    """What the MP3 says about itself."""
    song = {"file": file, "title": "", "artists": [], "album": "", "album_artist": "", "number": 0,
            "year": "", "seconds": 0, "state": READY, "note": "", "keep": False,
            "video": "", "release": None}
    try:
        song["seconds"] = MP3(file).info.length
    except Exception:
        return {**song, "title": file.stem, "state": CANT, "note": "not an MP3 that can be read"}
    tags = engine.open_tags(file)
    if tags is None:
        return song
    song["title"] = useful(engine.first_text(tags, "TIT2"))
    song["album"] = useful(engine.first_text(tags, "TALB"))
    song["album_artist"] = useful(engine.first_text(tags, "TPE2"))
    if engine.is_various(engine.first_text(tags, "TPE2")) or engine.first_text(tags, "TCMP") == "1":
        song["album_artist"] = song["album_artist"] or "Various Artists"
    song["artists"] = engine.listed_artists(tags) or names_in(
        useful(engine.first_text(tags, "TPE1")), song["album_artist"])
    song["artists"] = song["artists"] or names_in(song["album_artist"]) * (
        not engine.is_various(song["album_artist"]))
    number = re.match(r"\d+", engine.first_text(tags, "TRCK"))
    song["number"] = int(number.group()) if number else 0
    year = re.match(r"\d{4}", str(tags["TDRC"].text[0]) if tags.getall("TDRC") and tags["TDRC"].text else "")
    song["year"] = year.group() if year else ""
    song["video"] = engine.read_ytid(tags)[0]
    return song


class Site:
    """YouTube Music, for as long as it answers. Without internet, the tags have to do."""

    def __init__(self, yt, check_stop):
        self.yt = getattr(yt, "_yt", yt)
        self.check_stop = check_stop
        self.off = False
        self.failed = 0
        self.albums = {}

    def ask(self, name, *args, **more):
        for attempt in range(3):
            self.check_stop()
            if self.off:
                return None
            try:
                answer = getattr(self.yt, name)(*args, **more)
                self.failed = 0
                return answer
            except Exception as error:
                engine.log(f"  YouTube Music did not answer ({engine.one_line(error)[:120]})")
                for _ in range(4 * attempt + 2):
                    self.check_stop()
                    time.sleep(.5)
        self.failed += 1
        self.off = self.failed >= 3
        return None

    def album(self, number):
        if number not in self.albums:
            self.albums[number] = self.ask("get_album", number)
        return self.albums[number]


def forms(title):
    """A title without guests, also each half of one in two languages."""
    title = JUNK.sub("", str(title or ""))
    title = re.sub(r"\s*-\s*(single|ep)$", "", GUEST.sub("", title), flags=re.IGNORECASE)
    both = [title, engine.english_title(title)]
    if engine.has_non_latin(title):
        both += re.split(r"\s+[-\u2013\u2014/|]\s+", title)
    return {engine.normalize(text) for text in both} - {""}


def is_artist(wanted, listed):
    return any(engine.same_artwork_artist(wanted, name) for name in listed)


def best(results, artist, title, seconds, near=()):
    """(sure, song) from the search results, or None. sure: the title and the artist are the
    same, and the length is about the same too."""
    found = []
    wanted = forms(title)

    def rank(place, item):
        album = (item.get("album") or {}).get("name") or ""
        return (not album) * 3 + bool(LATER.search(album)) * 2 + bool(forms(album) & wanted), place

    for place, item in enumerate(results or ()):
        if not artist and seconds:            # LinkinPark-Numb: no sign of where one ends
            names = [engine.normalize(name) for name in engine.artist_names(item)[:1]]
            far = abs((item.get("duration_seconds") or 0) - seconds)
            if far <= 7 and any(name and engine.normalize(title) in (name + form, form + name)
                                for name in names for form in forms(item.get("title"))):
                found.append((False, far > 3, rank(place, item), item))
                continue
        if not wanted & forms(item.get("title")) or not item.get("videoId"):
            continue
        names = engine.artist_names(item)
        far = abs((item.get("duration_seconds") or 0) - seconds) if seconds else 0
        if artist:
            right = is_artist(artist, names)
            if right:
                found.append((far > 7, far > 3, rank(place, item), item))
        elif far <= 2:
            found.append((not any(is_artist(name, names) for name in near), far > 1, (0, place), item))
    if not found:
        return None
    unsure, _, _, item = min(found, key=lambda entry: entry[:3])
    return not unsure, item


def search(site, guesses, seconds, near):
    """The song on YouTube Music for what the file name can mean."""
    backup = None
    asked = {}
    for artist, title in dict.fromkeys(guesses):
        words = f"{artist} {title}".strip()
        key = engine.normalize(words)
        if key not in asked:
            asked[key] = site.ask("search", words, filter="songs", limit=20)
        found = best(asked[key], artist, title, seconds, near)
        if found and found[0]:
            return found
        backup = backup or found
    return backup


def fill_in(song, item, site):
    """Everything from the song that was found, and its album."""
    names = engine.artist_names(item)
    song.update(title=engine.english_title(item.get("title") or song["title"]), artists=names,
                video=item["videoId"], album="", album_artist=names[0] if names else "", number=0, year="")
    release = (item.get("album") or {}).get("id")
    album = release and site.album(release)
    if not album:
        return
    who = (album.get("artists") or [{}])[0]
    kind = str(album.get("type") or "").strip().lower()
    title = album.get("title") or (item["album"].get("name") or "")
    listed = audio_track(item, album)
    if who.get("name"):
        song["album_artist"] = engine.name_for_folder(who.get("id") or "", engine.clean_artist(who["name"]))
    song.update(album=engine.english_title(title), year=str(album.get("year") or ""), release={
        "id": release, "kind": kind, "playlist": album.get("audioPlaylistId") or "", "title": title})
    if listed:
        place, track = listed
        song.update(number=int(track.get("trackNumber") or place), video=track.get("videoId") or song["video"])
        song["artists"] = engine.merge_artists("", names, engine.artist_names(track))


def audio_track(item, album):
    tracks = list(enumerate(album.get("tracks") or [], 1))
    return next((pair for pair in tracks if pair[1].get("videoId") == item["videoId"]), None) or next(
        (pair for pair in tracks if audio.same_form(pair[1].get("title")) == audio.same_form(item.get("title"))),
        None)


def kind_of(songs, site):
    """Is this album of the tags an album, a single or an EP? And what is it called there?"""
    artist, album = songs[0]["album_artist"], songs[0]["album"]
    label = SINGLE.search(album)
    plain = SINGLE.sub("", album)
    guess = label.group(1).lower() if label else ("single" if len(songs) == 1 and forms(plain) & forms(
        songs[0]["title"]) else "album")
    results = site.ask("search", f"{artist} {plain}", filter="albums", limit=20) or []
    same = [item for item in results if forms(plain) & forms(item.get("title"))
            and (engine.is_various(artist) or is_artist(artist, engine.artist_names(item)))]
    same.sort(key=lambda item: str(item.get("type") or "").lower() != guess)
    if same:
        item = same[0]
        return {"id": "", "kind": str(item.get("type") or guess).lower(), "playlist": "",
                "title": item.get("title") or album}
    return {"id": "", "kind": guess, "playlist": "", "title": plain if label else album}


def look(folder, yt, check_stop):
    """Every song in the folder, with where its details come from."""
    say = engine.print
    folder = Path(folder)
    root = engine.DOWNLOAD_ROOT.resolve()
    here = folder.resolve()
    if here == root or root in here.parents:
        raise ValueError("This music is in the app already. Choose a folder outside of its music folder.")
    say(f"Looking for music in {folder}...")
    files, others = [], 0
    for place, inside, names in os.walk(folder, onerror=lambda error: None):
        check_stop()
        inside[:] = sorted(name for name in inside if (Path(place) / name).resolve() != root)
        for name in sorted(names):
            kind = Path(name).suffix.lower()
            others += kind in OTHER_KINDS
            if kind == ".mp3" and not name.startswith("._"):
                files.append(Path(place) / name)
    result = {"folder": folder, "others": others, "songs": [], "offline": False}
    if not files:
        return result

    songs = result["songs"]
    say(f"Reading the tags of {len(files)} song(s)...")
    with engine.ProgressBar(len(files), "songs read") as bar:
        for number, file in enumerate(files, 1):
            songs.append(read(file))
            bar.set(number)

    site = Site(yt, check_stop)
    usable = [song for song in songs if song["state"] != CANT]
    whole = [song for song in usable if song["title"] and song["artists"] and song["album"]]
    open_ones = [song for song in usable if not (song["title"] and song["artists"] and song["album"])]
    say(f"{len(whole)} have complete tags. Looking up {len(open_ones)}...")

    if open_ones:
        with engine.ProgressBar(len(open_ones), "songs looked up") as bar:
            for number, song in enumerate(open_ones, 1):
                check_stop()
                look_up(song, site, folder)
                bar.set(number)

    # Songs of one album stay together, also when each one names another artist
    albums = collections.defaultdict(list)
    for song in whole:
        song.update(keep=True, note="from its own tags")
        albums[song["file"].parent, engine.normalize(song["album"])].append(song)
    for group in albums.values():
        if not any(song["album_artist"] for song in group):
            count = collections.Counter(song["artists"][0] for song in group)
            name, most = count.most_common(1)[0]
            name = name if most * 2 > len(group) else "Various Artists"
        else:
            name = next(song["album_artist"] for song in group if song["album_artist"])
        for song in group:
            song["album_artist"] = song["album_artist"] or name

    groups = collections.defaultdict(list)
    for song in whole:
        groups[engine.normalize(song["album_artist"]), engine.normalize(song["album"])].append(song)
    if groups:
        say(f"Checking {len(groups)} album(s)...")
        with engine.ProgressBar(len(groups), "albums checked") as bar:
            for number, group in enumerate(groups.values(), 1):
                check_stop()
                kind = kind_of(group, site)
                for song in group:
                    song["release"] = kind
                bar.set(number)

    seen = {}
    shelf = Shelf()
    for song in usable:
        if song["state"] == READY:
            look_again(song, shelf, seen)
    result["offline"] = site.off
    return result


def look_again(song, shelf, seen):
    """Is it in the music folder already, or twice in the list?"""
    target, same = shelf.place(song)
    first = seen.setdefault(engine.path_key(target), song)
    if same:
        song.update(state=HAVE, note="you have this one already")
    elif first is not song:
        song.update(state=HAVE, note=f"the same as {first['file'].name}")


def look_up(song, site, folder):
    """A song whose tags are not complete."""
    tagged = bool(song["title"] and song["artists"])
    guesses = parse_name(song["title"]) if song["title"] and not song["artists"] else []
    guesses += [] if tagged else parse_name(song["file"].stem)
    if song["title"] and song["artists"]:
        guesses = [(song["artists"][0], song["title"])]
    elif song["artists"]:                     # the artist is known, only the title is not
        mine = song["artists"][0]
        guesses = [(mine, title) for artist, title in guesses if engine.normalize(artist) != engine.normalize(title)
                   and engine.normalize(title) != engine.normalize(mine)]
    guesses = list(dict.fromkeys(guess for guess in guesses if engine.normalize(guess[1])))
    near = [part for part in song["file"].parent.parts[-3:]]
    old = dict(song)
    found = search(site, guesses, song["seconds"], near) if guesses else None

    if found and (found[0] or not tagged):
        fill_in(song, found[1], site)
        if tagged:                            # its own words stay, only the album is added
            song.update(title=old["title"], artists=old["artists"], year=old["year"] or song["year"],
                        note="from its own tags, album found online")
        elif found[0]:
            song["note"] = "found by its file name"
        else:
            song.update(state=CHECK, note="the length is different" if any(artist for artist, _ in guesses)
                        else "maybe this one")
        return
    if tagged:
        song.update(keep=True, note="from its own tags, no album found")
        song["album_artist"] = song["album_artist"] or song["artists"][0]
        return

    artist, title = guesses[0] if guesses else ("", song["file"].stem)
    song.update(title=title, artists=names_in(artist), state=CHECK,
                note="not found, only from its file name" if artist else "not found, type the artist")
    song["album_artist"] = song["artists"][0] if song["artists"] else ""


# ==========================================
# WHERE IT GOES
# ==========================================

class Shelf:
    """The music folder, sorted like everything the app downloads."""

    def __init__(self):
        self.folders = {}         # folder -> {plain name: folder in it}
        self.found = {}

    def inside(self, folder, name):
        """The folder with this name, also when it is written a bit differently."""
        if folder not in self.folders:
            try:
                self.folders[folder] = {engine.normalize(p.name) or p.name: p for p in folder.iterdir() if p.is_dir()}
            except OSError:
                self.folders[folder] = {}
        return self.folders[folder].get(engine.normalize(name) or name)

    def place(self, song):
        """(the new file, the file that is there already or None)"""
        who = song["album_artist"] or song["artists"][0]
        artist = self.inside(engine.DOWNLOAD_ROOT, who) or engine.DOWNLOAD_ROOT / engine.clean_name(who)
        title = engine.clean_name(song["title"])[:120].strip(" .") or "Unknown Track"
        release = song["release"]

        if song["album"] or release:
            name = (release or {}).get("title") or song["album"]
            single = (release or {}).get("kind") in engine.SINGLE_TYPES
            order = ("Singles & EPs", "Albums") if single else ("Albums", "Singles & EPs")
            plain = engine.clean_name(engine.english_title(name))[:120].strip(" .")
            folder = next(filter(None, (self.inside(artist / category, option) for category in order
                                        for option in (plain, name, song["album"]))), None)
            folder = folder or artist / order[0] / plain
            if folder.parent.name == "Albums" and song["number"]:
                title = f"{song['number']:02d} - {title}"
        else:
            folder = artist / "Other"

        if folder not in self.found:
            self.found[folder] = engine.scan_release_folder(folder)
        mine = {engine.normalize(song["title"]), engine.normalize(engine.english_title(song["title"]))} - {""}
        same = next((item["file"] for item in self.found[folder] if mine & item["forms"]
                     or song["video"] and item["video_id"] == song["video"]), None)
        return folder / f"{title}.mp3", same

    def added(self, song, target):
        self.folders.clear()
        self.found.setdefault(target.parent, []).append({
            "file": target, "video_id": song["video"], "number": None,
            "forms": {engine.normalize(song["title"]), engine.normalize(engine.english_title(song["title"]))} - {""},
        })


def write(file, song):
    try:
        tags = ID3(file)
    except ID3NoHeaderError:
        tags = ID3()
    who = song["album_artist"] or song["artists"][0]
    if song["keep"]:              # only what is missing
        if not engine.first_text(tags, "TPE2"):
            tags.setall("TPE2", [TPE2(encoding=3, text=who)])
        if not engine.listed_artists(tags):
            tags.add(TXXX(encoding=3, desc="ARTISTS", text=list(song["artists"])))
        if not engine.first_text(tags, "TALB"):
            tags.setall("TALB", [TALB(encoding=3, text=song["title"])])
    else:
        tags.setall("TIT2", [TIT2(encoding=3, text=song["title"])])
        engine.put_artists(tags, song["artists"])
        tags.setall("TPE2", [TPE2(encoding=3, text=who)])
        tags.setall("TALB", [TALB(encoding=3, text=song["album"] or song["title"])])
        if song["number"]:
            tags.setall("TRCK", [TRCK(encoding=3, text=str(song["number"]))])
        if song["year"]:
            tags.setall("TDRC", [TDRC(encoding=3, text=song["year"])])
        tags.delall("TXXX:YTID")
        tags.delall("TXXX:YTREL")
        if song["video"]:
            tags.add(TXXX(encoding=3, desc="YTID", text=song["video"]))
        if song["release"] and song["release"]["id"]:
            tags.add(TXXX(encoding=3, desc="YTREL", text=song["release"]["id"]))
    # The uninstaller never deletes music that somebody brought in
    tags.setall("TXXX:OWNFILE", [TXXX(encoding=3, desc="OWNFILE", text="1")])
    tags.save(file, v2_version=3, v23_sep=None)


def change(song, title, artist, album):
    """What was typed in the list. The rest of a wrong match has to go too."""
    if (title, artist, album) == shown(song):
        return song
    song = {**song, "keep": False, "video": "", "note": "typed by you", "title": title}
    if artist != shown(song)[1]:
        song["artists"] = names_in(artist, artist if "," not in artist else "")
        song["album_artist"] = song["artists"][0]
        song["release"] = None
    if album != song["album"]:
        song.update(album=album, release=None, year="")
    if song["release"]:
        song["release"] = {**song["release"], "id": ""}
    return song


def shown(song):
    return song["title"], ", ".join(song["artists"]), song["album"]


def add(songs, move, start, check_stop):
    """Puts the songs in the music folder. Each one is copied and tagged first, and the old file
    only goes away when the new one is complete."""
    say = engine.print
    shelf = Shelf()
    done, had, failed = [], 0, 0
    left = []
    try:
        with engine.ProgressBar(len(songs), "songs moved" if move else "songs copied") as bar:
            for number, song in enumerate(songs, 1):
                check_stop()
                part = None
                try:
                    file = song["file"]
                    target, same = shelf.place(song)
                    if same or target.exists():
                        had += 1
                        say(f"  You have this one already, so it stays where it is: {file}")
                        continue
                    target.parent.mkdir(parents=True, exist_ok=True)
                    size = file.stat().st_size
                    if shutil.disk_usage(target.parent).free < size + 100_000_000:
                        raise ValueError("there is not enough room on the drive")
                    part = target.with_name(target.name + ".part")
                    shutil.copy2(file, part)
                    if part.stat().st_size != size:
                        raise OSError("it was not copied completely")
                    write(part, song)
                    os.replace(part, target)
                    part = None
                    done.append(target)
                    shelf.added(song, target)
                    remember(song)
                    if move:
                        try:
                            file.unlink()
                        except OSError:
                            left.append(file)
                except Exception as error:
                    failed += 1
                    say(f"  {song['file'].name}: {engine.one_line(error)}")
                finally:
                    if part:
                        part.unlink(missing_ok=True)
                bar.set(number)
    finally:
        if move:
            empty_folders({song["file"].parent for song in songs}, Path(start))
        word = "Moved" if move else "Copied"
        say(f"\n{word} {len(done)} of {len(songs)} song(s) to {engine.DOWNLOAD_ROOT}")
        if had:
            say(f"{had} you had already. They stay where they are.")
        if failed:
            say(f"{failed} could not be {word.lower()}. They stay where they are.")
        if left:
            say(f"{len(left)} old file(s) are in use and could not be deleted, such as {left[0]}")
        if done:
            say("Tools > Add genres finds genres for songs without one.")


def remember(song):
    """So that Update knows that you have it."""
    release = song["release"]
    if release and release["id"] and song["video"]:
        engine.append_archive(engine.RELEASE_ARCHIVE, [engine.release_archive_line(
            release["id"], release["playlist"], song["video"], ", ".join(song["artists"]),
            song["album"], song["title"])])


def empty_folders(folders, start):
    """The folders of the moved songs, when nothing is left in them."""
    for folder in sorted(folders, key=lambda p: -len(p.parts)):
        while folder != start and start in folder.parents:
            try:
                folder.rmdir()               # only works when it is empty
            except OSError:
                break
            folder = folder.parent
