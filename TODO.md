# TODO / nice to have

Roughly in priority order. See [TECHNICAL.md](TECHNICAL.md) for how things work today.

## 1. Test in the game (first!)

Nothing has been played yet. Checklist for the first session:

- [ ] Pak loads from `Paks/~mods/` (else: move it to `Paks/`)
- [ ] Song appears in the track list (it's appended at the end), unlocked
- [ ] Book page: title, composer, composer text, year, description, cover (album art), composer portrait ("?" silhouette)
- [ ] Menu preview plays the right excerpt
- [ ] All four difficulties start, in VR and flat-screen
- [ ] Count-in feels right, music starts on the first beat after it
- [ ] Gestures are readable and comfortable per difficulty; accents / two-hand / soft gestures make sense
- [ ] Cues point at sensible sections; crescendos/sustains feel musical; final cut-off lands on the last chord
- [ ] Musicians move in time with the music
- [ ] Failing (playing badly) switches to the fail-mode audio
- [ ] End of song: applause, results screen, score saved, no crash from the `None` leaderboard/achievement tag
- [ ] `HashSignature` doesn't block anything
- [ ] Several custom songs at once, plus a rebuild with one removed

## 2. Covers and portraits

Done: cover from an image file or the audio's embedded album art, optional composer portrait (see README).

- [ ] Check in-game: the book page, the track list icon, the results screen
- [ ] Cover / portrait picker in the song manager UI (drop an image, crop preview)
- [ ] If uncompressed 512×512 covers look soft or cost too much memory: add BC1/DXT1 encoding for 1024×1024 like the base game

## 3. Song manager UI

A small local UI so nobody has to touch json or the command line. Preferably a stdlib `http.server` serving one
HTML page (no installs, works in any browser), started by `manager.bat`.

- [ ] Song list: title, composer, duration, BPM, meter, template, build status, enabled/disabled
- [ ] Add songs by drag & drop / file picker (copies into `songs/`)
- [ ] Edit metadata (title, composer, texts, year) → writes the sidecar json
- [ ] Show the cover / portrait, pick or drop a new image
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
- [ ] Tempo changes / rubato: piecewise tempo prior, or a semi-automatic tap-along mode
- [ ] Phrase detection (repetition / novelty) to place cues, camera changes and dynamics on phrase boundaries
- [ ] Instrument-aware cues (spectral templates for brass / strings / woodwinds / percussion / choir) instead of register only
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
