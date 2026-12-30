"""Saves the video itself as an MP4, instead of only its sound.

Waiting out a block, the cookie files and the sign-in checks all come from
downloder.py, so a video behaves like a song there.
"""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from mutagen.mp4 import MP4

import downloder as engine

FOLDER = Path()                # set by the settings
HEIGHTS = (0, 2160, 1440, 1080, 720, 480, 360)     # 0 = the best there is

# name, what yt-dlp and FFmpeg call it, how FFmpeg makes it
CODECS = {
    "h264": ("H.264", ("avc", "h264"),
             ["libx264", "-preset", "fast", "-crf", "20", "-pix_fmt", "yuv420p"]),
    "h265": ("H.265", ("hev", "hvc", "h265"),
             ["libx265", "-preset", "fast", "-crf", "23", "-pix_fmt", "yuv420p",
              "-tag:v", "hvc1", "-x265-params", "log-level=error"]),
    "vp9": ("VP9", ("vp9", "vp09"),
            ["libvpx-vp9", "-crf", "31", "-b:v", "0", "-cpu-used", "4", "-row-mt", "1",
             "-pix_fmt", "yuv420p"]),
    "av01": ("AV1", ("av01", "av1"),
             ["libsvtav1", "-preset", "8", "-crf", "30", "-pix_fmt", "yuv420p"]),
}


def work_folder():
    return engine.WORK_FOLDER / "videos"


def wanted(item):
    return {"height": int(item["height"]), "fps": int(item.get("fps") or 60),
            "codec": item.get("codec") if item.get("codec") in CODECS else ""}


def choice(want):
    """The best picture up to this height. Without a chosen encoding, H.264 and AAC
    come first, because every player can play them. A chosen encoding goes before
    the frame rate. "lang" is the original language."""
    size = f"res:{want['height']}" if want["height"] else "res"
    fps = f"fps:{want['fps']}"
    order = [f"vcodec:{want['codec']}", fps] if want["codec"] else [fps, "vcodec:h264"]
    return ["-f", "bv*+ba/b", "-S", ",".join([size, *order, "lang", "acodec:aac"])]


def to_convert(info, want):
    """The FFmpeg options that are still needed, or [] when the video is right."""
    parts = info.get("requested_formats") or [info]
    picture = next((p for p in parts if p.get("vcodec") not in (None, "none")), info)
    codec = str(picture.get("vcodec") or "").lower()
    fast = float(picture.get("fps") or 0) > want["fps"] + 0.5
    names = CODECS[want["codec"]][1] if want["codec"] else ()

    if not fast and (not names or codec.startswith(names)):
        return []
    return (["-vf", f"fps={want['fps']}"] if fast else []) + [
        "-c:v", *CODECS[want["codec"] or "h264"][2]
    ]


def details(video_id, want):
    """What yt-dlp says about the video, with the size it would download."""
    attempt = 0

    while True:
        attempt += 1
        result = engine.run_ytdlp(
            lambda: [
                str(engine.YT_DLP), "--dump-single-json", "--no-playlist", "--skip-download",
                "--no-warnings", "--extractor-args", f"youtube:lang={engine.LANGUAGE}",
            ] + choice(want) + engine.cookie_args() + [
                f"https://www.youtube.com/watch?v={video_id}",
            ],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )

        if engine.FLAGS["stopped"]:
            raise KeyboardInterrupt

        if result.returncode == 0 and result.stdout.strip():
            info = json.loads(result.stdout)
            if info.get("is_live"):
                raise ValueError("This is a live stream that is still going. Try again when it is over.")
            return info

        problem = result.stderr or ""
        kind = engine.failure_kind(problem)

        if kind == "never" or (kind not in engine.KEEP_TRYING and attempt >= 3):
            lines = [line for line in problem.splitlines() if line.startswith("ERROR")]
            raise ValueError(engine.one_line((lines or ["YouTube gave no answer."])[-1]))
        if not engine.pause_before_retry(kind, "reading the video's details", attempt):
            raise KeyboardInterrupt


def same_video(file, video_id):
    """yt-dlp writes the link of the video in the file."""
    try:
        return any(video_id in str(text) for text in (MP4(file).tags or {}).get("\xa9cmt", []))
    except Exception:
        return False


def made_file():
    return engine.TEST_ROOT / "videos_made.txt"


def read_made():
    """The videos that the app saved, as channel/name. The uninstaller only touches these when
    they are in a folder that somebody picked."""
    try:
        return set(made_file().read_text(encoding="utf-8").casefold().splitlines())
    except (OSError, ValueError):
        return set()


def write_made(file):
    try:
        with open(made_file(), "a", encoding="utf-8") as notes:
            notes.write(f"{file.parent.name}/{file.name}\n")
    except OSError:
        pass


def place_for(info, video_id, want):
    channel = engine.clean_name(info.get("channel") or info.get("uploader") or "Unknown channel")
    sides = [int(info[key]) for key in ("width", "height") if info.get(key)]
    about = [f"{min(sides)}p"] if sides else []
    if want["fps"] < 60:
        about.append(f"{want['fps']}fps")
    if want["codec"]:
        about.append(CODECS[want["codec"]][0])
    size = f" ({' '.join(about)})" if about else ""
    title = engine.clean_name(info.get("title") or video_id)[:120].strip(" .")
    file = FOLDER / channel / f"{title}{size}.mp4"

    if file.is_file() and not same_video(file, video_id):     # another one with this title
        file = file.with_name(f"{title}{size} [{video_id}].mp4")
    return file


def convert(source, target, options, length, on_percent):
    """Returns what went wrong, or "". The sound is not changed."""
    command = [
        str(engine.FFMPEG), "-hide_banner", "-loglevel", "error", "-nostats", "-y",
        "-i", str(source), "-map", "0:v:0", "-map", "0:a?", *options, "-c:a", "copy",
        "-map_metadata", "0", "-movflags", "+faststart", "-progress", "pipe:1", str(target),
    ]
    lines = []
    quiet = {"creationflags": 0x4000} if os.name == "nt" else {}   # the PC stays usable

    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                          encoding="utf-8", errors="replace", **quiet) as process:
        for line in process.stdout:
            key, _, value = line.strip().partition("=")
            if key == "out_time_us":
                if length and value.isdigit():
                    on_percent(min(100, int(value) / 10000 / length))
                else:
                    on_percent(0)
            elif not re.fullmatch(r"[\w.]+=.*", line.strip()):
                lines.append(line)

    if process.returncode:
        return "The video could not be converted: " + (
            engine.one_line(lines[-1]) if lines else "FFmpeg stopped")
    return ""


def download_one(video_id, url, title, job):
    """One try. The same answer as download_one_track in downloder.py. What was
    downloaded before a pause is kept, so a long video goes on where it was."""
    folder = work_folder()
    folder.mkdir(parents=True, exist_ok=True)
    want = job["want"]
    name = "-".join([video_id, str(want["height"]), str(want["fps"]), want["codec"] or "auto"])
    source = folder / f"{name}.whole.mp4"          # downloaded, maybe not converted yet
    info_file = folder / f"{name}.info.json"
    seen = {"last": 0.0, "part": 0}

    def on_percent(percent):
        # First the picture, then the sound, each from 0 to 100
        if percent < seen["last"] - 50:
            seen["part"] = 1
        seen["last"] = percent
        job["progress"](video_id, percent * 0.87 if not seen["part"] else 87 + percent * 0.1)

    if not source.is_file():
        ready = folder / f"{name}.mp4"
        ready.unlink(missing_ok=True)
        result = engine.run_ytdlp(
            lambda: [
                str(engine.YT_DLP), *choice(want),
                "--merge-output-format", "mp4", "--remux-video", "mp4", "--embed-metadata",
                "--write-info-json", "--concurrent-fragments", "4",
                "--sleep-interval", str(engine.SLEEP_MIN),
                "--max-sleep-interval", str(engine.SLEEP_MAX),
                "--sleep-requests", "0.75", "--no-playlist", "--no-colors", "--newline",
                "--no-mtime", "-P", str(folder), "-o", f"{name}.%(ext)s",
            ] + engine.cookie_args() + [url],
            on_percent=on_percent, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace",
        )

        if result.returncode or not ready.is_file():
            if engine.FLAGS["stopped"]:
                return False, "", "other"
            output = result.stdout or ""
            kind = engine.failure_kind(output)
            if kind not in engine.KEEP_TRYING:       # the next try starts from zero
                clean(name)
            return False, "\n".join(output.strip().splitlines()[-6:]), kind

        engine.cookies_work()
        os.replace(ready, source)

    result_file = source
    options = to_convert(json.loads(info_file.read_text(encoding="utf-8")), want)

    if options:
        engine.log(f"  Converting to {CODECS[want['codec'] or 'h264'][0]}: {title}")
        result_file = folder / f"{name}.converted.mp4"
        problem = convert(source, result_file, options, job["length"],
                          lambda percent: job["progress"](video_id, percent, "converting"))

        if problem:
            result_file.unlink(missing_ok=True)
            if not engine.FLAGS["stopped"]:
                clean(name)
            return False, problem, "never"      # trying again would not help

    final = job["file"]
    part = final.with_name(final.name + ".part")

    try:
        final.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(result_file, part)       # may be on another drive
        os.replace(part, final)
    except OSError as error:
        part.unlink(missing_ok=True)
        return False, f"The video could not be saved: {error}", "other"

    write_made(final)
    clean(name)
    return True, "", ""


def clean(name):
    for file in work_folder().glob(f"{name}.*"):
        try:
            file.unlink()
        except OSError:
            pass
