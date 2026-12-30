"""Playlists: every song goes to its own artist, like any other song, and a playlist file
in Downloads / Playlists keeps the order. Music players and servers can open that file."""
import json
import os
import re

import audio
import bring
import downloder as engine


def playlist_of(link):
    """The ID of a playlist link, or None. A song that was opened from a playlist is a song,
    and an album has an ID of its own kind."""
    if engine.get_video_id(link):
        return None
    match = re.search(r"(?:[?&]list=|/browse/VL)([\w-]+)", link)
    return match.group(1) if match and not match.group(1).startswith("OLAK5uy_") else None


def folder():
    return engine.DOWNLOAD_ROOT / "Playlists"


def list_file():
    return engine.TEST_ROOT / "playlists.json"


def read_known():
    """{playlist: {"file": name, "songs": {song: path in Downloads}}}"""
    try:
        data = json.loads(list_file().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_known(data):
    new = list_file().with_suffix(".new")
    new.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(new, list_file())


def file_name(title, playlist, known):
    """Two playlists can have the same name, but not the same file."""
    old = known.get(playlist, {}).get("file")
    if old:
        return old
    taken = {entry.get("file", "").casefold() for entry in known.values()}
    name = plain = engine.clean_name(title)[:120].strip(" .") or "Playlist"
    number = 1
    while f"{name}.m3u8".casefold() in taken:
        number += 1
        name = f"{plain} ({number})"
    return f"{name}.m3u8"


def get(playlist, yt):
    if re.match(r"RD(?!CLAK)", playlist):
        raise ValueError("This is a mix that YouTube makes new for everybody, not a playlist with "
                         "fixed songs.")
    try:
        data = yt.once("get_playlist", playlist, None)
    except Exception as error:
        if engine.failure_kind(error) in engine.KEEP_TRYING:
            raise
        data = {}
    if not data.get("tracks"):
        raise ValueError("This playlist can't be opened. It is empty or private. Set it to Public or "
                         "Unlisted on YouTube Music and try again.")
    return data


def release_folder(album, release_id):
    """Where process_album saves the songs of this release."""
    who = (album.get("artists") or [{}])[0]
    artist = engine.name_for_folder(who.get("id") or "", engine.clean_artist(who.get("name")))
    single = str(album.get("type") or "").strip().lower() in engine.SINGLE_TYPES
    title = album.get("title") or "Unknown Release"
    return engine.find_release_folder(
        engine.DOWNLOAD_ROOT / engine.clean_name(artist) / ("Singles & EPs" if single else "Albums"),
        [engine.clean_name(engine.english_title(title)), engine.clean_name(title)], release_id,
    )


def on_album(track, album):
    """This song in the list of the album, or None. The album can have another ID for it."""
    tracks = [t for t in album.get("tracks") or [] if t.get("videoId")]
    same = [t for t in tracks if t["videoId"] == track["videoId"]]
    for form in (audio.same_form, engine.artwork_title_key):
        wanted = form(track.get("title"))
        same = same or [t for t in tracks if wanted and form(t.get("title")) == wanted]
    return same[0] if same else None


def real_song(track, yt):
    """Playlists are often made of music videos. This is the song itself on YouTube Music, when it
    has the same title and artist, as (release, song). A cover by somebody else stays a video."""
    if track.get("videoType") != audio.VIDEO or not track.get("artists"):
        return None
    found = audio.song_of_video(track, yt)
    if found:
        return found[0], track
    artist = engine.clean_artist(track["artists"][0].get("name"))
    title = audio.VIDEO_WORDS.sub("", track.get("title") or "")
    quoted = re.search("[\u300c\u300e\u201c\"]([^\u300d\u300f\u201d\"]+)[\u300d\u300f\u201d\"]", title)
    titles = [title, *([quoted.group(1)] if quoted else []), *(name for _, name in bring.parse_name(title))]
    results = yt.search(f"{artist} {(quoted.group(1) if quoted else title)}", filter="songs", limit=20)
    for name in dict.fromkeys(titles):
        match = bring.best(results, artist, name, track.get("duration_seconds") or 0)
        if match and (match[1].get("album") or {}).get("id"):
            return match[1]["album"]["id"], match[1]
    return None


def find_file(found, song):
    """The file of a song in a release folder."""
    form = audio.same_form(song.get("title"))
    for item in found:
        if item["video_id"] == song["videoId"]:
            return item["file"]
    return next((item["file"] for item in found if form in item["forms"]), None)


def write_file(name, title, tracks, files):
    """tracks in the order of the playlist, files: song -> path in Downloads."""
    lines = ["#EXTM3U", f"#PLAYLIST:{engine.one_line(title)}"]
    for track in tracks:
        path = files.get(track["videoId"])
        if path:
            tags = engine.open_tags(engine.DOWNLOAD_ROOT / path)
            artist = engine.first_text(tags, "TPE1") or engine.names_from(track.get("artists"))
            song = engine.first_text(tags, "TIT2") or engine.english_title(track.get("title") or "")
            lines.append(f"#EXTINF:{int(track.get('duration_seconds') or -1)},"
                         + engine.one_line(f"{artist} - {song}" if artist else song))
            lines.append(f"../{path}")
    if len(lines) > 2:
        folder().mkdir(parents=True, exist_ok=True)
        engine.replace_text_file(folder() / name, lines)
    return (len(lines) - 2) // 2


def download(link, yt, problem):
    """problem(title, error, item): one song that failed, and how to try it again."""
    say = engine.print
    playlist = playlist_of(link)
    say("\nReading the playlist...")
    data = get(playlist, yt)
    title = data.get("title") or "Playlist"
    gone = [t for t in data["tracks"] if not t.get("videoId") or t.get("isAvailable") is False]
    tracks = [t for t in data["tracks"] if t not in gone]
    known = read_known()
    name = file_name(title, playlist, known)
    old = known.get(playlist, {}).get("songs", {})
    files = {song: path for song, path in old.items() if (engine.DOWNLOAD_ROOT / path).is_file()}
    new = {t["videoId"]: t for t in tracks if t["videoId"] not in files}
    say(f"{title}: {len(tracks)} song(s), {len(new)} to look up.")
    if gone:
        say(f"{len(gone)} song(s) are not available anymore.")
    engine.FLAGS["several_links"] = True          # don't stop to ask questions
    several = engine.CURRENT["link"]
    wait_for_edit = engine.wait_for_edit
    engine.wait_for_edit = lambda *_: False       # not 30 seconds for every video

    def keep():
        known = read_known()
        known[playlist] = {"file": name, "title": title, "songs": files}
        write_known(known)
        return write_file(name, title, tracks, files)

    def stopped():
        if engine.FLAGS["stopped"]:
            raise KeyboardInterrupt

    try:
        albums = {}               # release -> its songs in the playlist
        others = []
        real = {}                 # song of the playlist -> the same one on its album
        for number, track in enumerate(new.values(), 1):
            stopped()
            release = (track.get("album") or {}).get("id")
            if not release:
                if number % 10 == 1:
                    say(f"Looking up the real songs of the music videos ({number} of {len(new)})...")
                try:
                    found = real_song(track, yt)
                    if found:
                        release, real[track["videoId"]] = found
                except Exception as error:
                    engine.log(f"  The album was not found ({engine.one_line(error)[:120]})")
            if release:
                albums.setdefault(release, []).append(track)
            else:
                others.append(track)

        for release, songs in albums.items():
            stopped()
            page = f"https://music.youtube.com/browse/{release}"
            try:
                album = yt.get_album(release)
                pairs = [(track, on_album(real.get(track["videoId"], track), album)) for track in songs]
                others += [track for track, song in pairs if not song]
                pairs = [(track, song) for track, song in pairs if song]
                if not pairs:
                    continue
                engine.CURRENT.update(link=page, artist_id="")
                engine.process_album(album, {song["videoId"] for _, song in pairs}, release_id=release)
            except Exception as error:
                for track in songs:
                    problem(track.get("title") or track["videoId"], error, retry(track))
                continue
            finally:
                engine.CURRENT.update(link="", artist_id="")
            found = engine.scan_release_folder(release_folder(album, release))
            for track, song in pairs:
                file = find_file(found, song)
                if file:
                    files[track["videoId"]] = file.relative_to(engine.DOWNLOAD_ROOT).as_posix()

        for track in others:
            stopped()
            engine.CURRENT.update(link=retry(track)["link"], artist_id="")
            try:
                engine.process_other(track["videoId"], track)
            except Exception as error:
                problem(track.get("title") or track["videoId"], error, retry(track))
            finally:
                engine.CURRENT.update(link="", artist_id="")
        stopped()
    finally:
        engine.CURRENT["link"] = several
        engine.wait_for_edit = wait_for_edit
        missing = {track["videoId"] for track in new.values()} - set(files)
        if missing:
            for file in engine.DOWNLOAD_ROOT.glob("*/Other/*.mp3"):
                tags = engine.open_tags(file)
                song = engine.read_ytid(tags)[0] if tags is not None else ""
                if song in missing:
                    files[song] = file.relative_to(engine.DOWNLOAD_ROOT).as_posix()
        count = keep()

    say(f"\n{title}: {count} of {len(tracks) + len(gone)} song(s) are in the playlist file:\n"
        f"{folder() / name}" if count else f"\n{title}: no song could be downloaded.")


def retry(track):
    return {"kind": "link", "title": track.get("title") or track["videoId"],
            "link": f"https://music.youtube.com/watch?v={track['videoId']}"}
