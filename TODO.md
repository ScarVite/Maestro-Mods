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
- [x] End of song: applause, results screen, score saved (seen in the save game)
- [ ] Cut-off scored now: `record.bat` report shows no "points never evaluated" (was 120 short before the applause fix)
- [ ] Several custom songs at once, plus a rebuild with one removed

## 2. Covers and portraits

Done: cover from an image file or the audio's embedded album art, optional composer portrait (see README).

- [x] Cover shows in-game
- [ ] Check the results screen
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

## 3. Song editor (`editor.bat`)

Done: song library (add by drop/picker, enable/disable, texts), playback with a timeline (beats, bar starts, loudness, one lane per instrument family with the
detection, cues per difficulty), drag to mark instrument sections, bar start (B), tap tempo (T), template / meter /
texts, save into the song's json, "Save & build" with live log.

- [ ] Show the cover / portrait, pick or drop a new image
- [ ] Move / resize marked sections by dragging their edges (now: remove and draw again)
- [ ] Show the gestures and dynamics of a difficulty, not only the cues
- [ ] Move or delete single cues (now: mark sections; automatic cues follow the detection)
- [ ] Remove a song from the library (now: delete the file in `songs/`)
- [ ] Waveform instead of per-beat loudness bars

## 4. Chart quality

- [ ] Chart viewer: gestures, cues and dynamics per difficulty on a timeline over the waveform
- [ ] Manual edits: export a chart to json, edit, build uses it (`chart_<difficulty>.json` override)
- [ ] Per-song density multiplier per difficulty (`"density": {"Expert": 1.2}`)
- [ ] Better downbeat detection (harmonic change, bass notes); handle meter changes within a song
- [x] Neural beat tracker (beat_this): 89 % beats on grid (77 % before), Swan Lake 30 → 86 %
- [ ] Very free tempo: tap-along mode in the UI to record beats (now mostly covered by the neural tracker)
- [ ] Tempo changes / rubato: piecewise tempo prior, or a semi-automatic tap-along mode
- [ ] Phrase detection (repetition / novelty) to place cues, camera changes and dynamics on phrase boundaries
- [x] Instrument-aware cues and automatic choir detection (AST AudioSet model, `setup.bat`)
- [x] Cue family learned from the base game's 1838 cues (`tools/train_cues.py`, 44 % vs 32 % on unseen songs)
- [ ] Learn *when* to cue too (now: hand-made strength score), e.g. a per-beat model over the same features
- [ ] Learn the other choices from the base charts the same way: accents, dynamics placement, two-hand gestures
- [ ] Single instruments inside a family (trumpet vs horn, violin vs cello): a model trained on orchestral stems,
      or source separation (e.g. Demucs) before tagging
- [x] Musician `Idle` curves from the detection (section model trained on the base game's musicians)
- [ ] Check in-game: musicians rest / play with the song, nobody frozen at the wrong moment
- [ ] Section model for piano and harp (no usable level inside an orchestra yet): more labelled songs, e.g. DLC songs
- [ ] Cue timing from section entrances (the musicians' on-switches), compare with the official cue times
- [x] Faster detection: CUDA PyTorch from `setup.bat` when an NVIDIA GPU is found
- [ ] `Fermata` dynamics on long held notes (exists in the game, unused by base charts; test how the game handles it)
- [ ] Smarter fail-mode audio (pitch drift + tempo wobble instead of a plain vibrato)

## 5. Fitting in

- [x] Auto-pick the template from the instrument detection (`template.choose_template`)
- [ ] Own section in the book for custom songs (a `ContentPackage` like the DLCs; would need an `AssetRegistry.bin` patch)
- [ ] Localised texts (FText per culture) for title/description
- [ ] Per-song volume trim (`gain_db`) on top of the automatic loudness match

## 6. Convenience & robustness

- [ ] Watch mode: rebuild automatically when files appear in `songs/`
- [x] Play-session report from the save game (`record.bat`)
- [ ] Live data while playing (hits / misses per event): the game keeps them only in memory (`ScoreSessionStats`),
      so this would need reading the process memory or a UE4SS-style script mod
- [ ] Warn when the game was updated since the last build (pak size/date changed) and rebuild everything
- [ ] Share "song packs" without audio: `song.json` + beats/chart files + audio fingerprint, so others rebuild with their own copy
- [ ] Linux / Steam Deck: find the Steam library on Linux, test the pak under Proton
- [ ] Tests in the repo (round-trip and encoder tests that run against the local game install, skipped if missing)
- [ ] Figure out `HashSignature` (`ComputeHashSignature` in the exe) and write a correct one
