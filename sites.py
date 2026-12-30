"""All questions to MusicBrainz and Apple, for covers and genres. They share one open
connection for each site and one pace.

MusicBrainz answers 503 when too many people in the whole world ask at once, whatever the
pace of this app is. The same question often works a second later, so it is asked again."""
import threading
import time

import requests

import downloder as engine

PATIENCE = 60           # seconds for one question after a download
MUSICBRAINZ = "musicbrainz.org"


class NoAnswer(OSError):
    """The site was busy or away for all of the time that was allowed."""


session = requests.Session()
session.headers["User-Agent"] = engine.ARTWORK_USER_AGENT
last = {}               # site -> time of the last question
lock = threading.Lock()


def stopped():
    if engine.FLAGS["stopped"]:
        raise OSError("stopped")


def wait_until(moment, check=stopped):
    while (left := moment - time.time()) > 0:
        check()
        time.sleep(min(left, .25))


def pause_after(site, tries, answer):
    """Seconds until the same question can be asked again."""
    try:
        asked = float(answer.headers.get("Retry-After") or 0) if answer is not None else 0
    except ValueError:
        asked = 0
    # Apple refuses everything for about a minute after too many questions
    own = min(1 + .25 * tries, 5) if site == MUSICBRAINZ else min(8 * tries, 40)
    return max(own, min(asked, 120))


def ask(url, seconds_apart, patience=None, check=stopped, slow=lambda site: None):
    """The answer to a search. Raises when the site gave none within the patience."""
    site = url.split("/")[2]
    begin = time.time()
    end = begin + (PATIENCE if patience is None else patience)
    tries = 0
    told = False

    with lock:
        while True:
            wait_until(last.get(site, 0) + seconds_apart, check)
            check()
            tries += 1
            answer = None
            try:
                answer = session.get(url, timeout=25)
                if answer.status_code not in (403, 429, 500, 502, 503, 504):
                    answer.raise_for_status()
                    return answer.json()
                problem = f"{site} is busy"
            except (requests.ConnectionError, requests.Timeout):
                problem = f"{site} can't be reached"
            finally:
                last[site] = time.time()

            again = time.time() + pause_after(site, tries, answer)
            if again > end:
                raise NoAnswer(problem)
            if not told and time.time() - begin > 20:
                told = True
                slow(site)
            wait_until(again, check)


engine.artwork_search = ask
