# Narration

Narration is optional. Ask the user before planning (SKILL.md Step 0); silent is the default.
The voice is Kokoro unless the user opts into Piper, which is much faster but sounds worse
([Engines](#engines-kokoro-default-or-piper-opt-in)).

## Writing the script

- Write it in the storyboard, one or two sentences per beat, before writing code.
- Conversational and concrete: "Watch the blue segment: that height is the sine." Not a
  textbook paragraph.
- About 2.5 words per second: a 10 s beat holds about 25 words. Sentences under 20 words.
- The voice gives the why and the connections; the screen shows the what. Never have the voice
  read on-screen text word for word, and keep on-screen text to labels.
- Spell symbols the way they should be spoken: "theta", "sine of theta", "x squared",
  "d L by d w", "git rebase". TTS reads `sin θ` or `dL/dw` badly.
- Avoid filler ("now", "so") at the start of every sentence; vary rhythm.
- Say every number as it is shown, with the same rounding ("1.4%" on screen, "one point four
  percent" in the voice; not "one and a half percent"). Viewers notice the mismatch.

## Pronunciation

The agent cannot listen to the audio, but Kokoro shows what it will say: its server has a
phoneme endpoint (Kokoro-FastAPI; American English is language `a`, British `b`):

```bash
curl -s -X POST "${KOKORO_BASE_URL%/v1}/dev/phonemize" -H 'Content-Type: application/json' \
     -d '{"text": "The 1s orbital is at minus 13.6 eV.", "language": "a"}'
# {"phonemes":"ðə wˈʌnz ˈɔɹbəTᵊl ... mˈInəs θˌɜɹtˈin pYnt sˈɪks ˌivˈi", ...}   "ones", "e v"
```

Check new technical words before rendering (not while two renders use the same server: the call
can time out then). Respellings that worked:

| Written | Read as | Write instead |
|---|---|---|
| 1s, 2p (orbitals) | "ones", "two p" run together | "one s", "two p" |
| eV, keV | the letters "e v" | "electron volts" |
| Legendre, Laguerre | anglicised | "le-zhondr", "la-gair" |
| Jastrow | English J | "Yastrow" |
| −2.9037 (many digits) | uneven digit reading | "minus two point nine zero three seven" |
| ψ, θ, ħ, ∇² | skipped or mangled | "psi", "theta", "h-bar", "the Laplacian" |

Keep the respelling in the narration script only; the screen shows the normal notation.

## Engines: Kokoro (default) or Piper (opt-in)

| | Kokoro (default) | Piper (opt-in) |
|---|---|---|
| Voice quality | natural, expressive | **lower**: flatter and more robotic |
| Speed (4-core CPU, measured on the nucbox) | about 0.7x real time | about 12x real time |
| Where it runs | a TTS server on the host (HTTP) | inside the render container, in-process |
| Container network | bridge (to reach the server) | none |
| Key | `KOKORO_API_KEY`, if the server needs one | none |
| Voices | `af_heart` (default), `am_michael`, ... | `en_US-hfc_female-medium` (default), `en_US-lessac-medium`, ... |

**Select Piper** with `"engine": "piper"` in job.json's `narration`, or `MANIM_TTS=piper` in the
environment (job.json wins; unset means Kokoro). Scenes written with
`self.set_speech_service(speech_service())` (`from narration_tts import speech_service`) and mux
jobs follow the switch with no code change. A scene that calls `KokoroService()` directly is
refused for a Piper job, with the fix.

**Tell the user** whenever Piper speaks, before rendering and in the final report: Piper's voice
is lower quality than Kokoro's; it is much faster. The render prints this as `NOTE for the user`,
and `out/report.md` repeats it under "Narration". Prefer Kokoro for anything that will be
published; Piper suits drafts, long scripts and quick iterations.

**Piper voices** are pairs of files, `<voice>.onnx` and `<voice>.onnx.json`. The wrapper mounts one
directory of them read-only into the container: `PIPER_VOICES_DIR`, or else the first of
`~/.local/share/manim-video/piper-voices` (Windows: `%LOCALAPPDATA%\manim-video\piper-voices`)
and `~/.local/share/agent-stack/piper-voices` that holds a voice. `narration.voice` (or
`PIPER_VOICE`) picks the voice; a Kokoro voice name there falls back to the Piper default, so
switching engines needs no other edit. To fetch a voice with the render image (free; from the
rhasspy/piper-voices collection on Hugging Face):

```bash
mkdir -p ~/.local/share/manim-video/piper-voices
docker run --rm --user "$(id -u):$(id -g)" -v ~/.local/share/manim-video/piper-voices:/piper-voices \
  manim-video:local exec python3 -m piper.download_voices en_US-hfc_female-medium --data-dir /piper-voices
```

(PowerShell: drop `--user ...` and mount `"$env:LOCALAPPDATA\manim-video\piper-voices:/piper-voices"`.)
On the host route (`render.sh`), Piper is a server at `PIPER_BASE_URL`
(default `http://127.0.0.1:8881/v1`, OpenAI-compatible like Kokoro), unless `PIPER_VOICES_DIR` is
set and the host Manim's Python has `piper-tts`.

## Primary path: manim-voiceover

`scripts/narration_tts.py` provides `speech_service()`, which returns the selected engine's
manim-voiceover `SpeechService`: `KokoroService` (`scripts/kokoro_service.py`), which POSTs to an
OpenAI-compatible `/v1/audio/speech` endpoint, or `PiperService` (`scripts/piper_service.py`).
They are on `PYTHONPATH` in the render image (and under `render.sh` on the host route). In the
container, set `"narration": {"enabled": true}` in job.json: only then does a Kokoro job get
network access to the TTS server (as `host.docker.internal`) and the key. A Piper job gets
neither; it gets the voice files.

Keep the words in job.json (`narration.script`, `{"beats": [{"id": "intro", "text": "..."}]}`)
and read them in the scene with `from narration_script import line`, then
`with self.voiceover(text=line("intro")) as tracker:`. You can then rewrite a sentence without
touching the code. Plain strings in `self.voiceover(text="...")` work too. If the scene already
uses `line` as a variable name (a `NumberLine`, say), import it under another name:
`from narration_script import line as say`.

manim-voiceover's audio track stops after the last clip, so a silent outro leaves it shorter than
the picture. In the container, the delivered video's audio is padded with silence to the video's
length, and `out/report.md` checks it (`av_length`: AAC, within 0.1 s of the video).

```python
from manim import *
from manim_voiceover import VoiceoverScene
from narration_tts import speech_service

class Explainer(VoiceoverScene):
    def construct(self):
        self.set_speech_service(speech_service())         # Kokoro (default) or Piper, per job.json
        with self.voiceover(text="Here is a circle of radius one.") as tracker:
            self.play(Create(circle), run_time=tracker.duration)
        with self.voiceover(text="Mark a point on it, then drop a line to the axis.") as tracker:
            self.play(FadeIn(dot), run_time=0.3 * tracker.duration)
            self.play(Create(drop), run_time=tracker.get_remaining_duration())
        self.wait(0.5)
```

- **One `voiceover` block per clause that has its own visual change.** Inside a block, several
  animations share the clip's time (fractions of `tracker.duration`, finishing with
  `tracker.get_remaining_duration()`), but the fractions are guesses about where words fall;
  separate blocks put each visual exactly on its words.
- When the block's animations end before the speech, manim-voiceover waits for the speech to
  finish at the end of the block, so a sentence is never cut off. Use that for transforms:
  `self.play(TransformMatchingTex(a, b), run_time=min(1.5, tracker.duration))` and let the block
  wait. Only motions that read well slowly (drawing a curve, a sweep, a moving point) should take
  `tracker.duration`; a morph stretched over a long sentence leaves a garbled intermediate shape
  on screen for seconds (seen in a final: four result-to-scoreboard morphs, each stretched across its whole
  sentence). The same goes for `run_time=tracker.get_remaining_duration()` on a `Transform`: play
  it in 1 to 1.5 s, then `self.wait(tracker.get_remaining_duration())`. The layout guard reports a
  text morph longer than 2.5 s as `MORPH`.
- Add `self.wait(0.3)` to `self.wait(1)` between blocks when a pause helps.
- Options: `speech_service(voice=..., speed=1.0)` passes through to the engine's service, e.g.
  `KokoroService(voice="am_michael")` or `PiperService(voice="en_US-lessac-medium")`. List Kokoro
  voices with `curl -s $KOKORO_BASE_URL/audio/voices`; Piper's are the files in its voice directory.
- Clips are cached in `media/voiceovers/` (with `cache.json`); re-renders only synthesize
  sentences whose text changed. Delete nothing there by hand during iteration. The first render
  of a long narrated scene is slow with Kokoro (on CPU it synthesizes slower than real time);
  later ones reuse the clips. Piper's clips (WAV) take a fraction of a second each. Switching the
  engine or voice synthesizes everything once, as new clips.
- Manim's own animation cache is different: reusing cached partial movies lets the picture drift
  from the audio by up to a frame per animation, so both routes pass `--disable_caching` for
  narrated renders. Leave it on.
- manim-voiceover writes `<Scene>.srt` next to the video, with every sentence's exact start and
  end. `render-in-container.sh JOB_DIR --frames --cues` (host: `frames.py VIDEO --cues`) takes
  one still per sentence, labelled with its text: the sync check for Step 4. The same file can be shipped as subtitles.
- Word-level bookmarks (`<bookmark mark="A"/>` with `self.wait_until_bookmark("A")`) need a
  transcription model (the `transcribe` extra, Whisper), which is not installed. Use separate
  `voiceover` blocks per sentence instead.

## Fallback: one WAV per beat, then mux

Use this when manim-voiceover cannot be installed or imported in the renderer.

**In the container** it is one setting: `"narration": {"enabled": true, "mode": "mux",
"script": "narration.json"}`. The container synthesizes and measures one WAV per beat before
rendering (into `out/audio/`), sets `NARRATION_TIMELINE` so `Timeline()` finds it, renders, then
muxes the clips onto the video and checks the audio. Write the scene as in step 3 below.

**On the host route**, by hand:

1. Write `narration.json` (template: `templates/narration.json`): beat ids, text, optional
   per-beat `gap`.
2. Synthesize and measure: `python3 "$SKILL_DIR/scripts/narrate_mux.py" tts narration.json`
   (`MANIM_TTS=piper` in front for Piper; `timeline.json` records the engine).
   This writes `audio/NN_<id>.wav` and `audio/timeline.json` with each beat's start, speech
   duration and slot. Unchanged beats are not re-synthesized.
3. Time the scene from the timeline with `scripts/narration_timeline.py` (on `PYTHONPATH` under
   `render.sh`):

   ```python
   from narration_timeline import Timeline
   TL = Timeline()          # audio/timeline.json, or $NARRATION_TIMELINE in the container
   ...
       TL.sync(self, "intro")                       # wait until the intro clip starts
       self.play(Create(circle), run_time=TL.speech("intro"))
       TL.sync(self, "point")
       ...
       TL.finish(self)                              # hold until the narration has ended
   ```

   `sync` prints a `NARRATION` warning (shown by `render.sh`) if the scene runs late for a beat.
4. Render silently (`render.sh preview` or `final`), then mux:
   `python3 "$SKILL_DIR/scripts/narrate_mux.py" mux <video.mp4> audio/timeline.json --out final.mp4`.
5. Check with `qa_check.py final.mp4 --expect-audio`.

## Settings and secrets

| Variable | Default | Meaning |
|---|---|---|
| `KOKORO_BASE_URL` | `http://127.0.0.1:8880/v1` | OpenAI-compatible base URL |
| `KOKORO_MODEL` | `kokoro` | model name sent to the server |
| `KOKORO_VOICE` | `af_heart` | voice id |
| `KOKORO_API_KEY` | unset | optional; sent as `Authorization: Bearer` |
| `MANIM_TTS` | `kokoro` | engine: `kokoro` or `piper` (job.json `narration.engine` wins) |
| `PIPER_VOICE` | `en_US-hfc_female-medium` | Piper voice when `narration.voice` is not one |
| `PIPER_VOICES_DIR` | see above | host directory of Piper voices (container: mounted read-only) |
| `PIPER_BASE_URL` | `http://127.0.0.1:8881/v1` | host route only: a Piper server, when `PIPER_VOICES_DIR` is unset |

The key is only ever read from the environment. Do not print it, echo it, write it into scene
files, logs or reports, or pass it on a command line. In the container route,
`render-in-container.sh` passes it to narrated jobs by name only (silent jobs never get it); if it
is not set, it reads only the `KOKORO_API_KEY=` line from `KOKORO_ENV_FILE` (default
`~/.config/agent-stack/gateway.env`, if readable). In job.json, `narration.engine`,
`narration.voice` and `narration.kokoro.base_url`/`model` override the variables above. Piper jobs
never receive the Kokoro key.

**A TTS server on another machine** (for example rendering on a fast workstation while Kokoro runs
on a home server): set `narration.kokoro.base_url` in each job.json to that server's address
(`http://<server>:8880/v1`); only `127.0.0.1` and `localhost` are rewritten to the render host.
The default bridge network reaches other machines through the host's routes (including a VPN or
tailnet); if it does not, set `MANIM_TTS_NETWORK=host`. Check it with
`check_env.sh --job JOB_DIR` (or `render-in-container.sh --check --tts JOB_DIR`), which probes the
URL the job names rather than the local default. A CPU Kokoro synthesizes slower than real time:
for a long video keep at most two narrated renders at a time against one server, and keep each
job's `out/media/voiceovers` cache so re-renders only synthesize changed sentences.

## Checks specific to narration

- The automated checks (`out/report.md`; host: `qa_check.py --expect-audio`): audio stream present, not silent, not clipping, narration not
  cut off at the end, no long gaps in speech.
- `--frames --cues` (host: `frames.py VIDEO --cues`): confirm each sentence's still shows what
  the sentence talks about.
- If a beat feels rushed, lengthen the sentence's animations or add a short pause; if it drags,
  tighten the sentence rather than speeding up the voice.
