"""What is new in each version, newest first. Shown when the app opens after an update.
Somebody who never had the app gets the welcome and the guide instead.

"python changes.py" prints the newest part as the text for the release on GitHub."""
from about import APP_NAME

WELCOME = f"Welcome to {APP_NAME}!"
WELCOME_TEXT = (
    "Thank you for installing it. This app saves music from YouTube Music on your own PC, neatly sorted and ready for any "
    "player. It is still a beta, so you may run into a rough edge. Here is what it can do."
)
GUIDE = (
    ("Key features", (
        ("Search", "Type an artist, album, song or playlist on the Search page and press Download next "
         "to it. You don't need a link."),
        ("Download music", "Or paste the link of a song, an album or a whole artist, and press Download. "
         "Each link has its own box, so you can add several at once. You get MP3 files in a folder for "
         "each artist, sorted into Albums, Singles & EPs and Other."),
        ("Playlists", "Paste the link of a playlist to get all its songs. They are sorted by artist like "
         "the rest, and a playlist file in Downloads, Playlists keeps their order for your music player. "
         "Paste the link again later to get only the new songs. The playlist has to be Public or Unlisted."),
        ("Music you already have", "Tools > Add my own music brings in MP3s from another folder. It uses "
         "their own tags first, and looks up the rest by their file names. You see the list, and can "
         "correct it, before anything is moved."),
        ("The right sound", "An album on YouTube Music often plays the music video of a song, with an "
         "intro or extra scenes in it. The app looks for the plain song of the album instead."),
        ("Tags, genres and covers", "Every song gets its title, artist, album, year and track number, "
         "and the app looks up the genre. Cover art is off at first, to save space on your PC. To get "
         "covers too, tick Add cover art to new songs on the Quality page."),
        ("Pick songs", "You don't have to take everything from an artist. Press Pick songs to see "
         "the albums and singles, and tick only the albums or songs you want."),
        ("New music from your artists", "The Update page looks for albums, singles and EPs of your "
         "artists that you don't have yet, and downloads only those."),
        ("Videos", "Choose Video (MP4) next to Save as to save the video instead. The Quality page "
         "sets the resolution, frame rate and encoding, and the bitrate of your MP3s."),
        ("Nothing gets lost", "Pause whenever you like and go on later, also after a restart. If a "
         "song fails, you see why, and Retry tries it again."),
    )),
    ("The buttons on the Tools page", (
        ("Add my own music", "Moves or copies MP3s from a folder you choose into the music folder of "
         "the app, tagged and sorted by artist and album. Songs it is not sure about are not ticked, "
         "and songs you have already stay where they are."),
        ("Fix songs", "Finishes downloads that stopped halfway and are still named with random letters "
         "and numbers. Then it shortens titles in two languages to the English one, turns track "
         "numbers like 3/11 into 3, gives each album one album artist, and moves songs from "
         "@channel folders to the artist they belong to."),
        ("Fix video sound", "Finds songs you have with the sound of their music video, and replaces "
         "it with the real song. Names, tags and covers stay the same."),
        ("Add genres", "Finds songs without a genre and looks it up at Apple Music and "
         "MusicBrainz. If you want, it also looks up the genres you already have again."),
        ("Artist photos", "Gets the photo of an artist from YouTube Music and puts it in their folder. "
         "You choose for which artists."),
        ("Shrink covers", "Makes covers bigger than 500 x 500 smaller, inside your songs and in the "
         "Art Covers folder, to save space."),
        ("Sort Various Artists", "Moves the songs in a Various Artists folder to the folders of the "
         "artists who made them."),
        ("Guest artists", "For music servers that show a song with a guest, such as 'LISA, Megan "
         "Thee Stallion', as a new artist. You choose: keep the guests, or show only the main artist."),
        ("Clean up", "Finds half-finished downloads, double copies, old backups and .nfo files, and "
         "shows how much space they take. Deleted files don't go to the Recycle Bin."),
        ("Before you start one", "Each tool shows what it found and asks before it changes your songs."),
    )),
    ("And also", (
        ("", "Browse your music, and rename, delete or download it again on the Artists page."),
        ("", "Change tags yourself on the Edit tags page."),
        ("", "Colors, anime scenes, your own picture, Liquid glass and moving pictures on the Themes page."),
        ("", "Full screen with F11 or Alt+Enter."),
        ("", "Your own folders, and starting with Windows, in Settings."),
        ("", "The app tells you when there is a new version and what is new in it. You choose: install it, later, or skip it."),
        ("", "The app can keep working quietly by the clock."),
    )),
)

CHANGES = (
    ("Beta version 0.16.0", (
        ("Search", (
            "New Search page: find artists, albums, songs and playlists in the app.",
            "Download them from there, without copying a link.",
            "Words typed on the Download page are searched too.",
        )),
        ("Playlists", (
            "Paste the link of a playlist to get all its songs.",
            "The songs go to the folders of their own artists.",
            "A playlist file keeps their order for your music player.",
            "Paste the link again later to get only the new songs.",
        )),
        ("Music you already have", (
            "Tools > Add my own music brings in MP3s from another folder.",
            "It uses their own tags first, and looks up the rest by file name.",
            "You see the list and can correct it before anything is moved or copied.",
            "Songs it is not sure about are not ticked.",
        )),
        ("Look", (
            "Parallax: the themes with a picture move smoothly with your mouse.",
            "The highlight in the menu slides to the page you open.",
            "Both can be turned off on the Themes page.",
            "Full screen with F11 or Alt+Enter. Esc goes back.",
            "My picture fills the window now. Show the whole picture is still there on the Themes page.",
        )),
        ("New versions of the app", (
            "The pop-up for a new version shows its change log, so you can see what is new first.",
            "Install and restart: the app closes, installs the new version and opens again.",
            "Install later: asks again the next time you open the app.",
            "Skip this version: asks again only when there is a newer one.",
            "If you missed a few versions, you see what changed in all of them.",
        )),
        ("Welcome and change log", (
            "People who are new to the app get a welcome with a guide, and then this change log.",
            "After an update you only see what changed.",
            "The guide is still there: Settings > Guide.",
            "The change log has shorter points, sorted by subject.",
        )),
        ("Uninstalling", (
            "The uninstaller keeps your music, videos, cover art and cookies, like before.",
            "New: tick what you also want to delete. Nothing is ticked at first.",
            "It shows how many files it found, and asks once more before anything goes.",
            "Files go to the Recycle Bin, so you can get them back.",
            "Files the app didn't make always stay, also music you brought in yourself.",
        )),
        ("Lighter and cleaner", (
            "The setup is smaller, because parts the app didn't need are gone.",
            "The program that starts the app is built from its source code, which gave fewer false "
            "virus warnings in our tests.",
        )),
        ("Settings are kept safer", (
            "There is a spare copy, for when the settings file gets damaged.",
            "Choosing another music folder because the old one can't be used no longer resets the "
            "other settings, such as cover art.",
        )),
    )),
    ("Beta version 0.13.0", (
        "The setup only asks for a folder when the app is new on a PC, with the default folder already "
        "selected. An update keeps the folder you have.",
    )),
    ("Beta version 0.12.4", (
        "This window opens after the first installation too, with a welcome and a guide to the app.",
        "Cover art is off for new users, to save space. If you already had the app, nothing changes.",
        "A new version of the app is only installed when you say yes. You can also wait or skip it.",
        "When yt-dlp, FFmpeg or Deno can't be downloaded, the app tries again by itself until it works. "
        "FFmpeg can come from a second place.",
        "FFmpeg and Deno are updated every week instead of every month. New versions of the three "
        "are tested before they replace the old ones.",
    )),
    ("Beta version 0.12.3", (
        "The app has a new icon.",
    )),
    ("Beta version 0.12.2", (
        "The setup asks where your files should go: the default folder, or one you choose.",
    )),
    ("Beta version 0.12.1", (
        "The app has a new name. Your settings, themes and music stay as they are.",
        "Settings > About shows the licenses and where the source code is.",
    )),
    ("Beta version 0.12.0", (
        "The app updates itself. It never interrupts a download, and it can be turned off in Settings.",
    )),
    ("Beta version 0.11.0", (
        "Genres come from Apple again, without Deezer. No account is needed.",
        "When Apple lacks an album, it gets the genre of the artist's other music.",
        "Add genres can look up songs again that already have a genre, and shows the old one too.",
    )),
    ("Beta version 0.10.3", (
        "Genres come from Deezer too. The order is Apple, Deezer, and then MusicBrainz for the rest.",
        "Add genres no longer waits long for MusicBrainz when it is busy.",
    )),
    ("Beta version 0.10.2", (
        "Add genres no longer skips songs when MusicBrainz is busy. It asks again until it gets an answer.",
        "One open connection and fewer questions to MusicBrainz, for cover art and genres.",
    )),
    ("Beta version 0.10.1", (
        "The change log goes back to 0.2.0 and calls the older versions Alpha version.",
    )),
    ("Beta version 0.10.0", (
        "The app is in beta now. Version 1.0.0 will be the full release.",
        "The progress bar shows the search for cover art too, with the site it is looking at, "
        "and then the genre.",
    )),
    ("Alpha version 0.9.0", (
        "New songs get a genre.",
        "For the songs you already have: Tools > Add genres. You see the list before anything changes.",
        "Genre can be changed on the Edit tags page.",
        "This list of changes, and a Tutorial page with the steps for the cookies file.",
        "The app makes all its folders by itself: Downloads, Art Covers, Videos and Cookies.",
    )),
    ("Alpha version 0.8.3", ("My picture can be Dark, Light, or match the picture.",)),
    ("Alpha version 0.8.2", ("My picture is sharp, shows whole, and scales with the window.",)),
    ("Alpha version 0.8.1", ("Fix video sound shows clearly different songs and almost equal ones apart.",)),
    ("Alpha version 0.8.0", (
        "Songs come with the album's own sound instead of the sound of the music video.",
        "Tools > Fix video sound does the same for songs you already have.",
    )),
    ("Alpha version 0.7.0", ("Clear and Retry buttons on the Download page, with the reason why a song failed.",)),
    ("Alpha version 0.6.0", ("More colors, anime scenes, My color and My picture.",)),
    ("Alpha version 0.5.0", (
        "Themes page: System, Dark, Light and pink gradient themes, and the Liquid glass look.",
    )),
    ("Alpha version 0.4.0", (
        "Every link has its own box on the Download page.",
        "Save as is next to Show details.",
        "Frame rate and encoding for videos on the Quality page.",
    )),
    ("Alpha version 0.3.0", (
        "Quality page: the MP3 bitrate, cover art on or off, and the video resolution.",
        "Links can be saved as Video (MP4), in a folder of their own.",
        "Pick songs: choose certain songs or albums instead of everything from an artist.",
    )),
    ("Alpha version 0.2.0", (
        "Choose location in Settings, for music, art covers and cookies.",
        "The version is shown in the bottom right.",
    )),
)


def release_text(lines):
    """The points of a version in the way GitHub writes lists."""
    for line in lines:
        if isinstance(line, str):
            yield f"- {line}"
        else:
            yield f"\n### {line[0]}"
            yield from release_text(line[1])


if __name__ == "__main__":
    print("\n".join(release_text(CHANGES[0][1])).strip())
