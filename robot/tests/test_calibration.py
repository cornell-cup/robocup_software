"""Unit tests for Stage 1 ManualCompensator, wheel_peak, and predict_pose (`REQ-1.1`..`REQ-7.1`)."""

import math
import unittest

from firmware.mixing import compute_wheel_efforts
from laptop.calibration import (
    CONDITIONS,
    MAX_LEAD_S,
    ManualCompensator,
    predict_pose,
    wheel_peak,
)

MAX_DEADBAND = 0.45
MAX_TRIM_DEG = 30.0
MAX_CROSS_TRIM = 0.30
MAX_SPIN_TRIM = 0.50
MIN_SCALE = 0.10
MAX_SCALE = 2.00
MAX_LAG_MS = 300.0


class Stage1CalibrationEngineTest(unittest.TestCase):
    def test_defaults_and_roundtrip_dict(self):
        comp = ManualCompensator()
        d = comp.to_dict()
        self.assertEqual(len(d), 17)
        self.assertEqual(CONDITIONS, ("unloaded", "with_ball"))
        self.assertEqual(comp(0.0, 0.0, 0.0), (0.0, 0.0, 0.0))
        self.assertEqual(comp(0.5, -0.3, 0.2), (0.5, -0.3, 0.2))
        restored = ManualCompensator.from_dict(d)
        self.assertEqual(restored.to_dict(), d)

    def test_req_1_1_and_1_2_six_directional_deadbands_and_linear_mapping(self):
        comp = ManualCompensator(
            deadband_forward=0.10,
            deadband_backward=0.20,
            deadband_left=0.15,
            deadband_right=0.25,
            deadband_ccw=0.12,
            deadband_cw=0.30,
        )
        # Zero input strictly stays 0.0 (no idle creep)
        self.assertEqual(comp(0.0, 0.0, 0.0), (0.0, 0.0, 0.0))

        # Forward (+0.5) -> 0.10 + 0.90 * 0.5 = 0.55; Backward (-0.5) -> -(0.20 + 0.80 * 0.5) = -0.60
        self.assertAlmostEqual(comp(0.5, 0.0, 0.0)[0], 0.55, places=6)
        self.assertAlmostEqual(comp(-0.5, 0.0, 0.0)[0], -0.60, places=6)

        # Left (+0.4) -> 0.15 + 0.85 * 0.4 = 0.49; Right (-0.4) -> -(0.25 + 0.75 * 0.4) = -0.55
        self.assertAlmostEqual(comp(0.0, 0.4, 0.0)[1], 0.49, places=6)
        self.assertAlmostEqual(comp(0.0, -0.4, 0.0)[1], -0.55, places=6)

        # CCW (+0.5) -> 0.12 + 0.88 * 0.5 = 0.56; CW (-0.5) -> -(0.30 + 0.70 * 0.5) = -0.65
        self.assertAlmostEqual(comp(0.0, 0.0, 0.5)[2], 0.56, places=6)
        self.assertAlmostEqual(comp(0.0, 0.0, -0.5)[2], -0.65, places=6)

        # Full-scale command reaches +/-1.0 cleanly
        self.assertAlmostEqual(comp(1.0, 0.0, 0.0)[0], 1.0, places=6)
        self.assertAlmostEqual(comp(-1.0, 0.0, 0.0)[0], -1.0, places=6)

        # Convenience uniform `deadband` kwarg fills unspecified directional deadbands
        uni = ManualCompensator(deadband=0.14, deadband_left=0.22)
        self.assertAlmostEqual(uni.deadband_forward, 0.14)
        self.assertAlmostEqual(uni.deadband_backward, 0.14)
        self.assertAlmostEqual(uni.deadband_left, 0.22)
        self.assertAlmostEqual(uni.deadband_right, 0.14)
        self.assertAlmostEqual(uni.deadband_ccw, 0.14)
        self.assertAlmostEqual(uni.deadband_cw, 0.14)

    def test_req_2_1_trim_deg_2d_counter_rotation(self):
        # Positive trim_deg counter-rotates translation clockwise (-trim_deg in +forward/+left frame)
        comp = ManualCompensator(trim_deg=10.0, mixing_guard=False)
        f_out, l_out, t_out = comp(0.8, 0.0, 0.0)
        rad = -math.radians(10.0)
        self.assertAlmostEqual(f_out, 0.8 * math.cos(rad), places=6)
        self.assertAlmostEqual(l_out, 0.8 * math.sin(rad), places=6)
        self.assertAlmostEqual(t_out, 0.0, places=6)

    def test_req_2_3_four_directional_cross_trims_bypass_secondary_deadband(self):
        # CRITICAL REQ-2.3: Even when lateral deadbands are large (0.30), a gentle cross_forward
        # offset on pure forward motion MUST NOT be lifted to 0.30!
        comp = ManualCompensator(
            deadband_left=0.30,
            deadband_right=0.30,
            deadband_forward=0.25,
            deadband_backward=0.25,
            cross_forward=0.05,
            cross_backward=-0.08,
            cross_left=0.06,
            cross_right=-0.04,
            mixing_guard=False,
        )
        # Pure forward (+0.6): primary f is lifted, secondary l gets ONLY +0.05 * 0.6 = +0.03 (not >= 0.30!)
        f_fwd, l_fwd, _ = comp(0.6, 0.0, 0.0)
        self.assertAlmostEqual(f_fwd, 0.25 + 0.75 * 0.6, places=6)
        self.assertAlmostEqual(l_fwd, 0.05 * 0.6, places=6)
        self.assertLess(abs(l_fwd), 0.05)

        # Pure backward (-0.6): secondary l gets -0.08 * 0.6 = -0.048 (no -0.30 jump!)
        _, l_back, _ = comp(-0.6, 0.0, 0.0)
        self.assertAlmostEqual(l_back, -0.08 * 0.6, places=6)

        # Pure strafe left (+0.5): secondary f gets +0.06 * 0.5 = +0.03 (no +0.25 jump!)
        f_left, _, _ = comp(0.0, 0.5, 0.0)
        self.assertAlmostEqual(f_left, 0.06 * 0.5, places=6)

        # Pure strafe right (-0.5): secondary f gets -0.04 * 0.5 = -0.02
        f_right, _, _ = comp(0.0, -0.5, 0.0)
        self.assertAlmostEqual(f_right, -0.04 * 0.5, places=6)

    def test_req_2_2_spin_trim_proportional_and_reverse_sign_flip_without_deadband_jump(self):
        comp = ManualCompensator(
            deadband_ccw=0.28,
            deadband_cw=0.28,
            spin_trim=-0.10,
            mixing_guard=False,
        )
        # Forward (+0.5): turn gets -0.10 * 0.5 = -0.05 (NOT lifted across 0.28 CW deadband!)
        _, _, t_fwd = comp(0.5, 0.0, 0.0)
        self.assertAlmostEqual(t_fwd, -0.05, places=6)

        # Reverse (-0.5): sign flips automatically -> +0.05
        _, _, t_rev = comp(-0.5, 0.0, 0.0)
        self.assertAlmostEqual(t_rev, +0.05, places=6)

        # Pure strafe (+0.6 left, forward == 0): sign_dir = +1.0 -> -0.06
        _, _, t_str = comp(0.0, 0.6, 0.0)
        self.assertAlmostEqual(t_str, -0.06, places=6)

    def test_req_3_1_and_4_1_4_2_asymmetric_spin_and_translation_scales_before_deadband(self):
        comp = ManualCompensator(
            deadband_forward=0.10,
            forward_scale=1.20,
            left_scale=0.80,
            turn_ccw_scale=0.75,
            turn_cw_scale=1.30,
        )
        # Forward: u_scaled = 0.5 * 1.20 = 0.60 -> lifted = 0.10 + 0.90 * 0.60 = 0.64
        self.assertAlmostEqual(comp(0.5, 0.0, 0.0)[0], 0.64, places=6)
        # Strafe: 0.5 * 0.80 = 0.40
        self.assertAlmostEqual(comp(0.0, 0.5, 0.0)[1], 0.40, places=6)
        # CCW vs CW turn scales apply independently
        self.assertAlmostEqual(comp(0.0, 0.0, 0.5)[2], 0.375, places=6)
        self.assertAlmostEqual(comp(0.0, 0.0, -0.5)[2], -0.65, places=6)

        # Convenience `turn_scale` sets both when directional kwargs omitted
        sym = ManualCompensator(turn_scale=0.90)
        self.assertAlmostEqual(sym.turn_ccw_scale, 0.90)
        self.assertAlmostEqual(sym.turn_cw_scale, 0.90)

    def test_req_5_1_and_5_2_three_wheel_anti_saturation_preserves_direction_and_spin_ratio(self):
        comp = ManualCompensator(forward_scale=1.30, left_scale=1.20, turn_ccw_scale=1.20)
        unguarded = ManualCompensator(
            forward_scale=1.30, left_scale=1.20, turn_ccw_scale=1.20, mixing_guard=False
        )
        f_raw, l_raw, t_raw = unguarded(0.8, 0.7, 0.6)
        self.assertGreater(wheel_peak(f_raw, l_raw, t_raw), 1.0)

        # Unguarded output clips f_raw at 1.0 (distorting l_raw/f_raw away from 0.84/1.04),
        # whereas guarded output preserves exact scaled axis ratios into [-1, 1]
        self.assertAlmostEqual(f_raw, 1.0, places=6)
        self.assertNotAlmostEqual(l_raw / f_raw, (0.7 * 1.20) / (0.8 * 1.30), places=2)

        f_g, l_g, t_g = comp(0.8, 0.7, 0.6)
        peak = wheel_peak(f_g, l_g, t_g)
        self.assertAlmostEqual(peak, 1.0, places=6)
        # Firmware wheel outputs all within [-1, 1] without per-wheel clipping distortion
        fl, fr, back = compute_wheel_efforts(-l_g, f_g, t_g)
        self.assertLessEqual(max(abs(fl), abs(fr), abs(back)), 1.0 + 1e-6)
        # Heading angle and spin-to-translation ratios preserved
        self.assertAlmostEqual(l_g / f_g, (0.7 * 1.20) / (0.8 * 1.30), places=5)
        self.assertAlmostEqual(t_g / f_g, (0.6 * 1.20) / (0.8 * 1.30), places=5)

    def test_req_6_1_and_6_2_predict_pose_cap_and_angle_wrap(self):
        comp = ManualCompensator(lag_ms=150.0)
        self.assertAlmostEqual(comp.latency_s, 0.15, places=6)

        # Zero / negative / NaN lead_s returns exact current pose
        self.assertEqual(predict_pose(1.0, 2.0, 0.5, 1.0, -1.0, 2.0, 0.0), (1.0, 2.0, 0.5))
        self.assertEqual(predict_pose(1.0, 2.0, 0.5, 1.0, -1.0, 2.0, -0.1), (1.0, 2.0, 0.5))
        self.assertEqual(predict_pose(1.0, 2.0, 0.5, 1.0, -1.0, 2.0, float("nan")), (1.0, 2.0, 0.5))

        # Lead above MAX_LEAD_S (0.30 s) is clamped to 0.30 s, and theta wraps into [-pi, pi]
        xp, yp, tp = predict_pose(1.0, 2.0, math.pi - 0.1, 2.0, -1.0, 2.0, 0.90)
        self.assertAlmostEqual(xp, 1.0 + 2.0 * MAX_LEAD_S, places=6)
        self.assertAlmostEqual(yp, 2.0 - 1.0 * MAX_LEAD_S, places=6)
        self.assertGreaterEqual(tp, -math.pi)
        self.assertLessEqual(tp, math.pi)
        expected_theta = math.atan2(math.sin(math.pi - 0.1 + 0.6), math.cos(math.pi - 0.1 + 0.6))
        self.assertAlmostEqual(tp, expected_theta, places=6)

    def test_req_7_1_strict_validation_rejects_bool_none_nan_inf_strings_and_bounds(self):
        # Explicit bool rejection (even though isinstance(True, int) is True in Python!)
        for bad in (True, False, None, "0.1", float("nan"), float("inf"), -float("inf"), [], {}):
            with self.assertRaises(ValueError, msg=f"Should reject {bad!r}"):
                ManualCompensator(deadband_forward=bad)  # type: ignore[arg-type]
            with self.assertRaises(ValueError, msg=f"Should reject {bad!r} in from_dict"):
                ManualCompensator.from_dict({"forward_scale": bad})

        # Out-of-bounds rejection for every group
        out_of_bounds_cases = [
            {"deadband_forward": -0.01},
            {"deadband_cw": MAX_DEADBAND + 0.01},
            {"trim_deg": -(MAX_TRIM_DEG + 0.1)},
            {"trim_deg": MAX_TRIM_DEG + 0.1},
            {"cross_forward": MAX_CROSS_TRIM + 0.01},
            {"cross_right": -(MAX_CROSS_TRIM + 0.01)},
            {"spin_trim": MAX_SPIN_TRIM + 0.01},
            {"forward_scale": MIN_SCALE - 0.01},
            {"left_scale": MAX_SCALE + 0.01},
            {"turn_ccw_scale": 0.0},
            {"turn_cw_scale": 2.5},
            {"lag_ms": -1.0},
            {"lag_ms": MAX_LAG_MS + 1.0},
            {"unknown_future_param": 1.0},
        ]
        for bad_dict in out_of_bounds_cases:
            with self.assertRaises(ValueError, msg=f"Should reject {bad_dict!r}"):
                ManualCompensator.from_dict(bad_dict)

        # Runtime command call rejects bool/NaN/inf inputs cleanly
        comp = ManualCompensator()
        with self.assertRaises(ValueError):
            comp(True, 0.0, 0.0)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            comp(float("nan"), 0.0, 0.0)


if __name__ == "__main__":
    unittest.main()
