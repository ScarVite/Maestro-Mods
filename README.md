# Maestro Mods: custom songs for Maestro

## Disclaimer
This is an unofficial fan-made mod and is not affiliated with or endorsed by the game's developers or publisher. All rights and assets belong to their respective owners.

If you are a rights holder and would like this repository removed, please reach out to me at `scarvite [at] gmail [dot] com` or open an issue, and I will gladly take it down promptly.

## AI Disclaimer
Heads up, this is done Mostly AI generated, i've been wanting to see and try the capabilities of Having an AI Orchestrate and Iterate over a full Project and trying to get stuff going.
I've handled ingame testing and Installation, but the Code has been fully AI Generated.

## What this attempts to do

Maestro only ships with its own set of songs right now. This project tries to let you add **any song you own** and have it feel like it belongs in the game.

Drop a `.flac` / `.mp3` onto `build.bat`, start Maestro, and the song shows up in the track list with its title, composer and cover art. The idea is that it's playable on all four difficulties, in VR and flat-screen, with a chart generated from the music itself instead of being hand-made.

To get there it:
- **Finds the beat and bars** with a neural beat tracker, so gestures land on the music.
- **Generates the conducting**: patterns, accents, crescendos, holds and cut-offs, tuned against the game's own charts.
- **Listens for instruments** (strings, brass, choir, drums, ...), so cues point at sections that are actually playing, the choir sings where the song has one, and the orchestra on stage rests and plays with the music.
- **Picks a fitting orchestra** from the base game to clone (e.g. a choir orchestra for choir songs).
- **Comes with a small editor** (`editor.bat`) to listen through a song, fix detected sections or the beat, and manage which songs are installed.

Everything is built from your own game install and your own audio files; this repository contains no game files and no music.

It's not on par with the developers' handmade charts, especially on Easy and Medium, but it's getting closer.

The Animations might not fully sync up either, due to us simply "using" animation timings from a similar official BPM song.

## Readme

Turn any music file into a playable track in the VR conducting game **Maestro**: all four difficulties, VR and
flat-screen, a full orchestra on stage, and gestures that follow the music.

**Drop a `.flac` / `.mp3` onto `build.bat` → start the game → the song is in the track list.**

- Gestures follow the song's beat and meter with real conducting patterns, using a neural beat tracker (89 % of
  beats on the game's own beat grid for its songs, 77 % before). Accents land on the big hits, crescendos on real swells.
- **You point at what you hear**: an instrument-recognition model (optional, `setup.bat`) detects choir, drums,
  timpani, cymbals, piano, harp, bass, strings, brass, woodwinds, saxophone and mallets. Cues point at the
  section that comes in, the choir sings where the song has one, and the orchestra is picked to match.
- **Editor** (`editor.bat`): listen to a song, see beats / instruments / cues on a timeline and fix anything by
  dragging.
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
3. Optional but recommended: double-click **`setup.bat`** once. It installs the instrument recognition (PyTorch +
   Hugging Face transformers + the AST AudioSet model, ~650 MB) into `.venv/` inside this folder; nothing else on the
   PC changes. It also installs the neural beat tracker *beat_this* (~80 MB), which puts gestures on the beat far more
   reliably. Without it, builds still work: the kit's own beat tracker, cues guessed from frequency bands.
   **With an NVIDIA graphics card** it installs PyTorch with CUDA instead (~2.5 GB download) and detection runs on the
   GPU: seconds per song instead of several minutes. It ends with `running on CUDA` (or `CPU`). Running it again
   switches an existing CPU install to the GPU. AMD cards use the CPU.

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

## Instrument detection and the editor

With `setup.bat` done, the first build of a song listens to it in 10-second windows (several minutes per song on a
CPU, seconds on an NVIDIA GPU, cached afterwards) and prints what it heard, e.g. `heard: strings 95%, brass 60%,
choir 30% -> template Verdi_DiesIrae; choir at 0:04-1:39, 3:26-4:07`.

Which sections play when is learned from the game itself: every musician in every base song has a hand-made
animation saying when it plays, and a small model on top of the AudioSet recogniser was trained on those
(`tools/train_sections.py`). On songs it has never seen it gets strings, bass, brass, woodwinds, cymbals and choir
right far more often than the plain recogniser did (ROC AUC 0.85 vs 0.68; details in TECHNICAL.md). From that:

- **Cues** point at an instrument family at a bar start (drums → snare/bass drum/percussion, timpani, choir, piano,
  brass → trumpets/horns, strings, woodwinds, …), using the sections the chosen orchestra has. *Which* family is
  chosen was learned from the base game's own 1838 cues (`tools/train_cues.py`): on songs it has never seen it picks
  the designers' family 44 % of the time (always the loudest: 40 %; the old hand-made rule: 32 %). In whole charts,
  cues on the same family as the official ones went from 31 % to 34 % (and 25 % to 29 % of the official cues matched).
- **Choir** sections are found automatically: the choir on stage sings there and you're cued when it comes in.
- **Musicians play when their section plays** and rest when it doesn't (strings, bass, brass, woodwinds, timpani,
  drums, cymbals, choir, sax, mallets), instead of copying the template song's motions.
- **The orchestra** (the *template*) is picked to cover what's heard: choir → Verdi/Prokofiev, choir + piano → Orff,
  drum kit + piano + sax → big band, harp → Danse Macabre/Swan Lake, otherwise Dvořák.

**What the template is:** a custom song can't bring its own stage, musicians or animations (those need Unreal
Engine), so each song is built as a copy of one base-game song: its orchestra on stage, the musicians and their
playing motions (re-timed to your song), the names of the sections you can cue, camera and sound setup. Music, chart,
texts and cover are replaced with yours. It is picked automatically. Set `"template"` in the song's json or in the
editor only to change the choice.

**`editor.bat`** opens the song editor in your browser (it runs locally, nothing goes online):

- **Library**: all songs in `songs/`. **+ Add songs** (or drop audio files on the list) copies them into `songs/`;
  the checkbox switches a song **on/off** (off = stays in `songs/`, left out of the game at the next build; with
  every song off, the build removes the mod). Title, composer, year, description and composer text are editable
  per song.
- Play the song and watch the timeline: beats (bar starts brighter), loudness, one lane per instrument family with
  the detected strength, dashed = detected sections, ▼ = cues of the chosen difficulty.
- **Drag** on a lane to mark where an instrument plays: its start becomes a "point here" cue on every difficulty.
  **Click** a marked section to remove it, **right-click** a lane to go back to what was detected.
- **B** = "a bar starts here" (at the playhead), **T** = tap the tempo, Space = play/pause; plus orchestra,
  beats per bar, texts.
- **Save & build** writes your changes into the song's json and runs the normal build; the timeline then shows the
  new result.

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
  "sections": {"drums": "0:30-1:10", "piano": [[95, 130]]},
  "cover": "my cover.png",
  "composer_image": "soken.jpg"
}
```

| Field | Meaning |
|---|---|
| `title`, `composer`, `composer_description`, `description`, `year` | Text in the game's book. Defaults come from the file's tags. |
| `id` | Internal name (default: made from the title). Letters/digits/`_`, must start with a letter and must not end in `_<number>`. |
| `audio` | In a `song.json`: the audio file, if the folder holds more than one. |
| `template` | Base-game song whose orchestra and musician motions are used. Default: picked from the instrument detection (see above); without it `Dvorak_FromTheNewWorld`, or `Prokofiev_BattleIce` with `choir`. Run `python maestro_mods.py templates` for the list. Vivaldi *Winter* is strings and harpsichord. |
| `choir` | Where a choir sings, e.g. `"1:03-1:22, 3:10-3:40"` (or `[[63, 82], [190, 220]]` in seconds). Replaces the detection: the choir on stage sings only there, and every difficulty cues you to point at it when it comes in. `""` = no choir. Without it (and without the model) the choir stays silent. |
| `enabled` | `false` = keep the song in `songs/` but leave it out of the game (the editor's checkbox). |
| `sections` | Where other instruments play, same format, per family: `choir timpani drums cymbals piano harp bass strings brass woodwinds saxophone mallets`. Replaces the detection for that family; each section start becomes a cue on every difficulty. Easiest to set with the editor. |
| `bpm_hint` | Tempo you want to conduct, if the detected one is half or double what you expect (the gesture density per difficulty adapts either way). Uses the kit's own beat tracker instead of the neural one. |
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

## Telling me how a song played (`record.bat`)

The game writes no log, but its save game keeps, per song and difficulty, score, accuracy, stars, play count and how
many of the chart's points the game actually evaluated. **Double-click `record.bat` before playing**, play, then
press Enter in its window and type a few notes on what felt off. It writes `sessions/<date>/report.md` (plus the
save before/after as JSON): what you played, the results, and for custom songs whether points went unscored or you
played an older build than the one installed. The folder holds no audio or game files, so it can be committed and
shared. `python tools/record.py --check` tests the scoring formula against base-game songs.

## How the gameplay is generated

| | Easy | Medium | Hard | Expert |
|---|---|---|---|---|
| Gestures per minute (base game median) | ~36 | ~58 | ~85 | ~125 |
| Pattern | one gesture per bar or half bar, Down/Up | half bars, full pattern in intense passages | full pattern, sparser in calm passages | full pattern; quick Down/Up on half beats only where the music moves in half beats |
| Two-hand gestures | 36 % | 30 % | 18 % | 14 % |
| Soft gestures (quiet passages) | – | – | – | 10 % |
| Dynamics | crescendos | + decrescendos | + sustains, quiet "contain" passages | more of everything |
| Section cues per minute | 10 | 13 | 20 | 24 |

- **Points** as in the game's scoring settings: 40 per gesture, 60 per cue, per beat of a dynamic 30 (crescendo,
  decrescendo), 20 (sustain, contain) or 60 (cut-off). Gestures must hit within ±0.2 s, cues within ±0.5 s.
- **Start**: every difficulty opens with a **two-hand Down** on the first audible beat, after an 8-beat count-in.
- **Pattern**: the classical conducting figures, Down–Left–Right–Up in 4/4 and Down–Right–Up in 3/4. The beat follows
  the song's tempo as it changes (sections, speeding up), and bar start and meter are detected from the audio.
  Density adapts to the tempo, so a difficulty feels the same at 70 and at 160 BPM.
- **Accents** go on the strongest hits, preferring the "1" of the bar. Two hands go on the loudest.
- **Crescendo / decrescendo** go where the music really gets ≥ 6 dB louder or softer within a few beats.
  **Sustain** goes on held chords, **Contain** on the quietest passages, and the final **cut-off** on the beat where
  the sound stops (not on the reverb tail), with the last two beats held. The applause follows at least 1 s later:
  the concert ends there, and a cut-off too close to it is never scored.
- **One hand at a time**: the off hand does dynamics and cues, so like in the base game there is never a two-hand
  gesture or a cue during a crescendo/sustain/contain, and never a cue on the same beat as a two-hand gesture.
- **Cues** point at the instrument family the model hears coming in (see above); without the model, at the section
  whose register enters (low → cellos, basses, timpani; high → flutes, violins, cymbals); loud entrances of
  everything → *Tutti*. Only sections that exist in the template's orchestra are used. Your marked sections and
  the choir's entrances are cued on every difficulty, and the base game's hand rules make way for them.
- **Anchor**: the spot where gestures appear turns towards the section being cued (left/centre/right of the stage,
  using the angles the template uses for that section), at most every 8 seconds.
- **Flat-screen** mode gets the same chart plus camera changes every few bars.

Details and the statistics behind these numbers are in [TECHNICAL.md](TECHNICAL.md).

## Limitations

- Instrument recognition hears families (strings, brass, choir, drums, …), not single instruments: whether a brass cue
  goes to the trumpets or the horns is a guess. Fix anything in the editor.
- The first build of a song with the model takes a few minutes on a CPU (cached afterwards).
- Songs with very free tempo (rubato) are tracked less precisely; `beats_file` gives full control.
- Songs without any image keep the template's cover. Musicians use the template's motions, re-timed to your song.
- Custom songs don't post to Steam leaderboards and don't award achievements (on purpose).
- Builds are not byte-identical between runs: ffmpeg gives each Ogg stream a random serial number.

## Command line

```
python maestro_mods.py build [audio files...]   add files to songs/, build all, install
python maestro_mods.py build --out dist         write the pak to dist/ instead of the game folder
python maestro_mods.py templates                list templates
python maestro_mods.py ui                       the song editor
  --game "D:\SteamLibrary\steamapps\common\Maestro"   if auto-detection fails
```

## Repository layout

```
build.bat           double-click / drop files here
editor.bat          song editor in the browser
record.bat          play-session report from the save game (sessions/)
setup.bat           one-time install of the instrument recognition into .venv/
maestro_mods.py     command line: song discovery, build, verify, install, editor
kit/chart.py        gameplay generator (patterns, accents, dynamics, cues, camera)
kit/song.py         song builder: settings, sections, timeline, and the build of one song (cached)
kit/template.py     the base-game song a custom song is cloned from: reading it, picking it
kit/assets.py       edits to the cloned game packages: audio, loudness, animation curves, chart, texts, track list
kit/detect.py       instrument recognition (AST AudioSet model), choir sections, entrances
kit/cue_model.py    which family a cue points at, learned from the base game (weights: cue_model.json)
kit/section_model.json   which sections play when, learned from the base game's musicians (used by detect.py)
kit/save.py         reads the game's save (scores, accuracy, stars, play counts)
kit/ui.py, ui.html  the song editor (local web page)
kit/audio.py        ffmpeg encoding, tags, loudness, images; beat tracking and band analysis
kit/texture.py      uncompressed UI textures (covers, portraits)
kit/uasset.py       UE 4.27 cooked package reader/writer (tagged properties)
kit/pak.py          pak v11 reader/writer
kit/verify.py       post-build checks
tools/evaluate.py   scores the generator against the base game's own charts (see TECHNICAL.md)
tools/compare_beats.py   beat trackers against the official beat grids
tools/detect_base.py, train_sections.py, train_cues.py   detection on all base songs, section and cue model training
tools/record.py     play-session recorder (record.bat)
sessions/           play-session reports
songs/              your audio (+ optional json); audio is git-ignored
build/              per-song cache and check files (git-ignored)
TECHNICAL.md        game internals, file formats, algorithms, test results
```

## Legal

This repository contains only original code. Audio, game files and built paks are excluded by `.gitignore`.
Don't share paks or audio you don't have the rights to. Maestro belongs to its developers. This is an unofficial fan project.
