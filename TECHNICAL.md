# Technical notes

How Maestro stores songs, how the kit generates gameplay, and the binary formats it reads and writes.
Everything was reverse-engineered from the shipped game files (Steam build, `Maestro-Win64-Shipping.exe` 4.27.2.0,
exe dated 2026-08-10). Items marked **unverified** are inferred and have not been confirmed in-game.

## 1. The game

| | |
|---|---|
| Engine | Unreal Engine 4.27.2 (from the exe version info) |
| Content | One pak: `WindowsNoEditor/Maestro/Content/Paks/pakchunk0-WindowsNoEditor.pak` (~2.2 GB, 25,146 files) |
| Pak format | Version 11, **unencrypted** index and entries, zlib compression, no `.sig` signature files |
| Packages | Cooked, split `.uasset`/`.uexp`, **unversioned header but tagged properties** (property names and types are stored, so they can be parsed without the game's class definitions) |
| No IoStore | No `.utoc`/`.ucas`, so plain paks are all that's needed |

### DLC and content discovery

`Maestro/Config/DefaultGame.ini` (inside the pak) scans `ContentPackage` primary assets under `/Game`, and maps DLCs
to extra pak chunks (`Maestro_DLC_Barbarian=pakchunk1-` … `Maestro_DLC_AOT=pakchunk8-`). Each DLC ships a
`ContentPackage` (`DA_Content_<DLC>`, with a `DLCKey`). However `Maestro/AssetRegistry.bin` in the base pak
**already lists every DLC asset**, so a mod can't simply add a new `ContentPackage`: it wouldn't be in the registry.
Instead the kit overrides an existing list asset (section 3).

### How a track is reached

```
/Game/GameLogic/DA_Content_Maestro_Vanilla      (ContentPackage, no DLCKey = always active)
  └ UnlockableLists → /Game/GameLogic/Settings/DA_Unlockables     (UnlockableList)
      └ Tracks → /Game/LEVEL/Teatro/DA_Tracks                      (TrackListAsset)
          └ TrackAssets[] (soft object paths) → /Game/Scores/<Song>/DA_Track_<Song>
```

Soft object paths are loaded by package name through the pak file system and don't need the asset registry.
That's why a new entry in `DA_Tracks` pointing at a package in a mod pak is enough.

## 2. Anatomy of a song

Example: `/Game/Scores/Vivaldi_Winter/`. Classes come from `/Script/MaestroMeta`, `/Script/MaestroGameplay` and `/Script/MaestroMusicians`.

| Asset | Class | Notes |
|---|---|---|
| `DA_Track_<Song>` | `TrackAsset` | `Easy/Medium/Hard/Expert` (→ map assets), `OrchestraConfigAsset`, `Name`, `Composer`, `ComposerDescription`, `Year`, `Description` (FText from string table `ST_Scores_BaseGame`), `TrackPreview`, `ScoreImage`, `CardImage`, `LoudnessNRT` (soft refs) |
| `Map_<Song>_<Diff>` | `MaestroMapAsset` | `Score`, `FlatScreenScore`, `OrchestraScore` (soft refs), `AchievementTag_FiveStars`, `LeaderboardTag` (GameplayTag), `ScoringKey`, `Key` (names, used for saves), `Name`, `Icon`, `bIsReleased`, `bUnlockedByDefault`, `bUnlockedByDefault_Switch` |
| `Score_<Song>_<Diff>`, `FlatScreen/Score_<Song>_Flat_<Diff>` | `ScoreAsset` | The chart (below). VR and flat-screen have separate charts; flat ones add `CameraAnchorOverrides`. |
| `ScoreSoundAsset/<Song>` | `SoundWave` | The music: 48 kHz stereo Ogg Vorbis, stored inline |
| `ScoreSoundAsset/FailMode_*` | `SoundWave` | "Orchestra falls apart" version, crossfaded in by the cue (`Fade` parameter) |
| `ScoreSoundAsset/*Cue*` | `SoundCue` | Mixer + `ParamCrossFade` nodes (`Fade`, `Roto`) over the music and fail-mode wave players; has `Duration` |
| `ScoreSoundAsset/ASY_*` | `LoudnessNRT` (AudioSynesthesia) | Precomputed loudness analysis of the music |
| `/Game/Scores/AllTracks_Preview/PREVIEW_<Song>` | `SoundWave` | ~11 s mono menu preview |
| `Orchestra_Config/DA_Orchestra_*`, `DA_VenueConfig_*` | `OrchestraConfigAsset`, venue config | Which musicians sit where |
| `Musicians/OrchestraScore_<Song>` | `OrchestraScoreAsset` | `MusiciansScoreAssets`: map musician name → per-instrument score asset |
| `Musicians/<Instr>/<Instr>Score` | `StringScoreAsset`, `PercussionScoreAsset`, … | References `CurveFloat`s: `CursorCurve`, `PitchCurve`, `IdleCurve`, `LookAtCurve`, `NotesFrequencyCurve`; percussion `HandsData[]` = {`AmplitudeCurve`, `CursorCurve`} |
| `Musicians/<Instr>/<Instr>_*` | `CurveFloat` | Animation curves, **keyed in seconds of the song's audio** (`FloatCurve.Keys`, `RichCurveKey`s); some keys share a time (steps) |

### 2.1 `ScoreAsset` (the chart)

Enum names and values were read from the reflection tables in the game executable: name strings followed by
`(pointer, value)` pairs.

| Property | Type | Meaning |
|---|---|---|
| `Sound` | soft ref | The `SoundCue` |
| `Beats` | `float[]` | **Time grid** in seconds. Entries 0–7 are the **count-in** before the music, at conducting tempo (the audio contains matching silence: Vivaldi has 6.1 s of silence, entry 8 at 6.29 s). After that it's a fine grid: in slower songs it's the half beat (Vivaldi: count-in 0.79 s apart, grid 0.39–0.41 s; Mozart's grid is 301 per minute). It continues past the end of the music. Every other array indexes into it. |
| `NumInitialBeatsToSkip` | int | `8` in every base-game score: the count-in length |
| `ApplauseTime` | float | Roughly when the sound ends |
| `ScoreBeats` | `ScoreBeat[]` | Gestures: `BeatIndex`, `Tokens` (`EScoreToken[]`), `TokenType` (`EScoreTokenType`) |
| `ScoreDynamics` | `ScoreDynamics[]` | `DynamicsType` (`EDynamicsType`), `Instrument` (stage anchor, see below), `MusicianIds` (musician names), `BeatIndexBegin`, `BeatIndexEnd`. Every score ends with `Sustain` followed by a one-step `Cut` (the final cut-off). |
| `ScoreInstruments` | `ScoreInstrument[]` | `BeatIndexBegin`, `Instrument`: stage anchor in focus from that index (an "anchor override") |
| `ScoreCues` | `ScoreCue[]` | `BeatIndex`, `Instrument`: section to point at (`Violin2`, `Trumpet`, `Woodwinds`, `Brass`, `Strings`, `Tutti`, `Choir_Tutti`, …) |
| `CameraAnchorOverrides` | `CameraAnchorOverride[]` | Flat-screen only: `AnchorIndex`, `BeatIndexBegin`, `BeatIndexEnd` (camera angle for a span) |
| `HashSignature` | string | 32 hex chars. The exe has a `ComputeHashSignature` function, but no MD5 of any single property or combination of up to three properties/fields matches. **Purpose unknown**; the kit keeps the template's value. |

| Enum | Values |
|---|---|
| `EScoreToken` | `0 Up`, `1 Down`, `2 Left`, `3 Right`, `4 DownLeft`, `5 DownRight` |
| `EScoreTokenType` | `0 Normal`, `1 Low` (soft gesture), `2 Accent` |
| `EDynamicsType` | `Crescendo`, `Decrescendo`, `Sustain`, `Contain`, `Fermata` (unused by the base game), `Cut` |
| `EScoreSectionType` | `Token`, `Dynamic`, `Cue`, `AnchorOverride` |

Anchors are names like `Score_400_90`: the suffix is an angle across the stage (40, 65, 90, 115, 140, 165; 90 = centre,
used most).

How gestures are encoded (all 80 base-game charts):

- **One token** = a single gesture, `Normal` or `Low`.
- **Two tokens** = a **two-hand** gesture, always `Accent`: `(Down,Down)`, `(Up,Up)`, `(DownLeft,DownRight)`, rarely `(DownRight,DownLeft)`.
- **Three tokens** = `(X,X,X)`, always `Accent`: a one-hand accent in direction X.
- The executable has `IsTwoHandsScoreBeat` and `IsTwoHandsOrAccentScoreBeat`, and separate validation inputs for each direction and for the second hand.

### 2.2 Base-game chart statistics

Medians over the 20 base songs (Mendelssohn Hebrides Part 2 Expert is skipped: it has one gesture):

| | Easy | Medium | Hard | Expert |
|---|---|---|---|---|
| Gestures / minute (range) | 39 (16–58) | 61 (25–74) | 87 (71–138) | 132 (88–214) |
| Median seconds between gestures | 0.89 | 0.60 | 0.47 | 0.41 |
| Two-hand share | 39 % | 33 % | 18 % | 15 % |
| One-hand accent (3 tokens) share | 11 % | 10 % | 20 % | 19 % |
| `Low` gestures | 0 | 0 | 0 | 1,086 total (≈10 %) |
| Cues / minute | 12 | 14 | 22 | 25 |
| Dynamics used | Crescendo (+ ending) | Crescendo, rare Decrescendo | + Sustain, Contain, Decrescendo | same, more |

Most common gesture transitions:
- **Easy:** `Down→Up` / `Up→Down` (a 2-beat pattern).
- **Hard / Expert:** `Up→Down`, `Right→Up`, `Left→Right` and `Down→Left` (the 4/4 figure Down–Left–Right–Up), plus long `Down↔Up` runs.
- **Waltz:** Danse Macabre uses `Down→Right→Up` (3/4).

Other facts:
- Dynamics overlap gestures more often than not, so they are a separate channel.
- 57 % of cues fall on a step without a gesture.

### 2.3 How the base game combines things (84 charts)

The off hand does dynamics and cues; two-hand gestures need it too. The charts respect that:

| | Count |
|---|---|
| Two-hand gestures inside a dynamics span | **32 of 5,648 (0.6 %)** |
| One-hand accents (3 tokens) inside a dynamics span | 1,377 of 4,188 (33 %) |
| Single gestures inside a dynamics span | 5,862 of 16,335 (36 %) |
| Cues inside a dynamics span | **0 of 5,876** |
| Cues within one grid step of a two-hand gesture | 597 (10 %) |

- **Start:** 80 of 164 charts put the first gesture exactly at the end of the count-in (index 8). 65 % open with a two-hand `(Down,Down)` accent.
- **End:** the last gesture and the `Cut` sit on the beat where the sound stops (Vivaldi: cut at 195.2 s, the sound drops from −23 to −38 dB right after). The reverb tail doesn't count.
- **Anchors** (`ScoreInstruments`): about 24 moves per chart, between `Score_400_40` … `Score_400_165`. When the template cues a section, the active anchor is usually that section's side. In Dvořák, for example, `Strings` → 140°, `Trumpet` → 90°, `Woodwinds` → 90°. Flat-screen charts use their own anchor names (`Score_Flat_45/105/135`).
- **Tempo:** many base songs change tempo. Swan Lake's grid goes from 0.74 s to 0.43 s per step, Verdi switches between 0.39 s and 0.61 s, Prokofiev between 0.39 s and 0.33 s.
- **Choir:** choir members are normal musicians (`WindScoreAsset`). Their `Idle` curve is 0 while singing and 1 otherwise, with 0.2–0.4 s ramps. `NotesFrequency` is ~0.3 while singing.

### 2.4 Scoring (`GameLogic/Settings/ScoringSettings`)

The game's scoring settings (VR; `ScoringSettings_Flatscreen` for flat-screen):

| Setting | Value |
|---|---|
| Points: gesture (Low / Normal / Accent alike) | 40 per gesture, however many hands |
| Points: cue | 60 |
| Points per beat of a dynamic, `BeatIndexBegin`..`BeatIndexEnd` inclusive | Crescendo / Decrescendo 30, Sustain / Contain 20, Cut 60 (Fermata: none) |
| Gesture timing tolerance | ±0.2 s (first gesture: +0.5 s buffer, needs speed 140) |
| Gesture speed / angle | ≥ 75 (Low: 35–90, Accent: ≥ 100 and ≥ 350 travel), ±45° |
| Cue tolerance / shown ahead | ±0.5 s / 1.2 s |
| Dynamics shown ahead / fail tolerance | 2.0 s / 0.1 s (first: 0.5 s) |
| Cut-off validated | 0.1 s before to 0.3 s after |

- **`MaxScore`** = 40 × gestures + 60 × cues + Σ points × (end − begin + 1) over the dynamics. This reproduces the
  saved `MaxScore` of base charts exactly (Verdi Easy 10500, O Fortuna Medium 8670; `python tools/record.py --check`).
- **`EvaluatedMaxScore`** = the points of everything the game actually judged. In base songs it equals `MaxScore`.
- **The concert ends at `ApplauseTime`.** Base charts leave 0.8–3.3 s between the end of the cut-off and the
  applause. The first custom builds left 0.4 s, and the saves show `EvaluatedMaxScore` exactly 120 below `MaxScore`
  (= the 2-beat cut-off) on every custom song. The applause now comes ≥ 1 s after the cut-off, and `verify` rejects
  charts with less than 0.75 s.

## 3. What the mod does

One pak, `MaestroCustomSongs_P.pak`, placed in `Content/Paks/~mods/`:

- The `_P` suffix gives the pak patch priority over the base pak (UE4 pak ordering), and UE4 scans
  `Content/Paks/` recursively, so `~mods/` works (confirmed in-game).
- It contains a modified copy of `/Game/LEVEL/Teatro/DA_Tracks` with one soft path appended per custom song.
  This is the only base-game asset overridden, and the reason all songs share one pak.
- Each song lives under `/Game/Mods/<id>/…`: a clone of the template song folder plus its preview.

### Building a song (`kit/song.py`)

`song.build_song` runs the steps below; the template is read and chosen in `kit/template.py`, the package edits are
in `kit/assets.py`, and reading tagged properties (`items`, `int_of`, `name_of`, `floats_of`) in `kit/uasset.py`.

1. **Settings**: from `song.json` / `<audio>.json`, else the audio's tags (ffprobe), else the file name. The id is CamelCase ASCII from the title.
2. **Clone**: every package of the template folder and its preview is read from the base pak.
   - **Renaming:** only names under the template's folder or its preview path are rewritten (`/Game/Mods/<id>/…`), plus bare object names containing the template name. Shared assets (covers, sound classes, submixes) keep their paths.
   - **Tags:** achievement and leaderboard gameplay tags become `None`, so custom songs never post to Steam leaderboards or create new ones. **Effect of a `None` tag in-game is unverified.**
   - **GUID:** each package gets `md5(new package name)` as its GUID.
3. **Audio** (ffmpeg):
   - **Analysis:** bands, onsets and beats, see section 5.
   - **Count-in pad:** prepend silence so 8 count-in steps fit before the first beat.
   - **Loudness:** match the template's music. The gain is the template's integrated loudness (EBU R128) minus your song's, limited to ±20 dB, and kept at least 1 dB below your song's true peak.
   - **Encoding:** 48 kHz stereo Vorbis `-q:a 6`, a fail-mode variant (`vibrato=f=4:d=0.6`, same length) and a 12 s mono preview with fades.
   - **Metadata:** SoundWave `Duration`, `TotalSamples` (= last Ogg granule position), `NumChannels` and `SampleRate` are updated, and `SoundCue.Duration` too.
4. **Timeline**:
   - **Start:** beat 0 is the first audible beat. Detected beats before the first frame above −35 dB are dropped, and beats are added backwards if the music starts earlier, so the opening gesture starts the music.
   - **Grid:** the beat grid is the beats, plus half beats when the beat is ≥ 0.45 s (≤ 133 BPM).
   - **Count-in:** spaced one beat (two below 0.45 s).
   - **Length:** beats are extrapolated to where the sound is gone (−40 dB); applause starts there.
   - **Cut-off:** `chart.find_ending` places the cut on the last beat before the sound drops ≥ 10 dB into silence (below −30 dB, with nothing louder than −25 dB afterwards). For fade-outs without such a release it uses the last beat above −25 dB. Gestures stop two beats earlier, and those beats are a `Sustain`.
   - **Tail:** 16 grid steps follow.
5. **Charts**: generated from the music, see section 6.
   - **Choir:** with `choir` sections set, the default template becomes `Prokofiev_BattleIce`. Every choir member's `Idle` curve is rewritten to 0 (singing) inside the sections and 1 outside, and its `NotesFrequency` to 0.35 / 0, with the same ramps as the base game. Without sections, the choir of a choir template stays silent.
6. **Musician animation**: every `CurveFloat` key time is warped from the template's timeline onto the new one.
   - **Mapping:** template time → fractional template grid index. Indices past the count-in are scaled by (new cut − 8)/(template cut − 8), then mapped back to time on the new grid. Tangents are divided by the local stretch.
   - **Effect:** bows, breaths and hits keep their order and shape but follow your beats, and the template no longer needs to be as long as your song.
7. **Loudness analysis**: recomputed from the encoded music (section 4.6), scaled so its peak energy matches the template's.
8. **Texts**: culture-invariant FText literals (no string table); missing fields become empty, never the template's text.
   `bIsReleased` / `bUnlockedByDefault*` are set to true.
   **Images:**
   - **Source:** the cover comes from the json, an image named like the audio, `cover`/`folder` images in a song folder, or the audio's embedded album art (ffmpeg `-map 0:v:0`).
   - **Texture:** it is scaled and center-cropped to 512×512 and written as an uncompressed texture `/Game/Mods/<id>/T_<id>_Cover` (section 4.8).
   - **References:** `DA_Track.ScoreImage` and every `Map.Icon` point at it.
   - **Portrait:** the same, at 256×307, as `T_<id>_Composer` for `DA_Track.CardImage`. Without one, `CardImage` points at the game's "unknown composer" silhouette `TRACK_LORE/COMPOSER/T_Unknown_Wellerman`.
   - **No image:** the template's cover stays.
9. **Cache**: the song's finished files go to `build/<id>/assets.zip`.
   - **Cache key:** the kit's source, the song settings, the audio file's size and modification time, the beats file and the game pak's size.
   - **Unchanged songs** are reused in about a second.
10. **Verify** (`kit/verify.py`) runs on the whole pak before it replaces the installed one; a failing pak is discarded. Checks:
   - every package parses and round-trips byte-exact;
   - every `/Game/…` name resolves to a package in the mod pak or the base pak;
   - each inline audio payload offset points at `OggS`;
   - grid times strictly increase, and every chart index lies within the grid;
   - spans don't end before they start;
   - every gesture is valid (1–3 tokens of 0–5; multi-token ⇔ `Accent`);
   - animation curve keys are in order.

## 4. Binary formats

All little-endian. `FString` = `int32 len` (incl. NUL; negative = UTF-16 code units) + bytes.
`FName` in packages = `int32 index into name map` + `int32 number` (number `n>0` renders as `name_{n-1}`; FName never
splits a suffix with a leading zero such as `_01`).

### 4.1 Package summary (`.uasset` head), UE4.27 cooked

```
u32 tag 0x9E2A83C1 | i32 legacyVersion -7 | i32 legacyUE3 | i32 fileVersionUE4 (0 = unversioned) | i32 licensee
i32 nCustomVersions + {guid[16], i32}
i32 totalHeaderSize | FString folderName | u32 packageFlags (0x80000000 FilterEditorOnly)
i32 nameCount, nameOffset | i32 gatherableCount, gatherableOffset
i32 exportCount, exportOffset | i32 importCount, importOffset | i32 dependsOffset
i32 softPackageRefCount, softPackageRefOffset | i32 searchableNamesOffset | i32 thumbnailTableOffset
guid[16] | i32 nGenerations + {i32 exportCount, i32 nameCount}
FEngineVersion saved, compatible (u16 major, minor, patch; u32 changelist; FString branch)
u32 compressionFlags | i32 nCompressedChunks (0) | u32 packageSource | i32 n + FString[] additionalPackagesToCook
i32 assetRegistryDataOffset | i64 bulkDataStartOffset | i32 worldTileInfoOffset | i32 n + i32[] chunkIds
i32 preloadDependencyCount, preloadDependencyOffset
```

The name map follows the summary directly: `FString` + `u16 nonCaseHash, u16 caseHash` per entry.
**The 4.27 loader ignores those hashes**, so new names get zeros and existing ones keep theirs (round-trips stay byte-exact).
Changing the name map shifts everything behind it: every `*Offset` above, `totalHeaderSize`, each export's
`SerialOffset` (absolute in uasset+uexp) and `bulkDataStartOffset`. `kit/uasset.py` keeps the rest of the header as
raw bytes and patches those fields.

Import (28 bytes): `FName classPackage, FName className, i32 outer, FName objectName`.
Export (104 bytes): `i32 class, super, template, outer; FName name; u32 flags; i64 serialSize, serialOffset; ...`.
The `.uexp` is the export data concatenated, then `u32 0x9E2A83C1`.

### 4.2 Tagged properties

```
FName name (None terminates) | FName type | i32 size | i32 arrayIndex
type extras: Struct → FName structName + guid[16]; Bool → u8 value (size 0);
             Byte/Enum/Array/Set → FName inner/enum; Map → FName key, FName value
u8 hasGuid [+ guid[16]] | value[size]
```

`ArrayProperty` of structs: `i32 count`, then one inner tag (`name, "StructProperty", size of all elements, 0, structName, guid, 0`).
The inner tag is written even for empty arrays. Then come the elements, each a tagged list ending in `None`.
Chart structs (`ScoreBeat`, `ScoreCue`, `ScoreDynamics`, `ScoreInstrument`, `CameraAnchorOverride`) are tagged, and
their struct GUID is zero. `TokenType` is a `ByteProperty` with enum name `None`, `Tokens` an `ArrayProperty` of
`ByteProperty`, `DynamicsType` an `EnumProperty` (`EDynamicsType`). `RichCurveKey` is native binary (27 bytes:
`u8 interpMode, tangentMode, tangentWeightMode; f32 time, value, arriveTangent, arriveTangentWeight, leaveTangent, leaveTangentWeight`).

### 4.3 FText

String-table text (as shipped): `u32 flags | i8 historyType 11 | FName tableId | FString key`.
The kit writes **culture-invariant** text: `u32 flags=2 | i8 -1 | u32 hasString=1 | FString text` (UTF-16 when non-ASCII).

### 4.4 Soft object path

`FName assetPath ("/Game/Dir/Pkg.Object") | FString subPath`. That's 12 bytes when `subPath` is empty.

### 4.5 Cooked SoundWave tail (after the property list)

```
i32 0                     (no object GUID)
i32 1                     bCooked
i32 1                     number of formats
FName "OGG10000-1-1-1-1-1"
u32 bulkFlags 0x48        (ForceInlinePayload | SingleUse)
i32 elementCount, i32 sizeOnDisk  (= Ogg byte length)
i64 offsetInFile          absolute offset of the payload in uasset+uexp
<Ogg Vorbis bytes>
guid[16]                  CompressedDataGuid (kit: md5 of the Ogg, so no cached decode of the template is reused)
```

The offset is only known after layout, so the builder saves the package, patches the offset and saves again.

### 4.6 LoudnessNRT result (tail of the `ASY_*` export)

```
i32 0 | f32 durationSeconds | i32 1
i32 3 (map count) × { i32 channel (-1 = all, 0 = L, 1 = R), i32 n, n × { i32 channel, f32 time, f32 energy, f32 loudness } }
i32 3 × { i32 channel, f32 minLoudness, f32 maxLoudness }
```

Frames are 10 ms apart, the first at 0.0929 s (a ~93 ms window). `loudness = 10·log10(energy)` (−inf for silence).
Channel −1 energy = L + R.

### 4.7 Pak v11

Each entry in the data area is a 53-byte header followed by the file:
`i64 offset (0) | i64 size | i64 uncompressedSize | u32 compressionMethod | sha1[20] | u8 flags | u32 blockSize`.

Index (at `indexOffset`): `FString mount "../../../" | i32 fileCount | u64 pathHashSeed |
i32 1, i64 off, i64 size, sha1 (path-hash index) | i32 1, i64 off, i64 size, sha1 (full directory index) |
i32 encodedSize + encoded entries | i32 0`.

- **Encoded entry** (uncompressed): `u32 bits` (bit31 offset fits u32, bit30 size fits u32, bit29 compressed size fits u32,
  bits 23–28 compression method, 6–21 block count, 0–5 block size), then offset and size.
- **Path-hash index:** `i32 n + {u64 hash, i32 encodedOffset}`, then a "pruned" directory index (the kit writes the full one).
  The hash is **FNV-1a 64 over the lower-cased path as UTF-16LE, with offset basis `0xcbf29ce484222325 + seed`**.
  Verified against 500 entries of the official pak.
- **Full directory index:** `i32 nDirs + {FString dir ("Maestro/Content/X/", root "/"), i32 n + {FString file, i32 encodedOffset}}`.
  Every parent directory appears, with an empty file map.
- **Footer** (221 bytes): `guid[16] 0 | u8 encryptedIndex 0 | u32 0x5A6F12E1 | u32 11 | i64 indexOffset | i64 indexSize | sha1(index) | 5 × char[32] compression names`.

### 4.8 Cooked Texture2D (UI images)

The book's covers are opaque 1024×1024 `PF_DXT1` textures. Composer portraits include an uncompressed one,
`TRACK_LORE/COMPOSER/T_Unknown_Wellerman`: 256×307 `PF_B8G8R8A8`, one mip, `NeverStream`, `LODGroup TEXTUREGROUP_UI`,
`AddressX/Y TA_Clamp`. Both store their only mip inline.

Properties: `ImportedSize` (IntPoint, native 8 bytes), `LightingGuid`, `LODGroup`, `NeverStream`, …
After the property list:

```
i32 0                      (no object GUID)
u16 strip flags (UTexture), u16 strip flags (UTexture2D)
i32 1                      bCooked
FName pixel format         ("PF_B8G8R8A8"; the loop over cooked formats ends with FName None)
i64 skip                   ABSOLUTE offset (uasset+uexp) of the FName that follows this format's data
i32 SizeX, i32 SizeY, u32 packed (slice count | flags)
FString "PF_B8G8R8A8"
i32 firstMipToSerialize (0), i32 mipCount (1)
per mip: i32 bCooked | u32 bulk flags 0x48 (inline) | i32 count | i32 size | i64 absolute payload offset |
         pixels (BGRA, size = w*h*4) | i32 SizeX, SizeY, SizeZ
i32 bIsVirtual (0)
FName None
```

`kit/texture.py` clones the uncompressed portrait package for every custom image. It renames the package and object,
sets a new package GUID and `LightingGuid`, sets `ImportedSize`, writes the new pixels and sizes, then patches the two
absolute offsets after layout. A 512×512 BGRA cover is 1 MB.

## 5. Audio analysis (`kit/audio.py`)

Stdlib-only. ffmpeg decodes to 11,025 Hz.

1. **Bands**: an ffmpeg filter graph splits the mono mix into four bands: low-pass 200 Hz, band-pass 500 Hz,
   band-pass 1.6 kHz (1.5 octaves each) and high-pass 3.5 kHz. Energy per band in 46 ms windows every 23 ms.
2. **Onset envelope**: the sum over bands of the positive log-energy change, minus a 0.5 s moving average,
   normalised to unit RMS.
3. **Tempo curve**: songs change tempo, so the period is measured in 8 s windows every 2 s.
   - **Candidates:** autocorrelation of the onset envelope over 45–200 BPM. Each candidate lag is scored as a comb: the autocorrelation at 1×, 2×, 3× and 4× the lag, weighted 1, ½, ⅓, ¼. So only real periodicities win, never a lag between two of them.
   - **Prior:** log-normal around 100 BPM (σ = 0.8 octave; with `bpm_hint` σ = 0.3 around the hint).
   - **Smoothing:** Viterbi over the windows with a jump cost of 30·log2(ratio)². A tempo drift of ~10 % per window is cheap, an octave jump isn't.
   - **Refinement:** parabolic, to sub-frame precision (one frame is 23 ms, a few % of tempo). Interpolated per frame.
4. **Beats**: dynamic-programming tracker (Ellis 2007, tightness 100) using the local period at every frame. Gaps may range from half to twice the period.
5. **Neural beats** (default when `setup.bat` was run): *beat_this* (CPJKU / JKU Linz, 2024, MIT code and weights,
   checkpoint `final0`, ~78 MB) replaces the beats of step 4 and gives bar starts: beats per bar = the most common count
   between its downbeats (3 or 4, else the kit's own meter detection), bar phase = the phase most downbeats agree on.
   `detect.beats`, cached in `build/<id>/beats_<size>_<mtime>.json`; ~12 s per song on this laptop's CPU, ~1 s on a
   GPU. A json `beats_file` or `bpm_hint` keeps the kit's tracker; `meter` / `downbeat` still override.
   On all 21 base songs, where the official chart plays (`tools/compare_beats.py`):

| Tracker | Beats on the official grid | Official grid points found |
|---|---|---|
| Kit (steps 1–4) | 77 % | 46 % |
| beat_this | **87 %** | **65 %** (the grid holds half beats too, so 100 % isn't reachable) |

   Biggest gains: Swan Lake 30 → 86 %, Caravan 46 → 76 %, Hebrides 45 → 83 %, Beethoven 5th 62 → 91 %. Only
   Prokofiev's *Battle on the Ice* loses precision (94 → 86 %, recall 49 → 80 %).

### 5.1 Evaluation against the base game (`tools/evaluate.py`)

The harness runs the generator on base-game songs (their own audio and template) and compares the result with the
official charts. Metrics:
- **beats on grid:** share of detected beats within ±70 ms of an official grid point;
- **on-gesture:** share of generated gestures within ±80 ms of an official Expert gesture;
- **start / cut:** time of the first gesture and the cut-off vs the official ones;
- **conflicts:** two-hand gestures or cues inside dynamics.

Mean over Vivaldi, Dvořák, Swan Lake, Danse Macabre, Figaro, Verdi, Prokofiev, Wagner:

| Version | Beats on grid | Expert on-gesture | \|start\| | cut | conflicts |
|---|---|---|---|---|---|
| First version (one tempo per song, −40 dB cut) | 68 % | 63 % | 0.5 s | 1–3.4 s late | 1,098 |
| Tempo curve | 77 % | 67 % | 0.4 s | 1–3.4 s late | 1,074 |
| + start gesture, combination rules | 77 % | 68 % | **0.0 s** | 0.5–2.8 s late | **0** |
| + release-based cut-off | 77 % | 67 % | 0.0 s | **0.1–1.3 s** (DM 2.1) | 0 |
| + half beats only where the music subdivides, tempo-adaptive levels | 77 % | 73 % | 0.0 s | 0.1–1.3 s | 0 |
| + neural beats and bar starts (beat_this) | **89 %** | **81–83 %** | 0.0 s | 0.0–2.3 s | 0 |

Per song, beats on grid with the kit's tracker: Vivaldi 92 %, Danse Macabre 94 %, Figaro 94 %, Prokofiev 93 % (was
58 %), Dvořák 79 % (65 %), Wagner 72 %, Verdi 61 % (49 %), Swan Lake 30 % (very free tempo, accelerating from 81 to 139
per minute). With beat_this: Vivaldi 91 %, Danse Macabre 97 %, Figaro 97 %, Prokofiev 86 %, Dvořák 85 %, Wagner 86 %,
Verdi 81 %, Swan Lake 86 %. Cues with it: same family 38 %, official cues hit 32 % (from 35 % / 30 %). Danse
Macabre's Easy on-gesture drops (89 → 71 %): the beats now sit exactly on its 0.284 s grid and Easy conducts one per
bar like the official Easy, but the metric compares with the official Expert gestures, which skip beats there.

### 5.2 Instrument recognition (`kit/detect.py`, optional)

- **Model:** `MIT/ast-finetuned-audioset-10-10-0.4593`, the Audio Spectrogram Transformer fine-tuned on AudioSet (527 sound classes), run with PyTorch on the CPU through Hugging Face `transformers`. `setup.bat` installs it into `.venv/`. If it's missing, everything else works and cues fall back to frequency bands.
- **Input:** the song at 16 kHz mono, in **10.24 s windows every 2 s** (the clip length the model was trained on). The first version used 3 s windows padded with silence: the model then found only 5 % of Verdi's choir. With full windows it finds 79 %.
- **Output per window:** sigmoid probabilities, merged into families (the highest of the family's classes):

| Family | AudioSet classes |
|---|---|
| choir | Choir, Chant, Singing, Vocal music, Male/Female singing |
| timpani | Timpani |
| drums | Drum, Drum kit, Snare drum, Bass drum, Drum roll, Percussion |
| cymbals | Cymbal, Hi-hat, Gong |
| piano | Piano, Electric piano, Harpsichord, Keyboard (musical) |
| harp | Harp |
| bass | Double bass, Bass guitar |
| strings | Bowed string instrument, String section, Violin/fiddle, Cello, Pizzicato |
| brass | Brass instrument, French horn, Trumpet, Trombone |
| woodwinds | Wind instrument/woodwind instrument, Flute, Clarinet |
| saxophone | Saxophone |
| mallets | Marimba/xylophone, Glockenspiel, Vibraphone |

- **Cache:** `build/<id>/instruments_<size>_<mtime>.json` (AudioSet family probabilities) and `.npy` next to it (one
  embedding per window, float16, see the section model below). Windows every 1 s. A 4-minute song takes ~6 minutes on
  this laptop's CPU, seconds on an NVIDIA GPU (`setup.bat` installs CUDA PyTorch when it finds one; `detect.device()`).
- **Small numbers:** inside a full orchestra the AudioSet probabilities are small (Verdi's strings peak at 0.25) and
  often wrong about *which* section plays, which is why the section model below replaced them.

**Section model** (`tools/train_sections.py` → `kit/section_model.json`): which families play when, learned from the
base game itself.

- **Labels:** every musician of every base song has a hand-animated `Idle` curve (0 = playing, 1 = resting), 5–15
  on/off switches per song (Dvořák: 14 instruments, Prokofiev: 26). Per family and window the label is the share of
  the window in which any of its musicians plays (`chart.musician_families`; families without musicians count as
  silent). Compared with these, the AudioSet probabilities were often backwards: Dvořák's bassoon 0.006 while playing,
  0.065 while resting.
- **Features:** the AST's pooled output (768 values per 10 s window), cached by the same pass that gives the AudioSet
  probabilities, so a song costs no more than before. A pilot on 8 songs: pooled 0.87 AUC, mean tokens of layer 4 /
  8 / 12 0.81–0.85, all together 0.86.
- **Model:** one logistic regression per family on the standardised features, L2 30, soft labels, each song weighted
  the same; 21 base songs, 2419 windows (every 2 s, `tools/detect_base.py`; ~40 min on this laptop's CPU, once).
- **Result**, leave-one-song-out ROC AUC (0.5 = chance, 1 = perfect):

| Family | Songs | AudioSet | Section model |
|---|---|---|---|
| choir | 4 | 0.95 | **0.97** |
| timpani | 16 | 0.80 | **0.83** |
| drums | 11 | 0.57 | **0.79** |
| cymbals | 8 | 0.68 | **0.89** |
| bass | 16 | 0.66 | **0.95** |
| strings | 8 | 0.68 | **0.93** |
| brass | 19 | 0.61 | **0.88** |
| woodwinds | 12 | 0.63 | **0.86** |
| saxophone, mallets | 5, 2 | **0.84, 0.84** | 0.65, 0.56 |
| piano, harp | 7, 4 | 0.62, 0.63 | 0.60, 0.61 |
| **all** | 112 | 0.68 | **0.85** (each family with the better of the two) |

- **Rare families** (few songs to learn from) keep the AudioSet probability where it does better on unseen songs:
  saxophone and mallets through a 1-D calibration onto the same 0..1 scale (`calib`), piano and harp as they are
  (`raw`, threshold 0.3 as before), since no level of theirs agrees with the musicians inside an orchestra.
- **Playing threshold per family** (`on`): the level with the best Matthews correlation against the musicians over
  all songs (F1 picked "plays everywhere" for weak detectors). E.g. choir 0.34 (right in 97 % of windows), strings
  0.24 (98 %), drums 0.24 (86 %), brass 0.66 (82 %). Sections use hysteresis at `on` / 0.6 × `on`.
- **Musicians** (`song.musician_spans`): every template musician whose family the model finds with AUC ≥ 0.75 on
  unseen songs (`detect.reliable`) plays only inside that family's sections (its `Idle` curve is rewritten like the
  choir's); hand-marked sections always count. Others (piano, harp, guitar) keep the template's motion.
- **Fair scoring of everything downstream:** `build/eval/sections_unseen.npy` holds, per base song, the activity a
  model trained without that song predicts; `tools/train_cues.py` and `tools/evaluate.py` use it, so they see what a
  new song gets.
- **Entrance** of a family at time t: probability of the window just after t minus the window just before t (t ± 5.12 s). That peaks at the entrance, whereas a single window smears it over 10 s.
- **Choir sections:** hysteresis on the activity (without the section model: 0.05 / 0.025, calibrated on Verdi's *Dies Irae*). Gaps under 3 s are merged, and sections under 4 s are dropped.

**Results against the base game** (`tools/evaluate.py`, the songs' own audio paired with the official charts):

| | Without the model | With the model |
|---|---|---|
| Choir sections vs the official choir animation (overlap) | 0 % | 73 % with AudioSet (Verdi 78 %, Prokofiev 64 %); **75 %** with the section model (Verdi 90 %, Prokofiev 61 %) |

Expert cues against the official ones over 9 songs (same family within ±2 s):

| Cues from | Precision | Recall | Number of cues vs official |
|---|---|---|---|
| Frequency bands only (no model) | 25 % | 23 % | 70 % |
| Model only | **35 %** (Wagner 84 %) | 19 % | 50 %, too sparse |
| Model, then the rest of the quota from bands (`chart.find_cues`, the default since) | 30 % | 24 % | 71 % |

Then the family choice was learned (below). Same 8 songs as `tools/evaluate.py` (old rule: 31 % / 25 % there),
`--unseen` = each song scored with weights trained without it:

| Cues from | Precision | Recall |
|---|---|---|
| Model + bands, hand-made family rule | 31 % | 25 % |
| Model + bands, learned family | 34 % | 29 % (Vivaldi 30 → 49 %, Prokofiev 20 → 28 %, Verdi 17 → 23 %, Wagner 57 → 51 %) |
| **Section model + bands, learned family** (default) | **35 %** | **30 %** (Prokofiev 48 % / 29 %, Swan Lake 37 % / 33 %) |

The section model barely moves the cue agreement although it finds the sections far better: most sections play most
of the time (strings 97 %, bass 92 %, woodwinds 90 % of the windows), so "who plays" rarely decides which of them the
designers point at. Its gain is in the musicians and the choir.

The official cue choices are one designer's reading of the score, so 100 % isn't the goal. The comparison says whether
the cues point where a human would.

**Using the families:**
- **Cues** (`chart.family_candidates`): at each free bar or half-bar start, the strength of the moment is entrance + 0.3 × (level − song median) of the best family, normalised as above; the strongest moments get the cues. *Which* family is pointed at comes from the learned model below (fallback without `kit/cue_model.json`: the family with that best score). Three or more families entering at a loud moment gives `Tutti`. The cue then names a section from that family which the template has, the most used first: drums → `Drum`/`SnareDrum`/`BassDrum`/`Percussions`, brass → `Brass`/`FrenchHorn`/`Trumpet`/…, and so on (`chart.FAMILIES`).
- **Choir:** detected choir sections drive the choir animation and get a choir cue on every difficulty, at the detected entrance.
- **Template** (`template.choose_template`): the candidate whose cue sections cover the largest share of what's heard. Songs with a choir always get a choir template and others never do (the choir would be missing, or sit silent on stage). Candidates and their sections: Dvořák, Verdi (choir), Prokofiev Battle on the Ice (choir, percussion, sax), Orff Plango Vulnera (choir, piano), Danse Macabre (harp, mallets, percussion), Swan Lake (harp), Sing Sing Sing and Caravan (drum kit, piano, sax), Vivaldi (strings, harpsichord).
- **Hand-marked sections** (json `sections` / `choir`, or the editor) replace the detection for their family: probability 1 inside, 0 outside. Each section start is **reserved** as a cue on every difficulty: automatic dynamics covering that beat are dropped, and no two-hand gesture is placed there, so the cue always fits the base game's hand rules.

**Learned cue family** (`kit/cue_model.py`, trained by `tools/train_cues.py` on the output of `tools/detect_base.py`):

- **Why:** at the official cue moments the hand-made score above picked the designers' family only 32 % of the time,
  "the loudest family right after" 40 %. So the family choice, not the detection, was the weak part.
- **Data:** the detection of all 20 base songs and their 1838 official Expert cues. For each cue, every family the
  template can be cued to and the detection knows is a candidate.
- **Features per candidate** (each family scaled by its own 95th percentile): level after / before / at the cue,
  rise, whether it is the loudest after, raw level, the share of the song it is present, its mean, and the family
  itself (one-hot, so e.g. strings get a prior).
- **Model:** conditional logit (softmax over the candidates of one cue), L2-regularised, plain gradient descent in
  numpy. At build time it's a dot product in pure Python, weights in `kit/cue_model.json` (the build cache key
  includes them).
- **Result, leave-one-song-out** (trained without the song it's tested on): **44 %** vs 40 % loudest family vs 32 %
  hand-made, random ~20 %; on the section model's activity 45 % (loudest family 33 %). Best: Vivaldi 72 %, Whiplash 68 %; worst: Mozart 23 %, Night on Bald Mountain 24 %.
  The ceiling is low because the designers often cue a section the audio barely shows (e.g. the melody of a
  section within a tutti).

### 5.3 Editor (`kit/ui.py`, `kit/ui.html`)

- **Server:** a standard-library web server on `127.0.0.1:8765`, started with `editor.bat` / `maestro_mods.py ui`.
- **API:** `/api/songs`; `/api/editor/<id>`, i.e. `build/<id>/editor.json` from the last build (beats, bar starts, loudness per beat, the raw detection curves, detected and marked sections, and the cues per difficulty with their family); `/api/audio/<id>`, the original file with HTTP range support for seeking; `POST /api/settings/<id>`, which merges into the song's json (`null` = back to automatic); `/api/build`, which runs the normal build and streams its log.
- **Page:** one HTML file, canvas timeline, no libraries. Editing is limited to what the build understands: `sections`, `choir`, `downbeat`, `bpm_hint`, `meter`, `template`, `preview_start`, `enabled` and the texts.
- **Library:** `POST /api/upload/<file name>` stores a dropped file in `songs/`, using only the base name. It must be an audio extension and must not overwrite an existing file. `"enabled": false` in a song's json makes the build skip it; if no song is enabled, the build deletes the installed pak.

### 5.4 Save game and play-session recorder (`kit/save.py`, `tools/record.py`)

- **Save:** `%LOCALAPPDATA%\Maestro\Saved\SaveGames\MaestroSave.sav`, Unreal GVAS (header, custom versions, class
  `/Script/MaestroMeta.PlayerDataSave`, then tagged properties like in 4.2 but with string names instead of name
  indices). Synced through Steam Cloud. `kit/save.py` reads it into plain values, read-only.
- **Contents:** `UnlockedTracks` (custom songs are added automatically), `TrackStats`
  (`<song>_<difficulty>` → `Score`, `EvaluatedMaxScore`, `MaxScore`, `AverageAccuracy`, `NumStars`),
  `TrackPlayCount`, `SelectedTracks`, `SavedPlayParameters`, costumes, batons, venues, achievements, volume.
- **No logs:** the game is a shipping build with logging compiled out, so the save is the only record of a session.
  The per-event stats the game tracks while playing (`ScoreSessionStats`: token / cue / dynamics successes) are not
  saved.
- **Recorder:** snapshot before, snapshot after, diff per song and difficulty. For custom songs it compares the saved
  `MaxScore` with the installed chart (section 2.4) to tell whether the played build is the installed one, and
  reports unscored points. The player's notes go into the same report.

## 6. Chart generation (`kit/chart.py`)

**Per-beat features**:
- onset strength on the beat and half-way to the next;
- level of each band;
- loudness relative to the loudest beat.

**Meter and downbeat**:
- For 4/4 and 3/4 and every phase, the score is the mean "accent" on bar starts minus the mean elsewhere. The accent is the onset strength plus a third of the bass band's rise in dB.
- 3/4 is chosen only when its score is more than 1.5× the 4/4 score.
- `meter` and `downbeat` in the json override detection.

The ground truth is the pattern each base-game Expert chart uses: `Down→Right` = 3/4, `Down→Left` = 4/4.

| Song | Base chart | Detected |
|---|---|---|
| Saint-Saëns, Danse Macabre | 3/4 | 3/4 ✓ (score ratio 2.45) |
| Tchaikovsky, Swan Lake | 4/4 | 4/4 ✓ |
| Vivaldi, Winter | 4/4 | 4/4 ✓ |
| Mozart, Figaro | 4/4 | 4/4 ✓ |
| Mussorgsky, Night on Bald Mountain 1 | 4/4 | 4/4 ✓ |
| Verdi, Dies Irae | 4/4 | 4/4 ✓ |
| Beethoven, 5th Part 1 | 4/4 | 4/4 ✓ |
| Ellington, Caravan (swing) | 4/4 | 4/4 ✓ (ratio 1.25; this set the 1.5 threshold) |
| Orff, O Fortuna | 3/4 | 4/4 ✗ (beat level differs) |
| Prokofiev, Dance of the Knights | mixed (17 vs 20) | 4/4 |

**Gestures**. A bar can be charted at four levels:

| Level | Gestures |
|---|---|
| 0 | one per bar, alternating Down/Up |
| 1 | half bars: Down on 1, Up on 3 |
| 2 | every beat: Down–Left–Right–Up (4/4) or Down–Right–Up (3/4) |
| 3 | every grid step, a quick Down/Up (only with the half-beat grid) |

Each difficulty has a target rate and a highest allowed level:

| | Easy | Medium | Hard | Expert |
|---|---|---|---|---|
| Target gestures/min | 36 | 58 | 85 | 125 |
| Highest level | 1 | 2 | 3 | 3 |

How bars get their level:
- **Adapting to tempo:** a difficulty uses the two levels around its target rate. At 144 BPM, Hard mixes half bars and full patterns; at 76 BPM it mixes full patterns and half beats. The same difficulty feels the same at any tempo.
- **Raising bars:** every active bar starts at the lower level. Two-bar phrases are raised in order of intensity (onset strength plus loudness) until the target is reached.
- **Half beats:** level 3 is only allowed in bars where the off-beats really carry notes: off-beat onsets ≥ 70 % of the on-beat ones and above the song's median. Without this rule, Danse Macabre Expert matched official gestures 52 % of the time instead of 86–89 %.
- **Rests:** beats more than 35 dB below the peak get no gesture.
- **Opening:** every chart opens with a two-hand `(Down,Down)` accent on beat 0, the first audible beat.

**Accents**:
- The strongest beats are chosen: onset + loudness, plus 0.6 for beat 1 and 0.3 for beat 3.
- Two accents are never adjacent.
- The share follows the base game: Easy 36 % two-hand + 8 % one-hand … Expert 14 % + 18 %.
- The loudest get two hands: `(Down,Down)`, `(Up,Up)`, or `(DownLeft,DownRight)` on Left/Right. The rest get `(X,X,X)`.
- Expert marks up to 10 % of plain gestures `Low` in the quietest passages (≤ −12 dB).

**Dynamics**: candidates over 2–8 beats.

| Type | Condition |
|---|---|
| Crescendo / Decrescendo | ≥ 6 dB change, ending at the span's extreme |
| Sustain | a strong onset (≥ 60th percentile) followed by calm beats (≤ 30th percentile), level steady within 4 dB and above −20 dB |
| Contain | quietest quarter, but not silent |

Chosen per type by strength, without overlaps, up to a per-minute cap for each difficulty. Every chart ends with
`Sustain` over the last two beats and a one-step `Cut` (section 3, cut-off). Each dynamics entry uses the anchor and
musicians the template uses most for that type.

**One hand at a time** (section 2.3):
- An accent inside a dynamics span is one-handed `(X,X,X)`, never two-handed.
- Cues are only picked among free beats: not inside a dynamics span, and not on a two-hand gesture's beat.

**Cues**:
- At every bar and half-bar start, compare each band with the previous four beats (rise), and with its median level (prominence, half weight).
- The band with the best score picks a section of that register from the template's own cue names, rotating through them, most used first:

| Band | Sections |
|---|---|
| Low | DoubleBass, Cello, Tuba, Timpani, BassDrum, Bassoon… |
| Low-mid | Viola, Trombone, FrenchHorn, Clarinette, Strings, Brass, Choir… |
| High-mid | Violin2, Violins, Oboe, Trumpet, Woodwinds… |
| Treble | Violin1, Flute, Picolo, Cymbals, Triangle… |

- Unknown names count as low-mid.
- When three or more bands rise at a loud moment: `Tutti`.
- Downbeats get a +2 bonus. Cues stay ≥ 2 beats and 1.5 s apart, capped per minute per difficulty.
- **Choir:** choir sections are never guessed from the register. Each `choir` section start gets a `Choir_Tutti` cue (or the template's choir name) on every difficulty, on the first free beat. Other cues keep ≥ 2 beats away from it.

**Other**:
- **Anchor:** starts at the centre (`Score_400_90`). It turns to the template's anchor for the section being cued, at most every 8 s. VR and flat-screen use separate anchor tables.
- **Flat-screen:** the second half of each 8-bar phrase gets a camera span, cycling through the template's camera anchors.

Result for "From the Heavens (Orchestral Version)" (detected 144 BPM, 4/4, 4:36):

| | Gestures/min | Two-hand | One-hand accents | Soft | Cues | Dynamics |
|---|---|---|---|---|---|---|
| Easy | 37 | 50 | 20 | 0 | 45 | 11 Crescendo + ending |
| Medium | 58 | 70 | 35 | 0 | 58 | 12 Cresc, 1 Decresc + ending |
| Hard | 85 | 54 | 83 | 0 | 74 | 12 Cresc, 12 Sustain, 5 Decresc, 5 Contain + ending |
| Expert | 117 | 59 | 109 | 36 | 75 | same as Hard |

The VR anchor moves 20 times (90°/115°/140°), and the flat-screen anchor 14 times.

## 7. Code review findings fixed

| Problem | Effect | Fix |
|---|---|---|
| `verify` assumed every chart has `ScoreCues` etc. | Templates whose charts lack an array (e.g. Mendelssohn Part 2 Expert) failed every build | Arrays are optional |
| Renaming replaced the template name in *any* name | An external asset whose path contains the template name would have been redirected to a missing package | Only the template's own paths are renamed |
| `fname` split `X_01` into `X` #2 | Wrong name for leading-zero suffixes (FName keeps them whole) | Same rule as FName |
| Missing optional texts kept the template's string-table entries | e.g. Dvořák's description shown for your song | Missing texts become empty |
| Chart patterns were copied (tiled) from the template | Gestures, cues and crescendos unrelated to the music | Generated from the music (section 6) |
| Musicians animated only for the template's length | Musicians froze when the song was longer | Curves are time-warped (section 3) |
| No loudness matching | Custom songs louder or quieter than base songs | Matched to the template (EBU R128) |
| Analysis kept cumulative sums as Python float lists | ~100 MB per band for a 5-minute song | `array('d')` |
| Preview start beyond the song's end | ffmpeg wrote no audio, then a crash | Clamped; default is one third in |
| Short songs / few beats | Crashes in timeline code | Clear error (≥ 30 s, ≥ 16 beats) |
| Pak was written in place, and an open file handle blocked replacing it on Windows | A failed build could leave no pak; a running game gave a cryptic error | Written to `.tmp`, verified, then swapped; reader closed; clear "close Maestro" message |
| One bad song aborted the whole build | | Broken songs are skipped and listed |

After the first in-game test:

| Reported in-game | Cause | Fix |
|---|---|---|
| Gestures off-beat | One tempo per song, while many songs change tempo; tempo picked between two real periodicities | Tempo curve with comb scoring (section 5) |
| Off-beat gestures on Expert | Half-beat gestures in bars without half-beat notes | Level 3 only in subdivided bars |
| Hard as dense as Expert at fast tempos | Fixed level ranges per difficulty | Levels follow the tempo and the target rate |
| Start too early / no signal | First gesture 3–4 beats into the music; quiet intros played during the count-in | Beat 0 = first audible beat, opened by a two-hand Down |
| Gestures after the music ended | Cut-off where the reverb tail fell below −40 dB | Cut-off at the release (section 3) |
| Impossible combinations | Two-hand gestures and cues placed inside dynamics | The base game's rules (section 2.3) |
| Gesture spot always in the middle | One centre anchor | Anchor follows the cued section |
| No choir | No choir template; choir animation came from the template | `choir` sections, choir template, choir curves and cues |
| (from the save game) `EvaluatedMaxScore` 120 short on every custom song | Applause 0.4 s after the cut-off: the concert ended before the cut-off was judged | Applause ≥ 1 s after the cut-off, checked by `verify` (section 2.4) |
| (found building with the section model) a choir song got Danse Macabre, which has no choir | The choir counted a fixed 0.3 against near-100 % shares of the other sections | Choir songs choose among choir templates only |
| (review) optional detection / beat tracking raising anything but ImportError (CUDA out of memory, DLL load errors) | The whole build stopped | Caught: the song builds without it, with a message; tested by forcing a failure |
| (review) transformers 4.x installs (`encoder.layer` instead of `layers`) | Detection crashed | Both layouts |
| (review) bar phase anchored at the first downbeat, which can sit in a quiet intro that gets cut | Every bar start a beat off | Anchored at a mid-song downbeat of the majority phase |
| (review) recorder said "played an older build" after a run that didn't beat the saved one | Misleading A/B reports | Unchanged stats are reported as "from an earlier run" |
| (review) piano / harp (raw AudioSet) needed 0.3 to count as present | Practically never cued | Their old 0.02 threshold |
| (review) editor accepted requests from any website; re-read every song (ffprobe) per audio request; bad ranges got 206 | Other pages could change settings / start builds; slow seeking | Origin / Host check (403), cached song list, 416 |
| (review) silent re-detection after updates; stale detection caches kept per audio version | Looked like a hang; build/ grew | Message whenever detection runs; caches of older audio versions are removed |
| (found testing that fix) a file that ends abruptly left no room for the applause | `verify` rejected the song, so the build skipped it | 3 s of silence after the music (`song.TAIL`); tested with a 45 s excerpt cut mid-music |

## 8. Tests performed

- `kit/uasset.py`: load + save of 241 cooked packages (two complete songs, previews, all string tables). All byte-identical, and every export's property list parses.
- Chart item encoders: all 731 chart arrays of the 80 base charts (VR + flat) decoded and re-encoded with the builder's encoders → **byte-identical**.
- `kit/verify.py` rules: no false positives on any base chart (two base camera spans have begin = end, so equal is allowed).
  Negative test: verifying against an empty base pak reports every base-game reference missing.
- `kit/pak.py`: written paks read back identically. The index, path-hash index and directory index SHA-1s and all path
  hashes are valid under the same checks that pass on the official pak.
- End-to-end:
  - **From the Heavens:** the FLAC with `song.json` builds.
  - **Drop-in:** an MP3 with a Japanese title tag, passed on the command line like a file dropped on `build.bat`, got id `Nightsong`, was detected as 3/4 (Danse Macabre excerpt) and charted Down–Right–Up.
  - **No tags:** an untagged OGG got `WinterTest` from its file name.
  - **Result:** all three went into one verified pak. A rebuild without changes took 1.4 s (cache).
- Musician warp: the template's music start (4.1 s) maps onto the new first beat (6.3 s), and the last keys land at the new song's end. Values unchanged.
- Textures: rebuilding the game's `T_Unknown_Wellerman` through `make_texture` with its own pixels gives **byte-identical**
  files. A 512×512 clone has its payload offset on the pixels and its skip offset on the closing `None`; `verify`
  checks both for every texture in the pak.
- Covers:
  - **Embedded art:** the FLAC's embedded album art (*Growing Light*) was decoded back out of the built texture and is correct, including colour order.
  - **No art:** an audio file without art keeps the template cover.
  - **Wide image:** a 640×360 `<song>.composer.png` is center-cropped to 256×307.
- Chart generator: `tools/evaluate.py` against 8 base songs (section 5.1).
- Scoring formula: `tools/record.py --check` reproduces the game's saved `MaxScore` of two base charts. The recorder's
  report, run on the real save, flags the 120 unscored points of the custom song and that the installed build
  (max 16430) differs from the one played (16440).
- `verify` on the build from before the applause fix reports "cut-off too close to the applause" for all 8 charts;
  the fixed build passes.
- Save reader: the real `MaestroSave.sav` parses completely (all 18 properties, maps of structs, sets, arrays).
- Instrument recognition: choir sections and cue families against the official charts (section 5.2).
- Editor (in a browser):
  - **Display:** timeline, lanes and detection render, with HTTP range requests for seeking.
  - **Editing:** dragging sections writes `choir` / `sections` into the song's json. "Save & build" runs the build, and the marked choir and drum sections become cues at their starts on **all four** difficulties (reserved before dynamics and two-hand gestures).
  - **Library:** disabling writes `"enabled": false` and the build skips the song; with every song disabled the build removes the pak.
  - **Upload:** files land in `songs/`. Duplicates and non-audio files are refused, and a crafted `../../escape.ogg` stays inside `songs/`.
- Choir: a build with `"choir": "1:00-1:30, 3:10-3:40"` picks `Prokofiev_BattleIce`. `Choir_Tutti` cues land at both entrances, and the choir `Idle` curve has exactly the four key pairs of the two sections.
- **In-game** (Steam, gaming PC, several songs): the pak loads from `~mods`, and the songs appear with title, composer and cover. Music plays. The feedback on gameplay feel led to the fixes in section 7.

## 9. Open questions

- What is `HashSignature`, and does the game check it? (Songs play with the template's value.)
- What does the game do with a `None` leaderboard or achievement tag at the end of a song?
- Does `TrackStats` keep the best run or the last one?
- Dvořák Hard/Expert put their cut-off on the last grid index, after the applause: is it ever scored there?

## 10. Using the library

```python
from kit.pak import PakReader
from kit.uasset import Package, export_props, get

base = PakReader(r'...\Maestro\WindowsNoEditor\Maestro\Content\Paks\pakchunk0-WindowsNoEditor.pak')
p = 'Maestro/Content/Scores/Vivaldi_Winter/Score_Vivaldi_Winter_Easy'
pkg = Package(base.read(p + '.uasset'), base.read(p + '.uexp'))
props, native_tail = export_props(pkg, 0)
print([(x.name, x.type, len(x.value)) for x in props])
```
