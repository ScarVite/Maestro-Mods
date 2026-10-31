"""Builds Maestro charts from the music: conducting gestures, accents, dynamics, section cues and flat-screen camera.

Target densities per difficulty come from statistics over the 80 base-game charts (see TECHNICAL.md).
Beat j = j-th beat of the song (original audio time). Grid index = position in the game's Beats array:
8 count-in entries, then each beat (and, when g == 2, the half-beat after it).
"""
import math, statistics
from collections import Counter

from .detect import at as detect_at, plays_from as detect_plays_from, rise as detect_rise

UP, DOWN, LEFT, RIGHT, DOWNLEFT, DOWNRIGHT = range(6)  # EScoreToken
NORMAL, LOW, ACCENT = range(3)                         # EScoreTokenType
PATTERNS = {4: (DOWN, LEFT, RIGHT, UP), 3: (DOWN, RIGHT, UP)}  # classical conducting patterns
COUNT_IN = 8

# Pattern levels: 0 = one gesture per bar, 1 = half bar (Down/Up), 2 = every beat (full pattern), 3 = every half beat.
# `top` = highest level a difficulty may use; the levels actually used follow from the song's tempo and `tokens`.
DIFFICULTIES = {
    'Easy':   dict(top=1, tokens=36, two=0.36, three=0.08, low=0.0, cues=10,
                   dyn={'Crescendo': 2.5}),
    'Medium': dict(top=2, tokens=58, two=0.30, three=0.10, low=0.0, cues=13,
                   dyn={'Crescendo': 3.0, 'Decrescendo': 0.3}),
    'Hard':   dict(top=3, tokens=85, two=0.18, three=0.18, low=0.0, cues=20,
                   dyn={'Crescendo': 3.5, 'Decrescendo': 1.1, 'Sustain': 5.0, 'Contain': 1.8}),
    'Expert': dict(top=3, tokens=125, two=0.14, three=0.18, low=0.10, cues=24,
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

# The game's cue sections by instrument family (the families detect.py recognises), most typical name first.
FAMILIES = {
    'choir': ('Choir_Tutti', 'Choir_Center', 'Choir_Left', 'Choir_Right'),
    'timpani': ('Timpani',),
    'drums': ('Drum', 'SnareDrum', 'BassDrum', 'Percussions'),
    'cymbals': ('Cymbals', 'Triangle'),
    'piano': ('Piano', 'Harpsichord'),
    'harp': ('Harp',),
    'bass': ('DoubleBass', 'Doublebass', 'Cello', 'Tuba'),
    'strings': ('Strings', 'Violins', 'Violin1', 'Violin2', 'Viola', 'ViolinSolo', 'Cello'),
    'brass': ('Brass', 'FrenchHorn', 'Trumpet', 'Trombone', 'Tuba'),
    'woodwinds': ('Woodwinds', 'Winds', 'Flute', 'Oboe', 'Clarinette', 'Bassoon', 'Picolo'),
    'saxophone': ('Saxophone',),
    'mallets': ('Xylophone',),
}
FAMILY_OF = {name: f for f, names in reversed(FAMILIES.items()) for name in names}  # first family listed wins
FAMILY_OF.update(Tutti='tutti')
MUSICIAN_EXTRA = {'BassClarinette': ('woodwinds',), 'ContraBassoon': ('woodwinds',), 'BassGuitar': ('bass',)}


def musician_families(name):
    """Families a musician of the base game plays in (`Cello` -> bass and strings); () for e.g. `Guitar`."""
    return MUSICIAN_EXTRA.get(name) or tuple(f for f, names in FAMILIES.items() if name in names)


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


def assign_levels(bars, active, meter, g, lo, hi, target, intensity, busy, subdivided):
    """Start every active bar at `lo`, then raise the most intense two-bar phrases until the token target is met.
    Half-beat gestures (level 3) only in `subdivided` bars, where the off-beats really carry notes."""
    level = {k: lo for k in active}
    cnt = lambda k, L: len(bar_tokens(bars[k], k, L, meter, g))
    total = sum(cnt(k, lo) for k in active)
    for L in range(lo + 1, hi + 1):
        rank = busy if L == 3 else intensity
        phrases = sorted({k // 2 for k in active}, key=lambda p: -max(rank[k] for k in (2 * p, 2 * p + 1) if k in level))
        for p in phrases:
            if total >= target: break
            for k in (2 * p, 2 * p + 1):
                if level.get(k) == L - 1 and (L < 3 or k in subdivided):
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


def family_candidates(m, end, names, pos, free, det):
    """(score, beat, family) at bar/half-bar starts from the instrument detection: the family that enters (window
    after the beat vs window before) or stands out most; Tutti when three or more enter together at a loud moment.
    Each family is judged against its own range in the song (95th percentile), since instruments inside a full
    orchestra get small probabilities; families that never reach 0.02 count as absent. Which family a cue points
    at comes from the model learned on the base game's charts (kit/cue_model.json) when it is there."""
    from . import cue_model  # imports chart itself
    scale = {}
    for f, s in det['families'].items():
        top = sorted(s)[int(0.95 * (len(s) - 1))] if s else 0.0
        level = detect_plays_from(det, f) if det.get('activity') and f not in det.get('raw_families', ()) else 0.02
        if top >= level: scale[f] = max(top, 0.05)  # else: never plays
    half = det.get('win', 10.24) / 2
    at = lambda f, t: detect_at(det, f, t) / scale[f]
    pools = {f: [n for n, _ in names.most_common() if n in FAMILIES[f]] for f in FAMILIES if f != 'choir' and f in scale}
    pools = {f: p for f, p in pools.items() if p}
    if not pools: return [], pools
    med = {f: statistics.median(at(f, b + half) for b in m.beats[:end]) for f in pools}
    prep = cue_model.prepare(det)
    cand = []
    for j in range(4, end):
        if pos.get(j) not in (0, 2) or m.loud[j] < -30 or not free(j): continue
        t = m.beats[j]
        level = {f: at(f, t + half) for f in pools}
        rise = {f: detect_rise(det, f, t) / scale[f] for f in pools}
        bonus = 0.1 if pos[j] == 0 else 0.0  # prefer downbeats
        if 'Tutti' in names and m.loud[j] > -6 and sum(r >= 0.1 for r in rise.values()) >= 3:
            cand.append((sum(rise.values()) + bonus, j, 'tutti'))
            continue
        score = {f: rise[f] + 0.3 * (level[f] - med[f]) for f in pools if level[f] >= 0.3}
        if score:  # strength of the moment: hand-made rule; the family: learned (44% vs 32% on unseen songs)
            learned = cue_model.scores(prep, list(pools), t)
            f = max(learned or score, key=(learned or score).get)
            cand.append((max(score.values()) + bonus, j, f))
    return cand, pools


FILL_WITH_BANDS = True  # with detection: fill the remaining cue quota with frequency-band guesses (ranked below)


def band_candidates(m, end, names, pos, free):
    """(score, beat, band) at bar/half-bar starts: the register (frequency band) that rises / stands out most."""
    known = set(n for b in SECTION_BAND.values() for n in b)
    groups = {b: [n for n, _ in names.most_common() if n in SECTION_BAND[b]] for b in SECTION_BAND}
    groups[1] += [n for n, _ in names.most_common() if n not in known and n not in TUTTI]  # unknown → mid register
    usable = [b for b in groups if groups[b]]
    if not usable: return [], {}
    nearest = {b: min(usable, key=lambda u: abs(u - b)) for b in groups}
    med = [statistics.median(m.band[b][:end]) for b in range(4)]
    cand = []
    for j in range(4, end):
        if pos.get(j) not in (0, 2) or m.loud[j] < -30 or not free(j): continue
        rise = [m.band[b][j] - statistics.mean(m.band[b][j - 4:j]) for b in range(4)]
        score = [rise[b] + 0.5 * (m.band[b][j] - med[b]) for b in range(4)]
        bonus = 2.0 if pos[j] == 0 else 0.0  # prefer downbeats
        if 'Tutti' in names and m.loud[j] > -6 and sum(r >= 2 for r in rise) >= 3:
            cand.append((sum(rise) + bonus, j, 'tutti'))
        else:
            b = max(range(4), key=lambda b: score[b])
            cand.append((score[b] + bonus, j, nearest[b]))
    return cand, groups


def find_cues(m, end, names, rate, minutes, pos, free, det=None):
    """At bar and half-bar starts where `free(beat)`, point at a section: with instrument detection (`det`) the
    family that enters or stands out, then (FILL_WITH_BANDS) the section whose register rises / stands out most."""
    tutti = [n for n in TUTTI if n in names]
    if end < 8: return []
    cand, groups = [], {}
    if det:
        found, groups = family_candidates(m, end, names, pos, free, det)
        cand = [(1, s, j, f) for s, j, f in found]  # detected families rank first
    if not det or FILL_WITH_BANDS:
        found, bands = band_candidates(m, end, names, pos, free)
        cand += [(0, s, j, b) for s, j, b in found]
        groups.update(bands)
    picked, cap = [], int(rate * minutes + 0.5)
    for _, _, j, b in sorted(cand, reverse=True):
        if len(picked) >= cap: break
        if any(abs(j - pj) < 2 or abs(m.beats[j] - m.beats[pj]) < 1.5 for pj, _ in picked): continue
        picked.append((j, b))
    turn, out = Counter(), []
    for j, b in sorted(picked):  # rotate through the template's sections of that register, most used first
        pool = tutti if b == 'tutti' else groups[b]
        out.append((j, pool[turn[b] % len(pool)])); turn[b] += 1
    return out


def find_ending(m, last):
    """(final, cut-off) beats. Like the base game, the conductor cuts off where the sound stops: the last beat before
    it drops >= 10 dB into silence with no music after; for fade-outs, where it falls below -25 dB. Gestures run
    until two beats before the cut-off; those are held (Sustain)."""
    L = m.loud
    release = [j for j in range(1, last) if L[j] > -30 and min(L[j + 1:j + 3]) < min(L[j] - 10, -30)
               and max(L[j + 1:last + 1]) < -25]
    cut = release[-1] if release else max((j for j in range(last + 1) if L[j] > -25), default=last)
    return max(1, cut - 2), max(cut, 3)


def anchor_moves(cues, start, table, m, min_gap=8.0):
    """Turn the conducting anchor towards the section being cued (the angle the template uses for that section),
    at most every `min_gap` seconds; the base game moves it ~24 times per song."""
    cur, since, out = start, -1e9, [(0, start)]
    for j, name in cues:
        a = table.get(name)
        if a and a != cur and m.beats[j] - since >= min_gap:
            out.append((j, a)); cur, since = a, m.beats[j]
    return out


def make_charts(m, g, final, cut, info, meter=None, downbeat=None, entries=(), det=None):
    """Charts for all difficulties. `final` / `cut` = beats of the final chord and its cut-off (find_ending);
    `downbeat` (seconds) pins the bar phase; `entries` = [(beat, family)] entrances cued on every difficulty
    (hand-marked sections, detected choir);
    `det` = instrument detection (detect.py) for section cues. Returns (charts, meta)."""
    gi = lambda j, half=0: COUNT_IN + j * g + half
    last = final  # gestures stop at the final chord, which is held (Sustain) until the cut-off
    meter, phase = detect_meter(m, last, meter)
    if downbeat is not None:
        phase = min(range(len(m.beats)), key=lambda j: abs(m.beats[j] - float(downbeat))) % meter
    bars = make_bars(len(m.beats), meter, phase)
    pos = {j: p for bar in bars for j, p in bar}
    active = {k for k, bar in enumerate(bars) if any(j < last and m.loud[j] > SILENT for j, _ in bar)}
    intensity = {k: statistics.mean(m.onset[j] + (m.loud[j] + 30) / 10 for j, _ in bars[k]) for k in active}
    busy = {k: statistics.mean(m.offbeat[j] for j, _ in bars[k]) for k in active}
    # Off-beats at least 70 % as strong as the beats, and busier than usual: otherwise half-beat gestures feel
    # off-beat (tested against the base charts: Danse Macabre Expert 52 % -> 89 % on official gestures).
    typical = statistics.median(busy.values()) if busy else 0.0
    subdivided = {k for k in active if busy[k] >= typical and busy[k] >= 0.7 * statistics.mean(m.onset[j] for j, _ in bars[k])}
    minutes = max(0.1, (m.beats[last] - m.beats[0]) / 60)
    rate = [sum(len(bar_tokens(bars[k], k, L, meter, g)) for k in active) / minutes for L in range(4)]
    charts = {}
    for diff, cfg in DIFFICULTIES.items():
        top = min(cfg['top'], 3 if g == 2 else 2)
        # The two levels around the target rate: the same difficulty works at 70 BPM and at 160 BPM.
        lo = max([L for L in range(top + 1) if rate[L] <= cfg['tokens']] or [0])
        hi = min(lo + 1, top)
        level = assign_levels(bars, active, meter, g, lo, hi, cfg["tokens"] * minutes, intensity, busy, subdivided)
        # The conductor starts the orchestra with a two-hand Down on the first beat (as most base-game charts do).
        toks = [(0, 0, DOWN)] + [t for k in sorted(level) for t in bar_tokens(bars[k], k, level[k], meter, g)
                                 if 0 < t[0] < last and m.loud[t[0]] > SILENT]
        shape = [(d,) for _, _, d in toks]
        kind = [NORMAL] * len(toks)
        shape[0], kind[0] = (DOWN, DOWN), ACCENT

        # The off hand does dynamics and cues, so (like the base game) no two-hand gesture or cue during a dynamic.
        # Marked / choir entrances are reserved first: dynamics and two-hand gestures make way for them, not the cue.
        reserved = {}
        for j0, f in entries:
            j = next((x for x in range(max(j0, 1), j0 + 8) if x not in reserved and x < final), None)
            if j is not None: reserved[j] = f
        dyn = [d for d in find_dynamics(m, final - 1, cfg['dyn'], minutes)
               if not any(d[1] <= r <= d[2] for r in reserved)] + [('Sustain', final, cut)]
        held = lambda j: any(a <= j <= b for _, a, b in dyn)

        # Accents on the strongest hits: two hands on the loudest, one hand (three tokens) on the rest.
        stress = {0: 0.6, 2: 0.3}  # conductors stress beat 1 (and 3); clearly louder off-beat hits still win
        cand = sorted((i for i, (j, h, _) in enumerate(toks) if i and h == 0 and m.loud[j] > -20),
                      key=lambda i: -(m.onset[toks[i][0]] + (m.loud[toks[i][0]] + 20) / 8 + stress.get(pos[toks[i][0]], 0)))
        want, chosen = int(len(toks) * (cfg['two'] + cfg['three'])), {0}
        for i in cand:
            if len(chosen) > want: break
            if i - 1 not in chosen and i + 1 not in chosen: chosen.add(i)
        chosen.discard(0)
        n_two = round(len(chosen) * cfg['two'] / (cfg['two'] + cfg['three'])) if chosen else 0
        for rank, i in enumerate(sorted(chosen, key=lambda i: -m.loud[toks[i][0]])):
            d = toks[i][2]
            if rank < n_two and not held(toks[i][0]) and toks[i][0] not in reserved:
                shape[i] = (d, d) if d in (DOWN, UP) else (DOWNLEFT, DOWNRIGHT)
            else: shape[i] = (d, d, d)
            kind[i] = ACCENT
        two_hand = [toks[i][0] for i in range(len(toks)) if len(shape[i]) == 2]

        # Cues: marked/choir entrances first (every difficulty), then detected ones, never while both hands are busy.
        busy_hands = set(two_hand)
        free = lambda j: not held(j) and j not in busy_hands
        cues = []
        for j, f in sorted(reserved.items()):
            name = info['choir_cue'] if f == 'choir' else next(
                (n for n, _ in info['cue_names'].most_common() if n in FAMILIES.get(f, ())), None)
            if name: cues.append((j, name))
        cues += find_cues(m, last, info['cue_names'], cfg['cues'], minutes, pos,
                          lambda j: free(j) and all(abs(j - c) > 2 for c, _ in cues), det)
        cues.sort()

        # Soft gestures in the quietest passages.
        if cfg['low']:
            singles = sorted((i for i in range(len(toks)) if kind[i] == NORMAL), key=lambda i: m.loud[toks[i][0]])
            for i in singles[:int(len(toks) * cfg['low'])]:
                if m.loud[toks[i][0]] < -12: kind[i] = LOW

        charts[diff] = dict(
            tokens=[(gi(j, h), shape[i], kind[i]) for i, (j, h, _) in enumerate(toks)],
            dynamics=sorted([(t, gi(j), gi(e)) for t, j, e in dyn] + [('Cut', gi(cut), gi(cut) + 1)], key=lambda d: d[1]),
            cues=[(gi(j), name) for j, name in cues],
            anchors=[(gi(j), a) for j, a in anchor_moves(cues, info['anchor'], info['section_anchor'], m)],
            flat_anchors=[(gi(j), a) for j, a in anchor_moves(cues, info['flat_anchor'], info['flat_section_anchor'], m)],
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
