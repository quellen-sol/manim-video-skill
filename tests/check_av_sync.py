#!/usr/bin/env python3
"""Check that narration in a delivered video sits exactly where the scene timed it.

Reads the delivered video's audio track as raw PCM on stdin (s16le, mono, 16 kHz; decode it with
the render image's ffmpeg, as test_container.sh does), finds the spoken stretches, and compares
them with where each narration clip should sound:
  - voiceover mode (--srt): the <Scene>.srt manim-voiceover writes next to Manim's video gives each
    sentence's start; out/media/voiceovers/cache.json maps the sentence to its WAV clip;
  - mux mode (--timeline): out/audio/timeline.json gives each beat's start and WAV clip.
A clip's speech should sound from start + (the clip's own leading silence) to start + (clip length
- its trailing silence); the same detector measures the clips and the delivered track.

    ffmpeg -i VIDEO -map 0:a:0 -ac 1 -ar 16000 -f s16le - \\
        | check_av_sync.py (--srt SCENE.srt --clips out/media/voiceovers | --timeline out/audio/timeline.json)

PASS when there is one spoken stretch per clip and each starts and ends within --tol (default
0.1 s) of where its clip puts it, inside the video. Exit 0 on PASS, 1 on FAIL. Stdlib only; clips
must be WAV (Piper's voiceover clips, and every mux-mode clip).
"""

from __future__ import annotations

import argparse
import array
import json
import re
import sys
import wave
from pathlib import Path

WINDOW = 0.01      # seconds per analysis window
THRESHOLD = 32768 * 10 ** (-40 / 20)   # -40 dBFS peak
MIN_GAP = 0.3      # silences shorter than this are pauses inside a sentence


def spans(samples: array.array, rate: int) -> list[tuple[float, float]]:
    """Spoken stretches (start, end) in seconds."""
    n = max(1, int(rate * WINDOW))
    voiced = [max(map(abs, samples[i:i + n]), default=0) >= THRESHOLD for i in range(0, len(samples), n)]
    out: list[list[float]] = []
    for k, v in enumerate(voiced):
        if not v:
            continue
        t0, t1 = k * n / rate, (k + 1) * n / rate
        if out and t0 - out[-1][1] < MIN_GAP:
            out[-1][1] = t1
        else:
            out.append([t0, t1])
    return [(a, min(b, len(samples) / rate)) for a, b in out]


def read_wav(path: Path) -> tuple[array.array, int]:
    with wave.open(str(path), "rb") as w:
        if w.getsampwidth() != 2:
            raise SystemExit(f"check_av_sync: {path} is not 16-bit PCM")
        ch, rate, raw = w.getnchannels(), w.getframerate(), w.readframes(w.getnframes())
    a = array.array("h", raw)
    if sys.byteorder == "big":
        a.byteswap()
    return (a[::ch] if ch > 1 else a), rate


def clip_window(path: Path, start: float) -> tuple[float, float]:
    """Where the clip's speech should sound if the clip starts at START."""
    samples, rate = read_wav(path)
    s = spans(samples, rate)
    if not s:
        raise SystemExit(f"check_av_sync: no speech in clip {path}")
    return start + s[0][0], start + s[-1][1]


def expected_from_srt(srt: Path, clips: Path) -> list[tuple[str, float, float]]:
    cache = json.loads((clips / "cache.json").read_text())
    by_text = {" ".join(e["input_text"].split()): clips / e["final_audio"] for e in cache}
    out = []
    for start, text in re.findall(r"(\d+:\d+:\d+,\d+) --> \S+\s*\n(.+?)(?:\n\n|\n*\Z)", srt.read_text(), re.S):
        h, m, sec = start.replace(",", ".").split(":")
        t = int(h) * 3600 + int(m) * 60 + float(sec)
        key = " ".join(text.split())
        if key not in by_text:
            raise SystemExit(f"check_av_sync: no clip in cache.json for cue {key!r}")
        out.append((key, *clip_window(by_text[key], t)))
    return out


def expected_from_timeline(path: Path) -> list[tuple[str, float, float]]:
    tl = json.loads(path.read_text())
    return [(b["id"], *clip_window(path.parent / b["file"], b["start"])) for b in tl["beats"]]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--srt", type=Path, help="<Scene>.srt next to Manim's video (voiceover mode)")
    ap.add_argument("--clips", type=Path, help="manim-voiceover's clip directory (out/media/voiceovers)")
    ap.add_argument("--timeline", type=Path, help="out/audio/timeline.json (mux mode)")
    ap.add_argument("--tol", type=float, default=0.1, help="allowed offset in seconds (default 0.1)")
    a = ap.parse_args()
    if a.timeline:
        expected = expected_from_timeline(a.timeline)
    elif a.srt and a.clips:
        expected = expected_from_srt(a.srt, a.clips)
    else:
        ap.error("give --srt and --clips, or --timeline")
    pcm = array.array("h", sys.stdin.buffer.read())
    if sys.byteorder == "big":
        pcm.byteswap()
    duration = len(pcm) / 16000
    found = spans(pcm, 16000)
    ok = len(found) == len(expected) and bool(expected)
    print(f"av_sync: {len(expected)} clip(s), {len(found)} spoken stretch(es) in {duration:.2f} s of audio")
    for (name, e0, e1), (f0, f1) in zip(expected, found):
        good = abs(f0 - e0) <= a.tol and abs(f1 - e1) <= a.tol and f1 <= duration
        ok &= good
        print(f"  {name[:40]:<40} expected {e0:6.2f}-{e1:6.2f} s, heard {f0:6.2f}-{f1:6.2f} s "
              f"(start {f0 - e0:+.2f}, end {f1 - e1:+.2f}) {'ok' if good else 'OUT OF SYNC'}")
    print(f"av_sync: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
