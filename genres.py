"""The genre of the music. YouTube Music does not tell it, so it comes from Apple / iTunes,
then from the other music of the artist, and from MusicBrainz for the rest."""
import collections
import re
import time
from urllib.parse import quote_plus

from mutagen.id3 import TCON

import downloder as engine
import sites

EMPTY = {"", "unknown", "unknown genre", "music", "other", "none", "genre"}
# Music servers cut a genre in two at a slash
NAMES = {"hip-hop/rap": "Hip-Hop", "r&b/soul": "R&B", "singer/songwriter": "Singer-Songwriter",
         "r&b": "R&B", "hip hop": "Hip-Hop", "edm": "EDM", "idm": "IDM", "uk garage": "UK Garage"}
PAUSE = 120          # seconds of rest for a site that gave no answer
APPLE = "itunes.apple.com"
# Seconds for one question. MusicBrainz is often busy, so it can't hold up the rest
PATIENCE = {APPLE: 45, sites.MUSICBRAINZ: 15}
LIBRARY_PATIENCE = {APPLE: 120, sites.MUSICBRAINZ: 15}
# Version 0.10.3 took these from Deezer. They say where music is from, not what it is
VAGUE = {"asian music", "african music", "indian music", "brazilian music"}
# These say something about one album, and nothing about the artist
SPECIAL = {"Soundtrack", "Original Score", "Holiday", "Christmas", "Karaoke"}

lists = {}           # artist -> what Apple has of them
people = {}          # artist -> their number on MusicBrainz
answers = {}         # what MusicBrainz said
refused = {}         # site -> time
unanswered = {}      # site -> questions in a row without an answer
manner = {}          # how sites.ask waits, set by add_to_library


def nice(name):
    name = str(name or "").strip()
    if name.lower() in EMPTY:
        return ""
    if name.lower() in NAMES:
        return NAMES[name.lower()]
    if name.islower():           # as MusicBrainz writes them: j-pop, alternative rock
        name = re.sub(r"(^|[\s-])(\w)", lambda m: m.group(1) + m.group(2).upper(), name)
    return re.sub(r"\s*/\s*", " & ", name)


def title_key(title):
    """A deluxe or remastered album has the genre of the plain one."""
    plain = re.sub(r"\s*[(\[][^)\]]*\b(remaster\w*|deluxe|edition|expanded|anniversary|version)\b"
                   r"[^)\]]*[)\]]", "", str(title or ""), flags=re.IGNORECASE)
    return engine.artwork_title_key(plain) or engine.artwork_title_key(title)


def now(tags):
    """The genre that a file has. '' also for words such as Unknown."""
    text = engine.first_text(tags, "TCON").strip()
    return "" if text.lower() in EMPTY | VAGUE else text


class Resting(OSError):
    """The site gave no answer for a long time, so it is left alone for a while."""


def search(url, seconds_apart):
    site = url.split("/")[2]
    if time.time() < refused.get(site, 0):
        raise Resting(site)
    try:
        patience = LIBRARY_PATIENCE if manner else PATIENCE
        answer = sites.ask(url, seconds_apart, patience.get(site), **manner)
    except sites.NoAnswer:
        unanswered[site] = unanswered.get(site, 0) + 1
        # MusicBrainz is busy for one question and free for the next
        if unanswered[site] >= (3 if site == sites.MUSICBRAINZ else 1):
            unanswered[site] = 0
            refused[site] = time.time() + PAUSE
        raise
    unanswered[site] = 0
    return answer


def most_common(names):
    names = [name for name in map(nice, names) if name]
    return collections.Counter(names).most_common(1)[0][0] if names else ""


def usual(names):
    """The genre of an artist, from the genres of their music."""
    names = list(names)
    return most_common(n for n in names if nice(n) not in SPECIAL) or most_common(names)


def apple(kind, words, more=""):
    return search(f"https://itunes.apple.com/search?media=music&entity={kind}{more}&term="
                  + quote_plus(words), 3.5).get("results", [])


def from_apple(artist, albums, songs, library):
    """Several artists can have the same name, such as Eve. The right one is the one
    with the same albums or songs."""
    key = engine.normalize(artist)
    if key not in lists:
        found = apple("album", artist, "&attribute=artistTerm&limit=200")
        named = [item for item in found
                 if engine.same_artwork_artist(artist, item.get("artistName"))]
        # Apple can write the name in other letters (BaishaJAWS). It is the right one when
        # it has the same albums, or when nobody else was found
        if not named:
            mine = {title_key(title) for title in [*albums, *library]} - {""}
            right = {item.get("artistId") for item in found
                     if title_key(item.get("collectionName")) in mine}
            right = right or {item.get("artistId") for item in found}
            named = [item for item in found if item.get("artistId") in right] * (len(right) == 1)
        lists[key] = [(item.get("artistId"), title_key(item.get("collectionName")),
                       item.get("primaryGenreName")) for item in named]
    known = lists[key]
    titles = {title_key(title) for title in albums} - {""}
    genre = most_common(name for _, title, name in known if title in titles)
    if genre:
        return genre

    def of(number):
        return usual(name for who, _, name in known if who == number)

    titles = {title_key(title) for title in library} - {""}
    same = collections.Counter(who for who, title, _ in known if title in titles)
    if same:
        return of(same.most_common(1)[0][0])

    for song in songs[:2]:
        title = title_key(song)
        genre = title and most_common(
            item.get("primaryGenreName") for item in apple("song", f"{artist} {song}", "&limit=25")
            if title_key(item.get("trackName")) == title
            and engine.same_artwork_artist(artist, item.get("artistName"))
        )
        if genre:
            return genre

    people = {who for who, _, _ in known}
    return of(people.pop()) if len(people) == 1 else ""       # nobody else has the name


def kept(url, seconds_apart):
    """Artists and releases are asked once, and the answer is kept."""
    if url not in answers:
        answers[url] = search(url, seconds_apart)
    return answers[url]


def musicbrainz(path):
    return kept(f"https://musicbrainz.org/ws/2/{path}", 1.1)


def top_genre(item):
    listed = sorted(item.get("genres") or [], key=lambda g: -(g.get("count") or 0))
    return next(filter(None, (nice(g.get("name")) for g in listed)), "")


def of_person(number, titles):
    """(the genre of the release with one of these titles, is it in the list?)
    One answer has the genres of up to 100 releases, so the other albums of the artist
    need no question of their own."""
    listed = musicbrainz(f"release-group?artist={number}&inc=genres&limit=100&fmt=json")
    same = [group for group in listed.get("release-groups", [])
            if title_key(group.get("title")) in titles]
    return next(filter(None, map(top_genre, same)), ""), bool(same)


def from_musicbrainz(artist, albums):
    def quoted(text):
        return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'

    def of_artist(number):
        return top_genre(musicbrainz(f"artist/{number}?fmt=json&inc=genres"))

    titles = {title_key(album) for album in albums} - {""}
    albums = [album for album in albums if title_key(album)]
    if not albums:
        return ""

    key = engine.normalize(artist)
    if key in people:
        genre, listed = of_person(people[key], titles)
        if listed:
            return genre or of_artist(people[key])

    words = " OR ".join(f"release:{quoted(album)}" for album in albums)
    found = musicbrainz("release/?fmt=json&limit=25&query="
                        + quote_plus(f"({words}) AND artist:{quoted(artist)}"))

    for release in found.get("releases", []):
        credit = next((c for c in release.get("artist-credit") or [] if isinstance(c, dict)), {})
        who = credit.get("artist") or {}
        if title_key(release.get("title")) not in titles or not (
            engine.same_artwork_artist(artist, credit.get("name"))
            or engine.same_artwork_artist(artist, who.get("name"))
        ):
            continue
        group = (release.get("release-group") or {}).get("id")
        genre, listed = "", False
        if who.get("id"):
            people[key] = who["id"]
            genre, listed = of_person(who["id"], titles)
        if not listed and group:
            genre = top_genre(musicbrainz(f"release-group/{group}?fmt=json&inc=genres"))
        return genre or (of_artist(who["id"]) if who.get("id") else "")
    return ""


def find(artist, albums=(), songs=(), library=(), quick=False, others=tuple):
    """(genre, were all sites reached?) A quick search leaves out MusicBrainz.
    others gives the genres of the other music of this artist."""
    albums, songs = list(albums), list(songs)
    reached = True
    ways = [lambda: from_apple(artist, albums, songs, library),
            lambda: usual(others()),
            lambda: not quick and from_musicbrainz(artist, albums)]

    for ask in ways:
        try:
            genre = ask()
            if genre:
                return genre, True
        except Resting:
            reached = False
        except Exception as error:
            if engine.FLAGS["stopped"]:
                return "", False
            reached = False
            engine.log(f"  A genre lookup failed ({engine.one_line(error)[:120]})")
    return "", reached


def artists_of(tags):
    return engine.listed_artists(tags) or engine.split_artists(engine.first_text(tags, "TPE1"))


def write(file, genre):
    tags = engine.open_tags(file)
    if tags is None:
        raise ValueError("its tags can't be read")
    tags.setall("TCON", [TCON(encoding=3, text=genre)])
    tags.save(file, v2_version=3, v23_sep=None)


def of_album(title):
    """The names an album can be listed under."""
    return engine.artwork_titles({"album_title": title, "raw_title": title})


def for_release(job, files, starting=lambda: None):
    """After a download. Never stops the music download."""
    try:
        missing = {file: tags for file in files
                   if (tags := engine.open_tags(file)) is not None and not now(tags)}
        if not missing or engine.FLAGS["stopped"]:
            return
        starting()
        artist = str(job["album_artist"])
        songs = [engine.first_text(tags, "TIT2") for tags in missing.values()]
        folder = engine.DOWNLOAD_ROOT / engine.clean_name(artist)
        library = [path.name for path in folder.glob("*/*") if path.is_dir()]

        if engine.is_various(artist):       # every song has its own artist
            for file, tags in missing.items():
                names = artists_of(tags)
                genre = names and find(names[0], [], [engine.first_text(tags, "TIT2")])[0]
                if genre:
                    write(file, genre)
            return

        def others():
            return [now(tags) for file in folder.rglob("*.mp3") if file not in missing
                    and (tags := engine.open_tags(file)) is not None]

        genre, _ = find(artist, engine.artwork_titles(job), songs, library, others=others)
        if not genre:
            engine.print("  No genre was found.")
            return
        for file in missing:
            write(file, genre)
        engine.print(f"  Genre: {genre}")
    except Exception as error:
        engine.print(f"  Genre problem: {error}")


# ==========================================
# SONGS THAT ARE THERE ALREADY
# ==========================================

def add_to_library(check_stop):
    say = engine.print
    say("Looking for songs without a genre...")
    groups = {}
    before = {}          # file -> the genre it has
    library = {}
    others = []          # these have a genre already

    for file in sorted(engine.DOWNLOAD_ROOT.rglob("*.mp3")):
        tags = engine.open_tags(file)
        if tags is None:
            continue
        artist = engine.first_text(tags, "TPE2") or file.relative_to(engine.DOWNLOAD_ROOT).parts[0]
        album, song = engine.first_text(tags, "TALB"), engine.first_text(tags, "TIT2")
        library.setdefault(artist, set()).add(album)
        if engine.is_various(artist):
            artist, album = (artists_of(tags) or [""])[0], ""
        old = now(tags)
        if old:
            others.append((artist, album, file, song))
            before[file] = old
        else:
            groups.setdefault((artist, album), []).append((file, song))

    if not groups and not others:
        say("There are no songs yet.")
        return
    count = sum(map(len, groups.values()))
    say(f"{count} song(s) have no genre, {len(others)} have one.")
    if others and engine.input(
        f"Look up the {len(others)} song(s) with a genre again too, also genres that you typed "
        "yourself? You see the changes first. (y/n): "
    ).strip().lower() == "y":
        for artist, album, file, song in others:
            groups.setdefault((artist, album), []).append((file, song))
    if not groups:
        return
    say(f"Looking up {len(groups)} album(s), a few seconds for each artist...")
    def look_up(key, quick):
        artist, album = key
        if not artist:
            return "", True
        return find(artist, of_album(album), [song for _, song in groups[key]],
                    library.get(artist, ()), quick)

    found = {}
    open_ones = []       # Apple has no answer
    missing = []         # nobody knows these
    later = []           # a site did not answer
    manner.update(check=check_stop)
    refused.clear()
    try:
        with engine.ProgressBar(len(groups), "albums looked up") as bar:
            for number, key in enumerate(groups, 1):
                check_stop()
                genre, _ = look_up(key, True)
                if genre:
                    found[key] = genre
                else:
                    open_ones.append(key)
                bar.set(number)

        # The other music of the artist says it for songs without a genre
        theirs = {}
        for key, genre in found.items():
            theirs.setdefault(engine.normalize(key[0]), []).append(genre)
        for artist, _, file, _ in others:
            theirs.setdefault(engine.normalize(artist), []).append(before[file])
        for key in list(open_ones):
            genre = usual(theirs.get(engine.normalize(key[0]), ()))
            if genre and all(file not in before for file, _ in groups[key]):
                found[key] = genre
                open_ones.remove(key)

        if open_ones and time.time() < refused.get(APPLE, 0):
            say("Apple gave no answer for a while. Waiting two minutes, then asking again...")
            sites.wait_until(refused[APPLE], check_stop)
        if open_ones:
            say(f"Asking MusicBrainz about {len(open_ones)} album(s) that Apple does not "
                "have...")
            with engine.ProgressBar(len(open_ones), "albums asked at MusicBrainz") as bar:
                for number, key in enumerate(open_ones, 1):
                    check_stop()
                    genre, reached = look_up(key, False)
                    if genre:
                        found[key] = genre
                    else:
                        (missing if reached else later).append(key)
                    bar.set(number)
    finally:
        manner.clear()

    unknown = [f"{artist or 'No artist'} - {album or groups[artist, album][0][1]}"
               for artist, album in missing]

    # Songs that have this genre already need no change
    for key, genre in list(found.items()):
        groups[key] = [(file, song) for file, song in groups[key] if before.get(file) != genre]
        if not groups[key]:
            del found[key]

    def change(key):
        old = {before[file] for file, _ in groups[key] if file in before}
        return f" (was {', '.join(sorted(old))})" if old else ""

    if found:
        ready = sum(len(groups[key]) for key in found)
        say(f"\nGenres for {ready} song(s):")
        for (artist, album), genre in list(found.items())[:300]:
            say(f"  {genre}:  {artist} - {album or groups[artist, album][0][1]}"
                + change((artist, album)))
        if len(found) > 300:
            say(f"  and {len(found) - 300} more")
    if unknown:
        say(f"\nNo genre was found for {len(unknown)}:")
        for name in unknown[:50]:
            say(f"  {name}")
        say("You can type those yourself on the Edit tags page.")
    if later:
        say(f"{len(later)} album(s) have no genre yet, because a site did not answer. "
            "Start this again later for those:")
        for artist, album in later[:50]:
            say(f"  {artist} - {album or groups[artist, album][0][1]}")
    if not found:
        say("\nThere is nothing to change.")
        return
    if engine.input("\nAdd these genres? (y/n): ").strip().lower() != "y":
        say("Nothing was changed.")
        return

    added = 0
    for key, genre in found.items():
        check_stop()
        for file, _ in groups[key]:
            try:
                write(file, genre)
                added += 1
            except PermissionError:
                say(f"  {file.name}: the file is in use. Close your music player.")
            except Exception as error:
                say(f"  {file.name}: {error}")
    say(f"\nAdded the genre to {added} song(s). Your music app shows it after its next scan.")
