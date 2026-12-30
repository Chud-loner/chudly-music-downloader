"""The real song instead of the sound of its music video.

Album pages of YouTube Music mostly list the music videos of the songs. Those can
have an intro or other sounds in them, and some are blocked by an age check. The
album's own playlist has the plain audio of the same songs, in the same order."""
import os
import re
import shutil
import threading
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

from mutagen.mp3 import MP3

import downloder as engine

AUDIO = "MUSIC_VIDEO_TYPE_ATV"
VIDEO = "MUSIC_VIDEO_TYPE_OMV"
SECONDS = 2          # songs that differ more than this are not the same recording
CLEAR = 5            # a smaller difference is mostly silence at the start or the end
VIDEO_WORDS = re.compile(
    r"(?i)\s*[(\[\u3010][^)\]\u3011]*(?:\bofficial\b|\bvideo\b|\bm/?v\b|\blyrics?\b|\bvisuali[sz]er\b)"
    r"[^)\]\u3011]*[)\]\u3011]"
)

lock = threading.Lock()
lists = {}           # playlist -> its songs


def same_form(title):
    return engine.normalize(engine.english_title(title or ""))


def songs_of(playlist_id):
    with lock:
        if playlist_id not in lists:
            found = engine.YT_CLIENT.get_playlist(playlist_id, limit=None).get("tracks") or []
            lists[playlist_id] = [
                {"id": track.get("videoId") or "", "form": same_form(track.get("title")),
                 "seconds": track.get("duration_seconds") or 0,
                 "audio": track.get("videoType") == AUDIO}
                for track in found
            ]
        return lists[playlist_id]


def find(video_id, job):
    """The plain audio of a song on an album: {"id", "seconds"}. None when there is
    none, or when the album lists the audio already."""
    entries = job.get("tracks_by_id", {}).get(video_id)

    if not entries or not job.get("playlist_id") or not engine.YT_CLIENT:
        return None

    number, track = entries[0]
    form = same_form(track.get("title"))
    songs = songs_of(job["playlist_id"])

    if any(song["id"] == video_id for song in songs):
        return None

    same = [(abs(place - number), place) for place, song in enumerate(songs, 1)
            if song["audio"] and song["id"] and form and song["form"] == form]

    if same:
        return songs[min(same)[1] - 1]

    # The title is written in another way, but the album is complete
    if len(songs) == job.get("total_tracks") and 0 < number <= len(songs):
        song = songs[number - 1]
        return song if song["audio"] and song["id"] else None
    return None


def separate(album, release_id):
    """Several versions of a song can share one music video on an album page. They
    would all get the same sound, so all but the first get their own audio's ID."""
    tracks = album.get("tracks") or []
    ids = [track.get("videoId") for track in tracks]
    shared = {i for i in ids if i and ids.count(i) > 1}

    if not shared or not album.get("audioPlaylistId"):
        return album

    known = {song for release, song in engine.load_release_archive() if release == release_id}

    try:
        songs = songs_of(album["audioPlaylistId"])
    except Exception:
        return album
    if len(songs) != len(tracks):
        return album

    seen = set()
    for track, song in zip(tracks, songs):
        old = track.get("videoId")
        if old in shared and old not in known:
            if old in seen and song["audio"] and song["id"] and song["id"] not in ids:
                track["videoId"], track["sharedId"] = song["id"], old
            seen.add(old)
    return album


def song_of_video(track, yt):
    """For a music video that YouTube Music shows without an album: the album that
    has it as the video of one of its songs, as (ID, album). Covers and other
    uploads are on no album, so those give None."""
    video_id = track.get("videoId")
    artists = track.get("artists") or []

    if track.get("videoType") != VIDEO or track.get("album") or not artists:
        return None

    name = artists[0].get("name") or ""
    plain = VIDEO_WORDS.sub("", track.get("title") or "").strip()
    plain = re.sub(rf"(?i)^{re.escape(name)}\s*[-\u2013\u2014:]\s*", "", plain) if name else plain
    tried = []

    for song in yt.search(f"{name} {plain}", filter="songs", limit=20):
        album_id = (song.get("album") or {}).get("id")
        if not album_id or album_id in tried or same_form(song.get("title")) != same_form(plain):
            continue
        tried.append(album_id)
        album = yt.get_album(album_id)
        if any(other.get("videoId") == video_id for other in album.get("tracks") or []):
            return album_id, album
        if len(tried) == 4:
            break
    return None


# ==========================================
# SONGS THAT ARE THERE ALREADY
# ==========================================

def minutes(seconds):
    seconds = round(seconds)
    return f"{seconds // 60}:{seconds % 60:02d}"


def video_length(video_id, yt):
    details = yt.get_song(video_id).get("videoDetails") or {}
    return int(details.get("lengthSeconds") or 0)


def look_at_release(release_id, files, yt):
    """[(file, plain audio, ID of the video)] of the songs of one release."""
    album = yt.get_album(release_id)
    tracks = album.get("tracks") or []
    found = []

    for file, video_id, tags in files:
        entries = [(int(t.get("trackNumber") or place), t, place)
                   for place, t in enumerate(tracks, 1)
                   if video_id in (t.get("videoId"), t.get("sharedId"))]
        total = len(tracks)
        number = re.match(r"\d+", (engine.first_text(tags, "TRCK") if tags else "") or "")
        number = int(number.group()) if number else 0

        if len(entries) > 1:      # versions that share one video
            entries = [entry for entry in entries if entry[0] == number] or entries
        if not entries:           # the album lists another video now, so go by the title
            entries = [(0, {"title": engine.first_text(tags, "TIT2") if tags else ""}, number)]
            total = 0

        song = find(video_id, {"playlist_id": album.get("audioPlaylistId"), "total_tracks": total,
                               "tracks_by_id": {video_id: [(entries[0][2], entries[0][1])]}})
        if song:
            found.append((file, song, video_id))
    return found


def look_at_other(file, video_id, yt):
    tracks = yt.get_watch_playlist(videoId=video_id, limit=1).get("tracks") or []
    album = tracks and tracks[0].get("videoId") == video_id and song_of_video(tracks[0], yt)

    if not album:
        return []
    place, track = next((n, t) for n, t in enumerate(album[1]["tracks"], 1)
                        if t.get("videoId") == video_id)
    song = find(video_id, {"playlist_id": album[1].get("audioPlaylistId"),
                           "total_tracks": len(album[1]["tracks"]),
                           "tracks_by_id": {video_id: [(place, track)]}})
    return [(file, song, video_id)] if song else []


def in_parallel(work, workers, check_stop):
    """Yields (what, result or error) as the answers come in. work: {what: function}"""
    with ThreadPoolExecutor(workers) as pool:
        waiting = {pool.submit(function): what for what, function in work.items()}
        try:
            while waiting:
                done, _ = wait(waiting, timeout=0.5, return_when=FIRST_COMPLETED)
                check_stop()
                for future in done:
                    error = future.exception()
                    if isinstance(error, KeyboardInterrupt):
                        raise error
                    yield waiting.pop(future), error or future.result()
        finally:
            for future in waiting:
                future.cancel()


def put_in(new, old):
    """The new sound in the old file: name, tags and cover stay."""
    tags = engine.open_tags(old)
    tags.delall("TLEN")
    ready = old.with_suffix(".new")
    shutil.copyfile(new, ready)
    try:
        tags.save(ready, v2_version=3, v23_sep=None)
        os.replace(ready, old)
    finally:
        ready.unlink(missing_ok=True)


def fix_library(yt, check_stop):
    say = engine.print
    say("Looking for songs with the sound of a music video...")
    releases = {}
    work = {}

    for file in sorted(engine.DOWNLOAD_ROOT.rglob("*.mp3")):
        tags = engine.open_tags(file)
        video_id, release_id = engine.read_ytid(tags) if tags is not None else ("", "")
        if video_id and release_id.startswith("MPREb_"):
            releases.setdefault(release_id, []).append((file, video_id, tags))
        elif video_id and not release_id:
            work[str(file)] = lambda f=file, v=video_id: look_at_other(f, v, yt)

    for release_id, files in releases.items():
        work[release_id] = lambda r=release_id, f=files: look_at_release(r, f, yt)

    maybe = []
    skipped = checked = 0

    with engine.ProgressBar(len(work), "releases checked") as bar:
        for count, (_, found) in enumerate(in_parallel(work, 4, check_stop), 1):
            bar.set(count)
            if isinstance(found, Exception):
                skipped += 1
                continue
            for file, song, video_id in found:
                try:
                    length = MP3(file).info.length
                except Exception:
                    continue
                checked += 1
                if song["seconds"] and abs(length - song["seconds"]) > SECONDS:
                    maybe.append((file, song, length, video_id))

    # A file only counts when it is exactly as long as the music video
    wrong = []
    unclear = 0
    work = {video_id: lambda v=video_id: video_length(v, yt) for *_, video_id in maybe}

    with engine.ProgressBar(len(work), "videos compared") as bar:
        lengths = {}
        for video_id, seconds in in_parallel(work, 4, check_stop):
            lengths[video_id] = 0 if isinstance(seconds, Exception) else seconds
            bar.set(len(lengths))

    for file, song, length, video_id in maybe:
        if lengths[video_id] and abs(length - lengths[video_id]) <= SECONDS:
            wrong.append((file, song, length))
        else:
            unclear += 1

    say("All song and video times come from YouTube Music.")
    if skipped:
        say(f"{skipped} release(s) could not be checked. Start this again later for those.")
    if unclear:
        say(f"{unclear} song(s) match neither the song nor the video, so they are left alone.")
    if not wrong:
        say("No songs with the length of a music video were found.")
        return

    wrong.sort(key=lambda item: str(item[0]).lower())
    clear = [item for item in wrong if abs(round(item[2]) - item[1]["seconds"]) > CLEAR]
    small = [item for item in wrong if item not in clear]

    for title, items in (
        ("CLEARLY DIFFERENT, such as an intro or a scene in the video", clear),
        (f"ALMOST THE SAME, {CLEAR} seconds or less. These mostly sound fine", small),
    ):
        if not items:
            continue
        say(f"\n{title} ({len(items)}):")
        for file, song, length in items[:250]:
            artist = file.relative_to(engine.DOWNLOAD_ROOT).parts[0]
            say(f"  {artist} - {file.stem}   yours {minutes(length)}, song {minutes(song['seconds'])}")
        if len(items) > 250:
            say(f"  and {len(items) - 250} more")

    say("\nOnly the sound is replaced. Names, tags and covers stay the same.")

    if clear and small:
        say(f"  1) Replace the {len(clear)} that are clearly different")
        say(f"  2) Replace all {len(wrong)}")
        chosen = {"1": clear, "2": wrong}.get(engine.input("Select what to replace: ").strip())
    else:
        yes = engine.input(f"Download the real song for these {len(wrong)}? (y/n): ")
        chosen = wrong if yes.strip().lower() == "y" else None

    if not chosen:
        say("Nothing was changed.")
        return
    replace(chosen, check_stop)


def replace(wrong, check_stop):
    say = engine.print
    folder = engine.WORK_FOLDER / "replace"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    users = {}
    for file, song, _ in wrong:         # one song can be there more than once
        users.setdefault(song["id"], (song, []))[1].append(file)

    parts = {}
    problems = []
    done = 0

    def get(song, file):
        return engine.download_until_done(
            song["id"], f"https://music.youtube.com/watch?v={song['id']}", file.stem,
            {"folder": folder, "progress": lambda i, percent: parts.__setitem__(i, percent / 100)},
        )

    try:
        with engine.ProgressBar(len(users), "song(s)") as bar:
            def check():
                bar.set(min(len(users), sum(list(parts.values()))), done)

            work = {i: lambda s=song, f=files[0]: get(s, f) for i, (song, files) in users.items()}

            for song_id, result in in_parallel(work, max(1, engine.TRACKS_AT_ONCE), check):
                song, files = users[song_id]
                new = folder / f"{song_id}.mp3"
                ok, reason = (False, str(result)) if isinstance(result, Exception) else result

                if ok and abs(MP3(new).info.length - song["seconds"]) > SECONDS:
                    ok, reason = False, "The download is not as long as the song"

                for file in files:
                    try:
                        if not ok:
                            reason = (reason.strip().splitlines() or ["unknown error"])[-1]
                            raise ValueError(re.sub(
                                r"^ERROR:\s*(\[[^\]]*\]\s*)?([\w-]{11}:\s*)?", "", reason))
                        put_in(new, file)
                        done += 1
                        say(f"  Replaced: {file.stem}")
                    except PermissionError:
                        problems.append(f"{file.stem}: the file is in use. Close your music player.")
                    except Exception as error:
                        problems.append(f"{file.stem}: {error}")
                parts[song_id] = 1
    finally:
        shutil.rmtree(folder, ignore_errors=True)
        say(f"\n{done} of {len(wrong)} song(s) have the real sound now.")

    if problems:
        say("These stay as they were:")
        for problem in problems:
            say(f"  {problem}")
