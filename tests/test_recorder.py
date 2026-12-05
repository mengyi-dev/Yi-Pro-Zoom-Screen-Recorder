import os
import tempfile
import unittest

import cv2
import numpy as np

import main as recorder


class TestZoomAndEasingMath(unittest.TestCase):
    def test_smoothstep_boundaries_and_symmetry(self):
        self.assertEqual(recorder.smoothstep(-1.0), 0.0)
        self.assertEqual(recorder.smoothstep(0.0), 0.0)
        self.assertAlmostEqual(recorder.smoothstep(0.5), 0.5, places=6)
        self.assertEqual(recorder.smoothstep(1.0), 1.0)
        self.assertEqual(recorder.smoothstep(2.5), 1.0)
        self.assertGreater(recorder.smoothstep(0.75), recorder.smoothstep(0.25))

    def test_smart_zoom_phases(self):
        clicks = [(10.0, 400, 300)]

        # Before pre-click window -> 1.0x default
        z, w, tgt, active = recorder.compute_smart_zoom(
            5.0, clicks, target_zoom=2.5, t_pre=2.0, t_hold=1.5, t_out=1.5
        )
        self.assertEqual(z, 1.0)
        self.assertEqual(w, 0.0)
        self.assertIsNone(active)

        # Midpoint of pre-click ramp -> smoothstep(0.5) = 0.5
        z, w, tgt, active = recorder.compute_smart_zoom(
            9.0, clicks, target_zoom=2.0, t_pre=2.0, t_hold=1.5, t_out=1.5
        )
        self.assertAlmostEqual(w, 0.5, places=6)
        self.assertAlmostEqual(z, 1.5, places=6)
        self.assertEqual(tgt, (400, 300))

        # Inside hold phase -> peak zoom
        z, w, tgt, active = recorder.compute_smart_zoom(
            10.5, clicks, target_zoom=2.4, t_pre=2.0, t_hold=1.5, t_out=1.5
        )
        self.assertAlmostEqual(z, 2.4, places=6)
        self.assertEqual(w, 1.0)
        self.assertEqual(active, 10.0)

        # Midpoint of zoom-out phase
        z, w, tgt, active = recorder.compute_smart_zoom(
            12.25, clicks, target_zoom=2.0, t_pre=2.0, t_hold=1.5, t_out=1.5
        )
        self.assertAlmostEqual(w, 0.5, places=6)
        self.assertAlmostEqual(z, 1.5, places=6)

        # After zoom-out finishes
        z, w, tgt, active = recorder.compute_smart_zoom(
            15.0, clicks, target_zoom=2.0, t_pre=2.0, t_hold=1.5, t_out=1.5
        )
        self.assertEqual(z, 1.0)
        self.assertEqual(w, 0.0)

    def test_smart_zoom_overlapping_clicks_and_zero_durations(self):
        clicks = [(10.0, 200, 200), (11.0, 1200, 800)]
        z, w, tgt, _ = recorder.compute_smart_zoom(
            11.2, clicks, target_zoom=2.0, t_pre=0.0, t_hold=1.0, t_out=0.0
        )
        self.assertEqual(z, 2.0)
        self.assertEqual(w, 1.0)
        self.assertIn(tgt, [(200, 200), (1200, 800)])


class TestCropAndCoordinateTransforms(unittest.TestCase):
    def test_crop_dimensions_landscape_and_portrait(self):
        cw, ch = recorder.get_crop_dimensions(1920, 1080, 1920, 1080, 2.0)
        self.assertEqual((cw, ch), (960, 540))

        cw_v, ch_v = recorder.get_crop_dimensions(1920, 1080, 1080, 1920, 1.0)
        self.assertEqual(ch_v, 1080)
        self.assertAlmostEqual(cw_v / ch_v, 1080 / 1920, places=2)

    def test_crop_dimensions_guards_invalid_inputs(self):
        cw, ch = recorder.get_crop_dimensions(1920, 1080, 1920, 1080, 0.2)
        self.assertEqual((cw, ch), (1920, 1080))
        with self.assertRaises(ValueError):
            recorder.get_crop_dimensions(0, 1080, 1920, 1080, 2.0)

    def test_clamp_crop_origin_and_cursor_mapping(self):
        left, top = recorder.clamp_crop_origin(50, 50, 960, 540, 1920, 1080)
        self.assertEqual((left, top), (0, 0))

        left2, top2 = recorder.clamp_crop_origin(1900, 1070, 960, 540, 1920, 1080)
        self.assertEqual((left2, top2), (960, 540))

        ox, oy = recorder.screen_to_output_coords(
            1440, 810, left2, top2, 960, 540, 1920, 1080
        )
        self.assertEqual((ox, oy), (960, 540))


class TestConfigParsers(unittest.TestCase):
    def test_resolution_presets(self):
        self.assertEqual(
            recorder.parse_resolution_preset("16:9 (1080p Landscape)"), (1920, 1080)
        )
        self.assertEqual(
            recorder.parse_resolution_preset("9:16 (1080x1920 Vertical/Shorts)"),
            (1080, 1920),
        )
        self.assertEqual(
            recorder.parse_resolution_preset("16:9 (720p Landscape)"), (1280, 720)
        )
        self.assertEqual(
            recorder.parse_resolution_preset("9:16 (720x1280 Vertical)"), (720, 1280)
        )

    def test_timings_speed_and_writer_fps(self):
        self.assertEqual(
            recorder.resolve_zoom_timings("Fast (Snappy)"), (1.2, 0.8, 0.8)
        )
        self.assertEqual(recorder.resolve_video_speed("2.0x (Double Speed)"), 2.0)
        self.assertEqual(recorder.resolve_lerp_weight("Instant (Snap)"), 1.0)
        self.assertEqual(recorder.compute_writer_fps(60, 3.0), 120)
        self.assertEqual(recorder.compute_writer_fps(24, 0.1), 10)


class TestFrameRenderAndMp4Pipeline(unittest.TestCase):
    def test_draw_all_cursor_styles_and_write_mp4(self):
        styles = [
            "Classic Arrow (White)",
            "Dark Mode Arrow (Black)",
            "Yellow Highlight (Tutorial)",
            "Red Laser Dot (Presentation)",
            "Hidden (No Cursor)",
        ]
        with tempfile.TemporaryDirectory() as tmpdir:
            out_path = os.path.join(tmpdir, "smoke_test.mp4")
            fourcc = cv2.VideoWriter_fourcc(*"mp4v")
            writer = cv2.VideoWriter(out_path, fourcc, 30, (640, 360))
            self.assertTrue(writer.isOpened())

            for idx, style in enumerate(styles):
                frame = np.zeros((360, 640, 3), dtype=np.uint8)
                recorder.draw_cursor_and_ripples(
                    frame_bgr=frame,
                    f_time=10.1,
                    f_mx=320,
                    f_my=180,
                    left=0,
                    top=0,
                    crop_w=640,
                    crop_h=360,
                    out_w=640,
                    out_h=360,
                    cursor_style=style,
                    show_ripple=True,
                    clicks_list=[(10.0, 320, 180)],
                )
                if "Hidden" in style:
                    self.assertEqual(int(frame.sum()), 0)
                else:
                    self.assertGreater(int(frame.sum()), 0)
                writer.write(frame)

            writer.release()
            self.assertTrue(os.path.exists(out_path))
            self.assertGreater(os.path.getsize(out_path), 0)

            cap = cv2.VideoCapture(out_path)
            self.assertTrue(cap.isOpened())
            frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
            cap.release()
            self.assertEqual(frame_count, len(styles))

    def test_preview_gif_asset_exists_and_is_valid(self):
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        gif_path = os.path.join(repo_root, "assets", "preview.gif")
        self.assertTrue(os.path.exists(gif_path), "Missing assets/preview.gif")
        with open(gif_path, "rb") as fh:
            header = fh.read(6)
        self.assertIn(header, (b"GIF87a", b"GIF89a"))


if __name__ == "__main__":
    unittest.main()
