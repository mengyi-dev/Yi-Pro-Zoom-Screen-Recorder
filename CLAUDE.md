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

**The capture loop (the core of the app).** Each iteration in `record_workflow`:
1. Reads the live cursor position via `pyautogui.position()`.
2. Lerps a smoothed camera center (`cam_x`, `cam_y`) toward the cursor. The `alpha` weight comes from the "Pan Smoothness" dropdown (`lerp_weights`) — lower alpha = smoother/laggier pan.
3. Crops a `crop_w`×`crop_h` region (derived from output resolution ÷ zoom) around that center, clamped to screen bounds, grabbed with `mss`.
4. Upscales the crop to the full output resolution with `cv2.INTER_LANCZOS4`.
5. Draws a synthetic cursor, then writes the frame with `cv2.VideoWriter` (`mp4v` codec).
6. Sleeps to hold the target FPS.

**Synthetic cursor.** `mss` does not capture the OS cursor, so it is drawn manually onto each frame. This requires a two-step coordinate transform: global screen coords → position within the crop (`- left`, `- top`) → scaled into output pixels (`* out_w/crop_w`). Any change to zoom, resolution, or crop math must keep this transform in sync or the drawn cursor will drift from the real one. Cursor styles are selected by string matching on the dropdown value (`"Arrow"`, `"White"`, `"Yellow"`, `"Laser"`, `"Hidden"`).

## Conventions

- UI options are plumbed through as human-readable strings (resolution presets, smoothness, cursor style) and parsed by substring matching inside `record_workflow` (e.g. `"Landscape" in preset`). Adding an option means updating both the `values=[...]` list in `build_ui` and the matching logic in the worker.
- Output defaults to `~/Videos/Yi Pro Screen Recorder/Recording_<timestamp>.mp4`; the filename auto-advances with a new timestamp after each recording to avoid overwrites.
- `pyautogui.PAUSE = 0` and `FAILSAFE = False` are set at import time because the loop polls cursor coordinates at high frequency; the default PyAutoGUI pause would throttle it. Do not remove these.
