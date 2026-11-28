"""manim-voiceover SpeechService for Piper: the opt-in narration engine, much faster than Kokoro but
with a lower-quality voice (tell the user; narration_tts.PIPER_QUALITY_NOTE).

    from narration_tts import speech_service   # picks Kokoro or Piper from job.json / MANIM_TTS
    class Explainer(VoiceoverScene):
        def construct(self):
            self.set_speech_service(speech_service())
            with self.voiceover(text="A circle of radius one.") as tracker:
                self.play(Create(circle), run_time=tracker.duration)

PiperService(voice=None, speed=1.0, voices_dir=None, base_url=None). In the render container Piper
runs in-process on the voice files mounted at $PIPER_VOICES_DIR (no network). On the host route,
without PIPER_VOICES_DIR, it calls a Piper server at PIPER_BASE_URL [http://127.0.0.1:8881/v1].
Voice: PIPER_VOICE [en_US-hfc_female-medium]. Clips are WAV files cached by manim-voiceover under
media/voiceovers/, so re-renders only synthesize changed sentences.
"""

from __future__ import annotations

from pathlib import Path

from manim_voiceover.helper import remove_bookmarks
from manim_voiceover.services.base import SpeechService

import narration_tts


class PiperService(SpeechService):
    def __init__(self, voice: str | None = None, speed: float = 1.0, voices_dir: str | None = None,
                 base_url: str | None = None, **kwargs):
        self.voice = narration_tts.piper_voice_name(voice)
        self.speed = speed
        self.voices_dir = voices_dir
        self.base_url = base_url
        SpeechService.__init__(self, **kwargs)

    def generate_from_text(self, text, cache_dir=None, path=None, **kwargs):
        cache_dir = cache_dir or self.cache_dir
        input_text = remove_bookmarks(text)
        input_data = {"input_text": input_text, "service": "piper", "voice": self.voice, "speed": self.speed}
        cached = self.get_cached_result(input_data, cache_dir)
        if cached is not None:
            return cached
        audio_path = str(path) if path else f"{self.get_audio_basename(input_data)}.wav"
        try:
            audio = narration_tts.piper_wav(input_text, voice=self.voice, speed=self.speed,
                                            voices_dir=self.voices_dir, base_url=self.base_url)
        except narration_tts.TTSError as exc:
            raise RuntimeError(str(exc)) from None
        Path(cache_dir, audio_path).write_bytes(audio)
        return {"input_text": text, "input_data": input_data, "original_audio": audio_path}
