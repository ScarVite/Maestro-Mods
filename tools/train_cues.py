"""Learn from the base game's own charts which instrument family its designers point at.

For every official cue, each family the song's orchestra can be cued to gets features from the instrument detection
(level before / at / after the cue, rise, how present the family is in the whole song, the family itself). A
conditional logit (softmax over the candidate families) learns which one the designer picked. Scored fairly with
leave-one-song-out: trained on all other songs, tested on the one left out. The weights go to kit/cue_model.json.

  .venv\\Scripts\\python tools/train_cues.py          (needs tools/detect_base.py first)
"""
import json, sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / 'tools'))
import evaluate, train_sections
from detect_base import EVAL_HOP, base_songs
from kit import chart, cue_model, detect, pak, song as songlib


def official(reader, T):
    """(cue names of the song's orchestra, [(time, family)] official Expert cues); cached in build/eval/."""
    cache = ROOT / 'build' / 'eval' / f'{T}.cues.json'
    if not cache.exists():
        _, pkgs = songlib.load_template(reader, T)
        info = songlib.template_info(pkgs)
        names = sorted(set(info['cue_names']) | ({info['choir_cue']} if info['choir_cue'] else set()))
        cache.write_text(json.dumps([names, evaluate.official_cues(pkgs, T)]))
    return json.loads(cache.read_text())


def dataset(reader):
    """[(song, [(candidate families, feature matrix, index of the official family)])]"""
    out = []
    for T in base_songs(reader):
        cache = ROOT / 'build' / 'eval' / f'{T}.json'
        if not cache.exists() or T.startswith('Tutorial'): continue
        names, cues = official(reader, T)
        det = train_sections.unseen(T, detect.detect(None, cache, hop=EVAL_HOP))
        fams = cue_model.candidates(det, names)
        prep = cue_model.prepare(det)
        rows = [(fams, np.array([cue_model.features(prep, f, t) for f in fams]), fams.index(f))
                for t, f in cues if f in fams]
        if rows: out.append((T, rows))
    return out


def stack(rows):
    """Pad every cue to the same number of candidates: X [cues, candidates, features], mask, labels."""
    n, k, d = len(rows), max(len(f) for f, _, _ in rows), rows[0][1].shape[1]
    X, mask = np.zeros((n, k, d)), np.zeros((n, k), bool)
    for i, (f, x, _) in enumerate(rows):
        X[i, :len(f)], mask[i, :len(f)] = x, True
    return X, mask, np.array([y for _, _, y in rows])


def train(rows, l2=1e-2, steps=2000, lr=0.5):
    """Conditional logit by gradient descent: P(family | cue) = softmax(X @ w) over that cue's candidates."""
    X, mask, y = stack(rows)
    w = np.zeros(X.shape[2])
    for _ in range(steps):
        z = np.where(mask, X @ w, -np.inf)
        p = np.exp(z - z.max(1, keepdims=True)); p /= p.sum(1, keepdims=True)
        g = np.einsum('nk,nkd->d', p, X) - X[np.arange(len(y)), y].sum(0)
        w -= lr * (g / len(y) + l2 * w)
    return w


def accuracy(rows, w):
    return float(np.mean([np.argmax(X @ w) == y for _, X, y in rows]))


def main():
    reader = pak.PakReader(evaluate.find_game(None) / evaluate.GAME_PAK)
    data = dataset(reader)
    print(f'{len(data)} songs, {sum(len(r) for _, r in data)} official cues')
    level = cue_model.FEATURES.index('after')
    scores = []
    for i, (T, rows) in enumerate(data):  # leave one song out
        w = train([r for j, (_, rs) in enumerate(data) if j != i for r in rs])
        base = float(np.mean([np.argmax(X[:, level]) == y for _, X, y in rows]))
        scores.append((len(rows), accuracy(rows, w), base))
        print(f'{T:42} cues {len(rows):4}  learned {scores[-1][1]:.0%}  loudest family {base:.0%}', flush=True)
    n = sum(s[0] for s in scores)
    print(f'ALL (left-out songs): learned {sum(s[0] * s[1] for s in scores) / n:.0%}  '
          f'loudest family {sum(s[0] * s[2] for s in scores) / n:.0%}')
    w = train([r for _, rs in data for r in rs])
    cue_model.PATH.write_text(json.dumps({'features': cue_model.FEATURES, 'weights': [round(float(x), 4) for x in w],
                                          'songs': len(data), 'cues': n}, indent=1))
    print('weights ->', cue_model.PATH.relative_to(ROOT))


if __name__ == '__main__':
    main()
