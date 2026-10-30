# TODO / nice to have

Roughly in priority order. See [TECHNICAL.md](TECHNICAL.md) for how things work today.

## 1. Test in the game (first!)

Nothing has been played yet. Checklist for the first session:

- [ ] Pak loads from `Paks/~mods/` (else: move it to `Paks/`)
- [ ] Song appears in the track list (it's appended at the end), unlocked
- [ ] Book page: title, composer, composer text, year, description, cover (template's), composer portrait ("?" silhouette)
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

## 2. Custom cover art and composer portraits

Feasible without texture compression: the game's "unknown composer" portrait
(`TRACK_LORE/COMPOSER/T_Unknown_Wellerman`) is an **uncompressed** `PF_B8G8R8A8` `Texture2D` (256×307, one mip,
stored inline, `NeverStream`).

- [ ] Clone that package per song, replace the pixels, update `SizeX/SizeY`, `ImportedSize` and the bulk data header.
      Album covers in the game are 1024² DXT5; 512² BGRA (1 MB) should be plenty.
- [ ] Cover source, in order: `cover.jpg/png` next to the audio → the audio file's embedded album art (FLAC/MP3 usually
      have one; ffmpeg can extract and scale it to raw BGRA) → template cover.
- [ ] Optional `composer_image` the same way.
- [ ] Point `DA_Track.ScoreImage`, `DA_Track.CardImage` and `Map.Icon` at the new textures.

## 3. Song manager UI

A small local UI so nobody has to touch json or the command line. Preferably a stdlib `http.server` serving one
HTML page (no installs, works in any browser), started by `manager.bat`.

- [ ] Song list: title, composer, duration, BPM, meter, template, build status, enabled/disabled
- [ ] Add songs by drag & drop / file picker (copies into `songs/`)
- [ ] Edit metadata (title, composer, texts, year) → writes the sidecar json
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
