# 🎥 Yi Pro Zoom Screen Recorder

A Windows desktop screen recorder that captures a **zoomed-in "virtual camera" view** which smoothly pans to follow your mouse cursor — producing polished auto-zoom footage ideal for tutorials, product demos, and vertical/Shorts videos. Built with Python and Tkinter.

## ✨ Features

- **Smart Zoom on Click** — records at normal full-screen view by default, automatically zooms into the mouse position starting ~2s before a click, holds on the target, and smoothly zooms back out.
- **Multiple Zoom Modes** — Smart Zoom on Click (2s Before), Always Zoom (Follow Cursor), or Full Screen (No Zoom).
- **Zoom Speed Control** — Normal (Smooth 2s lead / 1.5s hold), Slow (Gentle & Relaxed 3s lead), Fast (Snappy 1.2s lead), or Instant (Jump).
- **Video Playback Speed Control** — 1.0x (Normal Real-Time default), 0.75x (Relaxed), 0.5x (Slow Motion), 1.25x (Fast), 1.5x (1.5x Speed), 2.0x (Double Speed).
- **Click Ripple Animation** — optional visual expanding ring animation to highlight clicks.
- **Adjustable smoothing** — Instant / Fast / Medium (Smooth) / Ultra Smooth pan modes (linear-interpolation camera motion).
- **Zoom control** — 1.2x to 3.5x peak zoom level.
- **Format presets** — 16:9 landscape (1080p / 720p) and 9:16 vertical (1080×1920 / 720×1280) for Shorts and Reels.
- **Framerate selection** — 24, 30, or 60 FPS.
- **Synthetic cursor styles** — Classic Arrow (White), Dark Mode Arrow (Black), Yellow Highlight (Tutorial), Red Laser Dot (Presentation), or Hidden.
- **Auto-save** — output defaults to `~/Videos/Yi Pro Screen Recorder/` with timestamped filenames, and the save folder opens automatically when recording finishes.

## 📦 Requirements

- Windows
- Python 3.x

Install the dependencies (`tkinter` ships with Python):

```powershell
pip install opencv-python mss numpy pyautogui
```

## 🚀 Usage

```powershell
python main.py
```

1. Choose an output path (or use the timestamped default).
2. Pick your format, zoom level, pan smoothness, framerate, and cursor style.
3. Click **▶ Start Recording** — a 3-second countdown begins, then capture starts.
4. Click **⏹ Stop Recording** when done. The video is finalized and the output folder opens automatically.

## ⚙️ How it works

`mss` grabs a crop of the screen sized to `output_resolution ÷ zoom`, centered on a camera point that is linearly interpolated toward the live cursor position each frame. The crop is upscaled to the full output resolution with Lanczos interpolation, a synthetic cursor is drawn on top (the OS cursor is not captured by `mss`), and frames are written to an MP4 via OpenCV's `VideoWriter`.

## 📄 License

MIT
