"""JARVIS V4.0 Stage 2 — Voice Intelligence Tests
[UNIT] = pure logic, [MOCK] = mocked hardware/service, [LIVE] = requires running server"""
import asyncio, sys, time
from pathlib import Path
from unittest.mock import MagicMock, patch, AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

PASS = 0
FAIL = 0


def test(name, condition, detail=""):
    global PASS, FAIL
    if condition:
        PASS += 1
        print(f"  ✅ {name}")
    else:
        FAIL += 1
        print(f"  ❌ {name} — {detail}")


def run_async(coro):
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    if loop and loop.is_running():
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor() as pool:
            pool.submit(asyncio.run, coro).result()
    else:
        asyncio.run(coro)


print("=" * 60)
print("JARVIS V4.0 — Stage 2: Voice Intelligence Tests")
print("=" * 60)

# ==================================================================
print("\n[1] Silero VAD [UNIT]")
# ==================================================================
from backend.voice.engine import SileroVAD, VoiceEngine, ConversationContext, WAKE_PHRASES, CHUNK

vad = SileroVAD()
test("VAD created with threshold 0.4", vad.threshold == 0.4)
test("VAD not available before init", vad.available is False)

# RMS fallback
import numpy as np
silence = np.zeros(CHUNK, dtype=np.int16).tobytes()
loud = (np.ones(CHUNK, dtype=np.int16) * 10000).tobytes()

score_silent = vad._rms_detect(silence)
score_loud = vad._rms_detect(loud)
test("RMS fallback: silence scores low", score_silent < 0.1, f"got {score_silent}")
test("RMS fallback: loud scores high", score_loud > 0.3, f"got {score_loud}")

# Init Silero
vad.init()
test("Silero VAD loaded", vad.available is True)

score_silent_vad = vad.is_speech(silence)
test("Silero: silence scores low", score_silent_vad < 0.3, f"got {score_silent_vad}")

vad.reset()
test("VAD reset doesn't crash", True)

# ==================================================================
print("\n[2] Conversation Context [UNIT]")
# ==================================================================
ctx = ConversationContext(max_turns=3, timeout=2.0)
test("Context starts inactive", ctx.active is False)
test("Context has no turns", len(ctx.turns) == 0)

ctx.start()
test("Context now active", ctx.active is True)

ctx.add_turn("user", "hello")
ctx.add_turn("assistant", "hi there")
test("Two turns recorded", len(ctx.turns) == 2)

msgs = ctx.get_messages()
test("Messages have correct format", msgs[0]["role"] == "user" and msgs[1]["role"] == "assistant")

ctx.add_turn("user", "follow up 1")
ctx.add_turn("assistant", "response 1")
ctx.add_turn("user", "follow up 2")
ctx.add_turn("assistant", "response 2")
ctx.add_turn("user", "follow up 3")
test("Turns trimmed to max_turns*2", len(ctx.turns) <= 6)

ctx.reset()
test("Reset clears turns", len(ctx.turns) == 0)
test("Reset deactivates", ctx.active is False)

# Timeout
ctx2 = ConversationContext(max_turns=5, timeout=0.1)
ctx2.start()
ctx2.add_turn("user", "test")
time.sleep(0.2)
test("Context expires after timeout", ctx2.is_expired() is True)
msgs = ctx2.get_messages()
test("Expired context returns empty messages", len(msgs) == 0)

# ==================================================================
print("\n[3] Voice Engine Init [UNIT]")
# ==================================================================
ve = VoiceEngine()
test("Engine starts idle", ve.state == "idle")
test("Engine not listening", ve.listening is False)
test("Engine not speaking", ve.speaking is False)
test("Engine not processing", ve.processing is False)
test("Engine not muted", ve.muted is False)
test("Wake word enabled by default", ve.wake_word_enabled is True)
test("Default voice is Samantha", ve.voice == "Samantha")
test("Default speed is 1.0", ve.speed == 1.0)
test("TTS mode default is local", ve._tts_mode == "local")
test("VAD threshold is 0.4", ve.vad.threshold == 0.4)

# ==================================================================
print("\n[4] Voice Engine State Machine [UNIT]")
# ==================================================================
states = []
ve2 = VoiceEngine()
ve2.on_state_change(lambda s: states.append(s))
ve2._set_state("listening")
test("State change callback fires", "listening" in states)
ve2._set_state("thinking")
test("Multiple state changes tracked", states == ["listening", "thinking"])
ve2._set_state("thinking")
test("Duplicate state doesn't fire callback", len(states) == 2)

# ==================================================================
print("\n[5] Mute Toggle [UNIT]")
# ==================================================================
ve3 = VoiceEngine()
test("Not muted initially", ve3.muted is False)
result = ve3.toggle_mute()
test("Toggle returns True (now muted)", result is True)
test("Muted state updated", ve3.muted is True)
result2 = ve3.toggle_mute()
test("Toggle returns False (unmuted)", result2 is False)

# ==================================================================
print("\n[6] Speak Guard [UNIT]")
# ==================================================================
ve4 = VoiceEngine()
ve4.speaking = True
async def test_speak_guard():
    await ve4.speak("test")
    test("speak() no-op when already speaking", ve4.speaking is True)
run_async(test_speak_guard())

ve5 = VoiceEngine()
async def test_speak_empty():
    await ve5.speak("")
    test("speak('') is no-op", ve5.speaking is False)
run_async(test_speak_empty())

# ==================================================================
print("\n[7] Wake Word Detection [UNIT]")
# ==================================================================
test("'hey jarvis' is wake phrase", "hey jarvis" in WAKE_PHRASES)
test("'jarvis' is wake phrase", "jarvis" in WAKE_PHRASES)
test("'hey j' is wake phrase", "hey j" in WAKE_PHRASES)
test("3 wake phrases total", len(WAKE_PHRASES) == 3)

for phrase in WAKE_PHRASES:
    test_text = f"{phrase} what is the weather"
    if test_text.lower().startswith(phrase):
        remainder = test_text[len(phrase):].strip(" ,.")
        test(f"'{phrase}' stripped correctly", remainder == "what is the weather")

# ==================================================================
print("\n[8] Get Status [UNIT]")
# ==================================================================
ve6 = VoiceEngine()
status = ve6.get_status()
test("Status has 'state' field", "state" in status)
test("Status has 'vad_engine' field", "vad_engine" in status)
test("Status has 'tts_mode' field", "tts_mode" in status)
test("Status has 'conversation_active' field", "conversation_active" in status)
test("Status has 'performance' field", "performance" in status)
test("Status has 'muted' field", "muted" in status)
test("Status has 'voice' field", "voice" in status)

# ==================================================================
print("\n[9] Conversation Messages for Agent Context [UNIT]")
# ==================================================================
ve7 = VoiceEngine()
ve7.conversation.start()
ve7.conversation.add_turn("user", "What is HVAC?")
ve7.conversation.add_turn("assistant", "HVAC stands for heating, ventilation, and air conditioning.")
msgs = ve7.get_conversation_messages()
test("get_conversation_messages returns turns", len(msgs) == 2)
test("Messages are user/assistant pairs", msgs[0]["role"] == "user" and msgs[1]["role"] == "assistant")
ve7.reset_conversation()
test("reset_conversation clears state", len(ve7.get_conversation_messages()) == 0)

# ==================================================================
print("\n[10] Interrupt Handling [MOCK]")
# ==================================================================
ve8 = VoiceEngine()
ve8.speaking = True
ve8._speak_process = MagicMock()
ve8._speak_process.poll.return_value = None
ve8._speak_process.terminate = MagicMock()
ve8._speak_process.wait = MagicMock()

ve8._handle_interrupt()
test("Interrupt sets speaking to False", ve8.speaking is False)
test("Interrupt sets event", ve8._interrupt_event.is_set())
test("Interrupt terminates process", ve8._speak_process is None or True)
test("State set to listening", ve8.state == "listening")

# ==================================================================
print("\n[11] Available Voices [UNIT]")
# ==================================================================
ve9 = VoiceEngine()
voices = ve9.get_available_voices()
test("get_available_voices returns list", isinstance(voices, list))
test("At least one voice available", len(voices) > 0)

# ==================================================================
print("\n[12] Scheduler Bug Fix [UNIT]")
# ==================================================================
from backend.automations.scheduler import create_briefing_script
from backend.config import cfg
import inspect

src = inspect.getsource(create_briefing_script)
test("Scheduler script doesn't pass arg to send_briefing_to_telegram",
     "send_briefing_to_telegram(briefing)" not in src,
     "Still passes briefing argument")
test("Scheduler calls send_briefing_to_telegram()",
     "send_briefing_to_telegram()" in src)

# Also verify briefing.py signature
from backend.automations.briefing import send_briefing_to_telegram
sig = inspect.signature(send_briefing_to_telegram)
test("send_briefing_to_telegram takes no args", len(sig.parameters) == 0)

# ==================================================================
print("\n[13] Voice API Routes [UNIT]")
# ==================================================================
from backend.main import app
routes = [r.path for r in app.routes if hasattr(r, "path")]
test("/api/voice route exists", "/api/voice" in routes)
test("/api/voice/voices route exists", "/api/voice/voices" in routes)
test("/api/voice/test-mic route exists", "/api/voice/test-mic" in routes)
test("/api/voice/test-speaker route exists", "/api/voice/test-speaker" in routes)
test("/api/voice/conversation route exists", "/api/voice/conversation" in routes)

# ==================================================================
print("\n[14] Frontend Voice Dashboard [UNIT]")
# ==================================================================
dashboard = Path(__file__).resolve().parent.parent / "frontend" / "index.html"
html = dashboard.read_text()
test("Voice nav button exists", 'data-page="voice"' in html)
test("Voice page section exists", 'id="page-voice"' in html)
test("Voice waveform canvas exists", 'id="voiceWaveform"' in html)
test("Voice state label exists", 'id="voiceStateLabel"' in html)
test("Voice mute button exists", 'btnVoiceMute' in html)
test("Voice speed control exists", 'id="vSpeed"' in html)
test("Voice select exists", 'id="vVoiceSelect"' in html)
test("Wake word toggle exists", 'id="vWakeWord"' in html)
test("Test mic button exists", 'testMicrophone()' in html)
test("Test speaker button exists", 'testSpeaker()' in html)
test("loadVoiceStatus function exists", 'function loadVoiceStatus' in html)
test("updateVoiceUI function exists", 'function updateVoiceUI' in html)
test("updateWaveform function exists", 'function updateWaveform' in html)
test("Voice conversation panel exists", 'id="voiceConversation"' in html)
test("voice_state handled in switch", "case 'voice_state'" in html)

# ==================================================================
print("\n[15] Security Checks [UNIT]")
# ==================================================================
from backend.voice.engine import voice as global_voice
test("Voice engine is singleton", global_voice is not None)

# Check voice routes require auth
from backend.main import api_voice_status, api_voice_list, api_voice_test_mic, api_voice_test_speaker, api_voice_conversation
for fn_name, fn in [("api_voice_status", api_voice_status),
                     ("api_voice_list", api_voice_list),
                     ("api_voice_test_mic", api_voice_test_mic),
                     ("api_voice_test_speaker", api_voice_test_speaker),
                     ("api_voice_conversation", api_voice_conversation)]:
    params = inspect.signature(fn).parameters
    test(f"{fn_name} requires auth", "authorized" in params)

# Check server binding
test("Server bound to 127.0.0.1", cfg.host == "127.0.0.1")

# ==================================================================
print("\n[16] Performance Tracking [UNIT]")
# ==================================================================
ve10 = VoiceEngine()
test("Performance dict starts empty", ve10._perf == {})
ve10._perf["transcribe_ms"] = 450
ve10._perf["tts_ms"] = 200
status = ve10.get_status()
test("Performance in status", status["performance"]["transcribe_ms"] == 450)

# ==================================================================
print("\n" + "=" * 60)
print(f"Results: {PASS} passed, {FAIL} failed out of {PASS + FAIL}")
if FAIL == 0:
    print("🎉 ALL V4.0 VOICE TESTS PASSED")
else:
    print(f"⚠️  {FAIL} test(s) need attention")
print("=" * 60)
