"""Audio via ffmpeg: Ogg encoding, beat tracking and loudness analysis (stdlib only)."""
import math, shutil, subprocess, struct, wave
from array import array
from itertools import accumulate

RATE = 11025       # analysis sample rate
HOP = 256          # beat-tracking hop (~23 ms)
LOUD_WIN = 1024    # loudness window (~93 ms, like the game's LoudnessNRT data)
LOUD_HOP_S = 0.01


def ffmpeg():
    exe = shutil.which('ffmpeg')
    if not exe:
        raise SystemExit('ffmpeg not found on PATH. Install it (e.g. "winget install Gyan.FFmpeg" or "scoop install ffmpeg").')
    return exe


def run(args):
    p = subprocess.run([ffmpeg(), '-hide_banner', '-loglevel', 'error', '-y'] + args, capture_output=True)
    if p.returncode: raise SystemExit('ffmpeg failed: ' + p.stderr.decode(errors='replace'))
    return p.stdout


def encode_ogg(src, dst, pad_s=0.0, start=None, length=None, mono=False, extra_filter=None):
    """Encode to 48 kHz Ogg Vorbis (the format the game cooks). Returns the file bytes and sample count."""
    filters = [f'adelay={int(pad_s * 1000)}:all=1'] if pad_s > 0 else []
    if extra_filter: filters.append(extra_filter)
    args = []
    if start is not None: args += ['-ss', str(start)]
    if length is not None: args += ['-t', str(length)]
    args += ['-i', str(src), '-map', '0:a:0', '-vn']
    if filters: args += ['-af', ','.join(filters)]
    args += ['-ar', '48000', '-ac', '1' if mono else '2', '-c:a', 'libvorbis', '-q:a', '6', '-f', 'ogg', str(dst)]
    run(args)
    data = open(dst, 'rb').read()
    return data, ogg_samples(data)


def ogg_samples(data):
    """Total PCM samples = granule position of the last Ogg page."""
    i = data.rfind(b'OggS')
    return struct.unpack_from('<q', data, i + 6)[0]


def decode(src, channels=1, filter_complex=None):
    """Decode to float32 PCM at RATE. Returns a list of per-channel arrays."""
    args = ['-i', str(src)]
    if filter_complex: args += ['-filter_complex', filter_complex]
    else: args += ['-ac', str(channels)]
    raw = run(args + ['-ar', str(RATE), '-f', 'f32le', '-'])
    pcm = array('f'); pcm.frombytes(raw[:len(raw) // 4 * 4])
    return [pcm[c::channels] for c in range(channels)]


def _frame_energy(x, win, hop, n_frames, first_end):
    """Mean square of x over windows ending at first_end + k*hop."""
    c = [0.0] + list(accumulate(v * v for v in x))
    out = []
    for k in range(n_frames):
        e = min(int(first_end + k * hop), len(x))
        s = max(0, e - win)
        out.append((c[e] - c[s]) / win)
    return out


# ---------------- beat tracking ----------------

def onset_envelope(src):
    """Sum of positive log-energy flux over four frequency bands."""
    bands = ('lowpass=f=200', 'bandpass=f=500:width_type=o:w=1.5', 'bandpass=f=1600:width_type=o:w=1.5', 'highpass=f=3500')
    fc = '[0:a:0]aformat=channel_layouts=mono,aresample=%d,asplit=4%s;%s;%sjoin=inputs=4:channel_layout=4.0' % (
        RATE, ''.join(f'[s{i}]' for i in range(4)),
        ';'.join(f'[s{i}]{b}[b{i}]' for i, b in enumerate(bands)), ''.join(f'[b{i}]' for i in range(4)))
    chans = decode(src, 4, fc)
    n = len(chans[0]) // HOP
    env = [0.0] * n
    for x in chans:
        e = _frame_energy(x, 2 * HOP, HOP, n, HOP)
        loge = [10 * math.log10(v + 1e-10) for v in e]
        for t in range(1, n):
            d = loge[t] - loge[t - 1]
            if d > 0: env[t] += d
    # Remove the slowly varying part (~0.5 s) and normalise.
    w = int(0.25 * RATE / HOP)
    c = [0.0] + list(accumulate(env))
    env = [max(0.0, env[t] - (c[min(n, t + w + 1)] - c[max(0, t - w)]) / (min(n, t + w + 1) - max(0, t - w))) for t in range(n)]
    sd = math.sqrt(sum(v * v for v in env) / max(1, n)) or 1.0
    return [v / sd for v in env]


def estimate_period(env, bpm_hint=None):
    """Beat period in frames: autocorrelation weighted towards a comfortable conducting tempo."""
    fps = RATE / HOP
    prior = bpm_hint or 100.0
    best, best_lag = -1.0, None
    for lag in range(int(fps * 60 / 200), int(fps * 60 / 45) + 1):
        ac = sum(env[t] * env[t - lag] for t in range(lag, len(env))) / (len(env) - lag)
        bpm = 60 * fps / lag
        w = math.exp(-0.5 * (math.log2(bpm / prior) / (0.3 if bpm_hint else 0.8)) ** 2)
        if ac * w > best: best, best_lag = ac * w, lag
    return best_lag


def track_beats(env, period, tightness=100.0):
    """Dynamic-programming beat tracker (Ellis 2007). Returns beat frame indices."""
    n = len(env)
    score, back = [0.0] * n, [-1] * n
    lo, hi = max(1, int(period / 2)), int(period * 2)
    for t in range(n):
        best, arg = 0.0, -1
        for gap in range(lo, min(hi, t) + 1):
            v = score[t - gap] - tightness * math.log(gap / period) ** 2
            if v > best: best, arg = v, t - gap
        score[t] = env[t] + best
        back[t] = arg
    # Start backtracking from the best-scoring frame within the last two periods that still has music.
    active = [t for t in range(n) if env[t] > 0.1]
    end = active[-1] if active else n - 1
    t = max(range(max(0, end - 2 * period), end + 1), key=lambda i: score[i])
    beats = []
    while t >= 0:
        beats.append(t); t = back[t]
    return beats[::-1]


def detect_beats(src, bpm_hint=None):
    env = onset_envelope(src)
    period = estimate_period(env, bpm_hint)
    frames = track_beats(env, period)
    sec = HOP / RATE
    return [f * sec for f in frames], 60 / (period * sec)


def click_track(beats, duration, path):
    """Write a mono WAV with short clicks at each beat (accent every 4th) to check beat placement by ear."""
    n = int(duration * RATE) + RATE
    buf = array('h', [0]) * n
    for i, b in enumerate(beats):
        f, s = (1760.0, 0) if i % 4 == 0 else (880.0, 0)
        start = int(b * RATE)
        for k in range(int(0.03 * RATE)):
            if start + k < n:
                buf[start + k] = int(12000 * math.sin(2 * math.pi * f * k / RATE) * (1 - k / (0.03 * RATE)))
    with wave.open(str(path), 'wb') as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(RATE); w.writeframes(buf.tobytes())


# ---------------- loudness ----------------

def loudness(src):
    """Per-channel energy frames every 10 ms over ~93 ms windows. Returns (timestamps, [left, right])."""
    left, right = decode(src, 2)
    dur = len(left) / RATE
    win_s = LOUD_WIN / RATE
    n = int((dur - win_s) / LOUD_HOP_S) + 1
    hop = LOUD_HOP_S * RATE
    times = [win_s + k * LOUD_HOP_S for k in range(n)]
    return times, [_frame_energy(x, LOUD_WIN, hop, n, LOUD_WIN) for x in (left, right)], dur
