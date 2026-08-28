import os
import time
import datetime
import threading
from collections import deque
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
import cv2
import mss
import numpy as np
import pyautogui

# Disable PyAutoGUI pause/failsafe lag for high-frequency coordinate polling
pyautogui.PAUSE = 0
pyautogui.FAILSAFE = False

# Mouse click listener fallback (win32api / ctypes)
try:
    import win32api
    import win32con

    def is_mouse_button_down(btn_code):
        return bool(win32api.GetAsyncKeyState(btn_code) & 0x8000)
except ImportError:
    import ctypes

    user32 = ctypes.windll.user32

    def is_mouse_button_down(btn_code):
        return bool(user32.GetAsyncKeyState(btn_code) & 0x8000)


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
    p = max(0.0, min(1.0, p))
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
    Computes zoom factor, transition weight [0..1], camera target, and active click time
    for a given frame timestamp t.
    """
    best_weight = 0.0
    best_target = default_target
    active_click = None

    for t_k, cx, cy in clicks:
        if t_k - t_pre <= t < t_k:
            # 1. Pre-click zoom-in (lead time before click)
            p = (t - (t_k - t_pre)) / t_pre
            w = smoothstep(p)
            tgt = (cx, cy)
        elif t_k <= t <= t_k + t_hold:
            # 2. Hold at peak zoom on click
            w = 1.0
            tgt = (cx, cy)
            active_click = t_k
        elif t_k + t_hold < t <= t_k + t_hold + t_out:
            # 3. Zoom-out back to normal view
            p = (t - (t_k + t_hold)) / t_out
            w = 1.0 - smoothstep(p)
            tgt = (cx, cy)
        else:
            w = 0.0
            tgt = default_target

        if w > best_weight:
            best_weight = w
            best_target = tgt
            if t_k <= t <= t_k + t_hold:
                active_click = t_k

    zoom = 1.0 + (target_zoom - 1.0) * best_weight
    return zoom, best_weight, best_target, active_click


def get_crop_dimensions(screen_w, screen_h, out_w, out_h, current_zoom):
    """
    Calculates crop width and height strictly preserving the out_w : out_h aspect ratio.
    """
    screen_aspect = screen_w / screen_h
    out_aspect = out_w / out_h

    if screen_aspect > out_aspect:
        max_crop_h = screen_h
        max_crop_w = int(screen_h * out_aspect)
    else:
        max_crop_w = screen_w
        max_crop_h = int(screen_w / out_aspect)

    crop_w = max(32, min(screen_w, int(max_crop_w / current_zoom)))
    crop_h = max(32, min(screen_h, int(max_crop_h / current_zoom)))
    return crop_w, crop_h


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
        self.zoom_mode_var = tk.StringVar(
            value="Smart Zoom on Click (2s Before)"
        )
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
            values=[
                "Normal (Smooth)",
                "Slow (Gentle & Relaxed)",
                "Fast (Snappy)",
                "Instant (Jump)",
            ],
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

        if not output_file.endswith(".mp4"):
            output_file += ".mp4"
            self.file_var.set(output_file)

        output_dir = os.path.dirname(output_file)
        if output_dir:
            os.makedirs(output_dir, exist_ok=True)

        self.is_recording = True
        self.start_btn.config(state=tk.DISABLED)

        self.record_thread = threading.Thread(target=self.record_workflow)
        self.record_thread.daemon = True
        self.record_thread.start()

    def stop_recording(self):
        self.is_recording = False
        self.status_var.set("Status: Finalizing and saving video...")
        self.stop_btn.config(state=tk.DISABLED)

    def record_workflow(self):
        mouse_tracker = MouseTracker()
        out = None
        try:
            # --- COUNTDOWN ---
            for i in range(3, 0, -1):
                if not self.is_recording:
                    return
                self.status_var.set(f"Status: Starting in {i} seconds...")
                time.sleep(1)

            self.root.after(0, lambda: self.stop_btn.config(state=tk.NORMAL))
            self.start_timestamp = time.time()

            # --- RESOLUTION PARSING ---
            preset = self.preset_var.get()
            if "1080p" in preset or "1080x1920" in preset:
                out_w, out_h = (
                    (1920, 1080) if "Landscape" in preset else (1080, 1920)
                )
            else:
                out_w, out_h = (1280, 720) if "Landscape" in preset else (720, 1280)

            zoom_mode = self.zoom_mode_var.get()
            target_zoom = max(1.0, self.zoom_var.get())
            fps = self.fps_var.get()
            output_file = self.file_var.get()
            cursor_style = self.cursor_style_var.get()
            show_ripple = self.ripple_var.get()

            # --- ZOOM SPEED TIMING PARSING ---
            zoom_speed_mode = self.zoom_speed_var.get()
            zoom_timings = {
                "Slow (Gentle & Relaxed)": (3.0, 2.0, 2.0),
                "Normal (Smooth)": (2.0, 1.5, 1.5),
                "Fast (Snappy)": (1.2, 0.8, 0.8),
                "Instant (Jump)": (0.4, 0.6, 0.4),
            }
            t_pre, t_hold, t_out = zoom_timings.get(
                zoom_speed_mode, (2.0, 1.5, 1.5)
            )

            # --- VIDEO SPEED MULTIPLIER PARSING ---
            video_speed_mode = self.video_speed_var.get()
            speed_multipliers = {
                "0.5x (Slow Motion)": 0.5,
                "0.75x (Relaxed)": 0.75,
                "1.0x (Normal Real-Time)": 1.0,
                "1.25x (Fast)": 1.25,
                "1.5x (1.5x Speed)": 1.5,
                "2.0x (Double Speed)": 2.0,
            }
            speed_mult = speed_multipliers.get(video_speed_mode, 1.0)
            writer_fps = max(10, min(120, int(round(fps * speed_mult))))

            # --- PAN SMOOTHING WEIGHTS (LERP) ---
            smooth_mode = self.smooth_var.get()
            lerp_weights = {
                "Instant (Snap)": 1.0,
                "Fast": 0.30,
                "Medium (Smooth)": 0.15,
                "Ultra Smooth (Cinematic)": 0.08,
            }
            alpha = lerp_weights.get(smooth_mode, 0.15)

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
            sct = mss.mss()

            # Camera center coordinates [cam_x, cam_y]
            cam_center = [screen_w / 2.0, screen_h / 2.0]

            # Setup Lookahead Frame Buffer
            if "Smart Zoom" in zoom_mode:
                buffer_capacity = max(1, int(fps * t_pre))
            else:
                buffer_capacity = 1

            frame_buffer = deque()
            mouse_tracker.start()

            def render_and_write(f_time, raw_bgra, f_mx, f_my, clicks_list):
                # 1. Calculate Zoom and Target
                if "Smart Zoom" in zoom_mode:
                    cur_zoom, weight, tgt, active_clk = compute_smart_zoom(
                        f_time,
                        clicks_list,
                        target_zoom=target_zoom,
                        t_pre=t_pre,
                        t_hold=t_hold,
                        t_out=t_out,
                        default_target=(screen_w / 2.0, screen_h / 2.0),
                    )
                    if weight > 0:
                        target_x, target_y = tgt
                    else:
                        target_x, target_y = screen_w / 2.0, screen_h / 2.0
                elif "Always" in zoom_mode:
                    cur_zoom = target_zoom
                    target_x, target_y = float(f_mx), float(f_my)
                else:  # Full Screen (No Zoom)
                    cur_zoom = 1.0
                    target_x, target_y = screen_w / 2.0, screen_h / 2.0

                # 2. Smooth camera movement
                cam_center[0] += (target_x - cam_center[0]) * alpha
                cam_center[1] += (target_y - cam_center[1]) * alpha

                # 3. Calculate Crop Bounds preserving aspect ratio
                crop_w, crop_h = get_crop_dimensions(
                    screen_w, screen_h, out_w, out_h, cur_zoom
                )
                left = int(cam_center[0] - (crop_w // 2))
                top = int(cam_center[1] - (crop_h // 2))
                left = max(0, min(left, screen_w - crop_w))
                top = max(0, min(top, screen_h - crop_h))

                # 4. Crop first, then convert BGRA to BGR (optimal memory & CPU performance)
                cropped_bgra = raw_bgra[top : top + crop_h, left : left + crop_w]
                cropped_bgr = cv2.cvtColor(cropped_bgra, cv2.COLOR_BGRA2BGR)
                frame_resized = cv2.resize(
                    cropped_bgr, (out_w, out_h), interpolation=cv2.INTER_LINEAR
                )

                # 5. Draw Synthetic Cursor & Click Effects
                if "Hidden" not in cursor_style:
                    rel_x = f_mx - left
                    rel_y = f_my - top
                    scale_x = out_w / crop_w
                    scale_y = out_h / crop_h
                    cursor_x = int(rel_x * scale_x)
                    cursor_y = int(rel_y * scale_y)

                    # Click Ripple Indicator
                    if show_ripple:
                        for t_k, cx, cy in clicks_list:
                            dt_click = f_time - t_k
                            if 0.0 <= dt_click <= 0.35:
                                prog = dt_click / 0.35
                                radius = int(8 + 22 * prog)
                                r_rel_x = cx - left
                                r_rel_y = cy - top
                                rcx = int(r_rel_x * scale_x)
                                rcy = int(r_rel_y * scale_y)
                                if 0 <= rcx < out_w and 0 <= rcy < out_h:
                                    cv2.circle(
                                        frame_resized,
                                        (rcx, rcy),
                                        radius,
                                        (0, 215, 255),
                                        2,
                                        lineType=cv2.LINE_AA,
                                    )
                                    if prog < 0.25:
                                        cv2.circle(
                                            frame_resized,
                                            (rcx, rcy),
                                            5,
                                            (0, 255, 255),
                                            -1,
                                            lineType=cv2.LINE_AA,
                                        )

                    # Synthetic Cursor Icon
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

                            # Shadow
                            shadow_pts = arrow_points + np.array([3, 4])
                            cv2.fillPoly(
                                frame_resized,
                                [shadow_pts.reshape((-1, 1, 2))],
                                (40, 40, 40),
                                lineType=cv2.LINE_AA,
                            )

                            if "White" in cursor_style:
                                cv2.fillPoly(
                                    frame_resized, [pts], (255, 255, 255), lineType=cv2.LINE_AA
                                )
                                cv2.polylines(
                                    frame_resized,
                                    [pts],
                                    isClosed=True,
                                    color=(0, 0, 0),
                                    thickness=2,
                                    lineType=cv2.LINE_AA,
                                )
                            elif "Black" in cursor_style:
                                cv2.fillPoly(
                                    frame_resized, [pts], (40, 40, 40), lineType=cv2.LINE_AA
                                )
                                cv2.polylines(
                                    frame_resized,
                                    [pts],
                                    isClosed=True,
                                    color=(255, 255, 255),
                                    thickness=2,
                                    lineType=cv2.LINE_AA,
                                )

                        elif "Yellow" in cursor_style:
                            cv2.circle(
                                frame_resized,
                                (cursor_x, cursor_y),
                                18,
                                (0, 215, 255),
                                -1,
                                lineType=cv2.LINE_AA,
                            )
                            cv2.circle(
                                frame_resized,
                                (cursor_x, cursor_y),
                                10,
                                (30, 30, 30),
                                2,
                                lineType=cv2.LINE_AA,
                            )
                            cv2.circle(
                                frame_resized,
                                (cursor_x, cursor_y),
                                4,
                                (255, 255, 255),
                                -1,
                                lineType=cv2.LINE_AA,
                            )

                        elif "Laser" in cursor_style:
                            cv2.circle(
                                frame_resized,
                                (cursor_x, cursor_y),
                                14,
                                (0, 0, 200),
                                -1,
                                lineType=cv2.LINE_AA,
                            )
                            cv2.circle(
                                frame_resized,
                                (cursor_x, cursor_y),
                                7,
                                (50, 50, 255),
                                -1,
                                lineType=cv2.LINE_AA,
                            )
                            cv2.circle(
                                frame_resized,
                                (cursor_x, cursor_y),
                                2,
                                (255, 255, 255),
                                -1,
                                lineType=cv2.LINE_AA,
                            )

                out.write(frame_resized)

            # --- MAIN RECORDING LOOP WITH REAL-TIME CLOCK PACING ---
            target_interval = 1.0 / fps
            next_frame_time = time.time()

            while self.is_recording:
                now = time.time()
                if now < next_frame_time:
                    time.sleep(max(0.0005, next_frame_time - now))
                    continue

                loop_start = now
                next_frame_time += target_interval
                # Drift compensation
                if now - next_frame_time > target_interval * 2:
                    next_frame_time = now + target_interval

                # Update live elapsed time in UI
                elapsed = int(loop_start - self.start_timestamp)
                mins, secs = divmod(elapsed, 60)
                self.status_var.set(
                    f"🔴 Recording... [{mins:02d}:{secs:02d}] (Press Stop when done)"
                )

                # Capture full screen and mouse coordinate
                sct_img = sct.grab(screen_monitor)
                frame_bgra = np.array(sct_img)
                mx, my = pyautogui.position()

                frame_buffer.append((loop_start, frame_bgra, mx, my))

                # Process oldest frame once lookahead buffer is filled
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
                    self.status_var.set(
                        f"Status: Finalizing video ({buf_idx}/{total_buf} frames)..."
                    )

            out.release()
            out = None

            # Reset filename for next recording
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

        # Open the output folder automatically on Windows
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