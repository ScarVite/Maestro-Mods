"""Train the section model: which instrument families play when, learned from the base game's own musicians.

Every musician in a base song has a hand-animated `Idle` curve (0 = playing, 1 = resting), so each song says per
instrument when it plays. Labels per family and 10 s window = the share of the window in which any musician of that
family plays (families without musicians on stage count as silent). Features = the AST embeddings that
tools/detect_base.py caches. Model = one logistic regression per family on the standardised embeddings, plain numpy.

Scored fairly with leave-one-song-out (trained without the song it is tested on), against the AudioSet probabilities
used before: ROC AUC per family (0.5 = chance, 1 = perfect). Families where the AudioSet probability does better on
unseen songs (rare ones, few songs to learn from) keep it, calibrated to the same 0..1 activity scale.
Weights go to kit/section_model.json.

  .venv\\Scripts\\python tools/train_sections.py          (needs tools/detect_base.py first)
"""
import json, re, struct, sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / 'tools'))
from detect_base import base_songs
from maestro_mods import GAME_PAK, find_game
from kit import chart, detect, pak, song as songlib
from kit.uasset import read_props

FAMILIES = list(detect.LABELS)
# the pooled output of the embedding: best on unseen songs in a pilot (AUC 0.87; layer 4 / 8 / 12 means 0.81-0.85)
COLS = (2304, 3072)


def curve(pkg):
    props, _ = songlib.export_props(pkg, 0)
    v = songlib.get(read_props(pkg, songlib.get(props, 'FloatCurve').value)[0], 'Keys').value
    return [struct.unpack_from('<ff', v, 53 + 27 * k + 3) for k in range(struct.unpack_from('<i', v)[0])]


def playing(keys, ts):
    """Idle < 0.5 at times ts (linear between keys; constant before the first and after the last key)."""
    t, v = np.array([k[0] for k in keys]), np.array([k[1] for k in keys])
    return np.interp(ts, t, v) < 0.5


def labels(pkgs, n, hop, win):
    """[n windows, families] share of each window in which the family plays."""
    ts = np.arange(0, (n - 1) * hop + win, 0.25)
    play = np.zeros((len(ts), len(FAMILIES)), bool)
    for path, pkg in pkgs.items():
        m = re.search(r'/Musicians/(?:.*/)?([^/]+)_Idle$', path)
        if not m: continue
        keys = curve(pkg)
        if not keys: continue
        p = playing(keys, ts)
        for f in chart.musician_families(m.group(1)):
            play[:, FAMILIES.index(f)] |= p
    out = np.zeros((n, len(FAMILIES)))
    for i in range(n):
        sel = (ts >= i * hop) & (ts < i * hop + win)
        out[i] = play[sel].mean(0)
    return out


def dataset(reader):
    """[(song, embeddings [n, d], labels [n, F], AudioSet probabilities [n, F])]"""
    out = []
    for T in base_songs(reader):
        cache = ROOT / 'build' / 'eval' / f'{T}.json'
        if T.startswith('Tutorial') or not cache.with_suffix('.npy').exists(): continue
        raw = json.loads(cache.read_text())
        emb = np.load(cache.with_suffix('.npy'))[:, COLS[0]:COLS[1]].astype(np.float32)
        _, pkgs = songlib.load_template(reader, T)
        y = labels(pkgs, len(emb), raw['hop'], raw['win'])
        base = np.array([raw['families'].get(f, [0.0] * len(emb)) for f in FAMILIES]).T
        out.append((T, emb, y, base))
    return out


def train(X, Y, w, l2=30.0, steps=300, lr=0.5):
    """Logistic regression per family (soft labels), standardised inputs, L2, full-batch gradient descent with
    momentum. `w` = sample weights (each song counts the same)."""
    mean, std = X.mean(0), X.std(0) + 1e-6
    Z = (X - mean) / std
    W, b = np.zeros((X.shape[1], Y.shape[1])), np.zeros(Y.shape[1])
    vW, vb = np.zeros_like(W), np.zeros_like(b)
    pos = (w[:, None] * Y).sum(0) / w.sum()
    b[:] = np.log(np.clip(pos, 1e-3, 1 - 1e-3) / (1 - np.clip(pos, 1e-3, 1 - 1e-3)))
    for _ in range(steps):
        P = 1 / (1 + np.exp(-(Z @ W + b)))
        G = w[:, None] * (P - Y) / w.sum()
        vW = 0.9 * vW + Z.T @ G + l2 * W / len(Z)
        vb = 0.9 * vb + G.sum(0)
        W -= lr * vW / np.sqrt(Z.shape[1]); b -= lr * vb
    return dict(mean=mean, std=std, W=W, b=b)


def predict(m, X):
    return 1 / (1 + np.exp(-(((X - m['mean']) / m['std']) @ m['W'] + m['b'])))


def auc(score, label):
    """ROC AUC of `score` for label > 0.5 (None if one class is missing)."""
    y = label > 0.5
    if y.all() or not y.any(): return None
    r = np.argsort(np.argsort(score)) + 1
    return (r[y].sum() - y.sum() * (y.sum() + 1) / 2) / (y.sum() * (~y).sum())


def stack(data):
    X = np.concatenate([e for _, e, _, _ in data])
    Y = np.concatenate([y for _, _, y, _ in data])
    w = np.concatenate([np.full(len(e), 1 / len(e)) for _, e, _, _ in data])
    return X, Y, w


UNSEEN = ROOT / 'build' / 'eval' / 'sections_unseen.npy'


def unseen(T, det):
    """`det` of base song T with the section activity a model trained *without* T predicts (written by main), so
    tools that score or train on base songs see what a new song gets, not activity the model was fitted to."""
    if not det.get('activity') or not UNSEEN.exists(): return det
    pred = np.load(UNSEEN, allow_pickle=True).item().get(T)
    if pred is None: return det
    return dict(det, families={f: [round(float(v), 4) for v in pred[:, k]] for k, f in enumerate(FAMILIES)})


def logit(p):
    p = np.clip(p, 1e-4, 1 - 1e-4)
    return np.log(p / (1 - p))[:, None]


def calibrate(parts, k):
    """1-D logistic fit of family k's activity on the logit of its AudioSet probability over `parts` (data items)."""
    X, Y, w = stack([(T, logit(base[:, k]), y[:, k:k + 1], base) for T, _, y, base in parts])
    m = train(X, Y, w, l2=0.0, steps=500)
    return {key: float(np.ravel(v)[0]) for key, v in m.items()}


def mcc(pred, y):
    """Matthews correlation: 0 for always / never / random, 1 for perfect (so a weak detector can't win by saying
    "plays everywhere")."""
    tp, tn, fp, fn = (pred & y).sum(), (~pred & ~y).sum(), (pred & ~y).sum(), (~pred & y).sum()
    d = np.sqrt(float((tp + fp) * (tp + fn) * (tn + fp) * (tn + fn)))
    return (tp * tn - fp * fn) / d if d else 0.0


def threshold(p, y):
    """Activity level from which a family counts as playing: best agreement (Matthews correlation) with the real
    playing over all songs (songs without that section included, so false alarms count)."""
    return round(float(max(np.arange(0.02, 0.9, 0.02), key=lambda t: mcc(p >= t, y > 0.5))), 2)


def main():
    reader = pak.PakReader(find_game(None) / GAME_PAK)
    data = dataset(reader)
    print(f'{len(data)} songs, {sum(len(e) for _, e, _, _ in data)} windows')
    pred = {}
    for i, (T, emb, y, _) in enumerate(data):  # leave one song out
        X, Y, w = stack([d for j, d in enumerate(data) if j != i])
        pred[T] = predict(train(X, Y, w), emb)
        print(f'  {T} done', flush=True)
    print(f"\n{'family':10} {'songs':>5}  {'AudioSet AUC':>12}  {'section model AUC':>17}")
    summary = {}
    for k, f in enumerate(FAMILIES):
        old = [a for T, _, y, base in data if (a := auc(base[:, k], y[:, k])) is not None]
        new = [a for T, _, y, _ in data if (a := auc(pred[T][:, k], y[:, k])) is not None]
        if new:
            summary[f] = (len(new), float(np.mean(old)), float(np.mean(new)))
            print(f'{f:10} {len(new):5}  {np.mean(old):12.2f}  {np.mean(new):17.2f}')
    n = sum(s[0] for s in summary.values())
    print(f"{'ALL':10} {n:5}  {sum(s[0] * s[1] for s in summary.values()) / n:12.2f}  "
          f"{sum(s[0] * s[2] for s in summary.values()) / n:17.2f}")
    calib = {}
    for k, f in enumerate(FAMILIES):  # rare families: the calibrated AudioSet probability where it does better
        if f in summary and summary[f][1] > summary[f][2]:
            calib[f] = calibrate(data, k)
            for i, (T, _, _, base) in enumerate(data):
                c = calibrate([d for j, d in enumerate(data) if j != i], k)
                pred[T][:, k] = 1 / (1 + np.exp(-(((logit(base[:, k])[:, 0] - c['mean']) / c['std']) * c['W'] + c['b'])))
    print('AudioSet (calibrated) kept for:', ', '.join(calib) or '-')
    best = {f: max(s[1], s[2]) for f, s in summary.items()}
    print(f"combined AUC on unseen songs: {sum(summary[f][0] * best[f] for f in summary) / n:.2f}")
    on, raw = {}, []
    for k, f in enumerate(FAMILIES):
        p = np.concatenate([pred[T][:, k] for T, *_ in data]); y = np.concatenate([yy[:, k] for _, _, yy, _ in data])
        on[f] = threshold(p, y)
        sel = y > 0.5
        print(f'  {f:10} plays from {on[f]:.2f}: right in {((p >= on[f]) == sel).mean():.0%} of windows, correlation {mcc(p >= on[f], sel):.2f}')
        if mcc(p >= on[f], sel) < 0.2:  # no usable level (piano, harp inside an orchestra): raw AudioSet as before
            raw.append(f); on[f] = 0.3; calib.pop(f, None)
            for T, _, _, base in data: pred[T][:, k] = base[:, k]
    print('raw AudioSet probability (no usable level found) for:', ', '.join(raw) or '-')
    np.save(UNSEEN, pred, allow_pickle=True)
    m = train(*stack(data))
    detect.SECTION_MODEL.write_text(json.dumps({
        'families': FAMILIES, 'cols': COLS, 'songs': len(data), 'auc_unseen': {f: round(v, 3) for f, v in best.items()},
        'calib': calib, 'raw': raw, 'on': on,
        'mean': [round(float(v), 4) for v in m['mean']], 'std': [round(float(v), 4) for v in m['std']],
        'W': [[round(float(v), 5) for v in row] for row in m['W']], 'b': [round(float(v), 4) for v in m['b']]}))
    print('weights ->', detect.SECTION_MODEL.relative_to(ROOT))


if __name__ == '__main__':
    main()
