import datetime
import os
import threading
import time
from collections import deque
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import cv2
import mss
import numpy as np
import pyautogui

# Disable PyAutoGUI pause/failsafe lag for high-frequency coordinate polling
pyautogui.PAUSE = 0
pyautogui.FAILSAFE = False

# Mouse click listener fallback (win32api / ctypes)
try:
    import win32api  # type: ignore

    def is_mouse_button_down(btn_code):
        return bool(win32api.GetAsyncKeyState(btn_code) & 0x8000)

except ImportError:
    import ctypes

    user32 = getattr(getattr(ctypes, "windll", None), "user32", None)

    def is_mouse_button_down(btn_code):
        if user32 is None:
            return False
        return bool(user32.GetAsyncKeyState(btn_code) & 0x8000)


ZOOM_TIMINGS = {
    "Slow (Gentle & Relaxed)": (3.0, 2.0, 2.0),
    "Normal (Smooth)": (2.0, 1.5, 1.5),
    "Fast (Snappy)": (1.2, 0.8, 0.8),
    "Instant (Jump)": (0.4, 0.6, 0.4),
}

SPEED_MULTIPLIERS = {
    "0.5x (Slow Motion)": 0.5,
    "0.75x (Relaxed)": 0.75,
    "1.0x (Normal Real-Time)": 1.0,
    "1.25x (Fast)": 1.25,
    "1.5x (1.5x Speed)": 1.5,
    "2.0x (Double Speed)": 2.0,
}

LERP_WEIGHTS = {
    "Instant (Snap)": 1.0,
    "Fast": 0.30,
    "Medium (Smooth)": 0.15,
    "Ultra Smooth (Cinematic)": 0.08,
}


def parse_resolution_preset(preset):
    """Map a UI resolution preset string to an (out_w, out_h) pixel tuple."""
    is_1080 = "1080p" in preset or "1080x1920" in preset
    is_landscape = "Landscape" in preset
    if is_1080:
        return (1920, 1080) if is_landscape else (1080, 1920)
    return (1280, 720) if is_landscape else (720, 1280)


def resolve_zoom_timings(zoom_speed_mode):
    """Return (t_pre, t_hold, t_out) seconds for a zoom speed label."""
    return ZOOM_TIMINGS.get(zoom_speed_mode, (2.0, 1.5, 1.5))


def resolve_video_speed(video_speed_mode):
    """Return playback speed multiplier for a video speed label."""
    return SPEED_MULTIPLIERS.get(video_speed_mode, 1.0)


def resolve_lerp_weight(smooth_mode):
    """Return camera pan interpolation alpha in (0, 1]."""
    return LERP_WEIGHTS.get(smooth_mode, 0.15)


def compute_writer_fps(fps, speed_mult):
    """Clamp effective output writer FPS to a valid MP4 range [10, 120]."""
    return max(10, min(120, int(round(fps * speed_mult))))


class MouseTracker:
    """Thread-safe background poller for global mouse click events."""

    def __init__(self):
        self.clicks = []  # List of (timestamp, x, y)
        self.running = False
        self.lock = threading.Lock()
        self.thread = None

    def start(self):
        with self.lock:
            self.clicks.clear()
        self.running = True
        self.thread = threading.Thread(target=self._poll_loop, daemon=True)
        self.thread.start()

    def stop(self):
        self.running = False
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=0.5)

    def _poll_loop(self):
        last_l = False
        last_r = False
        while self.running:
            try:
                l_down = is_mouse_button_down(0x01)  # VK_LBUTTON
                r_down = is_mouse_button_down(0x02)  # VK_RBUTTON
                now = time.time()
                if (l_down and not last_l) or (r_down and not last_r):
                    pos = pyautogui.position()
                    with self.lock:
                        self.clicks.append((now, pos[0], pos[1]))
                last_l = l_down
                last_r = r_down
            except Exception:
                pass
            time.sleep(0.005)

    def get_clicks(self):
        with self.lock:
            return list(self.clicks)


def smoothstep(p):
    """Cubic smoothstep easing curve for natural ease-in ease-out transitions."""
    p = max(0.0, min(1.0, float(p)))
    return p * p * (3.0 - 2.0 * p)


def compute_smart_zoom(
    t,
    clicks,
    target_zoom=2.0,
    t_pre=2.0,
    t_hold=1.5,
    t_out=1.5,
    default_target=(960, 540),
):
    """
    Compute zoom factor, transition weight [0..1], camera target, and active click time
    for a given frame timestamp t.
    """
    safe_target_zoom = max(1.0, float(target_zoom))
    safe_pre = max(0.0, float(t_pre))
    safe_hold = max(0.0, float(t_hold))
    safe_out = max(0.0, float(t_out))

    best_weight = 0.0
    best_target = default_target
    active_click = None

    for t_k, cx, cy in clicks:
        if safe_pre > 0.0 and (t_k - safe_pre <= t < t_k):
            p = (t - (t_k - safe_pre)) / safe_pre
            w = smoothstep(p)
            tgt = (cx, cy)
        elif t_k <= t <= t_k + safe_hold:
            w = 1.0
            tgt = (cx, cy)
            active_click = t_k
        elif safe_out > 0.0 and (t_k + safe_hold < t <= t_k + safe_hold + safe_out):
            p = (t - (t_k + safe_hold)) / safe_out
            w = 1.0 - smoothstep(p)
            tgt = (cx, cy)
        else:
            w = 0.0
            tgt = default_target

        if w > best_weight:
            best_weight = w
            best_target = tgt
            if t_k <= t <= t_k + safe_hold:
                active_click = t_k

    zoom = 1.0 + (safe_target_zoom - 1.0) * best_weight
    return zoom, best_weight, best_target, active_click


def get_crop_dimensions(screen_w, screen_h, out_w, out_h, current_zoom):
    """
    Calculate crop width and height strictly preserving the out_w : out_h aspect ratio.
    """
    if screen_w <= 0 or screen_h <= 0 or out_w <= 0 or out_h <= 0:
        raise ValueError("Screen and output dimensions must be positive integers.")

    safe_zoom = max(1.0, float(current_zoom))
    screen_aspect = screen_w / screen_h
    out_aspect = out_w / out_h

    if screen_aspect > out_aspect:
        max_crop_h = screen_h
        max_crop_w = int(screen_h * out_aspect)
    else:
        max_crop_w = screen_w
        max_crop_h = int(screen_w / out_aspect)

    crop_w = max(32, min(screen_w, int(max_crop_w / safe_zoom)))
    crop_h = max(32, min(screen_h, int(max_crop_h / safe_zoom)))
    return crop_w, crop_h


def clamp_crop_origin(cam_x, cam_y, crop_w, crop_h, screen_w, screen_h):
    """Compute top-left crop origin centered on (cam_x, cam_y), clamped to screen bounds."""
    left = int(cam_x - (crop_w // 2))
    top = int(cam_y - (crop_h // 2))
    left = max(0, min(left, screen_w - crop_w))
    top = max(0, min(top, screen_h - crop_h))
    return left, top


def screen_to_output_coords(x, y, left, top, crop_w, crop_h, out_w, out_h):
    """Transform global screen coordinates into output video pixel coordinates."""
    rel_x = x - left
    rel_y = y - top
    scale_x = out_w / crop_w
    scale_y = out_h / crop_h
    return int(rel_x * scale_x), int(rel_y * scale_y)


def draw_cursor_and_ripples(
    frame_bgr,
    f_time,
    f_mx,
    f_my,
    left,
    top,
    crop_w,
    crop_h,
    out_w,
    out_h,
    cursor_style,
    show_ripple,
    clicks_list,
):
    """Render synthetic cursor and optional expanding click ripple onto frame_bgr in-place."""
    if "Hidden" in cursor_style:
        return frame_bgr

    cursor_x, cursor_y = screen_to_output_coords(
        f_mx, f_my, left, top, crop_w, crop_h, out_w, out_h
    )

    if show_ripple:
        for t_k, cx, cy in clicks_list:
            dt_click = f_time - t_k
            if 0.0 <= dt_click <= 0.35:
                prog = dt_click / 0.35
                radius = int(8 + 22 * prog)
                rcx, rcy = screen_to_output_coords(
                    cx, cy, left, top, crop_w, crop_h, out_w, out_h
                )
                if 0 <= rcx < out_w and 0 <= rcy < out_h:
                    cv2.circle(
                        frame_bgr,
                        (rcx, rcy),
                        radius,
                        (0, 215, 255),
                        2,
                        lineType=cv2.LINE_AA,
                    )
                    if prog < 0.25:
                        cv2.circle(
                            frame_bgr,
                            (rcx, rcy),
                            5,
                            (0, 255, 255),
                            -1,
                            lineType=cv2.LINE_AA,
                        )

    if 0 <= cursor_x < out_w and 0 <= cursor_y < out_h:
        if "Arrow" in cursor_style:
            cursor_scale = 1.3
            arrow_points = np.array(
                [
                    [0, 0],
                    [0, 22],
                    [6, 17],
                    [10, 27],
                    [14, 25],
                    [10, 15],
                    [18, 15],
                ],
                dtype=np.float32,
            )
            arrow_points = (arrow_points * cursor_scale) + np.array(
                [cursor_x, cursor_y]
            )
            arrow_points = arrow_points.astype(np.int32)
            pts = arrow_points.reshape((-1, 1, 2))

            shadow_pts = arrow_points + np.array([3, 4])
            cv2.fillPoly(
                frame_bgr,
                [shadow_pts.reshape((-1, 1, 2))],
                (40, 40, 40),
                lineType=cv2.LINE_AA,
            )

            if "White" in cursor_style:
                cv2.fillPoly(frame_bgr, [pts], (255, 255, 255), lineType=cv2.LINE_AA)
                cv2.polylines(
                    frame_bgr,
                    [pts],
                    isClosed=True,
                    color=(0, 0, 0),
                    thickness=2,
                    lineType=cv2.LINE_AA,
                )
            elif "Black" in cursor_style:
                cv2.fillPoly(frame_bgr, [pts], (40, 40, 40), lineType=cv2.LINE_AA)
                cv2.polylines(
                    frame_bgr,
                    [pts],
                    isClosed=True,
                    color=(255, 255, 255),
                    thickness=2,
                    lineType=cv2.LINE_AA,
                )

        elif "Yellow" in cursor_style:
            cv2.circle(
                frame_bgr, (cursor_x, cursor_y), 18, (0, 215, 255), -1, lineType=cv2.LINE_AA
            )
            cv2.circle(
                frame_bgr, (cursor_x, cursor_y), 10, (30, 30, 30), 2, lineType=cv2.LINE_AA
            )
            cv2.circle(
                frame_bgr, (cursor_x, cursor_y), 4, (255, 255, 255), -1, lineType=cv2.LINE_AA
            )

        elif "Laser" in cursor_style:
            cv2.circle(
                frame_bgr, (cursor_x, cursor_y), 14, (0, 0, 200), -1, lineType=cv2.LINE_AA
            )
            cv2.circle(
                frame_bgr, (cursor_x, cursor_y), 7, (50, 50, 255), -1, lineType=cv2.LINE_AA
            )
            cv2.circle(
                frame_bgr, (cursor_x, cursor_y), 2, (255, 255, 255), -1, lineType=cv2.LINE_AA
            )

    return frame_bgr


class ProductionScreenRecorderApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Yi Pro Zoom Screen Recorder")
        self.root.geometry("520x710")
        self.root.resizable(False, False)

        # Application state flags
        self.is_recording = False
        self.record_thread = None
        self.start_timestamp = 0

        # Apply a clean theme
        self.style = ttk.Style()
        self.style.theme_use("clam")

        self.build_ui()

        # Handle app closure safely to avoid video file corruption
        self.root.protocol("WM_DELETE_WINDOW", self.on_closing)

    def _set_status_safe(self, text):
        """Schedule a status label update safely on the Tk main thread."""
        try:
            self.root.after(0, self.status_var.set, text)
        except tk.TclError:
            pass

    def build_ui(self):
        main_frame = ttk.Frame(self.root, padding="18")
        main_frame.pack(fill=tk.BOTH, expand=True)

        # Header Title
        title_label = ttk.Label(
            main_frame, text="🎥 Pro Screen Recorder", font=("Helvetica", 14, "bold")
        )
        title_label.grid(row=0, column=0, columnspan=2, pady=(0, 12), sticky=tk.W)

        # 1. Output File Selection
        ttk.Label(main_frame, text="Output Path:", font=("Helvetica", 9, "bold")).grid(
            row=1, column=0, sticky=tk.W, pady=3
        )
        file_frame = ttk.Frame(main_frame)
        file_frame.grid(row=2, column=0, columnspan=2, sticky=tk.EW, pady=(0, 8))

        video_folder = os.path.join(
            os.path.expanduser("~"), "Videos", "Yi Pro Screen Recorder"
        )
        os.makedirs(video_folder, exist_ok=True)

        timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        default_path = os.path.join(video_folder, f"Recording_{timestamp}.mp4")

        self.file_var = tk.StringVar(value=default_path)
        file_entry = ttk.Entry(file_frame, textvariable=self.file_var)
        file_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 5))

        browse_btn = ttk.Button(file_frame, text="Browse...", command=self.browse_file)
        browse_btn.pack(side=tk.RIGHT)

        # Separator
        ttk.Separator(main_frame, orient="horizontal").grid(
            row=3, column=0, columnspan=2, sticky=tk.EW, pady=6
        )

        # 2. Aspect Ratio & Resolution Settings
        ttk.Label(main_frame, text="Format & Resolution:").grid(
            row=4, column=0, sticky=tk.W, pady=3
        )
        self.preset_var = tk.StringVar(value="16:9 (1080p Landscape)")
        preset_dropdown = ttk.Combobox(
            main_frame,
            textvariable=self.preset_var,
            values=[
                "16:9 (1080p Landscape)",
                "9:16 (1080x1920 Vertical/Shorts)",
                "16:9 (720p Landscape)",
                "9:16 (720x1280 Vertical)",
            ],
            state="readonly",
        )
        preset_dropdown.grid(row=4, column=1, sticky=tk.EW, pady=3)

        # 3. Zoom Mode (Trigger)
        ttk.Label(main_frame, text="Zoom Mode:").grid(
            row=5, column=0, sticky=tk.W, pady=3
        )
        self.zoom_mode_var = tk.StringVar(value="Smart Zoom on Click (2s Before)")
        zoom_mode_dropdown = ttk.Combobox(
            main_frame,
            textvariable=self.zoom_mode_var,
            values=[
                "Smart Zoom on Click (2s Before)",
                "Always Zoom (Follow Cursor)",
                "Full Screen (No Zoom)",
            ],
            state="readonly",
        )
        zoom_mode_dropdown.grid(row=5, column=1, sticky=tk.EW, pady=3)

        # 4. Zoom Factor Controls
        ttk.Label(main_frame, text="Zoom Level:").grid(
            row=6, column=0, sticky=tk.W, pady=3
        )
        zoom_frame = ttk.Frame(main_frame)
        zoom_frame.grid(row=6, column=1, sticky=tk.EW, pady=3)

        self.zoom_var = tk.DoubleVar(value=2.0)
        self.zoom_label = ttk.Label(zoom_frame, text="2.0x", width=5)
        self.zoom_label.pack(side=tk.RIGHT)

        zoom_slider = ttk.Scale(
            zoom_frame,
            from_=1.2,
            to=3.5,
            variable=self.zoom_var,
            command=self.update_zoom_label,
        )
        zoom_slider.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 5))

        # 5. Zoom Speed / Lead-in Duration
        ttk.Label(main_frame, text="Zoom Speed:").grid(
            row=7, column=0, sticky=tk.W, pady=3
        )
        self.zoom_speed_var = tk.StringVar(value="Normal (Smooth)")
        zoom_speed_dropdown = ttk.Combobox(
            main_frame,
            textvariable=self.zoom_speed_var,
            values=list(ZOOM_TIMINGS.keys()),
            state="readonly",
        )
        zoom_speed_dropdown.grid(row=7, column=1, sticky=tk.EW, pady=3)

        # 6. Camera Smoothness (Lerp factor)
        ttk.Label(main_frame, text="Pan Smoothness:").grid(
            row=8, column=0, sticky=tk.W, pady=3
        )
        self.smooth_var = tk.StringVar(value="Medium (Smooth)")
        smooth_dropdown = ttk.Combobox(
            main_frame,
            textvariable=self.smooth_var,
            values=[
                "Medium (Smooth)",
                "Ultra Smooth (Cinematic)",
                "Fast",
                "Instant (Snap)",
            ],
            state="readonly",
        )
        smooth_dropdown.grid(row=8, column=1, sticky=tk.EW, pady=3)

        # 7. Video Speed / Playback Pace
        ttk.Label(main_frame, text="Video Speed:").grid(
            row=9, column=0, sticky=tk.W, pady=3
        )
        self.video_speed_var = tk.StringVar(value="1.0x (Normal Real-Time)")
        video_speed_dropdown = ttk.Combobox(
            main_frame,
            textvariable=self.video_speed_var,
            values=[
                "1.0x (Normal Real-Time)",
                "0.75x (Relaxed)",
                "0.5x (Slow Motion)",
                "1.25x (Fast)",
                "1.5x (1.5x Speed)",
                "2.0x (Double Speed)",
            ],
            state="readonly",
        )
        video_speed_dropdown.grid(row=9, column=1, sticky=tk.EW, pady=3)

        # 8. Framerate Selector
        ttk.Label(main_frame, text="Framerate (FPS):").grid(
            row=10, column=0, sticky=tk.W, pady=3
        )
        self.fps_var = tk.IntVar(value=30)
        fps_dropdown = ttk.Combobox(
            main_frame,
            textvariable=self.fps_var,
            values=[24, 30, 60],
            state="readonly",
        )
        fps_dropdown.grid(row=10, column=1, sticky=tk.EW, pady=3)

        # 9. Cursor Style Selector
        ttk.Label(main_frame, text="Cursor Style:").grid(
            row=11, column=0, sticky=tk.W, pady=3
        )
        self.cursor_style_var = tk.StringVar(value="Classic Arrow (White)")
        cursor_dropdown = ttk.Combobox(
            main_frame,
            textvariable=self.cursor_style_var,
            values=[
                "Classic Arrow (White)",
                "Dark Mode Arrow (Black)",
                "Yellow Highlight (Tutorial)",
                "Red Laser Dot (Presentation)",
                "Hidden (No Cursor)",
            ],
            state="readonly",
        )
        cursor_dropdown.grid(row=11, column=1, sticky=tk.EW, pady=3)

        # 10. Visual Click Animation Effect
        ttk.Label(main_frame, text="Click Animation:").grid(
            row=12, column=0, sticky=tk.W, pady=3
        )
        self.ripple_var = tk.BooleanVar(value=True)
        ripple_chk = ttk.Checkbutton(
            main_frame,
            text="Highlight Clicks with Ripple Ring",
            variable=self.ripple_var,
        )
        ripple_chk.grid(row=12, column=1, sticky=tk.W, pady=3)

        # Separator
        ttk.Separator(main_frame, orient="horizontal").grid(
            row=13, column=0, columnspan=2, sticky=tk.EW, pady=8
        )

        # 11. Action Controls
        btn_frame = ttk.Frame(main_frame)
        btn_frame.grid(row=14, column=0, columnspan=2, pady=6)

        self.start_btn = ttk.Button(
            btn_frame, text="▶ Start Recording", command=self.start_recording
        )
        self.start_btn.pack(side=tk.LEFT, padx=10)

        self.stop_btn = ttk.Button(
            btn_frame,
            text="⏹ Stop Recording",
            command=self.stop_recording,
            state=tk.DISABLED,
        )
        self.stop_btn.pack(side=tk.LEFT, padx=10)

        # 12. Status Bar & Elapsed Timer
        self.status_var = tk.StringVar(value="Status: Ready")
        status_label = ttk.Label(
            main_frame,
            textvariable=self.status_var,
            font=("Helvetica", 9, "italic"),
            foreground="#555555",
        )
        status_label.grid(row=15, column=0, columnspan=2, sticky=tk.W, pady=(6, 0))

    def update_zoom_label(self, event=None):
        self.zoom_label.config(text=f"{self.zoom_var.get():.1f}x")

    def browse_file(self):
        video_folder = os.path.join(
            os.path.expanduser("~"), "Videos", "Yi Pro Screen Recorder"
        )
        filename = filedialog.asksaveasfilename(
            initialdir=video_folder,
            defaultextension=".mp4",
            filetypes=[("MP4 Video", "*.mp4"), ("All Files", "*.*")],
            title="Select Video Save Destination",
        )
        if filename:
            self.file_var.set(filename)

    def start_recording(self):
        output_file = self.file_var.get().strip()
        if not output_file:
            messagebox.showerror("Error", "Please select a valid output file path.")
            return

        if not output_file.lower().endswith(".mp4"):
            output_file += ".mp4"
            self.file_var.set(output_file)

        output_dir = os.path.dirname(output_file)
        if output_dir:
            os.makedirs(output_dir, exist_ok=True)

        # Snapshot all Tk variables on the main thread before starting the worker
        config = {
            "preset": self.preset_var.get(),
            "zoom_mode": self.zoom_mode_var.get(),
            "target_zoom": max(1.0, float(self.zoom_var.get())),
            "fps": int(self.fps_var.get()),
            "output_file": output_file,
            "cursor_style": self.cursor_style_var.get(),
            "show_ripple": bool(self.ripple_var.get()),
            "zoom_speed_mode": self.zoom_speed_var.get(),
            "video_speed_mode": self.video_speed_var.get(),
            "smooth_mode": self.smooth_var.get(),
        }

        self.is_recording = True
        self.start_btn.config(state=tk.DISABLED)

        self.record_thread = threading.Thread(
            target=self.record_workflow, args=(config,), daemon=True
        )
        self.record_thread.start()

    def stop_recording(self):
        self.is_recording = False
        self.status_var.set("Status: Finalizing and saving video...")
        self.stop_btn.config(state=tk.DISABLED)

    def record_workflow(self, config):
        mouse_tracker = MouseTracker()
        out = None
        try:
            # --- COUNTDOWN ---
            for i in range(3, 0, -1):
                if not self.is_recording:
                    self.root.after(0, lambda: self.start_btn.config(state=tk.NORMAL))
                    return
                self._set_status_safe(f"Status: Starting in {i} seconds...")
                time.sleep(1)

            self.root.after(0, lambda: self.stop_btn.config(state=tk.NORMAL))
            self.start_timestamp = time.time()

            # --- PARSE SNAPSHOTTED CONFIG ---
            out_w, out_h = parse_resolution_preset(config["preset"])
            zoom_mode = config["zoom_mode"]
            target_zoom = config["target_zoom"]
            fps = max(1, config["fps"])
            output_file = config["output_file"]
            cursor_style = config["cursor_style"]
            show_ripple = config["show_ripple"]

            t_pre, t_hold, t_out = resolve_zoom_timings(config["zoom_speed_mode"])
            speed_mult = resolve_video_speed(config["video_speed_mode"])
            writer_fps = compute_writer_fps(fps, speed_mult)
            alpha = resolve_lerp_weight(config["smooth_mode"])

            screen_w, screen_h = pyautogui.size()
            screen_monitor = {
                "top": 0,
                "left": 0,
                "width": screen_w,
                "height": screen_h,
            }

            # --- INITIALIZE RECORDING ENGINE ---
            fourcc = cv2.VideoWriter_fourcc(*"mp4v")
            out = cv2.VideoWriter(output_file, fourcc, writer_fps, (out_w, out_h))
            if not out.isOpened():
                raise RuntimeError(
                    f"Could not open MP4 VideoWriter for output path: {output_file}"
                )

            cam_center = [screen_w / 2.0, screen_h / 2.0]

            if "Smart Zoom" in zoom_mode:
                buffer_capacity = max(1, int(fps * t_pre))
            else:
                buffer_capacity = 1

            frame_buffer = deque()
            mouse_tracker.start()

            def render_and_write(f_time, raw_bgra, f_mx, f_my, clicks_list):
                if "Smart Zoom" in zoom_mode:
                    cur_zoom, weight, tgt, _ = compute_smart_zoom(
                        f_time,
                        clicks_list,
                        target_zoom=target_zoom,
                        t_pre=t_pre,
                        t_hold=t_hold,
                        t_out=t_out,
                        default_target=(screen_w / 2.0, screen_h / 2.0),
                    )
                    target_x, target_y = (
                        tgt if weight > 0 else (screen_w / 2.0, screen_h / 2.0)
                    )
                elif "Always" in zoom_mode:
                    cur_zoom = target_zoom
                    target_x, target_y = float(f_mx), float(f_my)
                else:
                    cur_zoom = 1.0
                    target_x, target_y = screen_w / 2.0, screen_h / 2.0

                cam_center[0] += (target_x - cam_center[0]) * alpha
                cam_center[1] += (target_y - cam_center[1]) * alpha

                crop_w, crop_h = get_crop_dimensions(
                    screen_w, screen_h, out_w, out_h, cur_zoom
                )
                left, top = clamp_crop_origin(
                    cam_center[0], cam_center[1], crop_w, crop_h, screen_w, screen_h
                )

                cropped_bgra = raw_bgra[top : top + crop_h, left : left + crop_w]
                cropped_bgr = cv2.cvtColor(cropped_bgra, cv2.COLOR_BGRA2BGR)
                frame_resized = cv2.resize(
                    cropped_bgr, (out_w, out_h), interpolation=cv2.INTER_LINEAR
                )

                draw_cursor_and_ripples(
                    frame_resized,
                    f_time,
                    f_mx,
                    f_my,
                    left,
                    top,
                    crop_w,
                    crop_h,
                    out_w,
                    out_h,
                    cursor_style,
                    show_ripple,
                    clicks_list,
                )
                out.write(frame_resized)

            # --- MAIN RECORDING LOOP WITH REAL-TIME CLOCK PACING ---
            target_interval = 1.0 / fps
            next_frame_time = time.time()
            last_elapsed_sec = -1

            with mss.mss() as sct:
                while self.is_recording:
                    now = time.time()
                    if now < next_frame_time:
                        time.sleep(max(0.0005, next_frame_time - now))
                        continue

                    loop_start = now
                    next_frame_time += target_interval
                    if now - next_frame_time > target_interval * 2:
                        next_frame_time = now + target_interval

                    elapsed = int(loop_start - self.start_timestamp)
                    if elapsed != last_elapsed_sec:
                        last_elapsed_sec = elapsed
                        mins, secs = divmod(elapsed, 60)
                        self._set_status_safe(
                            f"🔴 Recording... [{mins:02d}:{secs:02d}] (Press Stop when done)"
                        )

                    sct_img = sct.grab(screen_monitor)
                    frame_bgra = np.array(sct_img)
                    mx, my = pyautogui.position()

                    frame_buffer.append((loop_start, frame_bgra, mx, my))

                    if len(frame_buffer) > buffer_capacity:
                        f_time, f_bgra, f_mx, f_my = frame_buffer.popleft()
                        clicks = mouse_tracker.get_clicks()
                        render_and_write(f_time, f_bgra, f_mx, f_my, clicks)

            # --- FLUSH REMAINING BUFFERED FRAMES ---
            mouse_tracker.stop()
            clicks = mouse_tracker.get_clicks()
            total_buf = len(frame_buffer)
            buf_idx = 0

            while frame_buffer:
                f_time, f_bgra, f_mx, f_my = frame_buffer.popleft()
                render_and_write(f_time, f_bgra, f_mx, f_my, clicks)
                buf_idx += 1
                if total_buf > 0 and buf_idx % 10 == 0:
                    self._set_status_safe(
                        f"Status: Finalizing video ({buf_idx}/{total_buf} frames)..."
                    )

            out.release()
            out = None

            new_timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            new_default_path = os.path.join(
                os.path.dirname(output_file), f"Recording_{new_timestamp}.mp4"
            )
            self.root.after(0, lambda: self.file_var.set(new_default_path))
            self.root.after(0, self.on_recording_finished, output_file)

        except Exception as e:
            if out is not None:
                try:
                    out.release()
                except Exception:
                    pass
            self.root.after(0, self.on_recording_error, str(e))
        finally:
            mouse_tracker.stop()

    def on_recording_finished(self, filename):
        self.start_btn.config(state=tk.NORMAL)
        self.status_var.set("Status: Recording saved successfully!")

        try:
            os.startfile(os.path.dirname(filename))
        except Exception:
            pass

    def on_recording_error(self, error_msg):
        self.is_recording = False
        self.start_btn.config(state=tk.NORMAL)
        self.stop_btn.config(state=tk.DISABLED)
        self.status_var.set("Status: An error occurred during recording.")
        messagebox.showerror(
            "Recording Error", f"An unexpected error occurred:\n{error_msg}"
        )

    def on_closing(self):
        if self.is_recording:
            if messagebox.askokcancel(
                "Quit Application",
                "Recording is currently active. Do you want to stop and save before exiting?",
            ):
                self.is_recording = False
                if self.record_thread and self.record_thread.is_alive():
                    self.record_thread.join(timeout=2.5)
                self.root.destroy()
        else:
            self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    app = ProductionScreenRecorderApp(root)
    root.mainloop()
