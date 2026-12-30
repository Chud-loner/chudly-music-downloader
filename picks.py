"""Choosing certain songs or albums of an artist, and remembering which releases
were there at that time, so that Update only gets what came out later."""
import json
import os

import downloder as engine

SECTIONS = (("albums", "Albums"), ("singles", "Singles & EPs"))


def seen_file():
    return engine.TEST_ROOT / "picked_artists.json"


def read_seen():
    """{artist folder: {"artist_id": ..., "releases": [...]}}"""
    try:
        data = json.loads(seen_file().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def seen_of(folder):
    return next((e for name, e in read_seen().items() if name.casefold() == folder.casefold()), None)


def write_seen(folder, artist_id, releases):
    old = (seen_of(folder) or {}).get("releases", [])
    data = {k: v for k, v in read_seen().items() if k.casefold() != folder.casefold()}
    data[folder] = {"artist_id": artist_id, "releases": list(dict.fromkeys([*old, *releases]))}
    new = seen_file().with_suffix(".new")
    new.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(new, seen_file())


def whole_artists():
    """Folders of artists whose own page was downloaded: Update gets all they make."""
    return {
        e["folder"].casefold() for e in engine.read_saved_links()
        if engine.is_artist_link(e["link"])
    }


def read_page(artist_id, yt, folder=None):
    """The artist with every album, single and EP on the page."""
    page = yt.get_artist(artist_id)
    name = engine.name_for_folder(artist_id, engine.clean_artist(page.get("name")))

    if folder and engine.clean_name(name).casefold() != folder.casefold():
        name = folder                  # new songs go where the old ones are

    releases = {}

    for key, section in SECTIONS:
        # YouTube Music leaves some out once in a while. Update would then take
        # those for new ones later, so the list is read twice.
        for release in (engine.get_section_releases(yt, page, key)
                        + engine.get_section_releases(yt, page, key)):
            if release.get("browseId"):
                releases.setdefault(release["browseId"], pack(release, section))

    return {"artist_id": artist_id, "name": name, "releases": list(releases.values())}


def pack(release, section):
    return {
        "id": release["browseId"], "section": section,
        "title": engine.english_title(release.get("title") or "Unknown Release"),
        "year": str(release.get("year") or ""),
        "fallback": {key: release.get(key) for key in ("title", "type", "year", "thumbnails")
                     if release.get(key)},
    }


def load(sources, yt):
    """sources: artist folder names, or one pasted link."""
    engine.FLAGS["several_links"] = True       # don't stop to ask questions
    artists = []

    for source in sources:
        if "://" not in source:
            engine.print(f"Looking at the page of {source}...")
            artist_id = engine.artist_id_for_folder(engine.DOWNLOAD_ROOT / source, yt)
            if artist_id:
                artists.append(read_page(artist_id, yt, source))
            elif len(sources) == 1:
                raise ValueError(
                    f"The YouTube Music page of {source} was not found. Paste their link on "
                    "the Download page and press Pick songs there."
                )
            continue

        release_id = engine.get_album_browse_id(source, yt)

        if release_id:
            album = yt.get_album(release_id)
            kind = str(album.get("type") or "").lower()
            names = album.get("artists") or [{}]
            artists.append({
                "artist_id": "", "name": engine.clean_artist(names[0].get("name")),
                "releases": [pack({**album, "browseId": release_id},
                                  SECTIONS[kind in engine.SINGLE_TYPES][1])],
            })
        else:
            engine.print("Looking at the artist's page...")
            artists.append(read_page(engine.find_artist(source, yt), yt))

    have = {}
    for release_id, _ in engine.load_release_archive():
        have[release_id] = have.get(release_id, 0) + 1
    for artist in artists:
        for release in artist["releases"]:
            release["have"] = have.get(release["id"], 0)

    return artists


def load_songs(release_id, yt):
    known = engine.load_release_archive()
    return [
        {
            "id": track.get("videoId") or "",
            "title": engine.english_title(track.get("title") or "Unknown Track"),
            "length": track.get("duration") or "",
            "ok": bool(track.get("videoId")) and track.get("isAvailable") is not False,
            "have": (release_id, track.get("videoId")) in known,
        }
        for track in yt.get_album(release_id).get("tracks", [])
    ]


def download_release(item, yt):
    """One picked release, or some of its songs. Goes into the same folder as when
    the whole artist page is downloaded."""
    # The album's own link is remembered, not the artist's: that one would mean
    # that everything of this artist is wanted
    engine.CURRENT["link"] = f"https://music.youtube.com/browse/{item['release']}"
    engine.CURRENT["artist_id"] = item["artist_id"]

    try:
        return engine.process_album(
            yt.get_album(item["release"]),
            only_video_id=set(item["songs"]) if item["songs"] else None,
            artist_display_name=item["artist"] if item["artist_id"] else None,
            fallback=item["fallback"], release_id=item["release"],
        )
    finally:
        engine.CURRENT["link"] = engine.CURRENT["artist_id"] = ""


def download_new(folder, yt):
    """Update for an artist of whom only some music was picked."""
    say = engine.print
    say(f"\nLooking for new music by {folder}...")
    known = seen_of(folder)
    artist_id = (known or {}).get("artist_id") or engine.artist_id_for_folder(
        engine.DOWNLOAD_ROOT / folder, yt
    )

    if not artist_id:
        raise ValueError("Their YouTube Music page was not found. Paste the link of the artist "
                         "on the Download page once.")

    page = read_page(artist_id, yt, folder)
    releases = page["releases"]

    if not known:
        write_seen(folder, artist_id, [r["id"] for r in releases])
        say(f"From now on, Update gets what {folder} brings out after today. To get older "
            "music, use Pick songs.")
        return

    new = [r for r in releases if r["id"] not in known["releases"]]

    if not new:
        say(f"Nothing new by {folder}.")

    for release in new:
        ok = download_release({
            "release": release["id"], "songs": None, "artist": page["name"],
            "artist_id": artist_id, "fallback": release["fallback"],
        }, yt)

        if engine.FLAGS["stopped"]:
            return
        if ok:              # otherwise the next Update tries it again
            write_seen(folder, artist_id, [release["id"]])
