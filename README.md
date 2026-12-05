# Yi Pro Zoom Screen Recorder

<p align="left">
  <img src="https://img.shields.io/badge/Python-3.9%2B-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python" />
  <img src="https://img.shields.io/badge/Platform-Windows-0078D6?style=flat-square&logo=windows&logoColor=white" alt="Windows" />
  <img src="https://img.shields.io/badge/OpenCV-MP4%20Pipeline-5C3EE8?style=flat-square&logo=opencv&logoColor=white" alt="OpenCV" />
  <img src="https://img.shields.io/badge/License-MIT-10B981?style=flat-square" alt="MIT License" />
</p>

A Windows desktop screen recorder built with Python, Tkinter, `mss`, and OpenCV that captures a **smooth auto-zooming virtual camera** around your mouse clicks — producing polished product demos, walkthroughs, and vertical (`9:16`) or landscape (`16:9`) MP4 videos without manual keyframing.

## Live Preview

<p align="center">
  <img src="./assets/preview.gif" alt="Yi Pro Zoom Screen Recorder Smart Zoom and click ripple preview" width="840" />
</p>

---

## Features

| Capability | Options / Behavior |
| :--- | :--- |
| **Smart Zoom on Click** | Lookahead frame buffer begins zooming smoothly *before* each click, holds on target, and eases back out with cubic smoothstep curves |
| **Zoom Modes** | `Smart Zoom on Click`, `Always Zoom (Follow Cursor)`, `Full Screen (No Zoom)` |
| **Zoom Level & Speed** | `1.2x` to `3.5x` peak zoom; `Normal`, `Slow`, `Fast`, and `Instant` lead-in/hold/out profiles |
| **Pan Smoothness** | `Ultra Smooth (Cinematic)`, `Medium (Smooth)`, `Fast`, or `Instant (Snap)` linear camera interpolation |
| **Output Formats** | `16:9` (1080p / 720p) and `9:16` (`1080×1920` / `720×1280`) at `24`, `30`, or `60` FPS |
| **Playback Speed** | `0.5x`, `0.75x`, `1.0x`, `1.25x`, `1.5x`, `2.0x` output pacing |
| **Synthetic Cursor & Ripples** | White Arrow, Black Arrow, Yellow Highlight, Red Laser Dot, or Hidden, plus optional expanding click-ripple rings |
| **Safe Auto-Save** | Timestamped files in `~/Videos/Yi Pro Screen Recorder/`, thread-safe Tk status updates, and automatic buffer drain on stop |

---

## Quick Start

### 1. Prerequisites
- Windows 10 / 11
- Python 3.9+ (`tkinter` is included with standard Windows Python installations)

### 2. Install Dependencies
```powershell
pip install -r requirements.txt
```

### 3. Run the App
```powershell
python main.py
```

1. Choose an output file path or keep the timestamped default.
2. Select format/resolution, zoom mode, zoom level, smoothness, FPS, and cursor style.
3. Click **▶ Start Recording** (3-second countdown starts automatically).
4. Click **⏹ Stop Recording** when finished — buffered frames flush cleanly to MP4 and the output folder opens.

---

## Architecture Overview

1. **Main Thread (Tkinter UI):** Snapshots all configuration options on **Start Recording** and receives worker status updates safely via `root.after(0, ...)`.
2. **Global Click Tracker (`MouseTracker`):** Polls `GetAsyncKeyState` (`VK_LBUTTON` / `VK_RBUTTON`) on a background daemon thread with lock-protected timestamps.
3. **Lookahead Capture Pipeline (`record_workflow`):** Captures frames inside a `with mss.mss()` context, buffers frames for the configured pre-click lead window, computes smoothstep zoom + aspect-locked crop bounds, upscales to the target resolution, renders the synthetic cursor and click ripples, and writes MP4 frames via `cv2.VideoWriter`.

---

## Running Tests

Unit and OpenCV MP4 pipeline smoke tests are included in `tests/test_recorder.py`:

```powershell
python -m unittest discover -s tests -v
```

---

## License

MIT — see [LICENSE](./LICENSE).
