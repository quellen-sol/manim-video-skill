#!/usr/bin/env bash
# End-to-end test of the container route. Run from anywhere; needs Docker. About 3 minutes once
# the image is built (the first build takes about 6 minutes).
#
#   tests/test_container.sh [--no-tts] [--no-piper] [--no-gpu]
#
# Checks: the image builds and is current; a silent preview with Text, MathTex, Tex and Axes
# renders (CPU default, network none) with video, report and stills owned by the caller; --frames
# and --still work; a narrated job reaches Kokoro from inside the container (voiceover and mux
# modes) without the key appearing in any output; the opt-in Piper engine narrates inside the
# container with no network and no key (voiceover job, and the mux job switched by MANIM_TTS), says
# it is lower quality than Kokoro, and puts every sentence where the scene timed it
# (check_av_sync.py); the image refuses root; bad job.json and
# ManimGL code are rejected; parallel sections ("workers": 2) and "encoders": 4 give exactly the
# serial render's frames; a GPU-override run sees the render node (if the host has one); SIGTERM
# to the wrapper mid-render exits 130 and removes the container; no containers or networks are
# left behind.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
R="$ROOT/skills/manim-video/scripts/render-in-container.sh"
WORK="$ROOT/out/test-container"
IMAGE="${MANIM_IMAGE:-manim-video:local}"
TTS=1; PIPER=1; GPU=1
for a in "$@"; do case "$a" in --no-tts) TTS=0 ;; --no-piper) PIPER=0 ;; --no-gpu) GPU=0 ;; *) echo "unknown option $a" >&2; exit 2 ;; esac; done
unset MANIM_TTS PIPER_VOICE   # Kokoro must be the default here; the Piper tests set what they need

PASS=0; FAIL=0
pass() { printf 'PASS  %s\n' "$*"; PASS=$((PASS+1)); }
fail() { printf 'FAIL  %s\n' "$*"; FAIL=$((FAIL+1)); }
skip() { printf 'SKIP  %s\n' "$*"; }
field() { python3 -c "import json,sys; print(json.load(open(sys.argv[1])).get(sys.argv[2], ''))" "$@"; }
av_sync() {  # av_sync VIDEO CHECK_ARGS...: decode the audio in the image, then tests/check_av_sync.py
  local v="$1"; shift
  docker run --rm --network none --user "$(id -u):$(id -g)" -v "$(dirname "$v"):/v:ro" "$IMAGE" exec \
    ffmpeg -v error -i "/v/$(basename "$v")" -map 0:a:0 -ac 1 -ar 16000 -f s16le - | python3 "$ROOT/tests/check_av_sync.py" "$@"
}
frames_md5() {  # md5 of every decoded frame, in order
  docker run --rm --network none --user "$(id -u):$(id -g)" -v "$(dirname "$1"):/v:ro" "$IMAGE" exec \
    ffmpeg -v error -i "/v/$(basename "$1")" -map 0:v:0 -f framemd5 - | grep -v '^#' | awk -F, '{print $6}' | md5sum
}

rm -rf "$WORK"; mkdir -p "$WORK"
cp -r "$ROOT/tests/jobs/smoke" "$ROOT/tests/jobs/narrated" "$ROOT/tests/jobs/mux" "$ROOT/tests/jobs/piper" "$WORK/"
# Containers of THIS test's jobs (other renders may run concurrently and are not counted).
own_containers() {
  docker ps -a --filter label=com.docker.compose.service=manim --format '{{.Label "com.docker.compose.project"}}' \
    | grep -cE '^manim-(smoke|smoke-gpu|smoke-par|smoke-enc|smoke-int|trap-[a-z]+-[12]|narrated|narrated-piper|mux|mux-piper|piper|gl|doctor|ch[12]|long-join|ch1-small)-[0-9]+-[0-9]+$' || true
}
networks_before="$(docker network ls -q | sort | tr '\n' ' ')"

# 1. image
if "$R" --build >/dev/null 2>&1 && "$R" --status >/dev/null; then pass "image builds and is current: $("$R" --status)"
else fail "image build"; fi

# 2. silent preview on the CPU default
out="$("$R" "$WORK/smoke" 2>&1)"; rc=$?
if [ $rc -eq 0 ] && [ -f "$WORK/smoke/out/Smoke-preview.mp4" ]; then pass "smoke preview renders (exit 0)"; else fail "smoke preview (exit $rc): $(printf '%s' "$out" | tail -3)"; fi
grep -q "network none" <<<"$out" && grep -q "GPU off" <<<"$out" && pass "default job: GPU off, network none" || fail "default job isolation"
[ "$(field "$WORK/smoke/out/summary.json" checks)" = PASS ] && pass "smoke checks PASS" || fail "smoke checks: $(field "$WORK/smoke/out/summary.json" checks)"
ls "$WORK"/smoke/out/stills/sheet_*.png >/dev/null 2>&1 && pass "contact sheets written" || fail "no contact sheets"
grep -q "LayoutGuard: active" "$WORK/smoke/out/report.md" && pass "LayoutGuard ran" || fail "LayoutGuard did not run"
grep -q "MathTex\|Tex(" "$WORK/smoke/scene.py" && ! grep -qi "latex error" "$WORK/smoke/out/render.log" && pass "MathTex/Tex compiled (LaTeX in the image)" || fail "LaTeX"
owner="$(stat -c %u:%g "$WORK/smoke/out/Smoke-preview.mp4")"
[ "$owner" = "$(id -u):$(id -g)" ] && pass "output owned by the caller ($owner)" || fail "output owner $owner"
[ "$(stat -c %a "$WORK/smoke/scene.py")" = "$(stat -c %a "$ROOT/tests/jobs/smoke/scene.py")" ] && pass "job sources untouched" || fail "job sources changed"

# 2b. speed options: same frames as the serial render
for v in par enc; do
  cp -r "$ROOT/tests/jobs/smoke" "$WORK/smoke-$v"
  python3 - "$WORK/smoke-$v/job.json" "$v" <<'PY'
import json, sys
d = json.load(open(sys.argv[1])); d.update({"workers": 2} if sys.argv[2] == "par" else {"encoders": 4})
json.dump(d, open(sys.argv[1], "w"))
PY
  "$R" "$WORK/smoke-$v" >/dev/null 2>&1; rc=$?
  if [ $rc -eq 0 ] && [ "$(frames_md5 "$WORK/smoke-$v/out/Smoke-preview.mp4")" = "$(frames_md5 "$WORK/smoke/out/Smoke-preview.mp4")" ]; then
    pass "$([ $v = par ] && echo '"workers": 2 (parallel sections, seams checked)' || echo '"encoders": 4') renders exactly the serial frames"
  else fail "speed option $v (exit $rc) differs from the serial render"; fi
done
python3 -c "import json,sys; p=json.load(open(sys.argv[1])).get('parallel',{}); sys.exit(0 if p.get('status')=='ok' and p.get('seams') else 1)" \
  "$WORK/smoke-par/out/summary.json" && pass "parallel summary: status ok, seams recorded" || fail "parallel summary"
# traps: a TracedPath/dt updater must be stepped (same frames); a frame-rate-dependent updater must
# be caught by the seam or geometry check and rendered serially (same frames)
for cls in Traced Stateful; do
  for w in 1 2; do
    d="$WORK/trap-$cls-$w"; mkdir -p "$d"; cp "$ROOT/tests/jobs/parallel-traps/scene.py" "$d/"
    printf '{"scene": "%s", "quality": "preview", "workers": %s}\n' "$cls" "$w" > "$d/job.json"
    "$R" "$d" >/dev/null 2>&1 || fail "trap $cls workers=$w render failed"
  done
  st="$(python3 -c "import json,sys; print(json.load(open(sys.argv[1])).get('parallel',{}).get('status'))" "$WORK/trap-$cls-2/out/summary.json")"
  want=ok; [ "$cls" = Stateful ] && want=fallback
  if [ "$st" = "$want" ] && [ "$(frames_md5 "$WORK/trap-$cls-2/out/$cls-preview.mp4")" = "$(frames_md5 "$WORK/trap-$cls-1/out/$cls-preview.mp4")" ]; then
    pass "parallel trap $cls: $st, same frames as serial"
  else fail "parallel trap $cls: status $st (want $want) or frames differ"; fi
done

# 3. --frames and --still
"$R" "$WORK/smoke" --frames --at 3,9 >/dev/null 2>&1 && [ "$(ls "$WORK"/smoke/out/frames/frame_*.png 2>/dev/null | wc -l)" -eq 2 ] \
  && pass "--frames --at extracts stills without re-rendering" || fail "--frames"
"$R" "$WORK/smoke" --still 2 >/dev/null 2>&1 && ls "$WORK"/smoke/out/stills-full/anim_2-*.png >/dev/null 2>&1 \
  && [ "$(python3 -c "import struct,sys; d=open(sys.argv[1],'rb').read(24); print(struct.unpack('>II', d[16:24]))" "$(ls "$WORK"/smoke/out/stills-full/anim_2-*.png | head -1)")" = "(1920, 1080)" ] \
  && pass "--still 2 renders a 1920x1080 PNG" || fail "--still"

# 4. rejections
printf '{"scene": "Smoke", "qualty": "final"}\n' > "$WORK/smoke/job.json"
"$R" "$WORK/smoke" >/dev/null 2>&1; rc=$?
[ $rc -eq 2 ] && pass "job.json typo rejected (exit 2)" || fail "job.json typo: exit $rc"
mkdir -p "$WORK/gl"; printf 'from manim import *\nclass S(Scene):\n    def construct(self):\n        self.play(ShowCreation(Circle()))\n' > "$WORK/gl/scene.py"
printf '{"scene": "S"}\n' > "$WORK/gl/job.json"
out="$("$R" "$WORK/gl" 2>&1)"; rc=$?
[ $rc -eq 2 ] && grep -q "ManimGL" <<<"$out" && pass "ManimGL idiom refused (exit 2)" || fail "ManimGL refusal: exit $rc"
out="$(docker run --rm --user 0:0 "$IMAGE" render 2>&1)"; rc=$?
[ $rc -eq 3 ] && grep -q "refusing to run as root" <<<"$out" && pass "image refuses uid 0 (exit 3)" || fail "root refusal: exit $rc"
out="$(docker run --rm --user 1000:0 "$IMAGE" doctor 2>&1)"; rc=$?
[ $rc -eq 3 ] && pass "image refuses gid 0 (exit 3)" || fail "gid 0 refusal: exit $rc"

# 5. narration from inside the container
if [ $TTS -eq 1 ] && curl -s -o /dev/null --max-time 5 http://127.0.0.1:8880/v1/models; then
  out="$("$R" "$WORK/narrated" 2>&1)"; rc=$?
  if [ $rc -eq 0 ] && grep -q "network bridge" <<<"$out" && grep -q "1 audio stream" "$WORK/narrated/out/report.md"; then
    pass "narrated job (voiceover + KokoroService) reaches Kokoro from the container; audio present"
  else fail "narrated job (exit $rc): $(printf '%s' "$out" | tail -3)"; fi
  out="$("$R" "$WORK/mux" 2>&1)"; rc=$?
  if [ $rc -eq 0 ] && grep -q "1 audio stream" "$WORK/mux/out/report.md"; then pass "mux-mode narration renders with audio"
  else fail "mux job (exit $rc): $(printf '%s' "$out" | tail -3)"; fi
  envfile="${KOKORO_ENV_FILE:-$HOME/.config/agent-stack/gateway.env}"
  key="${KOKORO_API_KEY:-$( [ -r "$envfile" ] && sed -n -E 's/^(export[[:space:]]+)?KOKORO_API_KEY=//p' "$envfile" | tail -n 1 | tr -d "\"'")}"
  if [ -n "$key" ]; then
    if grep -rqF -- "Bearer $key" "$WORK"; then fail "the key appears in job output"; else pass "no bearer token in any job output"; fi
  else skip "no KOKORO_API_KEY available; key-leak check skipped"; fi
  unset key
else
  skip "Kokoro not reachable at 127.0.0.1:8880 (or --no-tts); narration tests skipped"
fi

# 5b. Piper (opt-in engine): in-process in the container, no network, no key, user told it is lower quality
if [ $PIPER -eq 1 ] && "$R" --check --tts 2>/dev/null | grep -q '^ok   Piper'; then
  out="$("$R" "$WORK/piper" 2>&1)"; rc=$?
  if [ $rc -eq 0 ] && grep -q "network none, narration Piper" <<<"$out" && grep -q "1 audio stream" "$WORK/piper/out/report.md"; then
    pass "Piper job (voiceover + speech_service) narrates inside the container with network none; audio present"
  else fail "Piper job (exit $rc): $(printf '%s' "$out" | tail -3)"; fi
  grep -q "NOTE for the user: Piper's voice is lower quality than Kokoro's" <<<"$out" \
    && grep -q "Tell the user:.*lower quality than Kokoro" "$WORK/piper/out/report.md" \
    && pass "Piper render tells the user it is lower quality than Kokoro (terminal and report.md)" || fail "Piper quality notice missing"
  grep -q "PASS av_length" "$WORK/piper/out/report.md" && pass "Piper: audio track as long as the video" || fail "Piper av_length"
  media="$WORK/piper/$(field "$WORK/piper/out/summary.json" media_video)"
  sync="$(av_sync "$WORK/piper/out/PiperNarrated-preview.mp4" --srt "${media%.mp4}.srt" --clips "$WORK/piper/out/media/voiceovers")"
  grep -q "av_sync: PASS" <<<"$sync" && pass "Piper voiceover: every sentence sounds where the scene timed it ($(grep -c ' ok$' <<<"$sync") of 3 within 0.1 s)" \
    || fail "Piper voiceover sync: $sync"
  cp -r "$ROOT/tests/jobs/mux" "$WORK/mux-piper"
  out="$(MANIM_TTS=piper "$R" "$WORK/mux-piper" 2>&1)"; rc=$?
  if [ $rc -eq 0 ] && grep -q "network none, narration Piper" <<<"$out" && grep -q '"engine": "piper"' "$WORK/mux-piper/out/audio/timeline.json"; then
    pass "MANIM_TTS=piper switches the unchanged mux job to Piper (network none)"
  else fail "mux job with MANIM_TTS=piper (exit $rc): $(printf '%s' "$out" | tail -3)"; fi
  sync="$(av_sync "$WORK/mux-piper/out/Muxed-preview.mp4" --timeline "$WORK/mux-piper/out/audio/timeline.json")"
  grep -q "av_sync: PASS" <<<"$sync" && pass "Piper mux: clips muxed at their timeline starts (within 0.1 s)" || fail "Piper mux sync: $sync"
  cp -r "$ROOT/tests/jobs/narrated" "$WORK/narrated-piper"
  out="$(MANIM_TTS=piper "$R" "$WORK/narrated-piper" 2>&1)"; rc=$?
  [ $rc -eq 2 ] && grep -q "selects Piper but the scene calls KokoroService" <<<"$out" \
    && pass "Piper selected for a scene hard-wired to KokoroService: refused with a fix (exit 2)" || fail "engine mismatch: exit $rc"
else
  skip "no Piper voice files found (or --no-piper); Piper tests skipped"
fi

# 6. GPU override
if [ $GPU -eq 1 ] && ls /dev/dri/renderD* >/dev/null 2>&1; then
  out="$("$R" --doctor --gpu 2>&1)"
  grep -q "dri nodes    \['/dev/dri/renderD" <<<"$out" && pass "GPU override: render node visible ($(grep '^opengl' <<<"$out" | sed 's/  */ /g'))" || fail "GPU override doctor"
  cp -r "$ROOT/tests/jobs/smoke" "$WORK/smoke-gpu"
  out="$("$R" "$WORK/smoke-gpu" --gpu 2>&1)"; rc=$?
  [ $rc -eq 0 ] && grep -q "GPU on" <<<"$out" && pass "GPU-override render (compose.gpu.yml)" || fail "GPU render (exit $rc)"
else
  skip "no /dev/dri render node (or --no-gpu); GPU override not tested"
fi

# 7. interrupt: SIGTERM to the wrapper mid-render
cp -r "$ROOT/tests/jobs/smoke" "$WORK/smoke-int"
printf '{"scene": "Smoke", "quality": "final", "cache": false}\n' > "$WORK/smoke-int/job.json"
"$R" "$WORK/smoke-int" >/dev/null 2>&1 &
pid=$!
for _ in $(seq 1 60); do grep -q "^\$ manim" "$WORK/smoke-int/out/render.log" 2>/dev/null && break; sleep 1; done
sleep 3; kill -TERM "$pid"; wait "$pid"; rc=$?
sleep 2
[ $rc -eq 130 ] && [ "$(docker ps -a --format '{{.Names}}' | grep -c 'manim-smoke-int-')" -eq 0 ] \
  && pass "SIGTERM mid-render: exit 130, container removed" || fail "interrupt: exit $rc, $(docker ps -a --format '{{.Names}}' | grep -c 'manim-smoke-int-') container(s) left"

# 7b. long videos: shared directory, Text lint, narration lint, --join, --small
L="$WORK/long"; mkdir -p "$L/shared" "$L/ch1" "$L/ch2" "$L/lint"
printf 'TITLE = "from shared"\n' > "$L/shared/teststyle.py"
for c in ch1 ch2; do
  cp "$ROOT/tests/jobs/smoke/scene.py" "$L/$c/scene.py"
  python3 - "$L/$c/scene.py" "$c" <<'PY'
import sys
p, c = sys.argv[1], sys.argv[2]
s = open(p).read().replace("from manim import *", "from manim import *\nfrom teststyle import TITLE", 1)
s = s.replace('Text("Container smoke test", font_size=44)', 'Text(TITLE + " " + "' + c + '", font_size=44)', 1)
if c == "ch1":
    s = s.replace("        self.wait(1)\n", '        slip = Text("E = -0.32", font_size=30).to_edge(DOWN, buff=0.8)\n'
                  '        sci = Text("err 1.6e+00", font_size=30).to_edge(DOWN, buff=0.8)\n'
                  "        self.play(FadeIn(slip))\n        self.play(ReplacementTransform(slip, sci), run_time=3)\n"
                  "        self.play(FadeOut(sci))\n        self.wait(1)\n", 1)
open(p, "w").write(s)
PY
  printf '{"scene": "Smoke", "quality": "preview", "shared": "../shared"}\n' > "$L/$c/job.json"
  out="$("$R" "$L/$c" 2>&1)"; rc=$?
  [ $rc -eq 0 ] && grep -q "shared $L/shared (read-only)" <<<"$out" && pass "shared directory: $c imports from it (exit 0)" \
    || fail "shared directory: $c exit $rc"
done
grep -q "TEXT Text('E = -0.32'): ASCII hyphen" "$L/ch1/out/report.md" && pass "Text lint: ASCII minus reported as LAYOUT TEXT" \
  || fail "Text lint: no TEXT line in ch1 report"
grep -q "TEXT Text('err 1.6e+00'): e-notation" "$L/ch1/out/report.md" && pass "Text lint: e-notation reported" \
  || fail "Text lint: no e-notation line in ch1 report"
grep -q "MORPH ReplacementTransform from Text('E = -0.32') to Text('err 1.6e+00') runs 3.0 s" "$L/ch1/out/report.md" \
  && pass "slow text morph reported as LAYOUT MORPH" || fail "no MORPH line in ch1 report"
cp "$ROOT/tests/jobs/smoke/scene.py" "$L/lint/scene.py"
printf 'from narration_script import line\nX = line("missing_beat")\n' >> "$L/lint/scene.py"
printf '{"scene": "Smoke", "narration": {"enabled": true, "script": {"beats": [{"id": "intro", "text": "Hello."}]}}}\n' > "$L/lint/job.json"
out="$("$R" "$L/lint" 2>&1)"; rc=$?
[ $rc -eq 2 ] && grep -q "missing_beat" <<<"$out" && [ ! -e "$L/lint/out/render.log" ] \
  && pass "narration lint: missing beat id stops the render before it starts (exit 2)" || fail "narration lint: exit $rc"
rm -rf "${L:?}/lint"
out="$("$R" --join "$L" "$L/ch1" "$L/ch2" --quality preview --small 0.1 2>&1)"; rc=$?
[ $rc -eq 0 ] && [ -s "$L/out/joined.mp4" ] && grep -q "Result: \*\*PASS\*\*\|Result: \*\*WARN\*\*" "$L/out/join/join-report.md" \
  && pass "--join: joined.mp4 and join-report.md ($(grep -m1 'length' "$L/out/join/join-report.md" | cut -c1-80))" \
  || fail "--join: exit $rc"
ls "$L/out/join/seams/"sheet_*.png >/dev/null 2>&1 && pass "--join: seam sheet written" || fail "--join: no seam sheet"
sz=$(stat -c %s "$L/out/joined-small.mp4" 2>/dev/null || echo 999999999)
[ "$sz" -le 100000 ] && [ -s "$L/out/join/small-legibility.png" ] \
  && pass "--small 0.1: joined-small.mp4 is $sz bytes (<= 100000), legibility sheet written" || fail "--small: size $sz"
out="$("$R" "$L/ch1" --small 0.05 --quality preview 2>&1)"; rc=$?
[ $rc -eq 0 ] && [ -s "$L/ch1/out/Smoke-small.mp4" ] && pass "JOB_DIR --small: Smoke-small.mp4 written" || fail "JOB_DIR --small: exit $rc"

# 8. nothing left behind
left="$(own_containers)"
[ "$left" -eq 0 ] && pass "no stray containers from this test's jobs (docker ps -a)" || fail "stray containers from this test: $left"
[ "$(docker network ls -q | sort | tr '\n' ' ')" = "$networks_before" ] && pass "no new networks" || fail "network list changed"

echo
echo "test_container: $PASS passed, $FAIL failed"
[ $FAIL -eq 0 ]
