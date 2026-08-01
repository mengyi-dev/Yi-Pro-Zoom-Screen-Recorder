import os
import time
import datetime
import threading
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
import cv2
import mss
import numpy as np
import pyautogui

# Disable PyAutoGUI pause/failsafe lag for high-frequency coordinate polling
pyautogui.PAUSE = 0
pyautogui.FAILSAFE = False


class ProductionScreenRecorderApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Yi Pro Zoom Screen Recorder")
        self.root.geometry("480x540")  # Fixed spacing, slightly taller for new UI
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
        main_frame = ttk.Frame(self.root, padding="20")
        main_frame.pack(fill=tk.BOTH, expand=True)

        # Header Title
        title_label = ttk.Label(
            main_frame, text="🎥 Pro Screen Recorder", font=("Helvetica", 14, "bold")
        )
        title_label.grid(row=0, column=0, columnspan=2, pady=(0, 15), sticky=tk.W)

        # 1. Output File Selection (Now defaults to Videos/Yi Pro Screen Recorder)
        ttk.Label(main_frame, text="Output Path:", font=("Helvetica", 9, "bold")).grid(
            row=1, column=0, sticky=tk.W, pady=5
        )
        file_frame = ttk.Frame(main_frame)
        file_frame.grid(row=2, column=0, columnspan=2, sticky=tk.EW, pady=(0, 10))

        # Generate default path with timestamp
        video_folder = os.path.join(os.path.expanduser("~"), "Videos", "Yi Pro Screen Recorder")
        os.makedirs(video_folder, exist_ok=True) # Ensure the folder exists immediately
        
        timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        default_path = os.path.join(video_folder, f"Recording_{timestamp}.mp4")
        
        self.file_var = tk.StringVar(value=default_path)
        file_entry = ttk.Entry(file_frame, textvariable=self.file_var)
        file_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 5))

        browse_btn = ttk.Button(file_frame, text="Browse...", command=self.browse_file)
        browse_btn.pack(side=tk.RIGHT)

        # Separator
        ttk.Separator(main_frame, orient="horizontal").grid(
            row=3, column=0, columnspan=2, sticky=tk.EW, pady=10
        )

        # 2. Aspect Ratio & Resolution Settings
        ttk.Label(main_frame, text="Format & Resolution:").grid(
            row=4, column=0, sticky=tk.W, pady=5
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
        preset_dropdown.grid(row=4, column=1, sticky=tk.EW, pady=5)

        # 3. Zoom Factor Controls
        ttk.Label(main_frame, text="Zoom Level:").grid(
            row=5, column=0, sticky=tk.W, pady=5
        )
        zoom_frame = ttk.Frame(main_frame)
        zoom_frame.grid(row=5, column=1, sticky=tk.EW, pady=5)

        self.zoom_var = tk.DoubleVar(value=2.0)
        self.zoom_label = ttk.Label(zoom_frame, text="2.0x", width=5)
        self.zoom_label.pack(side=tk.RIGHT)

        zoom_slider = ttk.Scale(
            zoom_frame,
            from_=1.0,
            to=3.5,
            variable=self.zoom_var,
            command=self.update_zoom_label,
        )
        zoom_slider.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 5))

        # 4. Camera Smoothness (Lerp factor)
        ttk.Label(main_frame, text="Pan Smoothness:").grid(
            row=6, column=0, sticky=tk.W, pady=5
        )
        self.smooth_var = tk.StringVar(value="Medium (Smooth)")
        smooth_dropdown = ttk.Combobox(
            main_frame,
            textvariable=self.smooth_var,
            values=["Instant (Snap)", "Fast", "Medium (Smooth)", "Ultra Smooth"],
            state="readonly",
        )
        smooth_dropdown.grid(row=6, column=1, sticky=tk.EW, pady=5)

        # 5. Framerate Selector
        ttk.Label(main_frame, text="Framerate (FPS):").grid(
            row=7, column=0, sticky=tk.W, pady=5
        )
        self.fps_var = tk.IntVar(value=30)
        fps_dropdown = ttk.Combobox(
            main_frame,
            textvariable=self.fps_var,
            values=[24, 30, 60],
            state="readonly",
        )
        fps_dropdown.grid(row=7, column=1, sticky=tk.EW, pady=5)

        # 6. NEW: Cursor Style Selector
        ttk.Label(main_frame, text="Cursor Style:").grid(
            row=8, column=0, sticky=tk.W, pady=5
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
                "Hidden (No Cursor)"
            ],
            state="readonly",
        )
        cursor_dropdown.grid(row=8, column=1, sticky=tk.EW, pady=5)

        # Separator
        ttk.Separator(main_frame, orient="horizontal").grid(
            row=9, column=0, columnspan=2, sticky=tk.EW, pady=10
        )

        # 7. Action Controls
        btn_frame = ttk.Frame(main_frame)
        btn_frame.grid(row=10, column=0, columnspan=2, pady=10)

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

        # 8. Status Bar & Elapsed Timer
        self.status_var = tk.StringVar(value="Status: Ready")
        status_label = ttk.Label(
            main_frame,
            textvariable=self.status_var,
            font=("Helvetica", 9, "italic"),
            foreground="#555555",
        )
        status_label.grid(row=11, column=0, columnspan=2, sticky=tk.W, pady=(10, 0))

    def update_zoom_label(self, event=None):
        self.zoom_label.config(text=f"{self.zoom_var.get():.1f}x")

    def browse_file(self):
        video_folder = os.path.join(os.path.expanduser("~"), "Videos", "Yi Pro Screen Recorder")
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
            
        # Ensure the directory exists right before saving just in case user typed a new folder path
        output_dir = os.path.dirname(output_file)
        if output_dir:
            os.makedirs(output_dir, exist_ok=True)

        # Disable start UI while running
        self.is_recording = True
        self.start_btn.config(state=tk.DISABLED)

        # Start background thread
        self.record_thread = threading.Thread(target=self.record_workflow)
        self.record_thread.daemon = True
        self.record_thread.start()

    def stop_recording(self):
        self.is_recording = False
        self.status_var.set("Status: Finalizing and saving video...")
        self.stop_btn.config(state=tk.DISABLED)

    def record_workflow(self):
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

            zoom = max(1.0, self.zoom_var.get())
            fps = self.fps_var.get()
            output_file = self.file_var.get()
            cursor_style = self.cursor_style_var.get()

            # --- PAN SMOOTHING WEIGHTS (LERP) ---
            smooth_mode = self.smooth_var.get()
            lerp_weights = {
                "Instant (Snap)": 1.0,
                "Fast": 0.35,
                "Medium (Smooth)": 0.18,
                "Ultra Smooth": 0.08,
            }
            alpha = lerp_weights.get(smooth_mode, 0.18)

            crop_w = int(out_w / zoom)
            crop_h = int(out_h / zoom)

            screen_w, screen_h = pyautogui.size()
            crop_w = min(crop_w, screen_w)
            crop_h = min(crop_h, screen_h)

            # --- INITIALIZE RECORDING ENGINE ---
            fourcc = cv2.VideoWriter_fourcc(*"mp4v")
            out = cv2.VideoWriter(output_file, fourcc, fps, (out_w, out_h))
            sct = mss.mss()

            # Initialize smoothed center points at current cursor position
            init_mx, init_my = pyautogui.position()
            cam_x, cam_y = float(init_mx), float(init_my)

            # --- MAIN RECORDING LOOP ---
            while self.is_recording:
                loop_start = time.time()

                # Update live elapsed time in UI
                elapsed = int(loop_start - self.start_timestamp)
                mins, secs = divmod(elapsed, 60)
                self.status_var.set(
                    f"🔴 Recording... [{mins:02d}:{secs:02d}] (Press Stop when done)"
                )

                # Real-time cursor coordinates
                target_x, target_y = pyautogui.position()

                # Linear Interpolation (Lerp) for smooth camera motion
                cam_x += (target_x - cam_x) * alpha
                cam_y += (target_y - cam_y) * alpha

                # Center bounding box on camera position
                left = int(cam_x - (crop_w // 2))
                top = int(cam_y - (crop_h // 2))

                # Keep capture window bound inside screen limits
                left = max(0, min(left, screen_w - crop_w))
                top = max(0, min(top, screen_h - crop_h))

                # Capture frame
                monitor = {
                    "top": top,
                    "left": left,
                    "width": crop_w,
                    "height": crop_h,
                }
                sct_img = sct.grab(monitor)

                frame = np.array(sct_img)
                frame = cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR)

                # High quality image scaling
                frame_resized = cv2.resize(
                    frame, (out_w, out_h), interpolation=cv2.INTER_LANCZOS4
                )

                # --- DRAW HIGH-DEFINITION CURSOR ---
                if "Hidden" not in cursor_style:
                    # Translate global mouse coordinates to cropped/scaled image frame
                    rel_x = target_x - left
                    rel_y = target_y - top

                    scale_x = out_w / crop_w
                    scale_y = out_h / crop_h

                    cursor_x = int(rel_x * scale_x)
                    cursor_y = int(rel_y * scale_y)

                    # Only draw cursor if inside current view
                    if 0 <= cursor_x < out_w and 0 <= cursor_y < out_h:
                        
                        if "Arrow" in cursor_style:
                            cursor_scale = 1.3 
                            arrow_points = np.array([
                                [0, 0], [0, 22], [6, 17], [10, 27],
                                [14, 25], [10, 15], [18, 15]
                            ], dtype=np.float32)

                            arrow_points = (arrow_points * cursor_scale) + np.array([cursor_x, cursor_y])
                            arrow_points = arrow_points.astype(np.int32)
                            pts = arrow_points.reshape((-1, 1, 2))
                            
                            # Shadow for Arrow
                            shadow_pts = arrow_points + np.array([3, 4])
                            cv2.fillPoly(frame_resized, [shadow_pts.reshape((-1, 1, 2))], (40, 40, 40), lineType=cv2.LINE_AA)

                            if "White" in cursor_style:
                                cv2.fillPoly(frame_resized, [pts], (255, 255, 255), lineType=cv2.LINE_AA)
                                cv2.polylines(frame_resized, [pts], isClosed=True, color=(0, 0, 0), thickness=2, lineType=cv2.LINE_AA)
                            elif "Black" in cursor_style:
                                cv2.fillPoly(frame_resized, [pts], (40, 40, 40), lineType=cv2.LINE_AA)
                                cv2.polylines(frame_resized, [pts], isClosed=True, color=(255, 255, 255), thickness=2, lineType=cv2.LINE_AA)

                        elif "Yellow" in cursor_style:
                            # Tutorial yellow circle
                            cv2.circle(frame_resized, (cursor_x, cursor_y), 18, (0, 215, 255), -1, lineType=cv2.LINE_AA)
                            cv2.circle(frame_resized, (cursor_x, cursor_y), 10, (30, 30, 30), 2, lineType=cv2.LINE_AA)
                            cv2.circle(frame_resized, (cursor_x, cursor_y), 4, (255, 255, 255), -1, lineType=cv2.LINE_AA)

                        elif "Laser" in cursor_style:
                            # Presentation red laser pointer
                            cv2.circle(frame_resized, (cursor_x, cursor_y), 14, (0, 0, 200), -1, lineType=cv2.LINE_AA) # Outer soft red
                            cv2.circle(frame_resized, (cursor_x, cursor_y), 7, (50, 50, 255), -1, lineType=cv2.LINE_AA) # Inner bright red
                            cv2.circle(frame_resized, (cursor_x, cursor_y), 2, (255, 255, 255), -1, lineType=cv2.LINE_AA) # White core

                out.write(frame_resized)

                # Frame-rate timing control
                processing_time = time.time() - loop_start
                sleep_time = max(0, (1.0 / fps) - processing_time)
                time.sleep(sleep_time)

            out.release()
            
            # Reset filename for next recording immediately so we don't accidentally overwrite
            new_timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            new_default_path = os.path.join(os.path.dirname(output_file), f"Recording_{new_timestamp}.mp4")
            self.root.after(0, lambda: self.file_var.set(new_default_path))
            
            self.root.after(0, self.on_recording_finished, output_file)

        except Exception as e:
            self.root.after(0, self.on_recording_error, str(e))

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