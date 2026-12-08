from __future__ import annotations
import asyncio, io, logging, os, subprocess, tempfile, threading, time, wave
from typing import Callable

import numpy as np
try:
    import pyaudio  # optional: pip install ".[voice]"
except ImportError:  # voice features disabled, rest of JARVIS still works
    pyaudio = None

from backend.config import cfg

log = logging.getLogger("jarvis.voice")

RATE = 16000
CHANNELS = 1
CHUNK = 512  # 32ms at 16kHz — Silero VAD requires exactly 512 samples at 16kHz
FORMAT = pyaudio.paInt16 if pyaudio else 8  # 8 == paInt16

WAKE_PHRASES = ["hey jarvis", "jarvis", "hey j"]
SILENCE_DURATION = 1.2
MIN_SPEECH_FRAMES = 5  # ~160ms minimum speech


class SileroVAD:
    """Silero VAD wrapper with RMS fallback."""

    def __init__(self):
        self.model = None
        self.available = False
        self.threshold = 0.4

    def init(self):
        try:
            import torch
            self.model, _ = torch.hub.load(
                repo_or_dir="snakers4/silero-vad",
                model="silero_vad",
                force_reload=False,
                trust_repo=True,
            )
            self.available = True
            log.info("Silero VAD loaded")
        except Exception as e:
            log.warning(f"Silero VAD unavailable, using RMS fallback: {e}")
            self.available = False

    def is_speech(self, audio_chunk: bytes) -> float:
        if not self.available:
            return self._rms_detect(audio_chunk)
        try:
            import torch
            samples = np.frombuffer(audio_chunk, dtype=np.int16).astype(np.float32) / 32768.0
            tensor = torch.from_numpy(samples)
            if len(tensor) != 512:
                tensor = torch.nn.functional.pad(tensor, (0, 512 - len(tensor))) if len(tensor) < 512 else tensor[:512]
            return self.model(tensor, RATE).item()
        except Exception as e:
            log.debug(f"VAD error, RMS fallback: {e}")
            return self._rms_detect(audio_chunk)

    def _rms_detect(self, audio_chunk: bytes) -> float:
        samples = np.frombuffer(audio_chunk, dtype=np.int16)
        rms = np.sqrt(np.mean(samples.astype(float) ** 2))
        return min(1.0, rms / 1500.0)

    def reset(self):
        if self.available and self.model is not None:
            try:
                self.model.reset_states()
            except Exception:
                pass


class ConversationContext:
    """Multi-turn voice conversation state."""

    def __init__(self, max_turns: int = 10, timeout: float = 300.0):
        self.turns: list[dict] = []
        self.max_turns = max_turns
        self.timeout = timeout
        self.last_activity: float = 0
        self.active = False

    def start(self):
        self.active = True
        self.last_activity = time.time()

    def add_turn(self, role: str, content: str):
        self.last_activity = time.time()
        self.turns.append({"role": role, "content": content, "time": time.time()})
        if len(self.turns) > self.max_turns * 2:
            self.turns = self.turns[-self.max_turns * 2:]

    def get_messages(self) -> list[dict]:
        if time.time() - self.last_activity > self.timeout:
            self.reset()
            return []
        return [{"role": t["role"], "content": t["content"]} for t in self.turns]

    def reset(self):
        self.turns.clear()
        self.active = False
        self.last_activity = 0

    def is_expired(self) -> bool:
        return self.active and (time.time() - self.last_activity > self.timeout)


class VoiceEngine:
    def __init__(self):
        self.pa: pyaudio.PyAudio | None = None
        self.listening = False
        self.speaking = False
        self.processing = False
        self._on_text: Callable[[str], None] | None = None
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self.wake_word_enabled = True
        self.muted = False
        self.volume = 1.0
        self.speed = 1.0
        self.voice = "Samantha"
        self.vad = SileroVAD()
        self.conversation = ConversationContext()
        self._interrupt_event = threading.Event()
        self._speak_process: subprocess.Popen | None = None
        self._tts_mode = "local"
        self.state = "idle"
        self._state_callbacks: list[Callable] = []
        self._perf: dict = {}

    def init(self) -> bool:
        try:
            if pyaudio is None:
                raise RuntimeError("pyaudio not installed; voice disabled")
            self.pa = pyaudio.PyAudio()
            info = self.pa.get_default_input_device_info()
            log.info(f"Microphone: {info['name']}")
        except Exception as e:
            log.error(f"Voice init failed (no microphone): {e}")
            self._set_state("error")
            return False
        self.vad.init()
        self._check_tts()
        self._set_state("idle")
        return True

    def _check_tts(self):
        if os.path.exists("/usr/bin/say"):
            self._tts_mode = "local"
            log.info("TTS: macOS say (local)")
        else:
            self._tts_mode = "external"
            log.info(f"TTS: external at {cfg.tts_url}")

    def _set_state(self, state: str):
        old = self.state
        self.state = state
        if old != state:
            for cb in self._state_callbacks:
                try:
                    cb(state)
                except Exception:
                    pass

    def on_state_change(self, callback: Callable):
        self._state_callbacks.append(callback)

    def start_listening(self, on_text: Callable[[str], None]):
        if self.listening:
            return
        self._on_text = on_text
        self._stop_event.clear()
        self._interrupt_event.clear()
        self._thread = threading.Thread(target=self._listen_loop, daemon=True)
        self._thread.start()
        self.listening = True
        self._set_state("listening")
        log.info("Voice listening started")

    def stop_listening(self):
        self._stop_event.set()
        self.listening = False
        self._set_state("idle")
        if self._thread:
            self._thread.join(timeout=3)
        log.info("Voice listening stopped")

    def _listen_loop(self):
        try:
            stream = self.pa.open(
                format=FORMAT, channels=CHANNELS, rate=RATE,
                input=True, frames_per_buffer=CHUNK,
            )
        except Exception as e:
            log.error(f"Could not open microphone: {e}")
            self.listening = False
            self._set_state("error")
            return

        audio_buffer: list[bytes] = []
        is_speaking = False
        silence_start = 0.0
        speech_frames = 0

        while not self._stop_event.is_set():
            try:
                data = stream.read(CHUNK, exception_on_overflow=False)

                if self.muted:
                    audio_buffer.clear()
                    is_speaking = False
                    silence_start = 0.0
                    speech_frames = 0
                    continue

                if self.speaking:
                    confidence = self.vad.is_speech(data)
                    if confidence > self.vad.threshold:
                        self._handle_interrupt()
                        audio_buffer = [data]
                        is_speaking = True
                        speech_frames = 1
                        silence_start = 0.0
                    continue

                confidence = self.vad.is_speech(data)

                if confidence > self.vad.threshold:
                    if not is_speaking:
                        is_speaking = True
                        audio_buffer = []
                        speech_frames = 0
                    audio_buffer.append(data)
                    speech_frames += 1
                    silence_start = 0.0
                elif is_speaking:
                    audio_buffer.append(data)
                    if silence_start == 0.0:
                        silence_start = time.time()
                    elif time.time() - silence_start > SILENCE_DURATION:
                        is_speaking = False
                        if speech_frames >= MIN_SPEECH_FRAMES:
                            self._process_audio(audio_buffer)
                        audio_buffer = []
                        silence_start = 0.0
                        speech_frames = 0
            except OSError as e:
                log.error(f"Microphone error: {e}")
                self._set_state("error")
                time.sleep(2)
                try:
                    stream.close()
                    stream = self.pa.open(
                        format=FORMAT, channels=CHANNELS, rate=RATE,
                        input=True, frames_per_buffer=CHUNK,
                    )
                    self._set_state("listening")
                    log.info("Microphone reconnected")
                except Exception:
                    log.error("Microphone reconnect failed")
                    break
            except Exception as e:
                log.error(f"Listen error: {e}")
                break

        try:
            stream.stop_stream()
            stream.close()
        except Exception:
            pass

    def _handle_interrupt(self):
        log.info("Interrupt detected")
        self._interrupt_event.set()
        self.speaking = False
        if self._speak_process and self._speak_process.poll() is None:
            try:
                self._speak_process.terminate()
                self._speak_process.wait(timeout=1)
            except Exception:
                try:
                    self._speak_process.kill()
                except Exception:
                    pass
        self._speak_process = None
        self._set_state("listening")

    def _process_audio(self, frames: list[bytes]):
        t0 = time.time()
        self._set_state("thinking")
        self.processing = True
        try:
            wav_data = self._frames_to_wav(frames)
            text = self._transcribe(wav_data)
            if not text or len(text.strip()) < 2:
                self._set_state("listening")
                self.processing = False
                return

            text_lower = text.lower().strip()
            log.info(f"Heard: {text_lower}")
            self._perf["transcribe_ms"] = int((time.time() - t0) * 1000)

            if self.wake_word_enabled and not self.conversation.active:
                wake_found = False
                for phrase in WAKE_PHRASES:
                    if text_lower.startswith(phrase):
                        text = text[len(phrase):].strip(" ,.")
                        wake_found = True
                        break
                if not wake_found:
                    self._set_state("listening")
                    self.processing = False
                    return
                self.conversation.start()

            if self.conversation.is_expired():
                self.conversation.reset()
                if self.wake_word_enabled:
                    self._set_state("listening")
                    self.processing = False
                    return

            self.conversation.add_turn("user", text)

            if text and self._on_text:
                self._on_text(text)
        except Exception as e:
            log.error(f"Process audio error: {e}")
            self._set_state("error")
        finally:
            self.processing = False

    def _frames_to_wav(self, frames: list[bytes]) -> bytes:
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(CHANNELS)
            wf.setsampwidth(2)
            wf.setframerate(RATE)
            wf.writeframes(b"".join(frames))
        return buf.getvalue()

    def _transcribe(self, wav_data: bytes) -> str:
        try:
            import mlx_whisper
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=True) as f:
                f.write(wav_data)
                f.flush()
                result = mlx_whisper.transcribe(
                    f.name,
                    path_or_hf_repo="mlx-community/whisper-small-mlx",
                    language="en",
                )
                return result.get("text", "").strip()
        except Exception as e:
            log.error(f"Transcription error: {e}")
            return ""

    async def speak(self, text: str):
        if not text or self.speaking:
            return
        self._interrupt_event.clear()
        self.speaking = True
        self._set_state("speaking")
        t0 = time.time()
        self.conversation.add_turn("assistant", text)
        try:
            if self._tts_mode == "local":
                await self._speak_local(text)
            else:
                await self._speak_external(text)
            self._perf["tts_ms"] = int((time.time() - t0) * 1000)
        except Exception as e:
            log.error(f"TTS ({self._tts_mode}) failed: {e}")
            try:
                if self._tts_mode == "local":
                    await self._speak_external(text)
                else:
                    await self._speak_local(text)
            except Exception as e2:
                log.error(f"TTS fallback also failed: {e2}")
        finally:
            self.speaking = False
            self._set_state("listening" if self.listening else "idle")

    async def _speak_local(self, text: str):
        clean = text[:1000].replace('"', '\\"')
        rate_wpm = int(180 * self.speed)

        def _run():
            if self._interrupt_event.is_set():
                return
            try:
                self._speak_process = subprocess.Popen(
                    ["say", "-v", self.voice, "-r", str(rate_wpm), clean],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
                self._speak_process.wait()
            except Exception as e:
                log.error(f"say error: {e}")
            finally:
                self._speak_process = None

        await asyncio.to_thread(_run)

    async def _speak_external(self, text: str):
        import httpx
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.post(
                f"{cfg.tts_url}/v1/audio/speech",
                json={"model": "tts-1", "input": text[:500], "voice": "nova", "speed": self.speed},
            )
            if r.status_code == 200:
                await self._play_audio(r.content)
            else:
                raise RuntimeError(f"External TTS returned {r.status_code}")

    async def _play_audio(self, audio_data: bytes):
        def _play():
            if self._interrupt_event.is_set():
                return
            try:
                stream = self.pa.open(format=pyaudio.paInt16, channels=1, rate=24000, output=True)
                chunk_size = 4800
                for i in range(0, len(audio_data), chunk_size):
                    if self._interrupt_event.is_set():
                        break
                    stream.write(audio_data[i:i + chunk_size])
                stream.stop_stream()
                stream.close()
            except Exception as e:
                log.error(f"Playback error: {e}")

        await asyncio.to_thread(_play)

    def interrupt(self):
        self._handle_interrupt()

    def toggle_mute(self) -> bool:
        self.muted = not self.muted
        return self.muted

    def get_status(self) -> dict:
        return {
            "state": self.state,
            "listening": self.listening,
            "speaking": self.speaking,
            "processing": self.processing,
            "muted": self.muted,
            "wake_word_enabled": self.wake_word_enabled,
            "volume": self.volume,
            "speed": self.speed,
            "voice": self.voice,
            "tts_mode": self._tts_mode,
            "vad_available": self.vad.available,
            "vad_engine": "silero" if self.vad.available else "rms_fallback",
            "conversation_active": self.conversation.active,
            "conversation_turns": len(self.conversation.turns),
            "microphone": bool(self.pa),
            "performance": dict(self._perf),
        }

    def get_conversation_messages(self) -> list[dict]:
        return self.conversation.get_messages()

    def reset_conversation(self):
        self.conversation.reset()

    def get_available_voices(self) -> list[str]:
        try:
            result = subprocess.run(["say", "--voice", "?"], capture_output=True, text=True, timeout=5)
            voices = []
            for line in result.stdout.strip().split("\n"):
                parts = line.split()
                if parts and "en_" in line:
                    voices.append(parts[0])
            return voices or ["Samantha", "Daniel", "Karen"]
        except Exception:
            return ["Samantha", "Daniel", "Karen"]

    def test_microphone(self) -> dict:
        if not self.pa:
            return {"success": False, "error": "No audio device"}
        try:
            stream = self.pa.open(format=FORMAT, channels=CHANNELS, rate=RATE, input=True, frames_per_buffer=CHUNK)
            levels = []
            for _ in range(int(RATE / CHUNK * 2)):
                data = stream.read(CHUNK, exception_on_overflow=False)
                samples = np.frombuffer(data, dtype=np.int16)
                levels.append(float(np.sqrt(np.mean(samples.astype(float) ** 2))))
            stream.stop_stream()
            stream.close()
            return {"success": True, "avg_level": sum(levels) / len(levels), "max_level": max(levels), "min_level": min(levels)}
        except Exception as e:
            return {"success": False, "error": str(e)}

    async def test_speaker(self) -> dict:
        try:
            await self._speak_local("JARVIS voice test. All systems nominal.")
            return {"success": True, "voice": self.voice, "tts_mode": self._tts_mode}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def cleanup(self):
        self.stop_listening()
        self.conversation.reset()
        if self.pa:
            self.pa.terminate()


voice = VoiceEngine()
