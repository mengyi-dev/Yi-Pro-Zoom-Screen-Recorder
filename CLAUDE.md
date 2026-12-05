# CLAUDE.md

This file provides guidance to coding agents working in this repository.

## What this is

A Windows desktop screen recorder (`main.py`) built with Tkinter, `mss`, and OpenCV. It records a zoomed-in "virtual camera" crop that smoothly follows clicks or cursor motion and outputs an `.mp4` file.

## Commands

```powershell
pip install -r requirements.txt
python main.py
python -m unittest discover -s tests -v
```

## Architecture

Core pure helpers (`parse_resolution_preset`, `resolve_zoom_timings`, `resolve_video_speed`, `resolve_lerp_weight`, `compute_writer_fps`, `smoothstep`, `compute_smart_zoom`, `get_crop_dimensions`, `clamp_crop_origin`, `screen_to_output_coords`, `draw_cursor_and_ripples`) live at module level in `main.py` so they can be unit-tested without launching a GUI.

**Threading model.** The Tkinter UI runs on the main thread; recording runs on a daemon thread (`record_workflow(config)`). All Tk variables are snapshotted into a plain `config` dict inside `start_recording()` on the main thread, and all UI status updates from the worker thread go through `_set_status_safe()` (`self.root.after(0, ...)`). Never read or mutate Tk variables directly from the worker thread.

**Capture & lookahead buffer.** `record_workflow` opens `mss.mss()` via a `with` context manager, validates `cv2.VideoWriter.isOpened()`, buffers frames for the pre-click window (`fps * t_pre`), applies `compute_smart_zoom` and `clamp_crop_origin`, draws synthetic cursors/ripples via `draw_cursor_and_ripples`, and flushes remaining buffered frames cleanly on stop.

## Conventions

- Keep `pyautogui.PAUSE = 0` and `pyautogui.FAILSAFE = False` at module load so high-frequency coordinate polling is not throttled.
- Keep UI dropdown labels aligned with `ZOOM_TIMINGS`, `SPEED_MULTIPLIERS`, `LERP_WEIGHTS`, and `parse_resolution_preset`.
- Run `python -m unittest discover -s tests -v` after any change to zoom math, crop bounds, or rendering helpers.
