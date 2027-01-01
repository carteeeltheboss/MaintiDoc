"""Local CPU audio and recorded-video processing for the browser workspace."""
import io
import os
from functools import lru_cache
from hmac import compare_digest
from pathlib import Path
import subprocess
import tempfile
from threading import Lock
from typing import Literal
import wave

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request as IncomingRequest, Response
import imageio_ffmpeg
from pydantic import BaseModel, Field

load_dotenv()
os.environ.update(HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1", ONNX_PROVIDER="CPUExecutionProvider")
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def authorize(request, call_next):
    if request.url.path != "/health":
        token = os.environ.get("MAINTIDOC_MEDIA_API_TOKEN", "")
        supplied = request.headers.get("authorization", "").encode()
        if not token or not compare_digest(supplied, f"Bearer {token}".encode()):
            return Response(status_code=401)
    return await call_next(request)
stt_lock, tts_lock = Lock(), Lock()
max_audio = 12 * 1024 * 1024


class SpeechInput(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    language: Literal["fr", "en"] = "en"


def ffmpeg(data, arguments):
    command = [imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-loglevel", "error",
               *arguments, "pipe:1"]
    try:
        return subprocess.run(command, input=data, capture_output=True, timeout=30, check=True,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except (subprocess.SubprocessError, OSError) as exc:
        raise HTTPException(422, "Could not process audio.") from exc


@lru_cache
def whisper():
    from faster_whisper import WhisperModel

    path = Path(os.environ["WHISPER_MODEL"]).resolve()
    if not (path / "model.bin").is_file():
        raise RuntimeError("The local Faster-Whisper model is missing.")
    return WhisperModel(str(path), device="cpu", compute_type="int8", cpu_threads=4,
                        local_files_only=True)


@lru_cache
def kokoro():
    from kokoro_onnx import Kokoro

    return Kokoro(os.environ["KOKORO_MODEL"], os.environ["KOKORO_VOICES"])


def transcribe_audio(data, pcm):
    input_args = ["-f", "s16le", "-ar", "48000", "-ac", "2"] if pcm else []
    import numpy as np

    audio = ffmpeg(data, [*input_args, "-i", "pipe:0", "-t", "60", "-vn", "-ac", "1",
                          "-ar", "16000", "-f", "s16le"])
    samples = np.frombuffer(audio, dtype="<i2").astype(np.float32) / 32768
    if not samples.size:
        return {"text": "", "language": None}
    with stt_lock:
        model = whisper()
        options = dict(beam_size=5, vad_filter=True, condition_on_previous_text=False)
        segments, info = model.transcribe(samples, **options)
        language = info.language
        if language not in {"fr", "en"}:
            probabilities = dict(info.all_language_probs or ())
            language = max(("fr", "en"), key=lambda code: probabilities.get(code, 0))
            segments, _ = model.transcribe(samples, language=language, **options)
        return {"text": " ".join(segment.text.strip() for segment in segments).strip(),
                "language": language}


@app.post("/transcribe")
async def transcribe(request: IncomingRequest, pcm: bool = False):
    from starlette.concurrency import run_in_threadpool

    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > max_audio:
            raise HTTPException(413, "Audio exceeded the size limit.")
    if not data:
        raise HTTPException(422, "Audio is empty.")
    return await run_in_threadpool(transcribe_audio, bytes(data), pcm)


@app.post("/speak")
def speak(payload: SpeechInput):
    import numpy as np

    voice, language = ("ff_siwis", "fr-fr") if payload.language == "fr" else ("af_sarah", "en-us")
    with tts_lock:
        samples, rate = kokoro().create(payload.text, voice=voice, speed=1.0, lang=language)
    output = io.BytesIO()
    with wave.open(output, "wb") as wav:
        wav.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        wav.writeframes((np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes())
    audio = ffmpeg(output.getvalue(), ["-i", "pipe:0", "-c:a", "libopus",
                                       "-application", "voip", "-b:a", "48k", "-f", "ogg"])
    return Response(audio, media_type="audio/ogg")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/frames")
async def frames(request: IncomingRequest):
    from starlette.concurrency import run_in_threadpool

    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > 20 * 1024 * 1024:
            raise HTTPException(413, "Video exceeds 20 MiB.")
        data.extend(chunk)

    def sample():
        # Use a seekable local file for uploads whose MP4 index is at the end.
        with tempfile.TemporaryDirectory() as folder:
            original = Path(folder, "recording")
            original.write_bytes(data)
            result = ffmpeg(b"", ["-t", "12", "-i", str(original), "-an",
                                 "-vf", "fps=1/3:start_time=0,scale=448:448:force_original_aspect_ratio=decrease,pad=448:448:(ow-iw)/2:(oh-ih)/2,tile=2x2:nb_frames=4",
                                 "-frames:v", "1", "-c:v", "mjpeg", "-f", "image2pipe"])
            if not result:
                raise HTTPException(422, "Could not extract video frames.")
            return result

    return Response(await run_in_threadpool(sample), media_type="image/jpeg")
