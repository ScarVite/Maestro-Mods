"""Builds Maestro charts from the music: conducting gestures, accents, dynamics, section cues and flat-screen camera.

Target densities per difficulty come from statistics over the 80 base-game charts (see TECHNICAL.md).
Beat j = j-th beat of the song (original audio time). Grid index = position in the game's Beats array:
8 count-in entries, then each beat (and, when g == 2, the half-beat after it).
"""
import math, statistics
from collections import Counter

UP, DOWN, LEFT, RIGHT, DOWNLEFT, DOWNRIGHT = range(6)  # EScoreToken
NORMAL, LOW, ACCENT = range(3)                         # EScoreTokenType
PATTERNS = {4: (DOWN, LEFT, RIGHT, UP), 3: (DOWN, RIGHT, UP)}  # classical conducting patterns
COUNT_IN = 8

# levels: 0 = one gesture per bar, 1 = half bar (Down/Up), 2 = every beat (full pattern), 3 = every half beat
DIFFICULTIES = {
    'Easy':   dict(levels=(0, 1), tokens=36, two=0.36, three=0.08, low=0.0, cues=10,
                   dyn={'Crescendo': 2.5}),
    'Medium': dict(levels=(1, 2), tokens=58, two=0.30, three=0.10, low=0.0, cues=13,
                   dyn={'Crescendo': 3.0, 'Decrescendo': 0.3}),
    'Hard':   dict(levels=(2, 3), tokens=85, two=0.18, three=0.18, low=0.0, cues=20,
                   dyn={'Crescendo': 3.5, 'Decrescendo': 1.1, 'Sustain': 5.0, 'Contain': 1.8}),
    'Expert': dict(levels=(2, 3), tokens=125, two=0.14, three=0.18, low=0.10, cues=24,
                   dyn={'Crescendo': 4.5, 'Decrescendo': 1.6, 'Sustain': 7.0, 'Contain': 3.5}),
}

# Orchestra sections by register, matching audio.BANDS: 0 bass (<200 Hz), 1 low-mid, 2 high-mid, 3 treble (>3.5 kHz).
SECTION_BAND = {
    0: ('DoubleBass', 'Doublebass', 'Cello', 'Tuba', 'Timpani', 'BassDrum', 'Bassoon', 'ContraBassoon', 'BassClarinette'),
    1: ('Viola', 'Trombone', 'FrenchHorn', 'Clarinette', 'Saxophone', 'Harp', 'Piano', 'Strings', 'Brass',
        'Choir_Left', 'Choir_Right', 'Choir_Center'),
    2: ('Violin2', 'Violins', 'Oboe', 'Trumpet', 'Harpsichord', 'Woodwinds', 'Xylophone'),
    3: ('Violin1', 'ViolinSolo', 'Flute', 'Picolo', 'Cymbals', 'Triangle', 'SnareDrum', 'Percussions'),
}
TUTTI = ('Tutti', 'Choir_Tutti')
SILENT = -35.0  # dB below the loudest beat: treated as rest


def db(e):
    return 10 * math.log10(e) if e > 1e-12 else -120.0


class Music:
    """Per-beat features: onset strength on the beat and half-way to the next, band levels and loudness."""

    def __init__(self, analysis, beats):
        env, fps, n = analysis['env'], analysis['fps'], len(analysis['env'])
        fr = lambda t: min(n - 1, max(0, int(round(t * fps))))
        peak = lambda t: max(env[max(0, fr(t) - 1):fr(t) + 2])
        nxt = beats[1:] + [2 * beats[-1] - beats[-2]]
        spans = [(fr(a), max(fr(a) + 1, fr(b))) for a, b in zip(beats, nxt)]
        means = [[sum(e[s:t]) / (t - s) for s, t in spans] for e in analysis['bands']]
        self.beats = beats
        self.onset = [peak(b) for b in beats]
        self.offbeat = [peak((a + b) / 2) for a, b in zip(beats, nxt)]
        self.band = [[db(v) for v in m] for m in means]
        total = [db(sum(m[j] for m in means)) for j in range(len(beats))]
        top = max(total)
        self.loud = [v - top for v in total]  # dB below the loudest beat


def detect_meter(m, last, forced=None):
    """(beats per bar, a downbeat index): the grouping whose first beats carry the strongest accents."""
    acc = [m.onset[j] + (max(0.0, m.band[0][j] - m.band[0][j - 1]) / 3 if j else 0.0) for j in range(last)]
    act = [j for j in range(last) if m.loud[j] > -30]
    best = {}
    for meter in ((forced,) if forced else (4, 3)):
        for phase in range(meter):
            on = [acc[j] for j in act if (j - phase) % meter == 0]
            off = [acc[j] for j in act if (j - phase) % meter]
            s = statistics.mean(on) - statistics.mean(off) if on and off else 0.0
            if meter not in best or s > best[meter][0]: best[meter] = (s, phase)
    if forced: return forced, best[forced][1]
    # 4/4 unless 3/4 is clearly stronger: 1.5x separates waltzes (2.4x) from swing (1.25x) on base-game songs
    meter = 3 if best[3][0] > 0 and best[3][0] > 1.5 * best[4][0] else 4
    return meter, best[meter][1]


def make_bars(n, meter, phase):
    """Bars as lists of (beat, position in bar); a pickup before the first downbeat forms a partial first bar."""
    start = phase - meter if phase else 0
    return [[(j, j - s) for j in range(max(0, s), min(n, s + meter))] for s in range(start, n, meter)]


def bar_tokens(bar, k, level, meter, g):
    """[(beat, half, direction)] of one bar at a pattern level."""
    pat, out = PATTERNS[meter], []
    for j, pos in bar:
        if level == 0:
            if pos == 0: out.append((j, 0, DOWN if k % 2 == 0 else UP))
        elif level == 1:
            if pos in (0, 2): out.append((j, 0, DOWN if pos == 0 else UP))
        elif level == 2 or g == 1:
            out.append((j, 0, pat[pos]))
        else:  # subdivided: quick Down/Up on every half beat, as the base game does in busy passages
            out += [(j, 0, DOWN), (j, 1, UP)]
    return out


def assign_levels(bars, active, meter, g, lo, hi, target, intensity, busy):
    """Start every active bar at `lo`, then raise the most intense two-bar phrases until the token target is met."""
    level = {k: lo for k in active}
    cnt = lambda k, L: len(bar_tokens(bars[k], k, L, meter, g))
    total = sum(cnt(k, lo) for k in active)
    for L in range(lo + 1, hi + 1):
        rank = busy if L == 3 else intensity
        phrases = sorted({k // 2 for k in active}, key=lambda p: -max(rank[k] for k in (2 * p, 2 * p + 1) if k in level))
        for p in phrases:
            if total >= target: break
            for k in (2 * p, 2 * p + 1):
                if level.get(k) == L - 1:
                    total += cnt(k, L) - cnt(k, L - 1); level[k] = L
    return level


def find_dynamics(m, end, caps, minutes):
    """Crescendo/Decrescendo on real level changes, Sustain on held chords, Contain in quiet passages."""
    L, on = m.loud, m.onset
    act = sorted(v for v in L[:end] if v > -40)
    quiet = act[len(act) // 4] if act else -30.0
    ons = sorted(on[:end])
    strong, calm = ons[int(len(ons) * 0.6)], ons[int(len(ons) * 0.3)]  # relative: dense music never has zero onsets
    cand = {k: [] for k in ('Crescendo', 'Decrescendo', 'Sustain', 'Contain')}
    for j in range(1, end):
        for span in (2, 3, 4, 6, 8):
            e = j + span
            if e >= end: break
            seg = L[j:e + 1]
            if span <= 6 and L[e] - L[j] >= 6 and L[e] >= max(seg) - 1:
                cand['Crescendo'].append((L[e] - L[j], j, e))
            if span <= 6 and L[j] - L[e] >= 6 and L[e] <= min(seg) + 1 and L[j] > -25:
                cand['Decrescendo'].append((L[j] - L[e], j, e))
            if span <= 4 and min(seg) > -20 and max(seg) - min(seg) < 4 and on[j] >= strong and max(on[j + 1:e + 1]) <= calm:
                cand['Sustain'].append((span - (max(seg) - min(seg)) / 4, j, e))
            if span >= 4 and max(seg) < quiet and min(seg) > -40:
                cand['Contain'].append((span, j, e))
    taken, out = [], []
    for typ, items in cand.items():
        cap = int(caps.get(typ, 0) * minutes + 0.5)
        for _, j, e in sorted(items, reverse=True):
            if cap <= 0: break
            if any(j <= te + 1 and e >= tj - 1 for tj, te in taken): continue
            taken.append((j, e)); out.append((typ, j, e)); cap -= 1
    return out


def find_cues(m, end, names, rate, minutes, pos):
    """At bar and half-bar starts, point at the section whose register rises / stands out most; Tutti when all rise."""
    known = set(n for b in SECTION_BAND.values() for n in b)
    groups = {b: [n for n, _ in names.most_common() if n in SECTION_BAND[b]] for b in SECTION_BAND}
    groups[1] += [n for n, _ in names.most_common() if n not in known and n not in TUTTI]  # unknown → mid register
    tutti = [n for n in TUTTI if n in names]
    usable = [b for b in groups if groups[b]]
    if not usable or end < 8: return []
    nearest = {b: min(usable, key=lambda u: abs(u - b)) for b in groups}
    med = [statistics.median(m.band[b][:end]) for b in range(4)]
    cand = []
    for j in range(4, end):
        if pos.get(j) not in (0, 2) or m.loud[j] < -30: continue
        rise = [m.band[b][j] - statistics.mean(m.band[b][j - 4:j]) for b in range(4)]
        score = [rise[b] + 0.5 * (m.band[b][j] - med[b]) for b in range(4)]
        bonus = 2.0 if pos[j] == 0 else 0.0  # prefer downbeats
        if tutti and m.loud[j] > -6 and sum(r >= 2 for r in rise) >= 3:
            cand.append((sum(rise) + bonus, j, 'tutti'))
        else:
            b = max(range(4), key=lambda b: score[b])
            cand.append((score[b] + bonus, j, nearest[b]))
    picked, cap = [], int(rate * minutes + 0.5)
    for _, j, b in sorted(cand, reverse=True):
        if len(picked) >= cap: break
        if any(abs(j - pj) < 2 or abs(m.beats[j] - m.beats[pj]) < 1.5 for pj, _ in picked): continue
        picked.append((j, b))
    turn, out = Counter(), []
    for j, b in sorted(picked):  # rotate through the template's sections of that register, most used first
        pool = tutti if b == 'tutti' else groups[b]
        out.append((j, pool[turn[b] % len(pool)])); turn[b] += 1
    return out


def make_charts(m, g, cut, info, meter=None, downbeat=None):
    """Charts for all difficulties. `cut` = beat of the final cut-off; `downbeat` (seconds) pins the bar phase.
    Returns (charts, meta)."""
    gi = lambda j, half=0: COUNT_IN + j * g + half
    last = cut - 2  # gestures stop where the final sustain begins
    meter, phase = detect_meter(m, last, meter)
    if downbeat is not None:
        phase = min(range(len(m.beats)), key=lambda j: abs(m.beats[j] - float(downbeat))) % meter
    bars = make_bars(len(m.beats), meter, phase)
    pos = {j: p for bar in bars for j, p in bar}
    active = {k for k, bar in enumerate(bars) if any(j < last and m.loud[j] > SILENT for j, _ in bar)}
    intensity = {k: statistics.mean(m.onset[j] + (m.loud[j] + 30) / 10 for j, _ in bars[k]) for k in active}
    busy = {k: statistics.mean(m.offbeat[j] for j, _ in bars[k]) for k in active}
    minutes = max(0.1, (m.beats[last] - m.beats[0]) / 60)
    charts = {}
    for diff, cfg in DIFFICULTIES.items():
        hi = min(cfg['levels'][1], 3 if g == 2 else 2)
        lo = min(cfg['levels'][0], hi)
        level = assign_levels(bars, active, meter, g, lo, hi, cfg['tokens'] * minutes, intensity, busy)
        toks = [t for k in sorted(level) for t in bar_tokens(bars[k], k, level[k], meter, g)
                if t[0] < last and m.loud[t[0]] > SILENT]
        shape = [(d,) for _, _, d in toks]
        kind = [NORMAL] * len(toks)

        # Accents on the strongest hits: two hands on the loudest, one hand (three tokens) on the rest.
        stress = {0: 0.6, 2: 0.3}  # conductors stress beat 1 (and 3); clearly louder off-beat hits still win
        cand = sorted((i for i, (j, h, _) in enumerate(toks) if h == 0 and m.loud[j] > -20),
                      key=lambda i: -(m.onset[toks[i][0]] + (m.loud[toks[i][0]] + 20) / 8 + stress.get(pos[toks[i][0]], 0)))
        want, chosen = int(len(toks) * (cfg['two'] + cfg['three'])), set()
        for i in cand:
            if len(chosen) >= want: break
            if i - 1 not in chosen and i + 1 not in chosen: chosen.add(i)
        n_two = round(len(chosen) * cfg['two'] / (cfg['two'] + cfg['three'])) if chosen else 0
        for rank, i in enumerate(sorted(chosen, key=lambda i: -m.loud[toks[i][0]])):
            d = toks[i][2]
            if rank < n_two: shape[i] = (d, d) if d in (DOWN, UP) else (DOWNLEFT, DOWNRIGHT)
            else: shape[i] = (d, d, d)
            kind[i] = ACCENT

        # Soft gestures in the quietest passages.
        if cfg['low']:
            singles = sorted((i for i in range(len(toks)) if kind[i] == NORMAL), key=lambda i: m.loud[toks[i][0]])
            for i in singles[:int(len(toks) * cfg['low'])]:
                if m.loud[toks[i][0]] < -12: kind[i] = LOW

        dyn = [(t, gi(j), gi(e)) for t, j, e in find_dynamics(m, cut - 3, cfg['dyn'], minutes)]
        dyn += [('Sustain', gi(cut - 2), gi(cut)), ('Cut', gi(cut), gi(cut) + 1)]
        charts[diff] = dict(
            tokens=[(gi(j, h), shape[i], kind[i]) for i, (j, h, _) in enumerate(toks)],
            dynamics=sorted(dyn, key=lambda d: d[1]),
            cues=[(gi(j), name) for j, name in find_cues(m, last, info['cue_names'], cfg['cues'], minutes, pos)],
            anchors=[(COUNT_IN, info['anchor'])],
            camera=camera_spans(bars, active, info['camera'], gi),
            minutes=minutes)
    return charts, dict(meter=meter, downbeats={j for j, p in pos.items() if p == 0})


def camera_spans(bars, active, anchors, gi):
    """Flat-screen camera: show the second half of every 8-bar phrase from another angle."""
    out = []
    for p in range(0, len(bars), 8):
        seg = [k for k in range(p + 4, min(p + 8, len(bars))) if k in active]
        if anchors and len(seg) >= 2:
            out.append((anchors[len(out) % len(anchors)], gi(bars[seg[0]][0][0]), gi(bars[seg[-1]][-1][0])))
    return out


def summary(chart):
    t = chart['tokens']
    c = Counter(len(s) for _, s, _ in t)
    d = Counter(x[0] for x in chart['dynamics'])
    return (f"{len(t) / chart['minutes']:.0f} gestures/min ({c[2]} two-hand, {c[3]} accents, "
            f"{sum(1 for x in t if x[2] == LOW)} soft), {len(chart['cues'])} cues, "
            + ', '.join(f'{v} {k}' for k, v in d.items()))
