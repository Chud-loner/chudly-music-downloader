# Chudly Music Downloader

A Windows app that saves music as MP3, sorted by artist and album, with tags, genres and, if you
want, covers. Search in the app or paste links from YouTube Music, also of playlists. It can save
videos as MP4, and bring in and tag MP3s you already have.

**Not affiliated with, endorsed or sponsored by YouTube or Google.** YouTube is a trademark of
Google LLC. Only download what you are allowed to, such as your own music, music that is free
to share, or music that you have permission for. You are responsible for how you use it.

## Install

Download the newest `setup` file from the Releases page and open it. It asks where your music,
covers, videos and cookies file should go: your Music folder, or one you choose. The app gets
yt-dlp, FFmpeg and Deno by itself when it starts for the first time. When there is a new version
of the app, it asks before it changes anything. If a version doesn't work for you, install an
older one over it: your music, settings and cookies stay.

To remove it, use Windows Settings > Apps.

Never share your cookies file, and never put one here. Whoever has it can use your account.

## The source

- `about.py`: the name, the version and the GitHub project.
- `app.py`, `look.py`, `scenes.py`: the window, the themes and the pictures, painted by code.
- `core.py`: runs the jobs, and gets yt-dlp, FFmpeg and Deno.
- `downloder.py`: does all the work with the music.
- `picks.py`, `video.py`, `audio.py`: picking songs, MP4 videos, and the right sound of a song.
- `search.py`, `lists.py`, `bring.py`: the search, playlists, and music that is already on the PC.
- `genres.py`, `sites.py`: genres and covers from Apple and MusicBrainz.
- `leave.py`: moves your files to the Recycle Bin, when you ask the uninstaller for it.
- `update.py`: gets new versions of the app from the Releases page.
- `changes.py`: the welcome and the change log.
- `installer`: the installer, made with NSIS.

Build it on Windows with Python 3.12:

    pip install PySide6-Essentials==6.8.3 ytmusicapi==1.12.5 mutagen==1.48.1 requests==2.34.2 pyinstaller==6.22.3
    pyinstaller build.spec

The released app has PyInstaller's starter (the bootloader) built from its source code, because virus
scanners often warn about the ready-made one. On Linux with `gcc-mingw-w64-x86-64`, in the
`bootloader` folder of PyInstaller's source from PyPI:

    CC=x86_64-w64-mingw32-gcc AR=x86_64-w64-mingw32-ar WINDRES=x86_64-w64-mingw32-windres python3 ./waf --target-arch=64bit --gcc all

Then copy `PyInstaller/bootloader/Windows-64bit-intel` over the same folder of the installed
PyInstaller before running `pyinstaller build.spec`.

Then, for the installer (NSIS 3):

    makensis "-DAPP=Chudly Music Downloader" -DVERSION=0.16.0 "-DAPPDIR=../dist/Chudly Music Downloader" "-DOUT=setup.exe" installer/setup.nsi

## License

GNU General Public License, version 3 or later. See [LICENSE](LICENSE). The parts made by others
keep their own licenses, listed in [licenses/THIRD-PARTY.txt](licenses/THIRD-PARTY.txt).
