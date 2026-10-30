"""Which instrument family to point at, learned from the base game's charts (tools/train_cues.py).

Features of a candidate family at a cue time come from the instrument detection; the weights are a small linear
model (kit/cue_model.json). Pure Python at build time.
"""
import json
from pathlib import Path

from .chart import FAMILIES, FAMILY_OF
from .detect import at

PATH = Path(__file__).with_name('cue_model.json')
FAMILY_LIST = list(FAMILIES)
FEATURES = ['after', 'before', 'now', 'rise', 'top_after', 'raw_after', 'share', 'mean'] + [f'is_{f}' for f in FAMILY_LIST]


def candidates(det, names):
    """Families the template can be cued to and the detection knows (choir needs a choir cue name)."""
    have = {FAMILY_OF.get(n) for n in names}
    return [f for f in FAMILY_LIST if f in have and f in det['families'] and det['families'][f]]


def prepare(det):
    """Per-song normalisation: each family relative to its own 95th percentile; presence over the whole song."""
    prep = {'det': det, 'half': det.get('win', 10.24) / 2, 'scale': {}, 'share': {}, 'mean': {}}
    for f, s in det['families'].items():
        if not s: continue
        scale = max(0.05, sorted(s)[int(0.95 * (len(s) - 1))])
        prep['scale'][f] = scale
        prep['share'][f] = sum(v / scale >= 0.5 for v in s) / len(s)
        prep['mean'][f] = sum(s) / len(s) / scale
    return prep


def features(prep, f, t):
    det, h, sc = prep['det'], prep['half'], prep['scale'][f]
    after, before, now = at(det, f, t + h) / sc, at(det, f, t - h) / sc, at(det, f, t) / sc
    top = max(at(det, g, t + h) / prep['scale'][g] for g in prep['scale'])
    return [after, before, now, after - before, float(after >= top), at(det, f, t + h), prep['share'][f], prep['mean'][f]] + \
           [float(f == g) for g in FAMILY_LIST]


_weights = None


def weights():
    global _weights
    if _weights is None:
        data = json.loads(PATH.read_text()) if PATH.exists() else None
        _weights = data['weights'] if data and data['features'] == FEATURES else []
    return _weights


def scores(prep, fams, t):
    """{family: learned score} at time t (higher = more likely the designers would point there); {} if untrained."""
    w = weights()
    if not w: return {}
    return {f: sum(a * b for a, b in zip(w, features(prep, f, t))) for f in fams}
