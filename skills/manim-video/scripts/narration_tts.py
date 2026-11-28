"""Text to speech for narration: Kokoro (the default) or Piper (opt-in: much faster, lower quality).

Pick the engine with job.json "narration.engine" or the MANIM_TTS environment variable
(kokoro | piper; job.json wins). In a scene, let the switch decide:

    from narration_tts import speech_service
    self.set_speech_service(speech_service())     # KokoroService or PiperService

Kokoro: an OpenAI-compatible /v1/audio/speech server. KOKORO_BASE_URL [http://127.0.0.1:8880/v1],
KOKORO_MODEL [kokoro], KOKORO_VOICE [af_heart], KOKORO_API_KEY [optional; never logged].

Piper: in-process with the piper-tts package (installed in the render image) when PIPER_VOICES_DIR
names a directory of voice files (<voice>.onnx with <voice>.onnx.json); the render container
mounts one read-only and sets it, so Piper jobs need no network. Without PIPER_VOICES_DIR (the
host route), an OpenAI-compatible Piper server at PIPER_BASE_URL [http://127.0.0.1:8881/v1].
PIPER_VOICE [en_US-hfc_female-medium]. A Kokoro voice name (no hyphen, e.g. af_heart) is not a
Piper voice and falls back to PIPER_VOICE, so switching engines needs no other edit.

PIPER_QUALITY_NOTE is what to tell the user whenever Piper speaks.
This module imports only the standard library at import time (piper is loaded on first use).
"""

from __future__ import annotations

import io
import json
import os
import threading
import urllib.error
import urllib.request
import wave
from pathlib import Path

ENGINES = ("kokoro", "piper")
DEFAULT_ENGINE = "kokoro"
DEFAULT_KOKORO_BASE_URL = "http://127.0.0.1:8880/v1"
DEFAULT_PIPER_BASE_URL = "http://127.0.0.1:8881/v1"
DEFAULT_PIPER_VOICE = "en_US-hfc_female-medium"
PIPER_QUALITY_NOTE = ("Piper's voice is lower quality than Kokoro's (flatter and more robotic). It is "
                      "much faster: about 12x real time, against about 0.7x for Kokoro, on a 4-core CPU. "
                      "Kokoro stays the default; use Piper when speed matters more than the voice.")


class TTSError(RuntimeError):
    pass


def engine(value: str | None = None) -> str:
    """The narration engine: VALUE, else $MANIM_TTS, else kokoro."""
    name = (value or os.environ.get("MANIM_TTS") or DEFAULT_ENGINE).strip().lower()
    if name not in ENGINES:
        raise TTSError(f"unknown TTS engine {name!r}: use kokoro (the default) or piper")
    return name


def is_piper_voice(name: str | None) -> bool:
    """Piper voices are named <lang>_<REGION>-<name>-<quality>; Kokoro voices have no hyphen."""
    return bool(name) and "-" in name


def piper_voice_name(requested: str | None = None) -> str:
    """REQUESTED if it is a Piper voice name, else $PIPER_VOICE, else the default Piper voice."""
    if is_piper_voice(requested):
        return requested
    return os.environ.get("PIPER_VOICE") or DEFAULT_PIPER_VOICE


def installed_piper_voices(voices_dir: str | Path) -> list[str]:
    d = Path(voices_dir)
    if not d.is_dir():
        return []
    return sorted(p.name[: -len(".onnx")] for p in d.glob("*.onnx") if Path(f"{p}.json").is_file())


def openai_speech(base_url: str, *, model: str, voice: str, text: str, fmt: str = "mp3",
                  speed: float = 1.0, api_key: str | None = None, timeout: float = 120,
                  label: str = "TTS") -> bytes:
    """POST to an OpenAI-compatible /audio/speech endpoint and return the audio bytes."""
    body = json.dumps({"model": model, "input": text, "voice": voice, "response_format": fmt,
                       "speed": speed}).encode()
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = "Bearer " + api_key
    url = f"{base_url.rstrip('/')}/audio/speech"
    request = urllib.request.Request(url, data=body, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            audio = response.read()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise TTSError(f"{label} request to {url} failed: {exc}") from None
    if len(audio) < 100:
        raise TTSError(f"{label} returned {len(audio)} bytes of audio for: {text[:60]!r}")
    return audio


_PIPER_VOICES: dict = {}
_PIPER_LOCK = threading.Lock()


def _piper_voice(voices_dir: str, voice: str):
    key = (str(voices_dir), voice)
    with _PIPER_LOCK:
        if key not in _PIPER_VOICES:
            model = Path(voices_dir) / f"{voice}.onnx"
            if not (model.is_file() and Path(f"{model}.json").is_file()):
                have = ", ".join(installed_piper_voices(voices_dir)) or "none"
                raise TTSError(f"Piper voice {voice} is not in {voices_dir} (needs {voice}.onnx and "
                               f"{voice}.onnx.json; installed: {have})")
            try:
                from piper import PiperVoice
            except ImportError:
                raise TTSError("the piper-tts package is not installed here (it is in the render image; "
                               "on the host route, unset PIPER_VOICES_DIR to use a Piper server at "
                               "PIPER_BASE_URL)") from None
            # download_dir: Piper only downloads extra data for some languages; keep it off the
            # (read-only) job directory.
            _PIPER_VOICES[key] = PiperVoice.load(model, download_dir=os.environ.get("TMPDIR", "/tmp"))
        return _PIPER_VOICES[key]


def piper_wav(text: str, *, voice: str | None = None, speed: float = 1.0, voices_dir: str | None = None,
              base_url: str | None = None, timeout: float = 120) -> bytes:
    """WAV bytes of TEXT spoken by Piper: in-process if a voices directory is given (argument or
    $PIPER_VOICES_DIR), otherwise through the Piper server at base_url / $PIPER_BASE_URL."""
    voice = piper_voice_name(voice)
    voices_dir = voices_dir or os.environ.get("PIPER_VOICES_DIR")
    if not voices_dir:
        url = base_url or os.environ.get("PIPER_BASE_URL") or DEFAULT_PIPER_BASE_URL
        return openai_speech(url, model="piper", voice=voice, text=text, fmt="wav", speed=speed,
                             timeout=timeout, label="Piper TTS")
    from piper import SynthesisConfig
    pv = _piper_voice(voices_dir, voice)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        pv.synthesize_wav(text, wav, syn_config=SynthesisConfig(length_scale=1.0 / float(speed)))
    audio = buf.getvalue()
    if len(audio) < 100:
        raise TTSError(f"Piper produced no audio for: {text[:60]!r}")
    return audio


def speech_service(**kwargs):
    """The manim-voiceover SpeechService for the selected engine (needs manim-voiceover)."""
    if engine() == "piper":
        from piper_service import PiperService
        return PiperService(**kwargs)
    from kokoro_service import KokoroService
    return KokoroService(**kwargs)
