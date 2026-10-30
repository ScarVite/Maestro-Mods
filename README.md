# Maestro Mods: custom songs for Maestro

Adds your own music to the VR conducting game **Maestro** as playable tracks: all four difficulties, VR and
flat-screen, with a full orchestra on stage.

Each custom song is built by cloning a base-game song (the *template*: its orchestra, musicians and gesture
patterns) and replacing its audio, its beat map (detected from your audio) and its texts. All custom songs go
into **one** pak file, so they never conflict with each other.

- Pure Python standard library (3.9+), plus **ffmpeg**. No Unreal Engine or modding tools needed.
- Reads the template from *your* game install, so the repo contains no game files and no music.
- Every build is verified before it's written (see [TECHNICAL.md](TECHNICAL.md)).

> **Status:** builds and verifies cleanly but has **not been tested in the running game yet**.
> See [Open questions](TECHNICAL.md#7-open-questions).

## Quick start

1. Install [Python](https://www.python.org/downloads/) and ffmpeg (`winget install Gyan.FFmpeg` or `scoop install ffmpeg`).
2. Put your audio file into the song folder, e.g. `songs/FFXIV_FromTheHeavens/From the Heavens (Orchestral Version).flac`.
   Audio is git-ignored and never committed.
3. Build and install:

   ```
   python maestro_mods.py build
   ```

   This finds Maestro through Steam (any library folder), builds every song in `songs/`, verifies the result and writes
   `...\Maestro\WindowsNoEditor\Maestro\Content\Paks\~mods\MaestroCustomSongs_P.pak`.
4. Start the game. The songs appear in the track list.

**Uninstall:** delete `MaestroCustomSongs_P.pak`. Nothing else in the game is touched.
If a song doesn't show up, move the pak one folder up, directly into `...\Content\Paks\`.
**Rebuild after game updates**: the pak carries a copy of the game's track list.

### Commands

```
python maestro_mods.py build                 # build songs/* and install into the game
python maestro_mods.py build --out dist      # write the pak somewhere else instead
python maestro_mods.py templates             # list base-game songs usable as "template"
  --game "D:\SteamLibrary\steamapps\common\Maestro"   # if auto-detection fails
```

## Adding a song

Create `songs/<AnyName>/` with your audio file (any format ffmpeg reads) and a `song.json`:

```json
{
  "id": "FFXIV_FromTheHeavens",
  "title": "From the Heavens (Orchestral Version)",
  "composer": "Masayoshi Soken",
  "composer_description": "Japanese composer and sound director of Final Fantasy XIV.",
  "description": "Orchestral arrangement from Growing Light: Final Fantasy XIV Original Soundtrack.",
  "year": "2024",
  "audio": "From the Heavens (Orchestral Version).flac",
  "template": "Dvorak_FromTheNewWorld",
  "preview_start": 60
}
```

| Field | Required | Meaning |
|---|---|---|
| `id` | yes | Unique; letters, digits, `_`; starts and ends with a letter. Used for asset paths and save keys. |
| `title`, `composer` | yes | Shown in the game's book. |
| `composer_description`, `description`, `year` | no | Shown in the game's book. |
| `audio` | yes | Audio file, relative to the song folder. |
| `template` | no | Base-game song to clone (default `Dvorak_FromTheNewWorld`, a full symphony orchestra). Pick one whose orchestra suits your music and that is **at least as long** as your song, or the musicians stop animating early. |
| `preview_start` | no | Seconds into the song where the 12 s menu preview starts (default 60). |
| `bpm_hint` | no | Steer the beat detector to the tempo you want to conduct (e.g. `76`, or `152` for double time). |
| `beats_file` | no | Text file with your own beat times in seconds (one per line, original audio time). Replaces detection. |

Templates in the base game (as of the current Steam build): Beethoven 5th (Parts 1/2), Duke Ellington *Caravan*,
Dvořák *New World*, *Whiplash*, Mendelssohn *Hebrides* (1/2), Mussorgsky *Night on Bald Mountain* (1/2),
Mozart *Figaro*, Orff *O Fortuna* / *Plango Vulnera* (choir), *Sing Sing Sing*, Prokofiev *Battle on the Ice*
(choir, biggest orchestra) / *Dance of the Knights*, Saint-Saëns *Danse Macabre*, Stravinsky *Rite of Spring*,
Tchaikovsky *Swan Lake*, Verdi *Dies Irae*, Vivaldi *Winter* (strings + harpsichord), Wagner *Ride of the Valkyries*.
Run `templates` for the exact names.

## Checking the beat map

Each build writes `songs/<id>/build/` (git-ignored):

| File | |
|---|---|
| `beat_check.ogg` | Your music with a click on every beat (high click every 4th). The clicks are where you conduct. |
| `beats_detected.txt` | The detected beat times. |
| `main.ogg`, `fail.ogg`, `preview.ogg` | The encoded audio as it goes into the game. |

If the clicks drift or the tempo feels wrong: try `bpm_hint` first. For full control, copy `beats_detected.txt`
next to `song.json`, edit it, and set `"beats_file": "beats_detected.txt"`.

## Limitations

- Gesture prompts, section cues and crescendo prompts are copied from the template, not derived from your music.
  The tempo you conduct does follow your song.
- Album cover, composer portrait and musician animations are the template's.
- Custom songs don't post to Steam leaderboards and don't award the template's five-star achievement (on purpose).
- Builds are not byte-identical between runs: ffmpeg gives each Ogg stream a random serial number.

## Repository layout

```
maestro_mods.py     command line
kit/uasset.py       UE 4.27 cooked package reader/writer (tagged properties)
kit/pak.py          pak v11 reader/writer
kit/audio.py        ffmpeg encoding, beat tracking, loudness analysis
kit/song.py         song builder (clone template, audio, chart, texts) + track-list override
kit/verify.py       post-build checks
songs/<id>/         one folder per song: song.json (+ your audio, not committed)
TECHNICAL.md        how Maestro stores songs, file formats, algorithms, test results
```

## Legal

This repository contains only original code. Audio, game files and built paks are excluded by `.gitignore`.
Don't share paks or audio you don't have the rights to. Maestro belongs to its developers. This is an unofficial fan project.
