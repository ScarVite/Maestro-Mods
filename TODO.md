# TODO / nice to have

Roughly in priority order. See [TECHNICAL.md](TECHNICAL.md) for how things work today.

## 1. In-game checks

First play test (gaming PC): pak loads, title/composer/cover show, music plays. Reworked since then, to check again:

- [x] Pak loads from `Paks/~mods/`
- [x] Song appears in the track list with title, composer and cover
- [x] Music plays
- [ ] Start: two-hand Down on the first beat, music starts with it
- [ ] Timing: gestures on the beat (tempo curve), Expert half-beat gestures only in busy passages
- [ ] No impossible combinations (two hands / pointing / holding a dynamic at once)
- [ ] Gesture spot moves to the sides with the cued section
- [ ] Ending: cut-off when the sound stops, no gestures after the music
- [ ] Choir: sings and gets cued only in the `choir` sections (choir template)
- [ ] Failing (playing badly) switches to the fail-mode audio
- [ ] End of song: applause, results screen, score saved, no problem from the `None` leaderboard/achievement tag
- [ ] Several custom songs at once, plus a rebuild with one removed

## 2. Covers and portraits

Done: cover from an image file or the audio's embedded album art, optional composer portrait (see README).

- [ ] Check in-game: the book page, the track list icon, the results screen
- [ ] Cover / portrait picker in the song manager UI (drop an image, crop preview)
- [ ] If uncompressed 512×512 covers look soft or cost too much memory: add BC1/DXT1 encoding for 1024×1024 like the base game

## 2b. Track button stamp (like the DLCs)

DLC songs (e.g. "La Crème de la Crème") have two extra `TrackAsset` fields, `TrackButtonImage` and
`TrackButtonImageFading`. They point at a 256×256 stamp with transparency (DXT5, 9 mips) shown on the song's button
in the track book. Same technique as the covers:

- [ ] Add both soft refs to custom songs' `TrackAsset`, pointing at uncompressed BGRA textures with alpha
- [ ] Source: `<song>.stamp.png` / `stamp` in the json, or a round stamp cut from the cover; the "fading" variant at lower opacity

Stages (venues) are player-chosen cosmetics (`DA_Venues`: Basic, Jazz Street, Versailles, …, plus DLC venues), not tied
to songs, so custom songs already play on whichever stage is selected. New stages would need cooked 3D levels
(Unreal Editor): out of scope.

## 3. Song manager UI

A small local UI so nobody has to touch json or the command line. Preferably a stdlib `http.server` serving one
HTML page (no installs, works in any browser), started by `manager.bat`.

- [ ] Song list: title, composer, duration, BPM, meter, template, build status, enabled/disabled
- [ ] Add songs by drag & drop / file picker (copies into `songs/`)
- [ ] Edit metadata (title, composer, texts, year) → writes the sidecar json
- [ ] Show the cover / portrait, pick or drop a new image
- [ ] Mark choir sections while listening (writes `choir`)
- [ ] Pick the template from a dropdown (with orchestra description), preview start slider
- [ ] Beat check: play `beat_check.ogg` in the page, see the beat grid over the waveform
- [ ] Fix tempo / bar start interactively: tap tempo, click "this is beat 1" (sets `bpm_hint` / `downbeat`)
- [ ] Enable/disable songs without deleting them
- [ ] "Build & install" button with live log and the per-difficulty summary
- [ ] Show where the pak was installed; "uninstall all" button

## 4. Chart quality

- [ ] Chart viewer: gestures, cues and dynamics per difficulty on a timeline over the waveform
- [ ] Manual edits: export a chart to json, edit, build uses it (`chart_<difficulty>.json` override)
- [ ] Per-song density multiplier per difficulty (`"density": {"Expert": 1.2}`)
- [ ] Better downbeat detection (harmonic change, bass notes); handle meter changes within a song
- [ ] Very free tempo (Swan Lake: 30 % beats on grid): tap-along mode in the UI to record beats
- [ ] Tempo changes / rubato: piecewise tempo prior, or a semi-automatic tap-along mode
- [ ] Phrase detection (repetition / novelty) to place cues, camera changes and dynamics on phrase boundaries
- [ ] Instrument-aware cues (spectral templates for brass / strings / woodwinds / percussion) instead of register only
- [ ] Automatic choir detection (vocal classifier) instead of hand-marked `choir` sections
- [ ] Musician `Idle` curves from the music (sections rest when their register is silent), like the choir now
- [ ] `Fermata` dynamics on long held notes (exists in the game, unused by base charts; test how the game handles it)
- [ ] Smarter fail-mode audio (pitch drift + tempo wobble instead of a plain vibrato)

## 5. Fitting in

- [ ] Auto-pick the template: choir detected → Prokofiev / Orff, strings only → Vivaldi, big band / swing → Caravan / Sing Sing Sing, else Dvořák
- [ ] Own section in the book for custom songs (a `ContentPackage` like the DLCs; would need an `AssetRegistry.bin` patch)
- [ ] Localised texts (FText per culture) for title/description
- [ ] Per-song volume trim (`gain_db`) on top of the automatic loudness match

## 6. Convenience & robustness

- [ ] Watch mode: rebuild automatically when files appear in `songs/`
- [ ] Warn when the game was updated since the last build (pak size/date changed) and rebuild everything
- [ ] Share "song packs" without audio: `song.json` + beats/chart files + audio fingerprint, so others rebuild with their own copy
- [ ] Linux / Steam Deck: find the Steam library on Linux, test the pak under Proton
- [ ] Tests in the repo (round-trip and encoder tests that run against the local game install, skipped if missing)
- [ ] Figure out `HashSignature` (`ComputeHashSignature` in the exe) and write a correct one
