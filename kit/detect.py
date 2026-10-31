"""Which instruments play when: an AudioSet model (AST, via Hugging Face transformers) over the song in 10 s windows,
and a small section model on top of it, trained on when the base game's musicians play (tools/train_sections.py).
Optional: needs the environment from setup.bat; without it the build falls back to frequency-band cues.

Result per song: {'hop': s, 'start': s, 'families': {family: [activity per hop]}, 'audioset': {...}}. The model output
is cached: AudioSet family probabilities as json, one embedding per window next to it (.npy).
"""
import json, os
from pathlib import Path

from . import audio

MODEL = 'MIT/ast-finetuned-audioset-10-10-0.4593'
# 10.24 s windows (what the model is trained on; shorter ones padded with silence lost most of the choir) every 1 s.
RATE, WIN, HOP = 16000, 10.24, 1.0
ON, OFF = 0.5, 0.3  # section model activity: plays from ON, stops below OFF (ON per family from training)
LAYERS = (4, 8, 12)  # embedding = mean token of these transformer layers + the pooled output (4 x 768)
SECTION_MODEL = Path(__file__).with_name('section_model.json')

# Instrument families -> AudioSet classes (names as in the model's labels).
LABELS = {
    'choir': ('Choir', 'Chant', 'Singing', 'Vocal music', 'Male singing', 'Female singing'),
    'timpani': ('Timpani',),
    'drums': ('Drum', 'Drum kit', 'Snare drum', 'Bass drum', 'Drum roll', 'Percussion'),
    'cymbals': ('Cymbal', 'Crash cymbal', 'Hi-hat', 'Gong'),
    'piano': ('Piano', 'Electric piano', 'Harpsichord', 'Keyboard (musical)'),
    'harp': ('Harp',),
    'bass': ('Double bass', 'Bass guitar'),
    'strings': ('Bowed string instrument', 'String section', 'Violin, fiddle', 'Cello', 'Pizzicato'),
    'brass': ('Brass instrument', 'French horn', 'Trumpet', 'Trombone'),
    'woodwinds': ('Wind instrument, woodwind instrument', 'Flute', 'Clarinet', 'Oboe', 'Bassoon'),
    'saxophone': ('Saxophone',),
    'mallets': ('Marimba, xylophone', 'Glockenspiel', 'Vibraphone'),
}


def available():
    try:
        import torch, transformers  # noqa: F401
        return True
    except Exception:  # not only ImportError: a broken install can fail loading its DLLs (OSError)
        return False


def beats_available():
    try:
        import beat_this  # noqa: F401
        return True
    except Exception:
        return False


def cached(cache, hop=HOP):
    """Whether analyse() has the model output for this song cached (else it runs the model: minutes on a CPU)."""
    if not (cache.exists() and cache.with_suffix('.npy').exists()): return False
    return json.loads(cache.read_text()).get('hop') == hop


def beats(src, cache):
    """(beats, downbeats) in seconds from the neural beat tracker beat_this (CPJKU, MIT; setup.bat installs it),
    cached in `cache` (json). On the base game's songs 87 % of its beats sit on the official grid, 77 % of the kit's
    own tracker's (tools/compare_beats.py)."""
    if cache.exists(): return tuple(json.loads(cache.read_text()))
    import numpy as np
    from beat_this.inference import Audio2Beats
    pcm = np.frombuffer(audio.decode(src, 1, rate=22050)[0].tobytes(), dtype=np.float32)
    b, d = Audio2Beats('final0', device())(pcm, 22050)
    out = ([round(float(x), 4) for x in b], [round(float(x), 4) for x in d])
    cache.write_text(json.dumps(out))
    return out


def device():
    import torch
    return 'cuda' if torch.cuda.is_available() else 'cpu'


def load():
    """Model and feature extractor (downloaded once into the Hugging Face cache), on the GPU when there is one."""
    from transformers import ASTFeatureExtractor, ASTForAudioClassification
    model = ASTForAudioClassification.from_pretrained(MODEL).eval().to(device())
    return ASTFeatureExtractor.from_pretrained(MODEL), model


def analyse(src, cache, hop=HOP):
    """Raw model output for audio file `src`: (AudioSet result dict, embeddings [windows, 3072] float16), cached in
    `cache` (json) and `cache`.npy."""
    import numpy as np
    emb_path = cache.with_suffix('.npy')
    if cached(cache, hop): return json.loads(cache.read_text()), np.load(emb_path)
    if src is None: raise FileNotFoundError(f'{cache}: no detection cached')
    import torch
    torch.set_num_threads(os.cpu_count() or 4)
    extractor, model = load()
    dev = device()
    index = {name: i for i, name in model.config.id2label.items()}
    columns = {f: [index[n] for n in names if n in index] for f, names in LABELS.items()}
    taken = {}
    ast = model.audio_spectrogram_transformer
    layers = getattr(ast, 'layers', None) or ast.encoder.layer  # transformers 5.x / 4.x
    for n in LAYERS:  # capture the token states of these layers on the way through
        layers[n - 1].register_forward_hook(
            lambda mod, inp, out, n=n: taken.__setitem__(n, out[0] if isinstance(out, tuple) else out))
    pcm = np.frombuffer(audio.decode(src, 1, rate=RATE)[0].tobytes(), dtype=np.float32)
    starts = range(0, max(1, int((len(pcm) / RATE - WIN) / hop) + 1))
    probs, embs, batch = [], [], 32 if dev == 'cuda' else 8
    with torch.inference_mode(), torch.autocast(dev, enabled=dev == 'cuda'):
        for i in range(0, len(starts), batch):
            clips = [pcm[int(s * hop * RATE):int((s * hop + WIN) * RATE)] for s in starts[i:i + batch]]
            x = extractor(clips, sampling_rate=RATE, return_tensors='pt')['input_values'].to(dev)
            out = model.audio_spectrogram_transformer(x)
            probs.append(torch.sigmoid(model.classifier(out.pooler_output)).float().cpu().numpy())
            embs.append(torch.cat([taken[n][:, 2:].mean(1) for n in LAYERS] + [out.pooler_output], 1).float().cpu().numpy())
    p, emb = np.concatenate(probs), np.concatenate(embs).astype(np.float16)
    raw = {'hop': hop, 'start': WIN / 2, 'win': WIN, 'model': MODEL,
           'families': {f: [round(float(v), 4) for v in p[:, cols].max(axis=1)] for f, cols in columns.items() if cols}}
    np.save(emb_path, emb)
    cache.write_text(json.dumps(raw))
    return raw, emb


def section_model():
    return json.loads(SECTION_MODEL.read_text()) if SECTION_MODEL.exists() else None


def section_activity(emb, w, audioset):
    """{family: [activity 0..1 per window]} from the embeddings with the trained section model `w`; families listed
    in w['calib'] from their calibrated AudioSet probability instead (better for rare families), in w['raw'] the
    AudioSet probability as it is (no usable level could be learned)."""
    import numpy as np
    c0, c1 = w['cols']
    x = (emb[:, c0:c1].astype(np.float32) - np.array(w['mean'], np.float32)) / np.array(w['std'], np.float32)
    p = 1 / (1 + np.exp(-(x @ np.array(w['W'], np.float32) + np.array(w['b'], np.float32))))
    for f in w.get('raw', []):
        p[:, w['families'].index(f)] = audioset[f]
    for f, c in w.get('calib', {}).items():
        q = np.clip(np.array(audioset[f], np.float32), 1e-4, 1 - 1e-4)
        p[:, w['families'].index(f)] = 1 / (1 + np.exp(-(((np.log(q / (1 - q)) - c['mean']) / c['std']) * c['W'] + c['b'])))
    return {f: [round(float(v), 4) for v in p[:, k]] for k, f in enumerate(w['families'])}


def detect(src, cache, hop=HOP):
    """Which families play when in audio file `src` (cache: see analyse). 'families' = the section model's activity
    when kit/section_model.json exists (the AudioSet probabilities otherwise); 'audioset' = the raw probabilities."""
    raw, emb = analyse(src, cache, hop)
    w = section_model()
    if not w: return dict(raw, audioset=raw['families'])
    return dict(raw, audioset=raw['families'], families=section_activity(emb, w, raw['families']), activity=True,
                auc=w['auc_unseen'], on=w.get('on', {}), raw_families=w.get('raw', []))


def plays_from(det, family):
    """Activity level from which `family` counts as playing (per family, trained; ON without one)."""
    return det.get('on', {}).get(family, ON)


def p95(series):
    """95th percentile of a family's level: how strong it gets in its loud parts (0 for an empty series)."""
    return sorted(series)[int(0.95 * (len(series) - 1))] if series else 0.0


def heard(det):
    """{family: share of the song in which it plays}."""
    level = lambda f: plays_from(det, f) if det.get('activity') else 0.3
    return {f: sum(v >= level(f) for v in s) / max(1, len(s)) for f, s in det['families'].items()}


def reliable(det, family, min_auc=0.75):
    """Whether the section model finds `family` well enough on songs it has never seen to drive the musicians."""
    return det.get('auc', {}).get(family, 0.0) >= min_auc


def at(det, family, t):
    """Probability of `family` at time t (seconds, song time); 0 outside the analysed range."""
    series = det['families'].get(family)
    if not series: return 0.0
    i = round((t - det['start']) / det['hop'])
    return series[min(max(i, 0), len(series) - 1)]


def rise(det, family, t):
    """How much `family` enters at time t: the window just after t minus the window just before it."""
    half = det.get('win', WIN) / 2
    return at(det, family, t + half) - at(det, family, t - half)


def entrance(det, family, t):
    """Time near t (-4 .. +8 s, whole seconds) where `family` enters most clearly."""
    return max((t + k for k in range(-4, 9)), key=lambda x: rise(det, family, x))


def sections(det, family, on=None, off=None, min_len=4.0, gap=3.0):
    """[(start, end)] seconds where `family` plays: hysteresis on the activity, short gaps merged, short bits dropped.
    Without the section model (raw AudioSet probabilities, small inside a full orchestra) the thresholds are 0.05 /
    0.025, which matched the official choir animation of Verdi's Dies Irae best (79 % overlap)."""
    if on is None: on, off = (plays_from(det, family), OFF / ON * plays_from(det, family)) if det.get('activity') else (0.05, 0.025)
    out, start = [], None
    for i, v in enumerate(det['families'].get(family, [])):
        t = det['start'] + i * det['hop']
        if start is None and v >= on: start = t - det['hop'] / 2
        elif start is not None and v < off:
            out.append((start, t)); start = None
    if start is not None: out.append((start, det['start'] + len(det['families'][family]) * det['hop']))
    merged = []
    for s, e in out:
        if merged and s - merged[-1][1] < gap: merged[-1] = (merged[-1][0], e)
        else: merged.append((s, e))
    return [(max(0.0, s), e) for s, e in merged if e - s >= min_len]
