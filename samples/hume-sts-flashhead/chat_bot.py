import asyncio
import base64
import json
import struct
import time
import threading
from collections import deque

import cv2
import numpy as np
import pyaudio
import sounddevice as sd
import websockets
from dotenv import load_dotenv
import os

load_dotenv()

def ts():
    """Return a timestamp string for logging."""
    return time.strftime("%H:%M:%S", time.localtime()) + f".{int(time.time()*1000)%1000:03d}"

LOG_FILE = os.path.join(os.path.dirname(__file__), "chat_bot.log")
log_lock = threading.Lock()

def log_line(message: str):
    print(message)
    with log_lock:
        with open(LOG_FILE, "a", encoding="utf-8") as fh:
            fh.write(message + "\n")

# ── Ojin config ──────────────────────────────────────────────────────────────
OJIN_API_KEY = os.getenv("OJIN_API_KEY", "")
OJIN_CONFIG_ID = os.getenv("OJIN_CONFIG_ID", "")
OJIN_URL = f"wss://models.ojin.ai/realtime?config_id={OJIN_CONFIG_ID}"

# ── Hume EVI config ─────────────────────────────────────────────────────────
HUME_API_KEY = os.getenv("HUME_API_KEY", "")
HUME_CONFIG_ID = os.getenv("HUME_CONFIG_ID", "") or None
HUME_EVI_URL = "wss://api.hume.ai/v0/evi/chat"

# ── Constants ────────────────────────────────────────────────────────────────
SAMPLE_RATE = 16000        # Ojin PCM int16 mono
HUME_SAMPLE_RATE = 48000   # Hume EVI audio I/O
FPS = 25
TARGET_BUFFER = 10
MIC_CHUNK = 2048           # ~42ms at 48kHz

# Ojin requires first audio message >= 1s
FIRST_CHUNK_BYTES = SAMPLE_RATE * 2       # 1s = 32000 bytes
REALTIME_CHUNK_BYTES = SAMPLE_RATE * 2 // 10  # 100ms = 3200 bytes


# ─────────────────────────────────────────────────────────────────────────────
# Ojin binary helpers (same as test.py)
# ─────────────────────────────────────────────────────────────────────────────

def build_audio_message(audio_bytes):
    """Build a binary InteractionInput message."""
    header = struct.pack('!BQI', 1, int(time.time() * 1000), 0)
    return header + audio_bytes

def parse_response(data):
    """Parse a binary InteractionResponse message."""
    fmt = '!B16sQIII'
    hdr_size = struct.calcsize(fmt)
    is_final, uid_bytes, ts, usage, index, n_payloads = struct.unpack(fmt, data[:hdr_size])

    offset = hdr_size
    image = audio = None
    for _ in range(n_payloads):
        size, ptype = struct.unpack('!IB', data[offset:offset+5])
        offset += 5
        if ptype == 2:
            image = data[offset:offset+size]
        elif ptype == 1:
            audio = data[offset:offset+size]
        offset += size

    return {
        'is_final': bool(is_final),
        'index': index,
        'image': image,
        'audio': audio,
    }

def resample_48k_to_16k(pcm_bytes_48k):
    """Resample PCM int16 from 48kHz to 16kHz (factor of 3)."""
    audio = np.frombuffer(pcm_bytes_48k, dtype=np.int16)
    return audio[::3].copy().tobytes()


# ─────────────────────────────────────────────────────────────────────────────
# Shared state between async tasks and the render thread
# ─────────────────────────────────────────────────────────────────────────────

FRAME_DURATION = 1.0 / FPS                         # 0.04s = 40ms
AUDIO_CHUNK_SIZE = int(SAMPLE_RATE * FRAME_DURATION) * 2  # 1280 bytes per 40ms
MAX_FRAMES_BUFFER = 5
MIN_FRAMES_BUFFER = 2
INITIAL_BUFFER = 6

frame_buffer = deque()
frame_lock = threading.Lock()

# Speech audio buffer — filled by Hume, drained by audio playback thread
speech_buffer = bytearray()
speech_buffer_lock = threading.Lock()

# Signalling between render and audio threads
audio_playing = False       # True while audio drain thread is active
audio_should_stop = False   # Signal audio drain thread to stop

running = True


# ─────────────────────────────────────────────────────────────────────────────
# Audio drain thread — plays speech_buffer in fixed 40ms chunks
# Matches pipecat's _playback_audio: sleep + spin-lock for precise timing
# ─────────────────────────────────────────────────────────────────────────────

def audio_drain_thread(pa_stream):
    """Drain speech_buffer at exactly 25fps (40ms per chunk). Started/stopped by render loop."""
    global audio_playing, audio_should_stop

    next_push = time.perf_counter()
    log_line(f"[{ts()}] [audio]     drain started")

    while running and not audio_should_stop:
        with speech_buffer_lock:
            if len(speech_buffer) >= AUDIO_CHUNK_SIZE:
                chunk = bytes(speech_buffer[:AUDIO_CHUNK_SIZE])
                del speech_buffer[:AUDIO_CHUNK_SIZE]
            elif len(speech_buffer) > 0:
                chunk = bytes(speech_buffer)
                speech_buffer.clear()
            else:
                chunk = None

        if chunk:
            try:
                pa_stream.write(chunk)
            except Exception:
                pass
            next_push += FRAME_DURATION
            # Sleep most of the wait, then spin-lock for precision
            now = time.perf_counter()
            sleep_time = next_push - now - 0.003
            if sleep_time > 0:
                time.sleep(sleep_time)
            while time.perf_counter() < next_push:
                pass
        else:
            # No audio available — wait briefly
            if audio_should_stop:
                break
            time.sleep(0.005)

    audio_playing = False
    audio_should_stop = False
    log_line(f"[{ts()}] [audio]     drain stopped")


# ─────────────────────────────────────────────────────────────────────────────
# Video render loop — runs on main thread for OpenCV
# Matches pipecat's _video_playback_loop: one frame per tick, precise timing
# ─────────────────────────────────────────────────────────────────────────────

def render_loop():
    global running, audio_playing, audio_should_stop

    pa = pyaudio.PyAudio()
    pa_stream = pa.open(
        format=pyaudio.paInt16,
        channels=1,
        rate=SAMPLE_RATE,
        output=True,
        frames_per_buffer=AUDIO_CHUNK_SIZE // 2,  # 640 samples
    )

    cv2.namedWindow("Ojin Flashhead", cv2.WINDOW_NORMAL)
    log_line("[player] Waiting for frames...")

    # Wait for initial buffer
    while running:
        with frame_lock:
            n = len(frame_buffer)
        if n >= TARGET_BUFFER:
            break
        if cv2.waitKey(10) & 0xFF == ord("q"):
            running = False
            return
        time.sleep(0.01)

    log_line(f"[player] Buffer filled ({TARGET_BUFFER} frames). Playback at {FPS}fps.")

    next_frame_time = time.perf_counter() + FRAME_DURATION
    initial_buf_count = INITIAL_BUFFER
    last_image_bytes = None
    last_frame_idx = -1
    waiting_for_first_speech = False
    waiting_to_play_silence = False
    skip_count = 0
    _audio_thread = None

    while running:
        # ── Precise timing: sleep most, then spin-lock ──
        now = time.perf_counter()
        sleep_time = next_frame_time - now - 0.003
        if sleep_time > 0:
            time.sleep(sleep_time)
        while time.perf_counter() < next_frame_time:
            pass
        next_frame_time += FRAME_DURATION

        # ── Pop exactly ONE frame from buffer ──
        frame = None
        buf_len = 0
        with frame_lock:
            buf_len = len(frame_buffer)
            if buf_len > 0:
                # Still filling initial buffer — skip this tick
                if initial_buf_count > 0:
                    initial_buf_count -= 1
                    continue
                frame = frame_buffer.popleft()
                buf_len = len(frame_buffer)

        if frame:
            frame_idx = frame['index']
            image_bytes = frame['image']
            last_image_bytes = image_bytes

            # Detect transitions
            if frame_idx != last_frame_idx:
                last_frame_idx = frame_idx
                if frame_idx == 1:
                    waiting_for_first_speech = True
                else:
                    waiting_to_play_silence = True

            # First real speech frame → start audio playback
            if waiting_for_first_speech and frame_idx == 1:
                waiting_for_first_speech = False
                if not audio_playing:
                    audio_playing = True
                    audio_should_stop = False
                    _audio_thread = threading.Thread(
                        target=audio_drain_thread, args=(pa_stream,), daemon=True)
                    _audio_thread.start()
                    log_line(f"[{ts()}] [render]    ── SPEECH START ──  buf={buf_len}")

            # First silence after speech → stop audio playback
            if waiting_to_play_silence and frame_idx == 0:
                waiting_to_play_silence = False
                if audio_playing:
                    audio_should_stop = True
                    log_line(f"[{ts()}] [render]    ── SPEECH END ──  buf={buf_len}")

            # Adaptive buffer management (from pipecat)
            all_silence = buf_len > 0 and all(
                f['index'] == 0 for f in frame_buffer)
            if all_silence and buf_len > MAX_FRAMES_BUFFER:
                skip_count += 1
                if skip_count % 2 == 0:
                    with frame_lock:
                        if frame_buffer:
                            frame_buffer.popleft()
            elif all_silence and buf_len < MIN_FRAMES_BUFFER:
                next_frame_time += FRAME_DURATION  # slow down

            # Render
            if image_bytes:
                img_arr = np.frombuffer(image_bytes, dtype=np.uint8)
                img = cv2.imdecode(img_arr, cv2.IMREAD_COLOR)
                if img is not None:
                    kind = "SPEECH" if frame_idx == 1 else "IDLE"
                    color = (0, 255, 0) if frame_idx == 1 else (200, 200, 200)
                    cv2.putText(img, f"{kind} | buf: {buf_len}",
                                (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.7, color, 2)
                    cv2.imshow("Ojin Flashhead", img)

        elif last_image_bytes:
            # Frame miss — repeat last frame (pipecat does this)
            img_arr = np.frombuffer(last_image_bytes, dtype=np.uint8)
            img = cv2.imdecode(img_arr, cv2.IMREAD_COLOR)
            if img is not None:
                cv2.putText(img, f"REPEAT | buf: {buf_len}",
                            (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 165, 255), 2)
                cv2.imshow("Ojin Flashhead", img)

        if cv2.waitKey(1) & 0xFF == ord("q"):
            running = False
            break

    # Cleanup
    audio_should_stop = True
    if _audio_thread and _audio_thread.is_alive():
        _audio_thread.join(timeout=1.0)
    pa_stream.stop_stream()
    pa_stream.close()
    pa.terminate()
    cv2.destroyAllWindows()


# ─────────────────────────────────────────────────────────────────────────────
# Ojin WebSocket: connect, receive frames, accept audio to send
# ─────────────────────────────────────────────────────────────────────────────

ojin_ws = None
ojin_ready = asyncio.Event()

async def ojin_connect():
    global ojin_ws
    log_line(f"[ojin] Connecting to {OJIN_URL}...")
    headers = {"Authorization": OJIN_API_KEY}
    ojin_ws = await websockets.connect(
        OJIN_URL, additional_headers=headers, ping_interval=30, ping_timeout=10, max_size=2**20,
    )
    msg = json.loads(await ojin_ws.recv())
    assert msg["type"] == "sessionReady"
    log_line(f"[ojin] Session ready: {json.dumps(msg['payload'], indent=2)}")

    # Kick off frame streaming
    silence = b"\x00\x00" * (SAMPLE_RATE // FPS)
    await ojin_ws.send(build_audio_message(silence))
    log_line("[ojin] Sent initial silence frame")
    ojin_ready.set()

async def ojin_receive():
    await ojin_ready.wait()
    async for data in ojin_ws:
        if not running:
            break
        if isinstance(data, str):
            try:
                msg = json.loads(data)
                if msg.get("type") == "errorResponse":
                    log_line(f"[ojin] Error: {msg.get('payload', msg)}")
                    break
                elif msg.get("type") in ("endInteraction", "cancelInteraction"):
                    log_line(f"[ojin] {msg['type']}")
                    break
            except json.JSONDecodeError:
                pass
            continue
        frame = parse_response(data)
        kind = "SPEECH" if frame['index'] == 1 else "idle"
        audio_len = len(frame['audio']) if frame['audio'] else 0
        log_line(f"[{ts()}] [ojin:recv] {kind} frame  audio={audio_len}B")
        with frame_lock:
            frame_buffer.append(frame)

async def ojin_send_audio(pcm_16k_bytes):
    await ojin_ready.wait()
    try:
        await ojin_ws.send(build_audio_message(pcm_16k_bytes))
        dur_ms = len(pcm_16k_bytes) / (SAMPLE_RATE * 2) * 1000
        log_line(f"[{ts()}] [ojin:send] {len(pcm_16k_bytes)}B ({dur_ms:.0f}ms audio)")
    except Exception:
        pass


# ─────────────────────────────────────────────────────────────────────────────
# Hume EVI: raw WebSocket — mic capture → Hume → audio_output → Ojin
# ─────────────────────────────────────────────────────────────────────────────

mic_queue = asyncio.Queue()
ojin_send_buf = bytearray()
ojin_first_sent = False  # True after first >=1s chunk sent to Ojin

def build_hume_url():
    params = f"api_key={HUME_API_KEY}"
    if HUME_CONFIG_ID:
        params += f"&config_id={HUME_CONFIG_ID}"
    return f"{HUME_EVI_URL}?{params}"

async def hume_session():
    global ojin_first_sent
    url = build_hume_url()
    log_line("[hume] Connecting to Hume EVI...")

    async with websockets.connect(url, ping_interval=20, ping_timeout=10) as hume_ws:
        log_line("[hume] Connected.")

        # Configure audio format
        await hume_ws.send(json.dumps({
            "type": "session_settings",
            "audio": {
                "encoding": "linear16",
                "channels": 1,
                "sample_rate": HUME_SAMPLE_RATE,
            },
        }))
        log_line(f"[hume] Audio configured: {HUME_SAMPLE_RATE}Hz, 1ch, linear16")

        await asyncio.gather(
            hume_mic_capture(),
            hume_mic_send(hume_ws),
            hume_receive(hume_ws),
        )

async def hume_mic_capture():
    """Capture mic via sounddevice, push PCM to queue."""
    loop = asyncio.get_event_loop()

    def _cb(indata, frames, time_info, status):
        if status:
            log_line(f"[hume] Mic: {status}")
        loop.call_soon_threadsafe(mic_queue.put_nowait, indata.tobytes())

    stream = sd.InputStream(samplerate=HUME_SAMPLE_RATE, channels=1, dtype="int16",
                            blocksize=MIC_CHUNK, callback=_cb)
    with stream:
        log_line("[hume] Mic started (48kHz, mono)")
        while running:
            await asyncio.sleep(0.1)
    log_line("[hume] Mic stopped")

async def hume_mic_send(ws):
    """Drain mic queue → Hume as audio_input."""
    while running:
        try:
            pcm = await asyncio.wait_for(mic_queue.get(), timeout=0.5)
        except asyncio.TimeoutError:
            continue
        b64 = base64.b64encode(pcm).decode("utf-8")
        try:
            await ws.send(json.dumps({"type": "audio_input", "data": b64}))
            log_line(f"[{ts()}] [hume:mic]  sent {len(pcm)}B to Hume")
        except Exception:
            break

async def hume_receive(ws):
    """Receive Hume messages, forward TTS audio to Ojin."""
    global ojin_first_sent
    async for raw in ws:
        if not running:
            break
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError:
            continue

        t = msg.get("type", "")

        if t == "chat_metadata":
            log_line(f"[hume] Chat — ID: {msg.get('chat_id', '?')}")

        elif t == "user_message":
            content = msg.get("message", {}).get("content", "")
            if not msg.get("interim") and content:
                log_line(f"[hume] You: {content}")

        elif t == "assistant_message":
            content = msg.get("message", {}).get("content", "")
            if content:
                log_line(f"[hume] Assistant: {content}")

        elif t == "audio_output":
            b64 = msg.get("data", "")
            if b64:
                pcm_48k = base64.b64decode(b64)
                pcm_16k = resample_48k_to_16k(pcm_48k)
                dur_ms = len(pcm_16k) / (SAMPLE_RATE * 2) * 1000

                # Buffer for paced playback (audio drain starts when first speech frame arrives)
                with speech_buffer_lock:
                    speech_buffer.extend(pcm_16k)
                    sb_len = len(speech_buffer)
                log_line(f"[{ts()}] [hume:recv] audio_output {len(pcm_16k)}B ({dur_ms:.0f}ms) sb={sb_len}B")

                # Also send to Ojin for lip-sync
                if not ojin_first_sent:
                    ojin_send_buf.extend(pcm_16k)
                    if len(ojin_send_buf) >= FIRST_CHUNK_BYTES:
                        chunk = bytes(ojin_send_buf)
                        ojin_send_buf.clear()
                        await ojin_send_audio(chunk)
                        ojin_first_sent = True
                        log_line(f"[{ts()}] [ojin:send] first chunk {len(chunk)}B")
                else:
                    await ojin_send_audio(pcm_16k)

        elif t == "assistant_end":
            log_line(f"[{ts()}] [hume] Assistant finished speaking")
            # Flush any remaining buffered audio (e.g. short response < 1s)
            if ojin_send_buf:
                await ojin_send_audio(bytes(ojin_send_buf))
                ojin_send_buf.clear()
            ojin_first_sent = False

        elif t == "user_interruption":
            log_line("[hume] User interrupted")
            ojin_send_buf.clear()
            ojin_first_sent = False
            with speech_buffer_lock:
                speech_buffer.clear()
            audio_should_stop = True

        elif t == "error":
            log_line(f"[hume] Error ({msg.get('code','?')}): {msg.get('message', msg)}")


# ─────────────────────────────────────────────────────────────────────────────
# Main
# ─────────────────────────────────────────────────────────────────────────────

async def async_main():
    if not OJIN_API_KEY:
        log_line("ERROR: Set OJIN_API_KEY in .env"); return
    if not OJIN_CONFIG_ID:
        log_line("ERROR: Set OJIN_CONFIG_ID in .env"); return
    if not HUME_API_KEY or HUME_API_KEY == "your_hume_api_key_here":
        log_line("ERROR: Set HUME_API_KEY in .env"); return

    await ojin_connect()
    await asyncio.gather(
        ojin_receive(),
        hume_session(),
    )

def main():
    global running

    def run_async():
        asyncio.run(async_main())

    t = threading.Thread(target=run_async, daemon=True)
    t.start()

    try:
        render_loop()
    except KeyboardInterrupt:
        log_line("\nStopping...")
    finally:
        running = False

if __name__ == "__main__":
    main()
