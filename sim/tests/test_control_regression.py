"""Stage 1 3-omniwheel Pymunk physics & closed-loop controller regression suite.

Exercises `ManualCompensator` (`G1`-`G5` + `F5` 3-wheel saturation guard) and
`robot_node.RobotController` (`latency_s` -> `predict_pose` look-ahead) on
`PymunkWorld`'s 3-wheel omniwheel rigid-body physics (`F = ma`, `tau = I * alpha`)
under controlled synthetic hardware faults:

  - `COMPOSITE_FLAW` (Unloaded): wheel gains `(1.0, 0.74, 0.92)`, per-wheel
    Coulomb stiction `0.14`, AprilTag mount twist `+5.0 deg`, loop lag `0.12 s`.
  - `WITH_BALL_FLAW` (Dribbling): adds front ball drag (`0.80x` longitudinal
    efficiency), higher forward pull-away stiction (`0.20`), and asymmetric CW
    pivot drag (`0.82x` CW vs `1.00x` CCW).
"""

from __future__ import annotations

import json
import math
import sys
import unittest
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SIM_DIR = Path(__file__).resolve().parents[1]
ROBOT_DIR = SIM_DIR.parent / "robot"
for _p in (str(SIM_DIR), str(ROBOT_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import config as sim_config  # noqa: E402
import pymunk_world  # noqa: E402
import robot_node  # noqa: E402
from laptop.calibration import ManualCompensator, wheel_peak  # noqa: E402
from laptop.protocol import body_axes  # noqa: E402

COMMAND_TIMEOUT_S = 0.25
TAG_ID = 7


@dataclass
class SyntheticHardwareFlaw:
    """Controlled synthetic electro-mechanical fault injected into 3-wheel physics."""

    name: str = "nominal"
    wheel_gains: tuple[float, float, float] = (1.0, 1.0, 1.0)
    wheel_deadband: float = 0.0
    directional_deadbands: tuple[float, float, float, float, float, float] | None = None
    tag_twist_deg: float = 0.0
    lag_s: float = 0.0
    forward_drag_gain: float = 1.0
    cw_spin_drag_gain: float = 1.0
    cross_crab_fwd: float = 0.0

    def apply_body(self, forward: float, left: float, turn: float) -> tuple[float, float, float]:
        f, l, t = forward, left, turn
        if self.directional_deadbands is not None:
            df_p, df_n, dl_p, dl_n, dt_p, dt_n = self.directional_deadbands
            df = df_p if f >= 0.0 else df_n
            dl = dl_p if l >= 0.0 else dl_n
            dt = dt_p if t >= 0.0 else dt_n
            f = 0.0 if abs(f) <= df else math.copysign((abs(f) - df) / (1.0 - df), f)
            l = 0.0 if abs(l) <= dl else math.copysign((abs(l) - dl) / (1.0 - dl), l)
            t = 0.0 if abs(t) <= dt else math.copysign((abs(t) - dt) / (1.0 - dt), t)
        if f != 0.0:
            f *= self.forward_drag_gain
        if f > 0.0 and self.cross_crab_fwd != 0.0:
            l += self.cross_crab_fwd * abs(f)
        if t < 0.0:
            t *= self.cw_spin_drag_gain
        return f, l, t

    def apply_wheels(self, wheels: list[float]) -> list[float]:
        out: list[float] = []
        d = self.wheel_deadband
        for w, g in zip(wheels, self.wheel_gains):
            if d > 0.0:
                w_eff = 0.0 if abs(w) <= d else math.copysign((abs(w) - d) / (1.0 - d), w)
            else:
                w_eff = w
            out.append(w_eff * g)
        return out


class SimTestRig:
    """Headless `PymunkWorld` 3-omniwheel physics test rig with delay buffer."""

    def __init__(self, flaw: SyntheticHardwareFlaw | None = None, compensator: Any = None) -> None:
        self.flaw = flaw or SyntheticHardwareFlaw()
        self.compensator = compensator
        self.name = self.flaw.name
        self.world = pymunk_world.PymunkWorld()
        w, h = sim_config.FIELD_W, sim_config.FIELD_H
        self.field = {"width": w, "height": h, "x0": 0.0, "y0": 0.0}
        body = self.world.robots[0]
        body.position, body.angle = (w / 2, h / 2), 0.0
        for i, other in enumerate(self.world.robots[1:], 1):
            other.position = (w * i / len(self.world.robots), 0.2)
        self.world.reset_ball((0.3, h - 0.3))

        self._t = 0.0
        self._ahead = 0.0
        self._cmd = (0.0, 0.0, 0.0)
        self._last_drive: float | None = None
        self._history: list[tuple[float, tuple[float, float, float] | None]] = []
        self._n = 0
        self._doc = self._capture()

    def sleep(self, dt: float) -> None:
        self._ahead += dt
        while self._ahead >= sim_config.DT / 2:
            self._step()
            self._ahead -= sim_config.DT

    def _step(self) -> None:
        lag = max(0.0, self.flaw.lag_s)
        if lag > 0.0:
            cutoff = self._t - lag
            while len(self._history) >= 2 and self._history[1][0] <= cutoff:
                self._history.pop(0)
            active_t, active_cmd = (
                self._history[0]
                if (self._history and self._history[0][0] <= cutoff)
                else (None, None)
            )
            fresh = (
                active_cmd is not None
                and active_t is not None
                and (cutoff - active_t) <= COMMAND_TIMEOUT_S
            )
            f, l, t = active_cmd if fresh else (0.0, 0.0, 0.0)
        else:
            fresh = self._last_drive is not None and (self._t - self._last_drive) <= COMMAND_TIMEOUT_S
            f, l, t = self._cmd if fresh else (0.0, 0.0, 0.0)

        if self.compensator is not None and fresh:
            f, l, t = self.compensator(f, l, t)

        # Rotate body command into physical chassis frame when AprilTag has residual twist
        twist_rad = math.radians(self.flaw.tag_twist_deg)
        if twist_rad != 0.0 and (f != 0.0 or l != 0.0):
            c, s = math.cos(twist_rad), math.sin(twist_rad)
            f, l = f * c - l * s, f * s + l * c

        f, l, t = self.flaw.apply_body(f, l, t)
        w = t * sim_config.FIELD_SCALE / sim_config.WHEEL_DISTANCE
        wheels = self.flaw.apply_wheels(robot_node._inverse_kinematics(f, l, w))
        self.world.step({0: wheels})
        self._t += sim_config.DT
        self._doc = self._capture()

    def _capture(self) -> dict[str, Any]:
        body = self.world.robots[0]
        self._n += 1
        return {
            "t_tags": self._t,
            "t_capture": self._t,
            "t_publish": self._t,
            "field": self.field,
            "tags": [
                {
                    "id": TAG_ID,
                    "x": body.position.x,
                    "y": body.position.y,
                    "theta_deg": math.degrees(body.angle),
                    "visible": True,
                }
            ],
        }

    def drive(self, name: str, axes: Any, buttons: Any) -> None:
        cmd = (-axes[1], -axes[0], -axes[2])
        self._cmd = cmd
        self._last_drive = self._t
        if self.flaw.lag_s > 0.0:
            self._history.append((self._t, cmd))

    def stop(self, name: str) -> None:
        self._last_drive = None
        if self.flaw.lag_s > 0.0:
            self._history.append((self._t, None))

    def snapshot(self) -> dict[str, Any]:
        return {"up": True, "age_s": 0.0, "n": self._n, "doc": self._doc}


def run_open_loop(
    flaw: SyntheticHardwareFlaw,
    compensator: Any,
    cmd: tuple[float, float, float],
    duration_s: float = 1.2,
) -> dict[str, float]:
    rig = SimTestRig(flaw, compensator)
    b = rig.world.robots[0]
    x0, y0, a0 = b.position.x, b.position.y, b.angle
    steps = int(round(duration_s / 0.04))
    for _ in range(steps):
        rig.drive("test", body_axes(*cmd), ())
        rig.sleep(0.04)
    dx = b.position.x - x0
    dy = b.position.y - y0
    da_deg = math.degrees(b.angle - a0)
    return {
        "dx": dx,
        "dy": dy,
        "dist": math.hypot(dx, dy),
        "heading_deg": math.degrees(math.atan2(dy, dx)) if math.hypot(dx, dy) > 1e-4 else 0.0,
        "yaw_change_deg": da_deg,
        "abs_yaw_deg": abs(da_deg),
    }


class Stage1OmniCalibrationRegressionTest(unittest.TestCase):
    """End-to-end Stage 1 physics regression suite (`REQ-1.1`..`REQ-6.2`, `REQ-7.4`)."""

    BENCHMARKS: dict[str, Any] = {}

    @classmethod
    def setUpClass(cls) -> None:
        # Unloaded composite flaw: weak wheel 1 (0.74) vs wheel 2 (0.92), wheel stiction 0.16,
        # +5.0 deg tag/mount skew, +0.06 lateral crabbing on forward, 120 ms loop lag.
        cls.composite_flaw = SyntheticHardwareFlaw(
            name="CompositeFlaw_Unloaded",
            wheel_gains=(1.0, 0.74, 0.92),
            wheel_deadband=0.16,
            tag_twist_deg=5.0,
            cross_crab_fwd=-0.06,
            lag_s=0.12,
        )
        # Stage 1 ManualCompensator tuned for `CompositeFlaw_Unloaded`
        cls.unloaded_comp = ManualCompensator(
            deadband_forward=0.19,
            deadband_backward=0.19,
            deadband_left=0.17,
            deadband_right=0.17,
            deadband_ccw=0.17,
            deadband_cw=0.17,
            trim_deg=5.0,
            cross_forward=0.06,
            spin_trim=-0.089,
            forward_scale=1.16,
            left_scale=1.06,
            turn_ccw_scale=1.08,
            turn_cw_scale=1.08,
            lag_ms=130.0,
        )

        # Ball-carrying flaw (`with_ball`): higher forward stiction, 0.80x drag, CW spin drag 0.78x
        cls.with_ball_flaw = SyntheticHardwareFlaw(
            name="WithBall_Dribble",
            directional_deadbands=(0.22, 0.14, 0.18, 0.18, 0.15, 0.22),
            forward_drag_gain=0.80,
            cw_spin_drag_gain=0.78,
            lag_s=0.15,
        )
        cls.with_ball_comp = ManualCompensator(
            deadband_forward=0.23,
            deadband_backward=0.15,
            deadband_left=0.19,
            deadband_right=0.19,
            deadband_ccw=0.16,
            deadband_cw=0.23,
            forward_scale=1.25,
            left_scale=1.00,
            turn_ccw_scale=1.00,
            turn_cw_scale=1.28,
            lag_ms=150.0,
        )

    @classmethod
    def tearDownClass(cls) -> None:
        if cls.BENCHMARKS:
            print("\n=== STAGE 1 PYMUNK PHYSICS BENCHMARKS ===")
            print(json.dumps(cls.BENCHMARKS, indent=2))

    def test_g1_six_direction_deadband_wakeup_and_zero_stop(self) -> None:
        # Zero command never creeps even with nonzero deadbands
        idle = run_open_loop(self.with_ball_flaw, self.with_ball_comp, (0.0, 0.0, 0.0), 1.0)
        self.assertLess(idle["dist"], 1e-5)
        self.assertLess(idle["abs_yaw_deg"], 1e-4)

        # Gentle 0.12 command stalls completely uncalibrated on all 6 directions,
        # and wakes up cleanly with Stage 1 6-direction deadband compensation
        probes = {
            "forward": (0.12, 0.0, 0.0),
            "backward": (-0.12, 0.0, 0.0),
            "left": (0.0, 0.12, 0.0),
            "right": (0.0, -0.12, 0.0),
            "spin_ccw": (0.0, 0.0, 0.12),
            "spin_cw": (0.0, 0.0, -0.12),
        }
        g1_metrics = {}
        for label, cmd in probes.items():
            raw = run_open_loop(self.with_ball_flaw, None, cmd, 1.0)
            cal = run_open_loop(self.with_ball_flaw, self.with_ball_comp, cmd, 1.0)
            if "spin" in label:
                self.assertLess(raw["abs_yaw_deg"], 0.1, msg=label)
                self.assertGreater(cal["abs_yaw_deg"], 12.0, msg=label)
                g1_metrics[label] = {
                    "raw_deg": round(raw["abs_yaw_deg"], 3),
                    "cal_deg": round(cal["abs_yaw_deg"], 2),
                }
            else:
                self.assertLess(raw["dist"], 0.003, msg=label)
                self.assertGreater(cal["dist"], 0.05, msg=label)
                g1_metrics[label] = {
                    "raw_m": round(raw["dist"], 4),
                    "cal_m": round(cal["dist"], 4),
                }
        self.__class__.BENCHMARKS["G1_deadband_wakeup"] = g1_metrics

    def test_g2_g3_straight_line_yaw_and_lateral_drift_cancellation(self) -> None:
        raw_fwd = run_open_loop(self.composite_flaw, None, (0.80, 0.0, 0.0), 1.32)
        cal_fwd = run_open_loop(self.composite_flaw, self.unloaded_comp, (0.80, 0.0, 0.0), 1.32)

        raw_rev = run_open_loop(self.composite_flaw, None, (-0.80, 0.0, 0.0), 1.32)
        cal_rev = run_open_loop(self.composite_flaw, self.unloaded_comp, (-0.80, 0.0, 0.0), 1.32)

        # Uncalibrated spins > 25 deg and drifts off-axis > 0.25 m over 1.2 s;
        # Stage 1 manual calibration slashes both yaw rotation and lateral drift by > 80%
        self.assertGreater(raw_fwd["abs_yaw_deg"], 25.0)
        self.assertLess(cal_fwd["abs_yaw_deg"], raw_fwd["abs_yaw_deg"] * 0.18)
        self.assertLess(abs(cal_fwd["dy"]), abs(raw_fwd["dy"]) * 0.20)

        # Reverse run also benefits from automatic spin_trim sign flip
        self.assertGreater(raw_rev["abs_yaw_deg"], 12.0)
        self.assertLess(cal_rev["abs_yaw_deg"], raw_rev["abs_yaw_deg"] * 0.25)

        self.__class__.BENCHMARKS["G2_G3_straight_run_1_2s"] = {
            "forward_raw_yaw_deg": round(raw_fwd["abs_yaw_deg"], 2),
            "forward_cal_yaw_deg": round(cal_fwd["abs_yaw_deg"], 2),
            "forward_yaw_reduction_pct": round(
                100.0 * (1.0 - cal_fwd["abs_yaw_deg"] / raw_fwd["abs_yaw_deg"]), 1
            ),
            "forward_raw_lat_drift_m": round(abs(raw_fwd["dy"]), 4),
            "forward_cal_lat_drift_m": round(abs(cal_fwd["dy"]), 4),
            "reverse_raw_yaw_deg": round(raw_rev["abs_yaw_deg"], 2),
            "reverse_cal_yaw_deg": round(cal_rev["abs_yaw_deg"], 2),
        }

    def test_g4_asymmetric_spin_and_with_ball_speed_recovery(self) -> None:
        nominal_fwd = run_open_loop(SyntheticHardwareFlaw(), None, (0.70, 0.0, 0.0), 1.20)
        ball_raw_fwd = run_open_loop(self.with_ball_flaw, None, (0.70, 0.0, 0.0), 1.35)
        ball_cal_fwd = run_open_loop(self.with_ball_flaw, self.with_ball_comp, (0.70, 0.0, 0.0), 1.35)

        # Ball drag slows uncalibrated robot significantly; with_ball profile restores sprint distance
        self.assertLess(ball_raw_fwd["dist"], nominal_fwd["dist"] * 0.72)
        self.assertLess(abs(ball_cal_fwd["dist"] - nominal_fwd["dist"]) / nominal_fwd["dist"], 0.08)

        # Asymmetric CW vs CCW spin under ball drag is equalized by turn_cw_scale / turn_ccw_scale
        raw_ccw = run_open_loop(self.with_ball_flaw, None, (0.0, 0.0, 0.65), 0.8)["abs_yaw_deg"]
        raw_cw = run_open_loop(self.with_ball_flaw, None, (0.0, 0.0, -0.65), 0.8)["abs_yaw_deg"]
        cal_ccw = run_open_loop(self.with_ball_flaw, self.with_ball_comp, (0.0, 0.0, 0.65), 0.8)["abs_yaw_deg"]
        cal_cw = run_open_loop(self.with_ball_flaw, self.with_ball_comp, (0.0, 0.0, -0.65), 0.8)["abs_yaw_deg"]

        raw_asym_pct = 100.0 * abs(raw_ccw - raw_cw) / max(raw_ccw, raw_cw)
        cal_asym_pct = 100.0 * abs(cal_ccw - cal_cw) / max(cal_ccw, cal_cw)
        self.assertGreater(raw_asym_pct, 22.0)
        self.assertLess(cal_asym_pct, 5.0)

        self.__class__.BENCHMARKS["G4_with_ball_and_spin_symmetry"] = {
            "nominal_fwd_m": round(nominal_fwd["dist"], 3),
            "ball_raw_fwd_m": round(ball_raw_fwd["dist"], 3),
            "ball_cal_fwd_m": round(ball_cal_fwd["dist"], 3),
            "raw_spin_asym_pct": round(raw_asym_pct, 1),
            "cal_spin_asym_pct": round(cal_asym_pct, 1),
        }

    def test_f5_multi_axis_saturation_guard_on_physics(self) -> None:
        # Boosted forward_scale (1.50x) on diagonal sprint pushes forward past [-1, 1] BLE ceiling
        # and 3-wheel effort past 1.0: without mixing_guard, forward clips at 1.0 while left stays
        # unclipped, distorting the physical trajectory angle on PymunkWorld!
        guarded = ManualCompensator(forward_scale=1.50, left_scale=1.00, turn_ccw_scale=1.10, mixing_guard=True)
        unguarded = ManualCompensator(forward_scale=1.50, left_scale=1.00, turn_ccw_scale=1.10, mixing_guard=False)

        diag_cmd = (0.92, 0.65, 0.0)
        ref_cmd = (0.92 * 1.50 * 0.50, 0.65 * 1.00 * 0.50, 0.0)
        ref_run = run_open_loop(SyntheticHardwareFlaw(), None, ref_cmd, 0.80)
        guard_run = run_open_loop(SyntheticHardwareFlaw(), guarded, diag_cmd, 0.80)
        clip_run = run_open_loop(SyntheticHardwareFlaw(), unguarded, diag_cmd, 0.80)

        # Also check 3-axis (forward + left + turn) peak stays strictly <= 1.0 and preserves ratios
        f3, l3, t3 = guarded(0.90, 0.55, 0.50)
        self.assertAlmostEqual(wheel_peak(f3, l3, t3), 1.0, places=5)
        self.assertAlmostEqual(l3 / f3, (0.55 * 1.00) / (0.90 * 1.50), places=5)
        self.assertAlmostEqual(t3 / f3, (0.50 * 1.10) / (0.90 * 1.50), places=5)

        guard_heading_err_deg = abs(guard_run["heading_deg"] - ref_run["heading_deg"])
        clip_heading_err_deg = abs(clip_run["heading_deg"] - ref_run["heading_deg"])

        self.assertGreater(clip_heading_err_deg, 5.0)
        self.assertLess(guard_heading_err_deg, 0.25)
        self.__class__.BENCHMARKS["F5_multi_axis_heading_distortion_deg"] = {
            "unguarded_heading_err_deg": round(clip_heading_err_deg, 2),
            "guarded_heading_err_deg": round(guard_heading_err_deg, 3),
            "three_axis_wheel_peak": round(wheel_peak(f3, l3, t3), 4),
        }

    def test_g5_closed_loop_controllers_with_predict_pose_latency_lead(self) -> None:
        """Exercises `robot_node.RobotController` (`latency_s` -> `predict_pose`) +
        `ManualCompensator` across all 3 controllers (`2005_INVERSION`, `MPC`, `2005_TIME_OPTIMAL`)
        under realistic 200 ms overhead-vision + BLE transport delay.
        """
        sprint_flaw = SyntheticHardwareFlaw(
            wheel_gains=(1.00, 0.74, 0.92),
            wheel_deadband=0.16,
            tag_twist_deg=5.0,
            lag_s=0.20,
            cross_crab_fwd=-0.06,
        )
        sprint_comp = ManualCompensator(
            deadband_forward=0.20,
            deadband_backward=0.20,
            deadband_left=0.18,
            deadband_right=0.18,
            deadband_ccw=0.18,
            deadband_cw=0.18,
            trim_deg=5.0,
            cross_forward=0.06,
            spin_trim=-0.089,
            forward_scale=1.18,
            left_scale=1.10,
            turn_ccw_scale=1.12,
            turn_cw_scale=1.12,
            lag_ms=200.0,
        )
        tau = sprint_comp.latency_s

        def run_approach(mode: str, use_calib: bool, use_lead: bool) -> tuple[float, float, float]:
            rig = SimTestRig(sprint_flaw, sprint_comp if use_calib else None)
            b = rig.world.robots[0]
            b.position = (2.0, 3.0)
            b.angle = 0.0
            b.velocity = (0.0, 0.0)
            b.angular_velocity = 0.0

            ctrl = robot_node.RobotController(0, mode=mode)
            ctrl.latency_s = tau if use_lead else 0.0
            target_x, target_y = 3.5, 3.0
            ctrl.set_target(target_x, target_y, mode=mode, target_angle=0.0)

            dt = 0.02
            prev = None
            vx_e, vy_e = 0.0, 0.0
            max_overshoot = 0.0
            ang_errs = []

            for k in range(int(4.5 / dt)):
                t_now = k * dt
                snap = rig.snapshot()["doc"]["tags"][0]
                ox, oy = float(snap["x"]), float(snap["y"])
                oa = math.radians(float(snap["theta_deg"]))
                if prev is not None:
                    vx_e = 0.6 * vx_e + 0.4 * ((ox - prev[1]) / dt)
                    vy_e = 0.6 * vy_e + 0.4 * ((oy - prev[2]) / dt)
                prev = (t_now, ox, oy)

                vx_b, vy_b, w_b = ctrl.compute_command(
                    {"x": ox, "y": oy, "vx": vx_e, "vy": vy_e, "angle": oa}
                )
                fc, lc, tc = robot_node._body_command(vx_b, vy_b, w_b)
                # Always transmit through the delayed BLE channel (including (0,0,0) braking)
                rig.drive("cl", body_axes(fc, lc, tc), ())
                rig.sleep(dt)

                if b.position.x > target_x:
                    max_overshoot = max(max_overshoot, b.position.x - target_x)
                if ctrl.target is not None:
                    ang_errs.append(
                        abs(math.degrees(((b.angle + math.pi) % (2 * math.pi)) - math.pi))
                    )

            final_err = math.hypot(b.position.x - target_x, b.position.y - target_y)
            mean_ang = sum(ang_errs) / max(1, len(ang_errs))
            return max_overshoot, final_err, mean_ang

        g5_summary = {}
        for mode in ("2005_INVERSION", "MPC", "2005_TIME_OPTIMAL"):
            raw_over, raw_fin, raw_ang = run_approach(mode, use_calib=False, use_lead=False)
            steady_over, steady_fin, _ = run_approach(mode, use_calib=True, use_lead=False)
            cal_over, cal_fin, cal_ang = run_approach(mode, use_calib=True, use_lead=True)

            # Look-ahead never increases overshoot vs no-lead, strictly reduces it when no-lead overshoots,
            # and significantly improves stopping accuracy vs uncalibrated hardware across all 3 controllers
            self.assertLessEqual(cal_over, steady_over, msg=mode)
            if steady_over > 0.005:
                self.assertLess(cal_over, steady_over, msg=mode)
            self.assertLess(cal_fin, raw_fin * 0.75, msg=mode)
            if mode == "2005_INVERSION":
                self.assertLess(cal_ang, raw_ang * 0.50, msg=mode)

            g5_summary[mode] = {
                "raw_overshoot_mm": round(raw_over * 1000.0, 1),
                "no_lead_overshoot_mm": round(steady_over * 1000.0, 1),
                "stage1_overshoot_mm": round(cal_over * 1000.0, 1),
                "raw_final_err_mm": round(raw_fin * 1000.0, 1),
                "no_lead_final_err_mm": round(steady_fin * 1000.0, 1),
                "stage1_final_err_mm": round(cal_fin * 1000.0, 1),
                "raw_mean_yaw_err_deg": round(raw_ang, 2),
                "stage1_mean_yaw_err_deg": round(cal_ang, 2),
            }
        self.__class__.BENCHMARKS["G5_closed_loop_1_5m_sprint_stop_200ms_lag"] = g5_summary


if __name__ == "__main__":
    unittest.main()
