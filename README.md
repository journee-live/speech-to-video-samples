# Ojin Speech-to-Video API — Sample Implementations

<p align="center">
  <strong>Reference implementations demonstrating how to integrate with Ojin's real-time Speech-to-Video APIs.</strong>
</p>

---

## Overview

This repository contains sample projects that showcase different ways to use [Ojin's](https://ojin.ai) Speech-to-Video APIs. Each sample is a self-contained, runnable application that pairs a speech/conversation provider with Ojin's real-time avatar rendering engine.

Ojin's **Flashhead** API accepts audio input over WebSocket and returns lip-synced video frames at 25fps — enabling real-time conversational avatars powered by any speech source.

## Samples

| Sample | Speech Provider | Ojin API | Description |
| ------ | --------------- | -------- | ----------- |
| [hume-sts-flashhead](./samples/hume-sts-flashhead/) | [Hume AI EVI](https://www.hume.ai/) | Flashhead | Real-time conversational avatar using Hume's empathic voice interface for speech-to-speech dialogue, with Ojin Flashhead rendering lip-synced video. |

> More samples coming soon — contributions welcome!

## Repository Structure

```
speech-to-video-samples/
├── README.md                 # This file
├── CONTRIBUTING.md            # Guidelines for adding new samples
└── samples/
    └── hume-sts-flashhead/    # Hume STS + Ojin Flashhead sample
        ├── README.md          # Sample-specific documentation
        ├── .env.example       # Environment variable template
        ├── requirements.txt   # Python dependencies
        └── chat_bot.py        # Main application
```

## Quick Start

1. **Clone the repository:**

   ```bash
   git clone https://github.com/journee-live/speech-to-video-samples.git
   cd speech-to-video-samples
   ```

2. **Choose a sample** from the table above and navigate to its directory.

3. **Follow the sample's README** for setup and usage instructions.

## Prerequisites

All samples require:

- **Ojin API Key** — Obtain from [Ojin](https://ojin.ai)
- **Python 3.10+** (for Python-based samples)
- A working **microphone** and **audio output device**

Additional provider-specific keys are documented in each sample's README.

## How It Works

Ojin's Flashhead API uses a binary WebSocket protocol:

1. **Connect** to `wss://models.ojin.ai/realtime` with your API key and config ID.
2. **Send audio** as PCM int16 mono at 16kHz — the API accepts speech or silence.
3. **Receive frames** — each response contains a JPEG image and optional audio, delivered at 25fps.
4. **Render** — display the frames and play audio in your application.

The samples in this repository handle all of this for you and demonstrate best practices for buffering, timing, and synchronization.

## Contributing

We welcome contributions of new samples! See [CONTRIBUTING.md](./CONTRIBUTING.md) for guidelines on adding a new integration.

## License

This project is licensed under the MIT License. See [LICENSE](./LICENSE) for details.
