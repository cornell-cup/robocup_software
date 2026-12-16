"""Stage 1 per-robot manual motion calibration and closed-loop lead prediction.

Implements the five student-tunable calibration groups (`G1`–`G5`) plus the
automatic 3-wheel 120° omniwheel anti-saturation guard (`F1`–`F6`):

  - G1 Low-Speed Pull-Away (`F1` · `REQ-1.1`, `REQ-1.2`):
      6 directional minimum pull-away duty-cycle offsets (`deadband_forward`,
      `deadband_backward`, `deadband_left`, `deadband_right`, `deadband_ccw`,
      `deadband_cw`) mapping primary commands linearly onto `[d, 1.0]` while
      keeping zero strictly at `0.0`.
  - G2 Straight-Line Trim (`F2.1`, `F2.3` · `REQ-2.1`, `REQ-2.3`):
      2D body translation angle counter-rotation (`trim_deg`) and 4 directional
      perpendicular cross-translation ratios (`cross_forward`, `cross_backward`,
      `cross_left`, `cross_right`) applied after primary deadband lifting so
      secondary trims never trigger a deadband step jump.
  - G3 Straight-Run Counter-Spin (`F2.2` · `REQ-2.2`):
      Speed-proportional yaw counter-trim (`spin_trim`) flipping sign between
      forward and reverse translation without deadband-lifting zero-turn motion.
  - G4 Speed Response (`F3.1`, `F4.1`, `F4.2` · `REQ-3.1`, `REQ-4.1`, `REQ-4.2`):
      Independent axis and spin-direction gain multipliers (`forward_scale`,
      `left_scale`, `turn_ccw_scale`, `turn_cw_scale`) applied before deadband
      remapping.
  - F5 Auto-Executed 3-Wheel Anti-Saturation (`REQ-5.1`, `REQ-5.2`):
      Proportional scaling via `wheel_peak` across the `(300°, 60°, 180°)`
      omniwheels (`firmware/mixing.py`) whenever 2+ compensated axes are active.
  - G5 Braking Delay Look-Ahead (`F6` · `REQ-6.1`, `REQ-6.2`):
      Loop dead-time `lag_ms` (`latency_s = lag_ms / 1000.0`, capped at
      `MAX_LEAD_S = 0.30 s`) and `predict_pose` for closed-loop controllers.
"""
from __future__ import annotations

import math
from typing import Any

#: Mirrors WHEEL_ANGLES_DEG in firmware/mixing.py for the saturation guard.
#: A different wheel layout must be changed in BOTH places.
WHEEL_ANGLES_RAD = tuple(math.radians(a) for a in (300.0, 60.0, 180.0))

#: Maximum look-ahead prediction horizon (seconds) for closed-loop braking.
MAX_LEAD_S = 0.30

#: Supported Stage 1 operating conditions (`REQ-7.4`).
CONDITIONS = ("unloaded", "with_ball")

_UNSET = object()


def _wrap_rad(angle: float) -> float:
    """Wrap angle in radians into `[-pi, pi]`."""
    wrapped = ((angle + math.pi) % (2.0 * math.pi)) - math.pi
    return math.pi if wrapped == -math.pi and angle > 0.0 else wrapped


def _validate_param(name: str, val: Any, lo: float, hi: float) -> float:
    """Strictly validate a numeric calibration parameter (`REQ-7.1`)."""
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ValueError(f"{name} must be a finite number between {lo} and {hi}")
    fval = float(val)
    if not math.isfinite(fval) or not (lo <= fval <= hi):
        raise ValueError(f"{name} must be between {lo} and {hi}")
    return fval


def wheel_peak(forward: float, left: float, turn: float, rotation_gain: float = 1.0) -> float:
    """Peak normalized effort across the three 120° omniwheels (`firmware/mixing.py`).

    In `mixing.py`, vx is right-positive (-left) and vy is forward-positive.
    """
    vx = -left
    vy = forward
    return max(
        abs(-math.cos(a) * vx - math.sin(a) * vy + rotation_gain * turn)
        for a in WHEEL_ANGLES_RAD
    )


def predict_pose(
    x: float,
    y: float,
    theta: float,
    vx: float,
    vy: float,
    omega: float = 0.0,
    lead_s: float = 0.0,
    *,
    latency_s: float | None = None,
) -> tuple[float, float, float]:
    """Advance world-frame pose `(x, y, theta)` across loop dead-time `lead_s` (`REQ-6.2`).

    Returns `(x, y, theta)` unchanged when `lead_s <= 0` or non-finite, clamps
    `tau = min(MAX_LEAD_S, lead_s)`, and wraps predicted heading to `[-pi, pi]`.
    Accepts `latency_s` as a keyword alias for `lead_s`.
    """
    eff_lead = lead_s if latency_s is None else latency_s
    if (
        isinstance(eff_lead, bool)
        or not isinstance(eff_lead, (int, float))
        or not math.isfinite(eff_lead)
        or eff_lead <= 0.0
    ):
        return x, y, theta
    tau = min(float(eff_lead), MAX_LEAD_S)
    return x + vx * tau, y + vy * tau, _wrap_rad(theta + omega * tau)


class ManualCompensator:
    """Stage 1 student-tunable per-robot motion compensator (`F1`–`F6`).

    Parameters and engine safety bounds:
      - `deadband_forward`, `deadband_backward`, `deadband_left`, `deadband_right`,
        `deadband_ccw`, `deadband_cw` (`0.00..0.45`, default `0.00`): minimum
        pull-away PWM duty cycle per direction (`REQ-1.1`, `REQ-1.2`). Optional
        convenience `deadband` seeds any unspecified directional deadband.
      - `trim_deg` (`-30.0..+30.0`, default `0.0`): 2D translation counter-rotation
        angle in degrees (`REQ-2.1`).
      - `cross_forward`, `cross_backward`, `cross_left`, `cross_right`
        (`-0.30..+0.30`, default `0.00`): perpendicular duty-cycle ratio added per
        unit primary translation without deadband lifting (`REQ-2.3`).
      - `spin_trim` (`-0.50..+0.50`, default `0.00`): straight-run counter-spin
        trim scaled by translation speed and longitudinal sign (`REQ-2.2`).
      - `forward_scale`, `left_scale`, `turn_ccw_scale`, `turn_cw_scale`
        (`0.10..2.00`, default `1.00`): primary axis / spin gains (`REQ-3.1`,
        `REQ-4.1`, `REQ-4.2`). Optional convenience `turn_scale` seeds any
        unspecified directional turn scale.
      - `lag_ms` (`0.0..300.0`, default `0.0`): closed-loop look-ahead delay in
        milliseconds (`REQ-6.1`).
      - `mixing_guard` (`bool`, default `True`): 3-wheel proportional saturation
        protection when 2+ compensated axes are non-zero (`REQ-5.1`, `REQ-5.2`).
    """

    def __init__(
        self,
        *,
        deadband_forward: Any = _UNSET,
        deadband_backward: Any = _UNSET,
        deadband_left: Any = _UNSET,
        deadband_right: Any = _UNSET,
        deadband_ccw: Any = _UNSET,
        deadband_cw: Any = _UNSET,
        deadband: Any = _UNSET,
        trim_deg: Any = 0.0,
        cross_forward: Any = 0.0,
        cross_backward: Any = 0.0,
        cross_left: Any = 0.0,
        cross_right: Any = 0.0,
        spin_trim: Any = 0.0,
        forward_scale: Any = 1.0,
        left_scale: Any = 1.0,
        turn_ccw_scale: Any = _UNSET,
        turn_cw_scale: Any = _UNSET,
        turn_scale: Any = _UNSET,
        lag_ms: Any = 0.0,
        mixing_guard: bool = True,
    ) -> None:
        base_db = (
            0.0
            if deadband is _UNSET
            else _validate_param("deadband", deadband, 0.0, 0.45)
        )
        base_turn = (
            1.0
            if turn_scale is _UNSET
            else _validate_param("turn_scale", turn_scale, 0.10, 2.00)
        )
        if not isinstance(mixing_guard, bool):
            raise ValueError("mixing_guard must be a boolean")

        self.deadband_forward = _validate_param(
            "deadband_forward",
            base_db if deadband_forward is _UNSET else deadband_forward,
            0.0,
            0.45,
        )
        self.deadband_backward = _validate_param(
            "deadband_backward",
            base_db if deadband_backward is _UNSET else deadband_backward,
            0.0,
            0.45,
        )
        self.deadband_left = _validate_param(
            "deadband_left",
            base_db if deadband_left is _UNSET else deadband_left,
            0.0,
            0.45,
        )
        self.deadband_right = _validate_param(
            "deadband_right",
            base_db if deadband_right is _UNSET else deadband_right,
            0.0,
            0.45,
        )
        self.deadband_ccw = _validate_param(
            "deadband_ccw",
            base_db if deadband_ccw is _UNSET else deadband_ccw,
            0.0,
            0.45,
        )
        self.deadband_cw = _validate_param(
            "deadband_cw",
            base_db if deadband_cw is _UNSET else deadband_cw,
            0.0,
            0.45,
        )

        self.trim_deg = _validate_param("trim_deg", trim_deg, -30.0, 30.0)
        self.cross_forward = _validate_param("cross_forward", cross_forward, -0.30, 0.30)
        self.cross_backward = _validate_param("cross_backward", cross_backward, -0.30, 0.30)
        self.cross_left = _validate_param("cross_left", cross_left, -0.30, 0.30)
        self.cross_right = _validate_param("cross_right", cross_right, -0.30, 0.30)

        self.spin_trim = _validate_param("spin_trim", spin_trim, -0.50, 0.50)

        self.forward_scale = _validate_param("forward_scale", forward_scale, 0.10, 2.00)
        self.left_scale = _validate_param("left_scale", left_scale, 0.10, 2.00)
        self.turn_ccw_scale = _validate_param(
            "turn_ccw_scale",
            base_turn if turn_ccw_scale is _UNSET else turn_ccw_scale,
            0.10,
            2.00,
        )
        self.turn_cw_scale = _validate_param(
            "turn_cw_scale",
            base_turn if turn_cw_scale is _UNSET else turn_cw_scale,
            0.10,
            2.00,
        )

        self.lag_ms = _validate_param("lag_ms", lag_ms, 0.0, 300.0)
        self.mixing_guard = mixing_guard

    @property
    def latency_s(self) -> float:
        return self.lag_ms / 1000.0

    @classmethod
    def from_dict(cls, data: Any) -> "ManualCompensator":
        """Construct and strictly validate a `ManualCompensator` from a mapping (`REQ-7.1`)."""
        if not isinstance(data, dict):
            raise ValueError("calibration manual parameters must be a dict")
        try:
            return cls(**data)
        except TypeError as exc:
            raise ValueError(f"invalid calibration parameter: {exc}") from None

    def to_dict(self) -> dict[str, float]:
        return {
            "deadband_forward": round(self.deadband_forward, 4),
            "deadband_backward": round(self.deadband_backward, 4),
            "deadband_left": round(self.deadband_left, 4),
            "deadband_right": round(self.deadband_right, 4),
            "deadband_ccw": round(self.deadband_ccw, 4),
            "deadband_cw": round(self.deadband_cw, 4),
            "trim_deg": round(self.trim_deg, 2),
            "cross_forward": round(self.cross_forward, 4),
            "cross_backward": round(self.cross_backward, 4),
            "cross_left": round(self.cross_left, 4),
            "cross_right": round(self.cross_right, 4),
            "spin_trim": round(self.spin_trim, 4),
            "forward_scale": round(self.forward_scale, 4),
            "left_scale": round(self.left_scale, 4),
            "turn_ccw_scale": round(self.turn_ccw_scale, 4),
            "turn_cw_scale": round(self.turn_cw_scale, 4),
            "lag_ms": round(self.lag_ms, 1),
        }

    @staticmethod
    def _lift_deadband(value: float, d_pos: float, d_neg: float, weight: float = 1.0) -> float:
        """Map signed primary axis command linearly from `[d, 1.0]` (`REQ-1.2`).

        Note: Does not pre-clip `abs(value) > 1.0` when `scale > 1.0` so multi-axis
        commands preserve exact axis ratios into `mixing_guard` (`REQ-5.2`), while
        single-axis commands are clamped to `[-1.0, 1.0]` on output.
        """
        if abs(value) <= 1e-12:
            return 0.0
        d = d_pos if value > 0.0 else d_neg
        u = abs(value)
        if d <= 0.0:
            return math.copysign(u, value)
        mag = d * weight + (1.0 - d) * u
        return math.copysign(mag, value)

    def __call__(self, forward: float, left: float, turn: float) -> tuple[float, float, float]:
        for value in (forward, left, turn):
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or abs(value) > 1.0
            ):
                raise ValueError("commands must be finite numbers between -1 and 1")
        if forward == 0 and left == 0 and turn == 0:
            return (0.0, 0.0, 0.0)

        # 1. Counter-rotate 2D translation vector by -trim_deg (REQ-2.1)
        f_rot, l_rot = float(forward), float(left)
        if abs(self.trim_deg) > 1e-12 and (f_rot != 0.0 or l_rot != 0.0):
            rad = math.radians(-self.trim_deg)
            c, s = math.cos(rad), math.sin(rad)
            f_rot, l_rot = c * f_rot - s * l_rot, s * f_rot + c * l_rot

        # 2. Primary axis scaling (REQ-3.1, REQ-4.1, REQ-4.2) + deadband lift (REQ-1.2).
        # Projection weights (w_f, w_l) equal 1.0 on pure cardinal axes while
        # preserving exact 2D translation angle when trim_deg rotates a 1D command.
        f_scaled = f_rot * self.forward_scale
        l_scaled = l_rot * self.left_scale
        trans_norm = math.hypot(f_scaled, l_scaled)
        if trans_norm > 1e-12:
            w_f = abs(f_scaled) / trans_norm
            w_l = abs(l_scaled) / trans_norm
            f_base = self._lift_deadband(
                f_scaled, self.deadband_forward, self.deadband_backward, w_f
            )
            l_base = self._lift_deadband(
                l_scaled, self.deadband_left, self.deadband_right, w_l
            )
        else:
            f_base = 0.0
            l_base = 0.0

        t_raw = float(turn)
        if abs(t_raw) > 1e-12:
            t_scale = self.turn_ccw_scale if t_raw > 0.0 else self.turn_cw_scale
            t_base = self._lift_deadband(
                t_raw * t_scale, self.deadband_ccw, self.deadband_cw
            )
        else:
            t_base = 0.0

        # 3. Secondary directional cross-translation trim WITHOUT deadband lift (REQ-2.3)
        u_f = min(1.0, abs(f_rot))
        u_l = min(1.0, abs(l_rot))
        l_cross = (
            self.cross_forward * u_f
            if f_rot > 1e-12
            else (self.cross_backward * u_f if f_rot < -1e-12 else 0.0)
        )
        f_cross = (
            self.cross_left * u_l
            if l_rot > 1e-12
            else (self.cross_right * u_l if l_rot < -1e-12 else 0.0)
        )
        f_cmd = f_base + f_cross
        l_cmd = l_base + l_cross

        # 4. Straight-run counter-spin trim WITHOUT deadband lift on zero turn (REQ-2.2)
        trans_mag = min(1.0, math.hypot(forward, left))
        if abs(self.spin_trim) > 1e-12 and trans_mag > 0.0:
            sign_dir = -1.0 if forward < 0.0 else 1.0
            t_cmd = t_base + self.spin_trim * trans_mag * sign_dir
        else:
            t_cmd = t_base

        # 5. Proportional 3-wheel omniwheel & BLE-axis anti-saturation guard (REQ-5.1, REQ-5.2)
        active_axes = sum(1 for v in (f_cmd, l_cmd, t_cmd) if abs(v) > 1e-9)
        if self.mixing_guard and active_axes >= 2:
            peak = max(wheel_peak(f_cmd, l_cmd, t_cmd), abs(f_cmd), abs(l_cmd), abs(t_cmd))
            if peak > 1.0:
                f_cmd, l_cmd, t_cmd = f_cmd / peak, l_cmd / peak, t_cmd / peak

        return (
            max(-1.0, min(1.0, f_cmd)),
            max(-1.0, min(1.0, l_cmd)),
            max(-1.0, min(1.0, t_cmd)),
        )
