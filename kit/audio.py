"""Audio via ffmpeg (encoding, tags, loudness) and stdlib analysis (bands, onsets, beats)."""
import bisect, json, math, re, shutil, statistics, subprocess, struct, wave
from array import array
from itertools import accumulate

RATE = 11025       # analysis sample rate
HOP = 256          # analysis frame (~23 ms)
BANDS = ('lowpass=f=200', 'bandpass=f=500:width_type=o:w=1.5', 'bandpass=f=1600:width_type=o:w=1.5', 'highpass=f=3500')
LOUD_WIN = 1024    # loudness window (~93 ms, like the game's LoudnessNRT data)
LOUD_HOP_S = 0.01


def tool(name):
    exe = shutil.which(name)
    if not exe:
        raise SystemExit(f'{name} not found on PATH. Install ffmpeg ("winget install Gyan.FFmpeg" or "scoop install ffmpeg").')
    return exe


def run(args, want_log=False):
    p = subprocess.run([tool('ffmpeg'), '-hide_banner', '-nostdin', '-y'] + ([] if want_log else ['-loglevel', 'error']) + args,
                       capture_output=True)
    if p.returncode: raise SystemExit('ffmpeg failed: ' + p.stderr.decode(errors='replace')[-2000:])
    return p.stderr if want_log else p.stdout


def tags(src):
    """Lower-cased container tags plus 'duration' (seconds)."""
    p = subprocess.run([tool('ffprobe'), '-v', 'error', '-show_entries', 'format=duration:format_tags', '-of', 'json', str(src)],
                       capture_output=True)
    if p.returncode: raise SystemExit(f'Cannot read {src}: ' + p.stderr.decode(errors='replace'))
    fmt = json.loads(p.stdout or b'{}').get('format', {})
    t = {k.lower(): v for k, v in fmt.get('tags', {}).items()}
    t['duration'] = float(fmt.get('duration') or 0)
    return t


def loudness_stats(src):
    """(integrated loudness LUFS, true peak dBFS) of the first audio stream, or (None, None)."""
    log = run(['-nostats', '-i', str(src), '-map', '0:a:0', '-af', 'ebur128=peak=true', '-f', 'null', '-'], want_log=True)
    log = log.decode(errors='replace')
    i, pk = re.findall(r'I:\s+(-?[\d.]+) LUFS', log), re.findall(r'Peak:\s+(-?[\d.]+|-inf) dBFS', log)
    return (float(i[-1]) if i else None), (float(pk[-1]) if pk and pk[-1] != '-inf' else None)


def encode_ogg(src, dst, pad_s=0.0, start=None, length=None, mono=False, gain_db=0.0, extra_filter=None, tail_s=0.0):
    """Encode to 48 kHz Ogg Vorbis (the format the game cooks), with `pad_s` silence before and `tail_s` after.
    Returns the file bytes and sample count."""
    filters = [f'adelay={int(round(pad_s * 1000))}:all=1'] if pad_s > 0 else []
    if abs(gain_db) > 0.05: filters.append(f'volume={gain_db:.2f}dB')
    if extra_filter: filters.append(extra_filter)
    if tail_s > 0: filters.append(f'apad=pad_dur={tail_s:.3f}')
    args = []
    if start is not None: args += ['-ss', f'{start:.3f}']
    if length is not None: args += ['-t', f'{length:.3f}']
    args += ['-i', str(src), '-map', '0:a:0']
    if filters: args += ['-af', ','.join(filters)]
    args += ['-ar', '48000', '-ac', '1' if mono else '2', '-c:a', 'libvorbis', '-q:a', '6', '-f', 'ogg', str(dst)]
    run(args)
    data = open(dst, 'rb').read()
    if not data.startswith(b'OggS'): raise SystemExit(f'ffmpeg produced no audio for {dst}')
    return data, ogg_samples(data)


def image_bgra(src, w, h):
    """First picture of `src` (an image file, or an audio file's embedded album art), scaled and cropped to fill w x h,
    as BGRA bytes; None if there is no picture."""
    p = subprocess.run([tool('ffmpeg'), '-hide_banner', '-nostdin', '-loglevel', 'error', '-i', str(src), '-map', '0:v:0',
                        '-frames:v', '1', '-vf', f'scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}',
                        '-f', 'rawvideo', '-pix_fmt', 'bgra', '-'], capture_output=True)
    return p.stdout if p.returncode == 0 and len(p.stdout) == w * h * 4 else None


def save_png(pixels, w, h, path):
    raw = path.with_suffix('.bgra')
    raw.write_bytes(pixels)
    run(['-f', 'rawvideo', '-pixel_format', 'bgra', '-video_size', f'{w}x{h}', '-i', str(raw), '-frames:v', '1', str(path)])
    raw.unlink()


def ogg_samples(data):
    """Total PCM samples = granule position of the last Ogg page."""
    return struct.unpack_from('<q', data, data.rfind(b'OggS') + 6)[0]


def decode(src, channels=1, filter_complex=None, rate=RATE):
    """Decode to float32 PCM at `rate`. Returns a list of per-channel arrays."""
    args = ['-i', str(src)]
    args += ['-filter_complex', filter_complex] if filter_complex else ['-map', '0:a:0', '-ac', str(channels)]
    raw = run(args + ['-ar', str(rate), '-f', 'f32le', '-'])
    pcm = array('f'); pcm.frombytes(raw[:len(raw) // 4 * 4])
    return [pcm[c::channels] for c in range(channels)]


def _window_energy(x, win, hop, n_frames, first_end):
    """Mean square of x over windows ending at first_end + k*hop."""
    c = array('d', [0.0]); c.extend(accumulate(v * v for v in x))
    last = len(c) - 1
    out = array('d')
    for k in range(n_frames):
        e = min(int(first_end + k * hop), last)
        out.append((c[e] - c[max(0, e - win)]) / win)
    return out


# ---------------- analysis & beat tracking ----------------

def analyse(src, bpm_hint=None):
    """Per-frame band energies (4 bands), onset envelope and tracked beats (seconds) of the original audio."""
    fc = '[0:a:0]aformat=channel_layouts=mono,aresample=%d,asplit=4%s;%s;%sjoin=inputs=4:channel_layout=4.0' % (
        RATE, ''.join(f'[s{i}]' for i in range(4)),
        ';'.join(f'[s{i}]{b}[b{i}]' for i, b in enumerate(BANDS)), ''.join(f'[b{i}]' for i in range(4)))
    chans = decode(src, 4, fc)
    n = len(chans[0]) // HOP
    if n < 100: raise SystemExit(f'{src}: audio too short')
    bands = [_window_energy(x, 2 * HOP, HOP, n, HOP) for x in chans]
    env = [0.0] * n
    for e in bands:  # positive log-energy flux, summed over bands
        prev = 10 * math.log10(e[0] + 1e-10)
        for t in range(1, n):
            v = 10 * math.log10(e[t] + 1e-10)
            if v > prev: env[t] += v - prev
            prev = v
    w = int(0.25 * RATE / HOP)  # remove the slowly varying part (~0.5 s) and normalise
    c = [0.0] + list(accumulate(env))
    env = [max(0.0, env[t] - (c[min(n, t + w + 1)] - c[max(0, t - w)]) / (min(n, t + w + 1) - max(0, t - w))) for t in range(n)]
    sd = math.sqrt(sum(v * v for v in env) / n) or 1.0
    env = [v / sd for v in env]
    period = tempo_curve(env, bpm_hint)
    sec = HOP / RATE
    return dict(env=env, bands=bands, fps=RATE / HOP, beats=[f * sec for f in track_beats(env, period)],
                bpm=60 / (statistics.median(period) * sec))


def tempo_curve(env, bpm_hint=None, win_s=8.0, hop_s=2.0):
    """Beat period (fractional frames) for every frame. Songs change tempo (sections, accelerando), so the period is
    measured in overlapping windows, then smoothed with Viterbi: it may drift, but not jump to half/double speed.
    Each candidate lag is scored with its multiples (a comb) so only real periodicities win."""
    fps, n = RATE / HOP, len(env)
    lo, hi = int(fps * 60 / 200), int(fps * 60 / 45) + 1
    width, step = min(n, int(win_s * fps)), int(hop_s * fps)
    starts = list(range(0, n - width + 1, step)) or [0]
    needed = sorted({k * lag for lag in range(lo - 1, hi + 2) for k in range(1, 5)})
    prior, sigma = bpm_hint or 100.0, (0.3 if bpm_hint else 0.8)
    log_prior = {lag: -0.5 * (math.log2(60 * fps / lag / prior) / sigma) ** 2 for lag in range(lo, hi + 1)}
    combs, obs = [], []
    for s in starts:
        seg = env[s:s + width]
        ac = {lag: sum(a * b for a, b in zip(seg[lag:], seg)) / max(1, len(seg) - lag) for lag in needed}
        comb = {lag: sum(ac[k * lag] / k for k in range(1, 5)) for lag in range(lo - 1, hi + 2)}
        top = max(comb.values()) or 1.0
        combs.append(comb)
        obs.append({lag: 4 * math.log(1e-3 + comb[lag] / top) + log_prior[lag] for lag in range(lo, hi + 1)})
    lags = range(lo, hi + 1)
    jump = lambda a, b: 30 * math.log2(b / a) ** 2  # ~10 % per window is cheap, an octave is not
    score, back = dict(obs[0]), []
    for o in obs[1:]:
        prev = {b: max(lags, key=lambda a: score[a] - jump(a, b)) for b in lags}
        back.append(prev)
        score = {b: score[prev[b]] - jump(prev[b], b) + o[b] for b in lags}
    path = [max(lags, key=lambda l: score[l])]
    for prev in reversed(back): path.append(prev[path[-1]])
    path.reverse()
    periods = []
    for comb, lag in zip(combs, path):  # parabolic refinement: a frame is 23 ms, i.e. a few % of tempo
        a, b, c = comb[lag - 1], comb[lag], comb[lag + 1]
        periods.append(lag + (0.5 * (a - c) / (a - 2 * b + c) if a - 2 * b + c < 0 else 0.0))
    centres = [s + width / 2 for s in starts]
    out = []
    for t in range(n):  # linear interpolation between window centres
        i = min(max(bisect.bisect_right(centres, t) - 1, 0), len(centres) - 1)
        j = min(i + 1, len(centres) - 1)
        f = 0.0 if i == j else min(1.0, max(0.0, (t - centres[i]) / (centres[j] - centres[i])))
        out.append(periods[i] + f * (periods[j] - periods[i]))
    return out


def track_beats(env, period, tightness=100.0):
    """Dynamic-programming beat tracker (Ellis 2007) following a per-frame beat period. Returns beat frame indices."""
    n = len(env)
    score, back = [0.0] * n, [-1] * n
    for t in range(n):
        p = period[t]
        best, arg = 0.0, -1
        for gap in range(max(1, int(p / 2)), min(int(p * 2), t) + 1):
            v = score[t - gap] - tightness * math.log(gap / p) ** 2
            if v > best: best, arg = v, t - gap
        score[t] = env[t] + best
        back[t] = arg
    # Start backtracking from the best-scoring frame within the last two periods that still has music.
    active = [t for t in range(n) if env[t] > 0.1]
    end = active[-1] if active else n - 1
    t = max(range(max(0, end - int(2 * period[end])), end + 1), key=lambda i: score[i])
    beats = []
    while t >= 0:
        beats.append(t); t = back[t]
    return beats[::-1]


def click_track(beats, accents, duration, path):
    """Mono WAV with a click per beat; higher click on each beat index in `accents` (downbeats)."""
    n = int(duration * RATE) + RATE
    buf = array('h', [0]) * n
    clen = int(0.03 * RATE)
    for i, b in enumerate(beats):
        f = 1760.0 if i in accents else 880.0
        start = int(b * RATE)
        for k in range(min(clen, max(0, n - start))):
            buf[start + k] = int(12000 * math.sin(2 * math.pi * f * k / RATE) * (1 - k / clen))
    with wave.open(str(path), 'wb') as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(RATE); w.writeframes(buf.tobytes())


def loudness(src):
    """Per-channel energy frames every 10 ms over ~93 ms windows. Returns (timestamps, [left, right], duration)."""
    left, right = decode(src, 2)
    dur = len(left) / RATE
    win_s = LOUD_WIN / RATE
    n = int((dur - win_s) / LOUD_HOP_S) + 1
    hop = LOUD_HOP_S * RATE
    times = [win_s + k * LOUD_HOP_S for k in range(n)]
    return times, [_window_energy(x, LOUD_WIN, hop, n, LOUD_WIN) for x in (left, right)], dur
