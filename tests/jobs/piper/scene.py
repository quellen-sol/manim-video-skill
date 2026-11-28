from manim import *
from manim_voiceover import VoiceoverScene
from narration_script import line
from narration_tts import speech_service

Text.set_default(font="Noto Sans")


class PiperNarrated(VoiceoverScene):
    """Piper narration test: three sentences, each driving its own animation, with pauses
    between them so the test can find every sentence in the audio and check its timing."""

    def construct(self):
        self.set_speech_service(speech_service())   # Piper here: job.json "narration.engine"
        circle = Circle(radius=2, color=BLUE)
        with self.voiceover(text=line("circle")) as tracker:
            self.play(Create(circle), run_time=tracker.duration)
        self.wait(0.8)
        dot = Dot(circle.point_at_angle(0), color=YELLOW)
        with self.voiceover(text=line("point")) as tracker:
            self.play(FadeIn(dot), run_time=0.3)
            self.play(MoveAlongPath(dot, circle), run_time=tracker.get_remaining_duration())
        self.wait(0.8)
        with self.voiceover(text=line("done")) as tracker:
            self.play(Indicate(dot), run_time=tracker.duration)
        self.play(FadeOut(circle, dot))
        self.wait(0.5)
