import numpy as np
from scipy.signal import lfilter, butter, fftconvolve
from scipy.io import wavfile

SR = 44100
BPM = 60
BEAT = 60 / BPM
BARS = 24
rng = np.random.default_rng(11)
N = int((BARS * 4 * BEAT + 6) * SR)
dry = np.zeros((N, 2))
wet = np.zeros((N, 2))   # reverb send
pad = np.zeros((N, 2))   # sidechained bus (drone / choir pads)
duck = np.ones(N)

def f(m): return 440 * 2 ** ((m - 69) / 12)

def put(bus, sig, beat, gain=1.0, pan=0.0, send=0.0):
    i = int(beat * BEAT * SR)
    if i >= N: return
    sig = sig[: N - i]
    l, r = np.cos((pan + 1) * np.pi / 4), np.sin((pan + 1) * np.pi / 4)
    bus[i:i + len(sig), 0] += sig * gain * l
    bus[i:i + len(sig), 1] += sig * gain * r
    if send:
        wet[i:i + len(sig), 0] += sig * gain * send * l
        wet[i:i + len(sig), 1] += sig * gain * send * r

def bp(x, lo, hi):
    b, a = butter(2, [lo / (SR / 2), min(hi / (SR / 2), 0.99)], btype="band")
    return lfilter(b, a, x)

def lp(x, fc):
    b, a = butter(2, min(fc / (SR / 2), 0.99)); return lfilter(b, a, x)

def hp(x, fc):
    b, a = butter(2, fc / (SR / 2), btype="high"); return lfilter(b, a, x)

# ---------- instruments ----------
def pluck(m, dur, bright=0.5, decay=0.996):
    """Karplus-Strong: oud / qanun / psaltery."""
    fr = f(m); n = int(dur * SR); P = max(2, int(round(SR / fr - 0.5)))
    x = np.zeros(n); burst = rng.uniform(-1, 1, P)
    burst = lp(burst, 800 + bright * 9000)
    x[:P] = burst
    a = np.zeros(P + 2); a[0] = 1; a[P] = -0.5 * decay; a[P + 1] = -0.5 * decay
    y = lfilter([1], a, x)
    y *= np.minimum(1, np.linspace(n / (0.02 * SR), 0, n))  # fade tail
    return y / (np.max(np.abs(y)) + 1e-9)

def formant(m, dur, forms, att=0.08, rel=0.15, vib=0.006, vrate=5.2, voices=3, tilt=1.0):
    """Additive source with formant bumps: choir, zurna, hurdy-gurdy."""
    n = int((dur + rel) * SR); t = np.arange(n) / SR; out = np.zeros(n)
    for v in range(voices):
        fr = f(m) * (1 + (v - (voices - 1) / 2) * 0.004)
        vd = np.minimum(1, t / 0.4) * vib
        ph = 2 * np.pi * np.cumsum(fr * (1 + vd * np.sin(2 * np.pi * (vrate + 0.3 * v) * t + v))) / SR
        k = 1
        while k * fr < 7000:
            amp = (1 / k ** tilt) * (0.08 + sum(g * np.exp(-((k * fr - fc) / bw) ** 2) for fc, bw, g in forms))
            out += amp * np.sin(k * ph + v * k)
            k += 1
    env = np.minimum(1, t / att) * np.minimum(1, np.maximum(0, (dur + rel - t) / rel))
    out *= env
    return out / (np.max(np.abs(out)) + 1e-9)

CHOIR = [(650, 180, 1.0), (1080, 200, 0.6), (2650, 300, 0.25)]
ZURNA = [(1100, 300, 0.7), (1900, 500, 1.0), (3200, 600, 0.6)]
GURDY = [(500, 400, 1.0), (1500, 800, 0.5), (3000, 900, 0.3)]

def choir(m, dur): return formant(m, dur, CHOIR, att=0.12, rel=0.3, voices=4, tilt=1.2)
def zurna(m, dur): return formant(m, dur, ZURNA, att=0.015, rel=0.05, vib=0.008, vrate=6, voices=2, tilt=0.6)
def gurdy(m, dur): return formant(m, dur, GURDY, att=0.3, rel=0.5, vib=0.001, voices=3, tilt=0.8)

def ney(m, dur):
    n = int((dur + 0.08) * SR); t = np.arange(n) / SR; fr = f(m)
    vib = np.minimum(1, t / 0.3) * 0.007 * np.sin(2 * np.pi * 5.5 * t)
    ph = 2 * np.pi * np.cumsum(fr * (1 + vib)) / SR
    tone = np.sin(ph) + 0.25 * np.sin(2 * ph) + 0.08 * np.sin(3 * ph)
    breath = bp(rng.normal(0, 1, n), fr * 0.9, fr * 2.5) * 0.9
    env = np.minimum(1, t / 0.04) * np.minimum(1, np.maximum(0, (dur + 0.08 - t) / 0.08))
    y = (tone + breath * (0.5 + 2 * np.exp(-t / 0.05))) * env
    return y / np.max(np.abs(y))

def dum(strength=1.0):   # big frame drum (daf) low stroke -> the "kick"
    n = int(0.45 * SR); t = np.arange(n) / SR
    fr = 48 + 90 * np.exp(-t / 0.035)
    y = np.sin(2 * np.pi * np.cumsum(fr) / SR) * np.exp(-t / 0.14)
    y += 0.25 * lp(rng.normal(0, 1, n), 900) * np.exp(-t / 0.02)
    return np.tanh(2.2 * y) * strength

def tek(strength=1.0):   # darbuka rim stroke -> the "snare"
    n = int(0.12 * SR); t = np.arange(n) / SR
    y = bp(rng.normal(0, 1, n), 1800, 6000) * np.exp(-t / 0.022)
    y += 0.6 * np.sin(2 * np.pi * 430 * t) * np.exp(-t / 0.03)
    return y / np.max(np.abs(y)) * strength

def clap():
    n = int(0.25 * SR); t = np.arange(n) / SR; y = np.zeros(n)
    for d in (0, 0.011, 0.023, 0.034):
        k = int(d * SR); e = np.zeros(n); e[k:] = np.exp(-t[: n - k] / (0.012 if d < 0.03 else 0.07))
        y += rng.normal(0, 1, n) * e
    y = bp(y, 900, 3500)
    return y / np.max(np.abs(y))

def zil(open_=False):    # finger cymbals -> the "hi-hat"
    d = 0.35 if open_ else 0.05
    n = int(d * 4 * SR); t = np.arange(n) / SR
    y = sum(np.sin(2 * np.pi * fr * t + i) for i, fr in enumerate((3120, 4410, 5230, 6870, 8140, 9650)))
    y = hp(y + 0.6 * rng.normal(0, 1, n), 3000) * np.exp(-t / d)
    return y / np.max(np.abs(y))

def bell(m, dur=5.0):
    n = int(dur * SR); t = np.arange(n) / SR; fr = f(m)
    parts = [(0.5, 1, 6), (1, 0.8, 4.5), (1.19, 0.6, 3), (1.5, 0.4, 2.5), (2, 0.5, 2), (2.74, 0.25, 1.2), (4.07, 0.15, 0.7)]
    y = sum(a * np.sin(2 * np.pi * fr * r * t) * np.exp(-t / d) for r, a, d in parts)
    return y / np.max(np.abs(y))

# cache drum hits
DUM, TEK, CLAP, ZC, ZO = dum(), tek(), clap(), zil(), zil(True)

def kick(beat, g=1.0, side=True):
    put(dry, DUM, beat, 0.95 * g)
    if side:
        i = int(beat * BEAT * SR); L = int(0.28 * SR)
        if i + L < N:
            duck[i:i + L] = np.minimum(duck[i:i + L], 0.25 + 0.75 * np.linspace(0, 1, L) ** 1.5)

KEM = [(900, 600, 1.0), (2300, 900, 0.5)]
DUD = [(480, 260, 1.0), (1150, 400, 0.3)]

def kem(m, dur, att=0.3):   # kemence / vielle: the "string section"
    return formant(m, dur, KEM, att=att, rel=0.5, vib=0.009, vrate=5.6, voices=2, tilt=0.9)

def duduk(m, dur):          # the lead "vocal"
    y = formant(m, dur, DUD, att=0.09, rel=0.25, vib=0.012, vrate=4.8, voices=1, tilt=1.25)
    n = len(y); t = np.arange(n) / SR
    y += 0.12 * bp(rng.normal(0, 1, n), 600, 2500) * np.minimum(1, t / 0.05) * np.minimum(1, np.maximum(0, (n / SR - t) / 0.25))
    return y / np.max(np.abs(y))

def line(inst, notes, b0, tr=0, g=0.5, pan=0.0, send=0.4, bus=None, stretch=1.0, legato=1.0):
    for s, d, m in notes:
        put(dry if bus is None else bus, inst(m + tr, d * stretch * BEAT * legato), b0 + s * stretch, g, pan, send)
# ---------- Ave Maris Stella (mode I, 9th-century hymn), one phrase per bar ----------
# For the descent into the Sunken Tribunal (VD.330-345): a hymn to the star of the sea, sung under the sea.
# Restrained: no clap, a slow heartbeat on the daf, a sea swell instead of a riser.
C, D, E, F, G, A, Bb = 60, 62, 64, 65, 67, 69, 70
P1 = [(0, 1, D), (1, 1, A), (2, .5, A), (2.5, .5, Bb), (3, .5, A), (3.5, .5, G)]          # Ave maris stella
P2 = [(0, .5, F), (.5, .5, G), (1, 1, A), (2, .5, G), (2.5, .5, F), (3, .5, E), (3.5, .5, D)]  # Dei mater alma
P3 = [(0, .5, C), (.5, .5, D), (1, .5, F), (1.5, .5, G), (2, 1, A), (3, .5, G), (3.5, .5, F)]  # atque semper virgo
P4 = [(0, .5, F), (.5, .5, D), (1, .5, E), (1.5, .5, C), (2, 2, D)]                          # felix caeli porta
CHANT = [(s + 4 * i, d, m) for i, p in enumerate((P1, P2, P3, P4)) for s, d, m in p]

# the bass: D - F - C - D (dorian), open fifths in the pads
CH = [(0, 4, (38, [50, 57, 62, 65, 69])), (4, 4, (41, [53, 57, 60, 65, 69])),
      (8, 4, (36, [48, 55, 60, 64, 67])), (12, 4, (38, [50, 57, 62, 65, 69]))]

def chord_at(beat):
    for s0, d0, c in CH:
        if s0 <= beat % 16 < s0 + d0: return c

def harp(b0, tr, bars=4, step=0.5, g=0.3, shape=(0, 1, 2, 3, 4, 3, 2, 1)):
    for i, p in enumerate(np.arange(0, 4 * bars, step)):
        t = chord_at(p)[1]
        put(dry, pluck(t[shape[i % len(shape)]] + tr, 3.0, bright=0.6, decay=0.998), b0 + p, g * (1.15 if i % len(shape) == 0 else 0.85),
            0.45 * np.sin(i * 0.8), 0.55)

def oud_bass(b0, tr, g=0.5):
    for s0, d0, c in CH:
        put(dry, pluck(c[0] + tr, d0 * BEAT * 1.2, bright=0.1, decay=0.9988), b0 + s0, g, 0, 0.15)

def strings(b0, tr, g=0.12, high=False):
    for s0, d0, c in CH:
        for j, idx in enumerate((1, 2) + ((4,) if high else ())):
            put(pad, kem(c[1][idx] + tr, d0 * BEAT), b0 + s0, g, (-0.5, 0.5, 0)[j], 0.7)

def choir_pad(b0, tr, g=0.12):
    for s0, d0, c in CH:
        for j, idx in enumerate((0, 1, 3)):
            put(pad, choir(c[1][idx] + tr, d0 * BEAT), b0 + s0, g, (-0.3, 0.3, 0)[j], 0.8)

def heartbeat(b0, bars, level=1.0):
    for bar in range(bars):
        b = b0 + 4 * bar
        put(dry, DUM, b, 0.5 * level, 0, 0.35); put(dry, DUM, b + 0.5, 0.3 * level, 0, 0.35)
        put(dry, DUM, b + 2, 0.38 * level, 0, 0.35)
        for e in (1, 3): put(dry, ZC, b + e + 0.5, 0.035 * level, 0.4, 0.3)

def sea(b0, beats, g=0.10):
    n = int(beats * BEAT * SR); t = np.arange(n) / SR
    x = lp(rng.normal(0, 1, n), 700) * (0.55 + 0.45 * np.sin(2 * np.pi * t / (8 * BEAT) - np.pi / 2))
    put(pad, x / np.max(np.abs(x)), b0, g, 0, 0.6)

B = lambda bar: bar * 4

# INTRO (0-2): a far bell, the sea, the harp alone
put(dry, bell(50, 7), 0, 0.2, 0, 0.95)
sea(0, BARS * 4, g=0.08)
for i, p in enumerate(np.arange(0, 8, 0.5)):
    t = [50, 57, 62, 65, 69, 65, 62, 57]
    put(dry, pluck(t[i % 8], 3.0, 0.6, 0.998), p, 0.24, 0.4 * np.sin(i), 0.6)

# VERSE 1 (2-6): duduk alone, the harp, the bass
b0 = B(2)
line(duduk, CHANT, b0, g=0.48, send=0.6)
harp(b0, 0, g=0.22); oud_bass(b0, 0, g=0.4)

# VERSE 2 (6-10): ney an octave up, strings and the heartbeat
b0 = B(6)
line(ney, CHANT, b0, tr=12, g=0.28, pan=0.2, send=0.7)
harp(b0, 0, g=0.22); oud_bass(b0, 0, g=0.45); strings(b0, 0, g=0.10); heartbeat(b0, 4, 0.8)

# CHORUS (10-14): the choir takes the hymn, two octaves
def chorus(b0, tr, lv=1.0):
    line(choir, CHANT, b0, tr=tr, g=0.32 * lv, pan=-0.25, send=0.8)
    line(choir, CHANT, b0, tr=tr - 12, g=0.24 * lv, pan=0.25, send=0.8)
    line(kem, CHANT, b0, tr=tr + 12, g=0.16 * lv, pan=0.35, send=0.7)
    harp(b0, tr, step=0.25, g=0.17, shape=(0, 2, 3, 4, 3, 2, 1, 2))
    oud_bass(b0, tr, g=0.55); strings(b0, tr, g=0.12 * lv, high=True); choir_pad(b0, tr, g=0.09 * lv)
    heartbeat(b0, 4, lv)

chorus(B(10), 0)

# BRIDGE (14-18): it falls away; the first phrase alone, low, then the ney over the gurdy drone
b0 = B(14)
line(choir, P1, b0, tr=-12, g=0.4, send=0.95)
line(ney, P4, b0 + 8, tr=12, g=0.24, pan=0.2, send=0.95)
for m, p in ((38, -0.3), (45, 0.3)): put(pad, gurdy(m, 15 * BEAT), b0, 0.09, p, 0.7)

# LAST CHORUS (18-22), then OUTRO (22-24): the harp alone again, back into the loop
chorus(B(18), 0, lv=1.1)
b0 = B(22)
for i, p in enumerate(np.arange(0, 8, 0.5)):
    t = [50, 57, 62, 65, 69, 65, 62, 57]
    put(dry, pluck(t[i % 8], 3.0, 0.6, 0.998), b0 + p, 0.22, 0.4 * np.sin(i), 0.6)
put(pad, gurdy(38, 8 * BEAT), b0, 0.07, 0, 0.7)


# ---------- mix (seamless loop) ----------
mix = dry + pad
n_ir = int(3.5 * SR); tt = np.arange(n_ir) / SR
for ch in range(2):
    ir = rng.normal(0, 1, n_ir) * np.exp(-tt / 0.8); ir = lp(ir, 4500)
    ir /= np.sqrt(np.sum(ir ** 2))
    mix[:, ch] += 0.5 * fftconvolve(wet[:, ch] + 0.5 * pad[:, ch], ir)[:N]
L = int(round(BARS * 4 * BEAT * SR))          # exact loop length
tail = mix[L:]; mix = mix[:L].copy(); mix[:len(tail)] += tail   # fold the reverb tail onto the loop start
mix /= np.max(np.abs(mix))
mix = np.tanh(1.5 * mix) / np.tanh(1.5)
wavfile.write("Ave_Maris_Stella_loop_v1.wav", SR, (mix * 0.97 * 32767).astype(np.int16))
print("ok", L / SR)
