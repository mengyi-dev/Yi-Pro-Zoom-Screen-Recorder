# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A single-file Windows desktop screen recorder (`main.py`) built with Tkinter. It records a "virtual camera" view: instead of capturing the whole screen, it captures a zoomed-in crop that pans to follow the mouse cursor, producing a smooth auto-zoom effect suited to tutorials and vertical/shorts video. Output is an `.mp4` written with OpenCV.

## Commands

No build system, test suite, or dependency manifest exists. Dependencies are imported directly and must be installed manually:

```powershell
pip install opencv-python mss numpy pyautogui   # tkinter ships with Python
python main.py                                   # run the app
```

## Architecture

Everything lives in `ProductionScreenRecorderApp`. Two things matter when changing it:

**Threading model.** The Tkinter UI runs on the main thread; recording runs on a daemon thread (`record_workflow`) started in `start_recording`. The two communicate through the `self.is_recording` flag — setting it `False` (via `stop_recording` or `on_closing`) is what ends the capture loop. The worker thread must never touch Tk widgets directly; all UI updates from the worker go through `self.root.after(0, ...)`. Preserve this split when adding features, or the app will crash or corrupt the video file.

**The capture loop & 2s lookahead buffer.** In `record_workflow`:
1. `MouseTracker` polls global mouse clicks asynchronously via `GetAsyncKeyState` (VK_LBUTTON, VK_RBUTTON).
2. Each tick grabs the screen with `mss`, polls live cursor coordinates via `pyautogui.position()`, and enqueues the frame into `frame_buffer`.
3. In "Smart Zoom" mode, a 2-second buffer window (e.g. 60 frames @ 30 FPS) provides lookahead into upcoming clicks.
4. When popping frames from the buffer:
   - Evaluates whether a click is upcoming in the next 2.0 seconds (`t_pre`), currently holding (`t_hold`), or zooming out (`t_out`).
   - Dynamically calculates zoom factor (1.0x normal up to configured target zoom) and pans camera center toward the click target using smoothstep easing.
   - Crops an aspect-ratio-locked region around camera center, clamped to screen bounds.
   - Upscales to output resolution with `cv2.INTER_LANCZOS4`.
   - Draws synthetic cursor and optional click ripple animation, then writes to `cv2.VideoWriter`.
5. On stop, the remaining buffered frames are drained and written to disk before closing the writer.

**Synthetic cursor.** `mss` does not capture the OS cursor, so it is drawn manually onto each frame. This requires a two-step coordinate transform: global screen coords → position within the crop (`- left`, `- top`) → scaled into output pixels (`* out_w/crop_w`). Any change to zoom, resolution, or crop math must keep this transform in sync or the drawn cursor will drift from the real one. Cursor styles are selected by string matching on the dropdown value (`"Arrow"`, `"White"`, `"Yellow"`, `"Laser"`, `"Hidden"`).

## Conventions

- UI options are plumbed through as human-readable strings (resolution presets, smoothness, cursor style) and parsed by substring matching inside `record_workflow` (e.g. `"Landscape" in preset`). Adding an option means updating both the `values=[...]` list in `build_ui` and the matching logic in the worker.
- Output defaults to `~/Videos/Yi Pro Screen Recorder/Recording_<timestamp>.mp4`; the filename auto-advances with a new timestamp after each recording to avoid overwrites.
- `pyautogui.PAUSE = 0` and `FAILSAFE = False` are set at import time because the loop polls cursor coordinates at high frequency; the default PyAutoGUI pause would throttle it. Do not remove these.
