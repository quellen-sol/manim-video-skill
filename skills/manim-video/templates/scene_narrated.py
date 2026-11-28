"""<Title>: <one-sentence learning goal>. Narrated through manim-voiceover.

Render: "$SKILL_DIR/scripts/render-in-container.sh" JOB_DIR, with job.json
  {"scene": "Explainer", "narration": {"enabled": true, "script": {"beats": [...]}}}
(clips are cached in out/media/voiceovers/, so re-renders only synthesize changed sentences).
Host route: render.sh preview scene.py Explainer.
The voice is Kokoro by default. "engine": "piper" in job.json's "narration" (or MANIM_TTS=piper)
switches to Piper with no code change: much faster, but a lower-quality voice; tell the user.
With the words in job.json, write  text=line("intro")  (from narration_script import line)
instead of the literal strings below.
"""

from manim import *
from manim_voiceover import VoiceoverScene

from narration_tts import speech_service  # on PYTHONPATH in the render image (and under render.sh)

try:  # layout and geometry checkers; on PYTHONPATH in the render image (and under render.sh)
    from manim_qa import LayoutGuard
    from geometry_qa import GeometryGuard, centered_in, concentric, symmetric, within_margin
except ImportError:  # keeps the file renderable without the skill
    print("LAYOUT-GUARD unavailable: manim_qa/geometry_qa not importable; checks are off", flush=True)

    class LayoutGuard:
        def qa_ignore(self, *m):
            return m[0] if len(m) == 1 else m

    class GeometryGuard:
        def geo_track(self, **_):
            return self

        def geo_rule(self, *_):
            return self

        def geo_ignore(self, *m):
            return m[0] if len(m) == 1 else m

    def concentric(*a, **k): return None
    def symmetric(*a, **k): return None
    def within_margin(*a, **k): return None
    def centered_in(*a, **k): return None

config.background_color = "#0F1117"
Text.set_default(font="Noto Sans")
MarkupText.set_default(font="Noto Sans")

C_MAIN = BLUE
C_ACCENT = YELLOW
C_MUTED = GREY_B
LABEL_SIZE = 30


class Explainer(GeometryGuard, LayoutGuard, VoiceoverScene):
    def construct(self):
        # Kokoro (default) or Piper, as job.json "narration.engine" / MANIM_TTS says; voice from job.json.
        self.set_speech_service(speech_service())
        self.beat_intro()
        self.beat_idea()
        self.wait(0.5)

    def beat_intro(self):
        circle = Circle(radius=2, color=C_MAIN)
        # Geometry (mandatory, measured): name the main figure and declare what must hold.
        self.geo_track(circle=circle)
        self.geo_rule(centered_in("circle"), within_margin("circle", pct=7))
        with self.voiceover(text="Start with a circle whose radius is one.") as tracker:
            self.play(Create(circle), run_time=tracker.duration)
        self.circle = circle

    def beat_idea(self):
        dot = Dot(self.circle.point_at_angle(0), color=C_ACCENT)
        label = Text("a point", font_size=LABEL_SIZE, color=C_ACCENT).next_to(dot, RIGHT, buff=0.2)
        with self.voiceover(
            text="Put a point on it. As the point travels around, watch its height."
        ) as tracker:
            # Split one sentence's time across several animations with fractions of the duration.
            self.play(FadeIn(dot, scale=0.5), FadeIn(label), run_time=0.3 * tracker.duration)
            self.play(
                MoveAlongPath(dot, self.circle),
                FadeOut(label),
                run_time=tracker.get_remaining_duration(),
            )
        self.play(FadeOut(self.circle, dot))
