# Maestro Mods: custom songs for Maestro

Turn any music file into a playable track in the VR conducting game **Maestro**: all four difficulties, VR and
flat-screen, a full orchestra on stage, and gestures that follow the music.

**Drop a `.flac` / `.mp3` onto `build.bat` → start the game → the song is in the track list.**

- Gestures follow the song's beat and meter with real conducting patterns. Accents land on the big hits,
  crescendos on real swells, and section cues on instrument entrances.
- Density per difficulty is matched to the base game's own charts.
- Musicians play in time with your song. Volume is matched to the base game's music.
- The song's album art becomes its cover in the game's book.
- Pure Python standard library (3.9+) plus **ffmpeg**. No Unreal Engine or modding tools needed.
- The repo contains no game files and no music: everything is built from *your* game install and *your* audio files.

> **Status:** tested in-game: songs load and show with title, composer and cover, and music plays. Gameplay was
> reworked after the first play test (timing, start, ending, hand conflicts, choir), see [TECHNICAL.md](TECHNICAL.md#7-code-review-findings-fixed).

## Setup (once)

1. Install [Python](https://www.python.org/downloads/) (tick "Add python.exe to PATH") and ffmpeg
   (`winget install Gyan.FFmpeg` or `scoop install ffmpeg`).
2. Clone or copy this folder anywhere.

## Adding songs

Either:

- **Drag audio files onto `build.bat`.** They're copied into `songs/`, built and installed, or
- put audio files into `songs/` and **double-click `build.bat`**.

`build.bat` finds Maestro through Steam (any library folder) and installs one file:
`...\Maestro\WindowsNoEditor\Maestro\Content\Paks\~mods\MaestroCustomSongs_P.pak`.
Every song in `songs/` goes into that pak. Songs that didn't change are reused from the cache, so rebuilding takes seconds.
The first build of a song takes about a minute. Close the game before building.

Title, composer, year and album come from the file's tags (falling back to the file name), and the cover from the
album art embedded in the file.
To remove a song, delete it from `songs/` and build again. To uninstall everything, delete `MaestroCustomSongs_P.pak`.
**Rebuild after game updates**: the pak contains a copy of the game's track list.

> If songs don't show up, move the pak one folder up, directly into `...\Content\Paks\`.

## Cover and composer portrait

| | Used, in this order |
|---|---|
| **Cover** | `cover` in the json → an image named like the audio (`songs/My Song.jpg`) → in a song folder: `cover.jpg` / `folder.jpg` → album art embedded in the audio file → the template's cover |
| **Composer portrait** | `composer_image` in the json → `songs/My Song.composer.jpg` → in a song folder: `composer.jpg` → the game's "unknown composer" silhouette |

`.jpg`, `.jpeg`, `.png` and `.webp` work. Images are scaled and center-cropped to the game's sizes: square 512×512 covers,
256×307 portraits. `build/<id>/cover.png` and `composer.png` show exactly what went into the game.

## Fine-tuning a song (optional)

Put a json file next to the audio with the same name (`songs/My Song.json` for `songs/My Song.flac`), or use a folder
`songs/<name>/` with the audio and a `song.json`. Every field is optional:

```json
{
  "title": "From the Heavens (Orchestral Version)",
  "composer": "Masayoshi Soken",
  "composer_description": "Japanese composer and sound director of Final Fantasy XIV.",
  "description": "Orchestral arrangement from Growing Light: Final Fantasy XIV Original Soundtrack.",
  "year": "2024",
  "template": "Dvorak_FromTheNewWorld",
  "bpm_hint": 76,
  "meter": 4,
  "downbeat": 6.3,
  "preview_start": 60,
  "choir": "1:03-1:22, 3:10-3:40",
  "cover": "my cover.png",
  "composer_image": "soken.jpg"
}
```

| Field | Meaning |
|---|---|
| `title`, `composer`, `composer_description`, `description`, `year` | Text in the game's book. Defaults come from the file's tags. |
| `id` | Internal name (default: made from the title). Letters/digits/`_`, must start with a letter and must not end in `_<number>`. |
| `audio` | In a `song.json`: the audio file, if the folder holds more than one. |
| `template` | Base-game song whose orchestra and musician motions are used (default `Dvorak_FromTheNewWorld`, full symphony orchestra; with `choir`: `Prokofiev_BattleIce`, orchestra + choir). Run `python maestro_mods.py templates` for the list. Vivaldi *Winter* is strings and harpsichord. |
| `choir` | Where a choir sings, e.g. `"1:03-1:22, 3:10-3:40"` (or `[[63, 82], [190, 220]]` in seconds). The choir on stage sings only there, and every difficulty cues you to point at it when it comes in. Without it the choir stays silent. |
| `bpm_hint` | Tempo you want to conduct, if the detected one is half or double what you expect (the gesture density per difficulty adapts either way). |
| `meter` | `3` for waltz-like music, `4` otherwise. Detected automatically. |
| `downbeat` | Time in seconds of any "1" of a bar, if the detected bar start is off. |
| `beats_file` | Text file with your own beat times in seconds (one per line). Replaces beat detection completely. |
| `preview_start` | Seconds into the song for the 12 s preview in the menu (default: one third in). |
| `cover`, `composer_image` | Image files (relative to the json) for the cover and the composer portrait, see above. |

### Checking the beats

Each build writes `build/<id>/`:

| File | |
|---|---|
| `beat_check.ogg` | Your music with a click on every beat, and a **higher click on each bar's first beat**. If clicks drift, set `bpm_hint`. If the high click isn't on the "1", set `downbeat`. |
| `beats_detected.txt` | Detected beat times. Copy it next to the audio, edit it and point `beats_file` at it for full control. |
| `main.ogg`, `fail.ogg`, `preview.ogg` | The audio exactly as it goes into the game. |
| `cover.png`, `composer.png` | The images as they go into the game (only when the song has them). |

The build log shows what each difficulty got, e.g.:

```
[FromTheHeavensOrchestralVersion] 144 BPM, 4/4, final chord at 270.4 s, cut-off at 271.9 s
    Easy    37 gestures/min (50 two-hand, 20 accents, 0 soft), 45 cues, 11 Crescendo, 1 Sustain, 1 Cut
    Expert  117 gestures/min (59 two-hand, 109 accents, 36 soft), 75 cues, 12 Sustain, 5 Decrescendo, 12 Crescendo, 5 Contain, 1 Cut
```

## How the gameplay is generated

| | Easy | Medium | Hard | Expert |
|---|---|---|---|---|
| Gestures per minute (base game median) | ~36 | ~58 | ~85 | ~125 |
| Pattern | one gesture per bar or half bar, Down/Up | half bars, full pattern in intense passages | full pattern, sparser in calm passages | full pattern; quick Down/Up on half beats only where the music moves in half beats |
| Two-hand gestures | 36 % | 30 % | 18 % | 14 % |
| Soft gestures (quiet passages) | – | – | – | 10 % |
| Dynamics | crescendos | + decrescendos | + sustains, quiet "contain" passages | more of everything |
| Section cues per minute | 10 | 13 | 20 | 24 |

- **Start**: every difficulty opens with a **two-hand Down** on the first audible beat, after an 8-beat count-in.
- **Pattern**: the classical conducting figures, Down–Left–Right–Up in 4/4 and Down–Right–Up in 3/4. The beat follows
  the song's tempo as it changes (sections, speeding up), and bar start and meter are detected from the audio.
  Density adapts to the tempo, so a difficulty feels the same at 70 and at 160 BPM.
- **Accents** go on the strongest hits, preferring the "1" of the bar. Two hands go on the loudest.
- **Crescendo / decrescendo** go where the music really gets ≥ 6 dB louder or softer within a few beats.
  **Sustain** goes on held chords, **Contain** on the quietest passages, and the final **cut-off** on the beat where
  the sound stops (not on the reverb tail), with the last two beats held.
- **One hand at a time**: the off hand does dynamics and cues, so like in the base game there is never a two-hand
  gesture or a cue during a crescendo/sustain/contain, and never a cue on the same beat as a two-hand gesture.
- **Cues** point at the section whose register enters or stands out: low → cellos, basses, timpani, bassoons;
  high → flutes, violins, cymbals; loud entrances across the board → *Tutti*.
  Only sections that exist in the template's orchestra are used. Choirs are only cued where `choir` says they sing.
- **Anchor**: the spot where gestures appear turns towards the section being cued (left/centre/right of the stage,
  using the angles the template uses for that section), at most every 8 seconds.
- **Flat-screen** mode gets the same chart plus camera changes every few bars.

Details and the statistics behind these numbers are in [TECHNICAL.md](TECHNICAL.md).

## Limitations

- Cues are chosen by frequency range, not by recognising instruments, so a cue may point at the horns when the cellos play.
- Choirs aren't detected automatically: mark them with `choir`.
- Songs with very free tempo (rubato) are tracked less precisely; `beats_file` gives full control.
- Songs without any image keep the template's cover. Musicians use the template's motions, re-timed to your song.
- Custom songs don't post to Steam leaderboards and don't award achievements (on purpose).
- Builds are not byte-identical between runs: ffmpeg gives each Ogg stream a random serial number.

## Command line

```
python maestro_mods.py build [audio files...]   add files to songs/, build all, install
python maestro_mods.py build --out dist         write the pak to dist/ instead of the game folder
python maestro_mods.py templates                list templates
  --game "D:\SteamLibrary\steamapps\common\Maestro"   if auto-detection fails
```

## Repository layout

```
build.bat           double-click / drop files here
maestro_mods.py     command line: song discovery, build, verify, install
kit/chart.py        gameplay generator (patterns, accents, dynamics, cues, camera)
kit/song.py         song builder: clone template, audio, charts, animation warp, texts, cache
kit/audio.py        ffmpeg encoding, tags, loudness, images; beat tracking and band analysis
kit/texture.py      uncompressed UI textures (covers, portraits)
kit/uasset.py       UE 4.27 cooked package reader/writer (tagged properties)
kit/pak.py          pak v11 reader/writer
kit/verify.py       post-build checks
tools/evaluate.py   scores the generator against the base game's own charts (see TECHNICAL.md)
songs/              your audio (+ optional json); audio is git-ignored
build/              per-song cache and check files (git-ignored)
TECHNICAL.md        game internals, file formats, algorithms, test results
```

## Legal

This repository contains only original code. Audio, game files and built paks are excluded by `.gitignore`.
Don't share paks or audio you don't have the rights to. Maestro belongs to its developers. This is an unofficial fan project.
