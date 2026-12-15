#!/usr/bin/env python3
"""Join rendered chapters into one video, and make a small copy under a size limit, with checks.

Usage:
  join_videos.py join OUT.mp4 IN1.mp4 IN2.mp4 ... [--report-dir DIR] [--small MB]
  join_videos.py small IN.mp4 OUT.mp4 --target-mb MB [--height 540] [--fps 15] [--audio-kbps 12]
                       [--report-dir DIR]

join   Concatenates the chapters in the order given. When every chapter has the same video stream
       parameters (codec, size, pixel format, frame rate: true for finals of one skill version), the
       video is stream-copied; otherwise it is re-encoded (H.264 CRF 18) to the first chapter's size
       and frame rate. The audio is always rebuilt: each chapter's audio is padded or trimmed to that
       chapter's video length, then the pieces are joined and encoded once (AAC 192 kbps). So the
       narration never drifts across seams (a plain stream-copy join adds the AAC priming delay at
       every seam: about 2 ms each, 21 ms after 10 chapters), and silent chapters get silence.
       Then it checks the result and writes DIR/join-report.md and .json (DIR defaults to OUT's
       folder): joined duration against the sum of the chapters, audio length against video length,
       qa_check.py on the joined file, the loudness on both sides of every seam, and stills at
       -1.0, -0.1, +0.1 and +1.0 s around every seam (DIR/seams/, one row per seam in sheet_NN.png).
       --small MB also makes the small copy of the joined file (below).

small  Re-encodes a video to fit MB megabytes (1 MB = 1,000,000 bytes) for sharing: speech audio as
       mono Opus (--audio-kbps, default 12), video as AV1 (SVT-AV1; H.265 or H.264 if the ffmpeg build
       lacks it) at --height (default 540) and --fps (default 15), with the video bitrate computed
       from the duration and re-encoded lower if the file comes out too big. It then picks the six
       most text-dense moments of the source (edge density) and writes DIR/small-legibility.png:
       left the source scaled to the small copy's size, right the small copy, one row per moment, at
       the small copy's real pixel size. Look at it: every formula must still be readable. AV1 plays
       in current Chrome, Edge, Firefox, VLC and mpv; the Windows Media Player app needs Microsoft's
       free AV1 Video Extension; older Apple devices have no AV1 decoder.

Exit status: 0 done and checks passed (WARNs allowed), 1 done but a check FAILed, 2 bad input,
4 ffmpeg failed. Needs ffmpeg and ffprobe (the render image has a build with SVT-AV1 and Opus;
render-in-container.sh --join / --small run this there). Python 3.9+, standard library only.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _ffbin import tool  # noqa: E402
from frames import make_sheets  # noqa: E402

FFMPEG, FFPROBE = tool("ffmpeg"), tool("ffprobe")
HERE = Path(__file__).resolve().parent
AUDIO_RATE = 48000


class Bad(Exception):
    pass


def run(cmd: list, what: str) -> None:
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        tail = "\n".join(r.stderr.strip().splitlines()[-12:])
        raise RuntimeError(f"ffmpeg failed while {what}:\n{tail}")


def info(path: Path) -> dict:
    """The stream facts a join or a small copy depends on."""
    if not path.is_file():
        raise Bad(f"no such video: {path}")
    r = subprocess.run([FFPROBE, "-v", "error", "-print_format", "json", "-show_format", "-show_streams",
                        str(path)], capture_output=True, text=True)
    if r.returncode != 0:
        raise Bad(f"not a readable video: {path}")
    d = json.loads(r.stdout)
    v = next((s for s in d["streams"] if s.get("codec_type") == "video"), None)
    a = next((s for s in d["streams"] if s.get("codec_type") == "audio"), None)
    if v is None:
        raise Bad(f"no video stream in {path}")
    num, den = (v.get("r_frame_rate") or "0/1").split("/")
    fps = float(num) / float(den or 1) if float(num) else 0.0
    fmt_dur = float(d["format"].get("duration") or 0)
    nb = int(v.get("nb_frames") or 0)
    vdur = nb / fps if nb and fps else float(v.get("duration") or fmt_dur)
    return {
        "path": str(path), "vcodec": v.get("codec_name"), "profile": v.get("profile"),
        "width": int(v["width"]), "height": int(v["height"]), "pix_fmt": v.get("pix_fmt"),
        "fps_str": v.get("r_frame_rate"), "fps": fps, "time_base": v.get("time_base"),
        "vdur": vdur, "duration": fmt_dur, "size": int(d["format"].get("size") or path.stat().st_size),
        "has_audio": a is not None, "acodec": a.get("codec_name") if a else None,
        "adur": float(a.get("duration") or 0) if a else 0.0,
    }


def volume(path: Path, start: float, length: float) -> tuple:
    """(mean, max) volume in dB of [start, start+length), or (None, None) without audio."""
    r = subprocess.run([FFMPEG, "-hide_banner", "-nostats", "-ss", f"{max(start, 0):.3f}", "-t", f"{length:.3f}",
                        "-i", str(path), "-vn", "-af", "volumedetect", "-f", "null", "-"],
                       capture_output=True, text=True)
    vals = {}
    for line in r.stderr.splitlines():
        for key in ("mean_volume", "max_volume"):
            if key + ":" in line:
                vals[key] = float(line.split(key + ":")[1].split("dB")[0])
    return vals.get("mean_volume"), vals.get("max_volume")


def still(video: Path, t: float, dest: Path, size: str | None = None) -> None:
    cmd = [FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{max(t, 0):.3f}", "-i", str(video),
           "-frames:v", "1"]
    if size:
        cmd += ["-vf", f"scale={size}:flags=lanczos"]
    run(cmd + [str(dest)], f"extracting a still at {t:.2f}s")


def qa(video: Path, expect_audio: bool, res: str, max_duration: float) -> dict:
    cmd = [sys.executable, str(HERE / "qa_check.py"), str(video),
           "--expect-audio" if expect_audio else "--expect-silent", "--expect-res", res,
           "--max-duration", f"{max_duration:.0f}", "--json"]
    r = subprocess.run(cmd, capture_output=True, text=True)
    try:
        return json.loads(r.stdout)
    except ValueError:
        return {"result": "FAIL", "checks": [{"level": "FAIL", "check": "qa", "message": r.stderr.strip()[-300:]}]}


# ---- join ----------------------------------------------------------------------------------------
def join(out: Path, inputs: list, report_dir: Path) -> tuple:
    if len(inputs) < 2:
        raise Bad("join needs at least two input videos")
    if out.resolve() in [p.resolve() for p in inputs]:
        raise Bad("the output must not be one of the inputs")
    chapters = [info(p) for p in inputs]
    first = chapters[0]
    keys = ("vcodec", "profile", "width", "height", "pix_fmt", "fps_str", "time_base")
    same = all(all(c[k] == first[k] for k in keys) for c in chapters)
    any_audio = any(c["has_audio"] for c in chapters)
    report_dir.mkdir(parents=True, exist_ok=True)
    out.parent.mkdir(parents=True, exist_ok=True)

    audio_chains, labels = [], []
    for i, c in enumerate(chapters):
        n = i + 1 if same else i        # input index: in copy mode input 0 is the concat list
        if c["has_audio"]:
            audio_chains.append(f"[{n}:a]aresample={AUDIO_RATE},aformat=sample_fmts=fltp:channel_layouts=stereo,"
                                f"apad,atrim=0:{c['vdur']:.6f},asetpts=N/SR/TB[a{i}]")
        else:
            audio_chains.append(f"anullsrc=r={AUDIO_RATE}:cl=stereo,atrim=0:{c['vdur']:.6f},asetpts=N/SR/TB[a{i}]")
        labels.append(f"[a{i}]")
    audio_args = ["-c:a", "aac", "-b:a", "192k"] if any_audio else []
    cmd = [FFMPEG, "-hide_banner", "-loglevel", "error", "-y"]
    if same:
        listing = out.parent / f".{out.stem}-concat.txt"
        listing.write_text("".join("file '" + str(Path(c["path"]).resolve()).replace("'", "'\\''") + "'\n"
                                   for c in chapters))
        cmd += ["-f", "concat", "-safe", "0", "-i", str(listing)]
        for c in chapters:
            cmd += ["-i", c["path"]]
        if any_audio:
            graph = ";".join(audio_chains) + ";" + "".join(labels) + f"concat=n={len(chapters)}:v=0:a=1[aout]"
            cmd += ["-filter_complex", graph, "-map", "0:v:0", "-map", "[aout]"]
        else:
            cmd += ["-map", "0:v:0"]
        cmd += ["-c:v", "copy", *audio_args, "-movflags", "+faststart", str(out)]
        mode = "stream copy (identical video parameters); audio rebuilt per chapter"
    else:
        w, h, fps = first["width"], first["height"], first["fps_str"]
        chains = []
        for i, c in enumerate(chapters):
            cmd += ["-i", c["path"]]
            chains.append(f"[{i}:v]scale={w}:{h}:force_original_aspect_ratio=decrease,"
                          f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,fps={fps},format=yuv420p,setsar=1,"
                          f"trim=0:{c['vdur']:.6f},setpts=PTS-STARTPTS[v{i}]")
        if any_audio:
            pairs = "".join(f"[v{i}][a{i}]" for i in range(len(chapters)))
            graph = ";".join(chains + audio_chains) + f";{pairs}concat=n={len(chapters)}:v=1:a=1[vout][aout]"
            cmd += ["-filter_complex", graph, "-map", "[vout]", "-map", "[aout]"]
        else:
            graph = ";".join(chains) + ";" + "".join(f"[v{i}]" for i in range(len(chapters))) \
                + f"concat=n={len(chapters)}:v=1:a=0[vout]"
            cmd += ["-filter_complex", graph, "-map", "[vout]"]
        cmd += ["-c:v", "libx264", "-crf", "18", "-preset", "medium", "-pix_fmt", "yuv420p", *audio_args,
                "-movflags", "+faststart", str(out)]
        diff = sorted({k for c in chapters for k in keys if c[k] != first[k]})
        mode = f"re-encoded to {w}x{h} at {fps} fps (chapters differ in: {', '.join(diff)})"
    run(cmd, "joining")
    if same:
        listing.unlink(missing_ok=True)

    res = info(out)
    checks = []

    def add(level, check, msg):
        checks.append({"level": level, "check": check, "message": msg})

    expected = sum(c["vdur"] for c in chapters)
    frame = 1.0 / (first["fps"] or 30)
    off = res["vdur"] - expected
    add("PASS" if abs(off) <= frame * len(chapters) else ("WARN" if abs(off) <= 0.5 else "FAIL"), "length",
        f"joined video {res['vdur']:.3f}s, chapters add up to {expected:.3f}s ({off * 1000:+.0f} ms)")
    if any_audio:
        drift = res["adur"] - res["vdur"]
        add("PASS" if abs(drift) <= 0.05 else "WARN", "av",
            f"audio {res['adur']:.3f}s against video {res['vdur']:.3f}s ({drift * 1000:+.0f} ms); every chapter's "
            "audio was cut to its own video length, so seams cannot drift")
    q = qa(out, any_audio, f"{res['width']}x{res['height']}", expected + 60)
    for c in q.get("checks", []):
        add(c["level"], "qa:" + c["check"], c["message"])

    seams, stills = [], []
    sdir = report_dir / "seams"
    sdir.mkdir(exist_ok=True)
    t = 0.0
    for k, c in enumerate(chapters[:-1], 1):
        t += c["vdur"]
        before = volume(out, t - 1.5, 1.5) if any_audio else (None, None)
        after = volume(out, t, 1.5) if any_audio else (None, None)
        seams.append({"seam": k, "t": round(t, 3), "from": Path(c["path"]).name,
                      "to": Path(chapters[k]["path"]).name,
                      "mean_db_before": before[0], "mean_db_after": after[0]})
        for d in (-1.0, -0.1, 0.1, 1.0):
            p = sdir / f"seam{k:02d}_{'+' if d > 0 else '-'}{abs(d):.1f}s.png"
            still(out, t + d, p)
            stills.append(p)
    sheets = make_sheets(stills, sdir, cols=4, per_sheet=16, tile_width=400) if stills else []

    worst = "FAIL" if any(c["level"] == "FAIL" for c in checks) else (
        "WARN" if any(c["level"] == "WARN" for c in checks) else "PASS")
    rep = {"output": str(out), "mode": mode, "result": worst, "duration": res["vdur"], "size": res["size"],
           "chapters": [{k: c[k] for k in ("path", "vdur", "has_audio", "width", "height", "fps_str", "vcodec")}
                        for c in chapters],
           "checks": checks, "seams": seams, "seam_sheets": [str(s) for s in sheets]}
    (report_dir / "join-report.json").write_text(json.dumps(rep, indent=1) + "\n")
    md = [f"# Join report: {out.name}", "", f"- Result: **{worst}**", f"- Mode: {mode}",
          f"- Duration {res['vdur']:.3f} s, {res['width']}x{res['height']}, {res['size']:,} bytes", "",
          "| # | chapter | seconds | audio |", "|---|---|---|---|"]
    md += [f"| {i} | {Path(c['path']).parent.parent.name}/{Path(c['path']).name} | {c['vdur']:.3f} | "
           f"{'yes' if c['has_audio'] else 'no (silence added)'} |" for i, c in enumerate(chapters, 1)]
    md += ["", "## Checks", ""] + [f"- {c['level']} {c['check']}: {c['message']}" for c in checks]
    md += ["", "## Seams", "", "Stills at -1.0, -0.1, +0.1 and +1.0 s, one row per seam: "
           + ", ".join(str(s) for s in sheets), "", "| seam | at (s) | mean dB before | mean dB after |",
           "|---|---|---|---|"]
    md += [f"| {s['seam']} | {s['t']:.3f} | {s['mean_db_before']} | {s['mean_db_after']} |" for s in seams]
    (report_dir / "join-report.md").write_text("\n".join(md) + "\n")
    print(f"join: {out} ({res['vdur']:.1f} s, {res['size']:,} bytes) {mode}; result {worst}")
    for c in checks:
        print(f"  {c['level']:<4} {c['check']}: {c['message']}")
    print(f"REPORT: {report_dir / 'join-report.md'}")
    for s in sheets:
        print(f"SEAMS: {s}")
    return out, worst


# ---- small copy ----------------------------------------------------------------------------------
def encoders() -> str:
    return subprocess.run([FFMPEG, "-hide_banner", "-encoders"], capture_output=True, text=True).stdout


def gray(video: Path, t: float, w: int = 192, h: int = 108) -> bytes:
    r = subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-ss", f"{t:.3f}", "-i", str(video),
                        "-frames:v", "1", "-vf", f"scale={w}:{h},format=gray", "-f", "rawvideo", "-"],
                       capture_output=True)
    return r.stdout if len(r.stdout) == w * h else b""


def edge_density(px: bytes, w: int = 192, h: int = 108) -> int:
    """Sum of strong horizontal and vertical brightness steps: high for text, formulas and tables."""
    if not px:
        return 0
    score = 0
    for y in range(h - 1):
        row, nxt = px[y * w:(y + 1) * w], px[(y + 1) * w:(y + 2) * w]
        for x in range(w - 1):
            if abs(row[x + 1] - row[x]) > 24:
                score += 1
            if abs(nxt[x] - row[x]) > 24:
                score += 1
    return score


def text_dense_times(video: Path, duration: float, k: int = 6, samples: int = 60) -> list:
    times = [duration * (0.02 + 0.96 * i / (samples - 1)) for i in range(samples)]
    scored = sorted(((edge_density(gray(video, t)), t) for t in times), reverse=True)
    picked = []
    for s, t in scored:
        if s and all(abs(t - p) > duration / (2.5 * k) for p in picked):
            picked.append(t)
        if len(picked) == k:
            break
    return sorted(picked)


def small(src: Path, out: Path, target_mb: float, height: int, fps: float, audio_kbps: int,
          report_dir: Path) -> tuple:
    s = info(src)
    if out.resolve() == src.resolve():
        raise Bad("the small copy must not overwrite its source")
    if target_mb <= 0:
        raise Bad("--target-mb must be positive")
    target = int(target_mb * 1_000_000)
    dur = s["vdur"] or s["duration"]
    akbps = audio_kbps if s["has_audio"] else 0
    vkbps = target * 8 * 0.97 / dur / 1000 - akbps * 1.05   # 3% for the container; Opus runs a bit over
    min_v = 6.0
    if vkbps < min_v:
        need = (min_v + akbps * 1.05) * 1000 * dur / 8 / 0.97 / 1_000_000
        raise Bad(f"{target_mb:g} MB is too small for {dur:.0f} s: at {akbps} kbps audio it needs at least "
                  f"about {need:.1f} MB (or lower --audio-kbps)")
    h = height - height % 2
    w = int(round(s["width"] * h / s["height"] / 2)) * 2
    enc = encoders()
    if "libsvtav1" in enc:
        vcodec = ["-c:v", "libsvtav1", "-preset", "6", "-svtav1-params", "tune=0"]
        cname = "AV1 (SVT-AV1)"
    elif "libx265" in enc:
        vcodec = ["-c:v", "libx265", "-preset", "slow", "-tag:v", "hvc1"]
        cname = "H.265 (x265)"
    else:
        vcodec = ["-c:v", "libx264", "-preset", "veryslow"]
        cname = "H.264 (x264)"
    acodec = []
    if s["has_audio"]:
        acodec = (["-c:a", "libopus", "-b:a", f"{akbps}k", "-ac", "1", "-application", "voip"]
                  if "libopus" in enc else ["-c:a", "aac", "-b:a", f"{max(akbps, 24)}k", "-ac", "1"])
    out.parent.mkdir(parents=True, exist_ok=True)
    attempts = []
    for attempt in range(3):
        cmd = [FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-i", str(src),
               "-vf", f"scale={w}:{h}:flags=lanczos,fps={fps:g}", *vcodec, "-b:v", f"{vkbps:.1f}k",
               "-g", str(int(fps * 10)), "-pix_fmt", "yuv420p", *acodec, "-movflags", "+faststart", str(out)]
        run(cmd, f"encoding the small copy (attempt {attempt + 1})")
        size = out.stat().st_size
        attempts.append({"video_kbps_target": round(vkbps, 1), "bytes": size})
        if size <= target:
            break
        vkbps *= target / size * 0.95
        if vkbps < min_v:
            break
    r = info(out)
    ok = r["size"] <= target
    picks = text_dense_times(src, dur)
    tiles = []
    ldir = report_dir / "small-legibility"
    ldir.mkdir(parents=True, exist_ok=True)
    for i, t in enumerate(picks):
        a, b = ldir / f"{i:02d}a_source_t{t:07.1f}.png", ldir / f"{i:02d}b_small_t{t:07.1f}.png"
        still(src, t, a, f"{w}:{h}")
        still(out, t, b)
        tiles += [a, b]
    sheet = None
    if tiles:
        made = make_sheets(tiles, ldir, cols=2, per_sheet=len(tiles), tile_width=w)
        sheet = report_dir / "small-legibility.png"
        made[0].replace(sheet)
    a_rate = None
    rr = subprocess.run([FFPROBE, "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=bit_rate",
                         "-of", "csv=p=0", str(out)], capture_output=True, text=True)
    if rr.stdout.strip().isdigit():
        a_rate = int(rr.stdout.strip()) / 1000
    rep = {"source": str(src), "output": str(out), "target_bytes": target, "bytes": r["size"], "fits": ok,
           "codec": cname, "size": f"{w}x{h}", "fps": fps, "audio_kbps_set": akbps, "audio_kbps_measured": a_rate,
           "attempts": attempts, "legibility_times": [round(t, 2) for t in picks],
           "legibility_sheet": str(sheet) if sheet else None,
           "playback": "AV1 in MP4 plays in current Chrome, Edge, Firefox, VLC and mpv; the Windows Media Player "
                       "app needs the free AV1 Video Extension; older Apple devices cannot decode AV1"
                       if cname.startswith("AV1") else "H.265/H.264 in MP4"}
    (report_dir / "small-report.json").write_text(json.dumps(rep, indent=1) + "\n")
    print(f"small: {out} {r['size']:,} bytes (target {target:,}: {'fits' if ok else 'DOES NOT FIT'}), {cname} "
          f"{w}x{h} at {fps:g} fps, video target {attempts[-1]['video_kbps_target']} kbps"
          + (f", audio Opus {akbps} kbps mono" if akbps else ""))
    if sheet:
        print(f"LEGIBILITY: {sheet}  (left: source scaled to {w}x{h}; right: small copy; rows at "
              + ", ".join(f"{t:.1f}s" for t in picks) + ")")
    return out, ok


def main(argv: list) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    j = sub.add_parser("join")
    j.add_argument("out", type=Path)
    j.add_argument("inputs", type=Path, nargs="+")
    j.add_argument("--report-dir", type=Path)
    j.add_argument("--small", type=float, metavar="MB")
    for p in (j,):
        p.add_argument("--height", type=int, default=540)
        p.add_argument("--fps", type=float, default=15)
        p.add_argument("--audio-kbps", type=int, default=12)
    sm = sub.add_parser("small")
    sm.add_argument("src", type=Path)
    sm.add_argument("out", type=Path)
    sm.add_argument("--target-mb", type=float, required=True)
    sm.add_argument("--height", type=int, default=540)
    sm.add_argument("--fps", type=float, default=15)
    sm.add_argument("--audio-kbps", type=int, default=12)
    sm.add_argument("--report-dir", type=Path)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "join":
            rd = a.report_dir or a.out.parent
            out, worst = join(a.out, a.inputs, rd)
            rc = 1 if worst == "FAIL" else 0
            if a.small:
                _, fits = small(out, out.with_name(out.stem + "-small.mp4"), a.small, a.height, a.fps,
                                a.audio_kbps, rd)
                rc = rc or (0 if fits else 1)
            return rc
        _, fits = small(a.src, a.out, a.target_mb, a.height, a.fps, a.audio_kbps, a.report_dir or a.out.parent)
        return 0 if fits else 1
    except Bad as e:
        print(f"join_videos: {e}", file=sys.stderr)
        return 2
    except RuntimeError as e:
        print(f"join_videos: {e}", file=sys.stderr)
        return 4


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
