# Hume STS + Ojin Flashhead

A real-time conversational avatar demo that combines **Hume AI's EVI** (Empathic Voice Interface) for speech-to-speech conversation with **Ojin Flashhead** for real-time lip-synced video generation.

## Architecture

```
┌──────────┐    48kHz PCM     ┌──────────┐    Text/Audio     ┌──────────┐
│          │ ──────────────► │          │ ◄──────────────►  │  Hume    │
│   Mic    │                  │  Client  │                   │  EVI     │
│          │                  │          │                   │  (STS)   │
└──────────┘                  └────┬─────┘                   └──────────┘
                                   │
                              16kHz PCM (resampled)
                                   │
                              ┌────▼─────┐
                              │  Ojin    │
                              │ Flashhead│ ──► JPEG frames + PCM audio
                              │  (WS)   │
                              └────┬─────┘
                                   │
                         ┌─────────▼──────────┐
                         │   OpenCV Window     │
                         │   + PyAudio Output  │
                         └─────────────────────┘
```

### Data Flow

1. **Mic → Hume**: Microphone audio (48kHz) is captured and streamed to Hume EVI via WebSocket.
2. **Hume → Client**: Hume returns conversation responses as audio chunks (48kHz PCM).
3. **Client → Ojin**: TTS audio is resampled to 16kHz and forwarded to Ojin Flashhead for lip-sync.
4. **Ojin → Client**: Ojin returns JPEG video frames at 25fps with synchronized audio.
5. **Client → Display**: Frames are rendered via OpenCV; audio is played via PyAudio with precise 40ms timing.

## Prerequisites

- **Python 3.10+**
- A working microphone
- API keys for both **Ojin** and **Hume AI**

## Setup

1. **Navigate to the sample directory:**

   ```bash
   cd samples/hume-sts-flashhead
   ```

2. **Create a virtual environment (recommended):**

   ```bash
   python -m venv venv
   source venv/bin/activate   # Linux/macOS
   venv\Scripts\activate      # Windows
   ```

3. **Install dependencies:**

   ```bash
   pip install -r requirements.txt
   ```

4. **Configure environment variables:**

   ```bash
   cp .env.example .env
   ```

   Edit `.env` and fill in your API keys:

   | Variable        | Description                              |
   | --------------- | ---------------------------------------- |
   | `OJIN_API_KEY`  | Your Ojin API key                        |
   | `OJIN_CONFIG_ID`| Configuration ID for your Flashhead model|
   | `HUME_API_KEY`  | Your Hume AI API key                     |
   | `HUME_CONFIG_ID`| (Optional) Hume EVI config ID           |

## Usage

```bash
python chat_bot.py
```

An OpenCV window titled **"Ojin Flashhead"** will open displaying the avatar. Speak into your microphone to start a conversation.

### Controls

- Press **`q`** to quit.

### On-Screen Indicators

| Label    | Meaning                                  |
| -------- | ---------------------------------------- |
| `SPEECH` | Avatar is actively speaking (lip-synced) |
| `IDLE`   | Avatar is idle / listening               |
| `REPEAT` | Frame was repeated (buffer underrun)     |
| `buf: N` | Current frame buffer depth               |

## Troubleshooting

- **No audio output?** Ensure PyAudio can access your default output device. On Linux, you may need `portaudio19-dev`.
- **High latency?** The initial buffer requires ~10 frames before playback starts. This is expected.
- **WebSocket errors?** Verify your API keys and network connectivity.
