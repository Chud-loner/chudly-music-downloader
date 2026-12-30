"""The Search page asks YouTube Music here, next to the downloads that run."""
import threading
from concurrent.futures import ThreadPoolExecutor

import requests
from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QImage

import downloder as engine

# name in the list: (what YouTube Music calls it, how many next to the other kinds)
KINDS = {"Everything": None, "Songs": ("songs", 8), "Albums": ("albums", 6), "Artists": ("artists", 3),
         "Playlists": ("playlists", 4), "Videos and covers": ("videos", 0)}
ORDER = ("Artists", "Songs", "Albums", "Playlists")
MOST = 25                  # results of one kind
PICTURES = ("googleusercontent.com", "ytimg.com", "ggpht.com")


class Finder(QObject):
    found = Signal(object, str)               # [(kind, results)], what went wrong
    picture = Signal(str, object)             # address, picture

    def __init__(self):
        super().__init__()
        self.number = 0                       # of the last search. Older ones are too late
        self.yt = None
        self.lock = threading.Lock()

    def start(self, words, kind):
        self.number += 1
        threading.Thread(target=self.search, args=(self.number, words, kind), daemon=True).start()

    def ask(self, words, kind):
        with self.lock:
            if self.yt is None:
                self.yt = engine.YTMusic(language=engine.LANGUAGE, location=engine.LOCATION)
        return [r for r in map(pack, self.yt.search(words, filter=KINDS[kind][0], limit=MOST)) if r]

    def search(self, number, words, kind):
        wanted = ORDER if kind == "Everything" else (kind,)
        groups, problem = [], ""
        with ThreadPoolExecutor(4) as pool:
            for name, job in [(name, pool.submit(self.ask, words, name)) for name in wanted]:
                try:
                    results = job.result()[:KINDS[name][1] if len(wanted) > 1 else MOST]
                except Exception as error:
                    engine.log(f"Search: {engine.one_line(error)[:200]}")
                    problem = "YouTube Music did not answer. Check your internet and try again."
                    continue
                if results:
                    groups.append((name, results))
        if number != self.number:
            return
        self.found.emit(groups, "" if groups else problem)
        links = dict.fromkeys(r["picture"] for _, results in groups for r in results if r["picture"])
        with ThreadPoolExecutor(6) as pool:
            for link in links:
                pool.submit(self.get_picture, number, link)

    def get_picture(self, number, link):
        if number != self.number:
            return
        try:
            data = requests.get(link, timeout=15).content
        except requests.RequestException:
            return
        image = QImage.fromData(data)
        if not image.isNull() and number == self.number:
            self.picture.emit(link, image)


def pack(item):
    """One result: what to show and which link to download."""
    kind = item.get("resultType")
    names = ", ".join(engine.artist_names(item))
    pictures = [t["url"] for t in item.get("thumbnails") or []
                if any(t.get("url", "").split("/")[2:3] and t["url"].split("/")[2].endswith(site)
                       for site in PICTURES)]
    title, about, link = engine.english_title(item.get("title")), [], ""

    if kind in ("song", "video") and item.get("videoId"):
        link = f"watch?v={item['videoId']}"
        about = [names, engine.english_title((item.get("album") or {}).get("name")), item.get("duration")]
    elif kind == "album" and item.get("browseId"):
        link = f"browse/{item['browseId']}"
        about = [names, item.get("type"), item.get("year")]
    elif kind == "artist" and item.get("browseId"):
        link = f"channel/{item['browseId']}"
        title = item.get("artist")
    elif kind == "playlist" and str(item.get("browseId")).startswith("VL"):
        link = f"playlist?list={item['browseId'][2:]}"
        count = item.get("itemCount")
        about = [f"by {item['author']}" if item.get("author") else "", f"{count} songs" if count else ""]

    if not link or not title:
        return None
    return {"kind": kind, "title": title, "about": "  \u2022  ".join(str(a) for a in about if a),
            "link": f"https://music.youtube.com/{link}", "picture": pictures[-1] if pictures else ""}
