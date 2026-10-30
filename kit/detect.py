"""Which instruments play when: an AudioSet tagger (AST, via Hugging Face transformers) over the song in short
windows. Optional: needs the environment from setup.bat; without it the build falls back to frequency-band cues.

Result per song: {'hop': s, 'start': s, 'families': {family: [probability per hop]}}, cached as json.
"""
import json, os

from . import audio

MODEL = 'MIT/ast-finetuned-audioset-10-10-0.4593'
# 10.24 s windows (what the model is trained on; shorter ones padded with silence lost most of the choir) every 2 s.
RATE, WIN, HOP = 16000, 10.24, 2.0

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
    except ImportError:
        return False


def load():
    """Model and feature extractor (downloaded once into the Hugging Face cache)."""
    from transformers import ASTFeatureExtractor, ASTForAudioClassification
    return ASTFeatureExtractor.from_pretrained(MODEL), ASTForAudioClassification.from_pretrained(MODEL).eval()


def detect(src, cache):
    """Family probabilities over time for audio file `src`; cached in `cache` (json)."""
    if cache.exists():
        return json.loads(cache.read_text())
    import numpy as np, torch
    torch.set_num_threads(os.cpu_count() or 4)
    extractor, model = load()
    index = {name: i for i, name in model.config.id2label.items()}
    columns = {f: [index[n] for n in names if n in index] for f, names in LABELS.items()}
    pcm = np.frombuffer(audio.decode(src, 1, rate=RATE)[0].tobytes(), dtype=np.float32)
    starts = range(0, max(1, int((len(pcm) / RATE - WIN) / HOP) + 1))
    probs = []
    with torch.inference_mode():
        for i in range(0, len(starts), 8):
            clips = [pcm[int(s * HOP * RATE):int((s * HOP + WIN) * RATE)] for s in starts[i:i + 8]]
            x = extractor(clips, sampling_rate=RATE, return_tensors='pt')
            probs.append(torch.sigmoid(model(**x).logits).numpy())
    p = np.concatenate(probs)
    result = {'hop': HOP, 'start': WIN / 2, 'win': WIN, 'model': MODEL,
              'families': {f: [round(float(v), 4) for v in p[:, cols].max(axis=1)] for f, cols in columns.items() if cols}}
    cache.write_text(json.dumps(result))
    return result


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


def sections(det, family, on=0.05, off=0.025, min_len=4.0, gap=3.0):
    """[(start, end)] seconds where `family` plays: hysteresis on the probability, short gaps merged, short bits dropped.
    Thresholds are low because instruments inside a full orchestra get small probabilities; for the choir 0.05
    matched the official choir animation of Verdi's Dies Irae best (79 % overlap)."""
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
