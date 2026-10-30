# Technical notes

How Maestro stores songs, what the kit changes, and the binary formats it reads and writes.
Everything here was reverse-engineered from the shipped game files (Steam build, `Maestro-Win64-Shipping.exe`
4.27.2.0, exe dated 2026-08-10). Items marked **unverified** are inferred and have not been confirmed in-game.

## 1. The game

| | |
|---|---|
| Engine | Unreal Engine 4.27.2 (from the exe version info) |
| Content | One pak: `WindowsNoEditor/Maestro/Content/Paks/pakchunk0-WindowsNoEditor.pak` (~2.2 GB, 25,146 files) |
| Pak format | Version 11, **unencrypted** index and entries, zlib compression, no `.sig` signature files |
| Packages | Cooked, split `.uasset`/`.uexp`, **unversioned header but tagged properties** (property names and types are stored, so they can be parsed without the game's class definitions) |
| No IoStore | No `.utoc`/`.ucas`, so plain paks are all that's needed |

### DLC and content discovery

`Maestro/Config/DefaultGame.ini` (inside the pak) contains:

```ini
+PrimaryAssetTypesToScan=(PrimaryAssetType="ContentPackage",AssetBaseClass=/Script/MaestroMeta.ContentPackage,...,Directories=((Path="/Game")),...)
[Maestro/DLCToAssetName]
+DLCMap=Maestro_DLC_Barbarian=pakchunk1-
...
+DLCMap=Maestro_DLC_AOT=pakchunk8-
```

DLCs are additional `pakchunkN` files. Each ships a `ContentPackage` asset (`DA_Content_<DLC>`, with a
`DLCKey` such as `Maestro_DLC_Live`). However `Maestro/AssetRegistry.bin` in the base pak **already lists every
DLC asset**, so the asset manager finds packages through that registry. A mod can't simply drop in a new
`ContentPackage`: it would not be in the registry. Hence the kit overrides an existing list asset instead (section 3).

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

Using `/Game/Scores/Vivaldi_Winter/` as example (classes from `/Script/MaestroMeta`, `/Script/MaestroGameplay`,
`/Script/MaestroMusicians`):

| Asset | Class | Notes |
|---|---|---|
| `DA_Track_<Song>` | `TrackAsset` | `Easy/Medium/Hard/Expert` (→ map assets), `OrchestraConfigAsset`, `Name`, `Composer`, `ComposerDescription`, `Year`, `Description` (FText from string table `ST_Scores_BaseGame`), `TrackPreview`, `ScoreImage`, `CardImage`, `LoudnessNRT` (soft refs) |
| `Map_<Song>_<Diff>` | `MaestroMapAsset` | `Score`, `FlatScreenScore`, `OrchestraScore` (soft refs), `AchievementTag_FiveStars`, `LeaderboardTag` (GameplayTag), `ScoringKey`, `Key` (names, used for saves), `Name`, `Icon`, `bIsReleased`, `bUnlockedByDefault`, `bUnlockedByDefault_Switch` |
| `Score_<Song>_<Diff>`, `FlatScreen/Score_<Song>_Flat_<Diff>` | `ScoreAsset` | The chart, see below. VR and flat-screen have separate charts. |
| `ScoreSoundAsset/<Song>` | `SoundWave` | The music, 48 kHz stereo Ogg Vorbis stored inline |
| `ScoreSoundAsset/FailMode_*` | `SoundWave` | "Orchestra falls apart" version, crossfaded in by the cue (`Fade` parameter) |
| `ScoreSoundAsset/*_Cue` | `SoundCue` | Mixer + two `ParamCrossFade` nodes (`Fade`, `Roto`) over two wave players (music, fail mode); has `Duration` |
| `ScoreSoundAsset/ASY_*` | `LoudnessNRT` (AudioSynesthesia) | Precomputed loudness analysis of the music |
| `/Game/Scores/AllTracks_Preview/PREVIEW_<Song>` | `SoundWave` | ~11 s mono menu preview |
| `Orchestra_Config/DA_Orchestra_*`, `DA_VenueConfig_*` | `OrchestraConfigAsset`, venue config | Which musicians sit where |
| `Musicians/OrchestraScore_<Song>` | | References per-instrument score assets |
| `Musicians/<Instr>/<Instr>Score` | `StringScoreAsset` etc. | `CursorCurve`, `PitchCurve`, `IdleCurve`, `LookAtCurve` (+ `NotesFrequency`, `Amplitude` for winds/percussion) |
| `Musicians/<Instr>/<Instr>_Cursor` … | `CurveFloat` | Animation curves (rich curve keys) driving the musicians |

### `ScoreAsset` (the chart)

| Property | Type | Meaning |
|---|---|---|
| `Sound` | soft ref | The `SoundCue` |
| `Beats` | `float[]` | Time in seconds of every beat the player conducts. Beats 0–7 are a **count-in** at a steady tempo before the music; the audio contains matching silence (Vivaldi: 6.1 s silence, beat 8 at 6.29 s). Beats continue past the end of the music. |
| `NumInitialBeatsToSkip` | int | `8` in every base-game score: the count-in length |
| `ApplauseTime` | float | Roughly when the sound ends |
| `ScoreBeats` | `ScoreBeat[]` | `BeatIndex`, `Tokens` (byte array, values 0–5), `TokenType` (byte 0/1/2). Gesture prompts on beats. Easy is sparse (Vivaldi: 92 items), Expert is nearly every beat (443). Tokens cycle 1,2,3,0 in Expert (looks like 4/4 beat positions); `TokenType 2` carries multi-token groups such as `(1,1,1)` or `(4,5)`. **Exact meaning unverified.** |
| `ScoreDynamics` | `ScoreDynamics[]` | `DynamicsType` (`EDynamicsType::Crescendo`, `Decrescendo`, `Sustain`, `Contain`, `Cut`), `Instrument` (name such as `Score_400_90`), `MusicianIds` (names), `BeatIndexBegin`, `BeatIndexEnd`. Every score ends with `Sustain` followed by a one-beat `Cut` (the final cut-off). |
| `ScoreInstruments` | `ScoreInstrument[]` | `BeatIndexBegin`, `Instrument`: which group is in focus from that beat on |
| `ScoreCues` | `ScoreCue[]` | `BeatIndex`, `Instrument` (section names like `Violin2`, `Harpsichord`, `Strings`, `Violins`, `Tutti`): "point at this section" prompts |
| `HashSignature` | string | 32 hex chars, an MD5-sized hash. Doesn't match MD5 of any single property or of the export data. **Purpose unknown**; the kit keeps the template's value. |

## 3. What the mod does

One pak, `MaestroCustomSongs_P.pak`, placed in `Content/Paks/~mods/`:

- The `_P` suffix gives the pak patch priority over the base pak (UE4 pak ordering), and UE4 scans
  `Content/Paks/` recursively, so `~mods/` works. **Unverified for this game.**
- It contains a modified copy of `/Game/LEVEL/Teatro/DA_Tracks` with one soft path appended per custom song.
  This is the only base-game asset overridden, and the reason all songs must share one pak.
- Each song lives under `/Game/Mods/<id>/…`, a clone of the template song folder plus its preview.

### Building a song (`kit/song.py`)

1. **Clone.** Every package under `/Game/Scores/<Template>/` and the template's preview is read from the base pak.
   In each name map: `<Template>` → `<id>`, `/Game/Scores/<id>/` → `/Game/Mods/<id>/`, preview path → `/Game/Mods/<id>/PREVIEW_<id>`.
   Achievement and leaderboard gameplay tags are renamed to `None`. That keeps custom songs from posting to the
   template's Steam leaderboard, or creating new ones. **Effect of a `None` tag in-game is unverified.**
   The package GUID is replaced with `md5(new package name)`.
2. **Audio** (ffmpeg): pad the start so the first music beat falls after 8 count-in beats, then encode 48 kHz stereo Vorbis (`-q:a 6`).
   Also encode a fail-mode variant (`vibrato=f=4:d=0.6`, same length) and a 12 s mono preview with fades.
   SoundWave `Duration`, `TotalSamples` (= last Ogg granule position), `NumChannels` and `SampleRate` are updated,
   and `SoundCue.Duration` too.
3. **Beat map**, see section 5.
4. **Chart**: `Beats` = count-in + music beats + 16 extrapolated tail beats. The template's `ScoreBeats`,
   `ScoreCues`, `ScoreInstruments` and `ScoreDynamics` are split into a *body* (beat 8 up to 8 beats before the
   template's `Cut`) and an *ending*. The body is tiled in whole bars (multiple of 4 beats) over the new body and cut off where it no longer fits.
   The ending is shifted so the template's `Cut` lands on the new cut beat. All four difficulties and both VR and flat-screen charts get this treatment.
5. **Loudness**: recomputed from the encoded music (section 4.6), scaled so its peak energy matches the template's.
6. **Texts**: `TrackAsset` and `MaestroMapAsset` texts become culture-invariant FText literals (no string table).
   `bIsReleased` / `bUnlockedByDefault*` are set to true.
7. **Verify** (`kit/verify.py`): every package in the new pak parses and round-trips byte-exact. Every `/Game/…`
   name resolves to a package in the mod pak or the base pak. Each inline audio payload offset points at `OggS`.
   Beats strictly increase, and every chart index is within `Beats`. A failing pak is deleted.

## 4. Binary formats

All little-endian. `FString` = `int32 len` (incl. NUL; negative = UTF-16 code units) + bytes.
`FName` in packages = `int32 index into name map` + `int32 number` (number `n>0` renders as `name_{n-1}`).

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
`SerialOffset` (absolute in uasset+uexp) and `bulkDataStartOffset`. `kit/uasset.py` keeps the rest of the
header as raw bytes and patches those fields.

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

`ArrayProperty` of structs: `i32 count`, then one inner tag (`name, "StructProperty", size of all elements, 0, structName, guid, 0`),
then the elements, each a tagged list ending in `None`. Native structs such as `RichCurveKey` are binary and stay untouched.

### 4.3 FText

String-table text (as shipped): `u32 flags | i8 historyType 11 | FName tableId | FString key`.
The kit writes **culture-invariant** text: `u32 flags=2 | i8 -1 | u32 hasString=1 | FString text`.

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

- Encoded entry (uncompressed): `u32 bits` (bit31 offset fits u32, bit30 size fits u32, bit29 compressed size fits u32,
  bits 23–28 compression method, 6–21 block count, 0–5 block size), then offset and size.
- Path-hash index: `i32 n + {u64 hash, i32 encodedOffset}`, then a "pruned" directory index (the kit writes the full one).
  The hash is **FNV-1a 64 over the lower-cased path as UTF-16LE, with offset basis `0xcbf29ce484222325 + seed`**.
  Verified against 500 entries of the official pak.
- Full directory index: `i32 nDirs + {FString dir ("Maestro/Content/X/", root "/"), i32 n + {FString file, i32 encodedOffset}}`.
  Every parent directory appears, with an empty file map.
- Footer, 221 bytes: `guid[16] 0 | u8 encryptedIndex 0 | u32 0x5A6F12E1 | u32 11 | i64 indexOffset | i64 indexSize | sha1(index) | 5 × char[32] compression names`.

## 5. Beat detection (`kit/audio.py`)

Stdlib-only. ffmpeg decodes to 11,025 Hz.

1. **Onset envelope**: four bands (low-pass 200 Hz, band-pass 500 Hz and 1.6 kHz, high-pass 3.5 kHz) via an ffmpeg
   filter graph. Per band, log-energy in 46 ms windows every 23 ms. Sum of positive differences across bands,
   minus a 0.5 s moving average, normalised.
2. **Tempo**: autocorrelation over 45–200 BPM, weighted by a log-normal prior around 100 BPM (or `bpm_hint`, with a narrower prior).
3. **Beats**: dynamic-programming tracker (Ellis 2007, tightness 100) that allows gaps from half to twice the period, so it follows tempo drift.
4. **Count-in** spacing = one beat period, or two if the beat is faster than 0.45 s (base-game count-ins are 0.5–0.8 s apart).
5. **End of music** = last 10 ms frame within 40 dB of peak energy. The cut beat is the first beat at or after (end − half a period).
   Missing beats up to it are extrapolated.

Accuracy against the game's hand-authored beat maps (share of detected beats within ±70 ms of a real one):

| Song | Detected | Reference | Within ±70 ms |
|---|---|---|---|
| Vivaldi, Winter (with `bpm_hint` 150) | 161.5 BPM, 516 beats | 161.5 BPM, 512 beats | 91 % |
| Vivaldi, Winter (no hint) | 80.7 BPM (half-time) | | 92 % |
| Dvořák, New World (strong rubato) | 136 BPM | 140.7 BPM | 65 % |

`beat_check.ogg` (music + clicks) lets you check the result by ear, and `beats_file` replaces detection entirely.

## 6. Tests performed

- `kit/uasset.py`: load + save of 241 cooked packages (two complete songs, previews, all string tables). All byte-identical, and every export's property list parses.
- `kit/pak.py`: writes paks that read back identically, with index, path-hash index and directory index SHA-1s
  and all path hashes valid under the same checks that pass on the official pak.
- `kit/verify.py`: runs after each build. As a negative test, verifying against an empty base pak reports all 72 base-game references as missing.
- **Not yet tested in the running game.**

## 7. Open questions

- Does the game mount paks from `Paks/~mods/`? (Fallback: put the pak directly in `Paks/`.)
- What is `HashSignature`, and does the game check it?
- What does the game do with a `None` leaderboard or achievement tag at the end of a song?
- What do the `Tokens` / `TokenType` values in `ScoreBeats` mean exactly? Knowing that would allow generating
  gestures from the music instead of tiling the template's.
- Custom covers would need cooked `Texture2D` assets (not implemented; the template's cover is reused).

## 8. Using the library

```python
from kit.pak import PakReader
from kit.uasset import Package, export_props, get

base = PakReader(r'...\Maestro\WindowsNoEditor\Maestro\Content\Paks\pakchunk0-WindowsNoEditor.pak')
p = 'Maestro/Content/Scores/Vivaldi_Winter/Score_Vivaldi_Winter_Easy'
pkg = Package(base.read(p + '.uasset'), base.read(p + '.uexp'))
props, native_tail = export_props(pkg, 0)
print([(x.name, x.type, len(x.value)) for x in props])
```
