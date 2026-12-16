# Student Robot Motion Calibration Guide (Stage 1)

Every physical 3-omniwheel XRP robot exhibits individual electro-mechanical quirks—motor and omniwheel static friction on gentle commands, carpet resistance, left/right motor thrust imbalance causing curved straight runs, omniwheel roller scrub pulling sideways, clockwise vs. counter-clockwise spin asymmetry, and vision-to-Bluetooth loop delay causing braking overshoot. Carrying a soccer ball on the dribbler adds front ball resistance and 4th dribbler motor current draw, changing those characteristics between free running and dribbling.

This guide covers **Stage 1 Per-Robot Manual Motion Calibration** on the **Robots** page (`uv run robocup-web` → **Robots** → **Motion calibration: Manual tune**) and via the CLI (`python -m laptop <ROBOT> --sim <ID> --calibrate [--condition unloaded|with_ball]`).

---

## 0. Mandatory Hardware Pre-Check Before Software Calibration

Before adjusting any software parameter:

1. **Inspect and straighten the overhead AprilTag by hand:** Verify the AprilTag plate sits flat and its forward arrow points squarely along the dribbler centerline. Straighten visibly skewed tags physically first (and verify the tracker's global heading offset) rather than masking a large mounting error with software trim.
2. **Check battery charge, motor wiring, and set screws:** Drive on charged batteries (not USB power alone) and verify `Motor L` (front-left, `300°`), `Motor R` (front-right, `60°`), `Motor 4` (rear, `180°`), and the 4th dribbler motor pass `firmware/motor_test.py`.

---

## 1. Operating Scenarios (`UC1a`–`UC6b`) & Dual-Condition Profiles (`REQ-7.4`)

Each robot stores **two independent calibration parameter sets** in `robot/profiles/<robot>/calibration.json`:

- **`Unloaded (a)` (`unloaded`)** — Free-running motion without possession of the ball.
- **`With ball (b)` (`with_ball`)** — Dribbling / ball-carrying motion with the ball engaged on the front dribbler.

Switching between **Unloaded (a)** and **With ball (b)** on the **Robots** page immediately activates that condition's saved `ManualCompensator` and syncs its look-ahead `lag_ms` to the simulator bridge—without overwriting the other condition's saved parameters. Switching **Motion calibration** to **Off** bypasses compensation while preserving both saved profiles on disk.

| Use Case | Unloaded `(a)` | With Ball `(b)` | Motion Exercise | Failure Modes | Target Groups |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **UC1** Low-Speed Start | `UC1a` Low-speed start (unloaded) | `UC1b` Low-speed start (with ball) | Gentle pull-away nudges (`0.05–0.20` command) across forward, reverse, strafe, and spin | `FM-1` | **G1** |
| **UC2** Straight Drive | `UC2a` Forward / reverse / strafe (unloaded) | `UC2b` Forward / reverse / strafe (with ball) | Pure straight translation (`forward` `±u` or `left` `±u`) over `1.0–1.5 m` | `FM-2`, `FM-3`, `FM-4`, `FM-5` | **G2**, **G3**, **G4** |
| **UC3** Turn in Place | `UC3a` CW / CCW spin (unloaded) | `UC3b` CW / CCW spin (with ball) | Pure rotational spin (`turn` `+u` CCW and `-u` CW, `forward = 0, left = 0`) | `FM-1`, `FM-5`, `FM-6` | **G1**, **G4** |
| **UC4** Turn While Moving | `UC4a` Multi-axis motion (unloaded) | `UC4b` Multi-axis motion (with ball) | Simultaneous translation + rotation `(forward, left, turn)` along curved paths | `FM-5`, `FM-7 (auto)` | **F5 (Auto)**, **G4 (with ball)** |
| **UC5** Braking | `UC5a` Braking to target (unloaded) | `UC5b` Braking to target (with ball) | `Follow sim` closed-loop sprint-and-stop (`PD`, `MPC`, `Time-Optimal`) | `FM-5`, `FM-8`, `FM-9` | **G5** |
| **UC6** Hold Commanded Speed | `UC6a` Steady speed hold (unloaded) | `UC6b` Steady speed hold (with ball) | Sustained translation and rotation at commanded speed across robots / conditions | `FM-10` | **G4** |

---

## 2. Parameter Groups (`G1`–`G5`) & Auto Saturation Protection (`F5`)

Recommended tuning order: **G1 (Deadband) → G4 (Speed Scales) → G2 & G3 (Straight-Line & Spin Trims) → G5 (Braking Delay)**, first in **Unloaded (a)** and then in **With ball (b)**.

> **Pre-Test Parameter Note:** All numeric bounds, defaults, and step sizes below are **initial pre-test software settings** matched across the calibration engine and web UI, to be refined empirically after physical robot testing on the competition carpet.

| Group | Parameter Key (`calibration.json`) | UI Label | Physical Unit | Default | Unified Range | Step |
| :--- | :--- | :--- | :--- | :---: | :---: | :---: |
| **G1** Low-Speed Pull-Away (`REQ-1.1`, `REQ-1.2`) | `deadband_forward` | `Fwd +` | `%` PWM duty (`0–45%`) | `0.00` | `0.00–0.45` | `0.01` |
| **G1** Low-Speed Pull-Away | `deadband_backward` | `Back −` | `%` PWM duty (`0–45%`) | `0.00` | `0.00–0.45` | `0.01` |
| **G1** Low-Speed Pull-Away | `deadband_left` | `Left +` | `%` PWM duty (`0–45%`) | `0.00` | `0.00–0.45` | `0.01` |
| **G1** Low-Speed Pull-Away | `deadband_right` | `Right −` | `%` PWM duty (`0–45%`) | `0.00` | `0.00–0.45` | `0.01` |
| **G1** Low-Speed Pull-Away | `deadband_ccw` | `CCW +` | `%` PWM duty (`0–45%`) | `0.00` | `0.00–0.45` | `0.01` |
| **G1** Low-Speed Pull-Away | `deadband_cw` | `CW −` | `%` PWM duty (`0–45%`) | `0.00` | `0.00–0.45` | `0.01` |
| **G2** Straight-Line Trim (`REQ-2.1`) | `trim_deg` | `Steer trim (°)` | Degrees (`°`) | `0.0` | `-30.0–+30.0` | `0.5` |
| **G2** Cross-Translation (`REQ-2.3`) | `cross_forward` | `Cross Fwd` | Lateral / Fwd duty ratio | `0.00` | `-0.30–+0.30` | `0.01` |
| **G2** Cross-Translation | `cross_backward` | `Cross Back` | Lateral / Back duty ratio | `0.00` | `-0.30–+0.30` | `0.01` |
| **G2** Cross-Translation | `cross_left` | `Cross Left` | Longitudinal / Left duty ratio | `0.00` | `-0.30–+0.30` | `0.01` |
| **G2** Cross-Translation | `cross_right` | `Cross Right` | Longitudinal / Right duty ratio | `0.00` | `-0.30–+0.30` | `0.01` |
| **G3** Counter-Spin Trim (`REQ-2.2`) | `spin_trim` | `Spin trim` | Turn / translation ratio | `0.00` | `-0.50–+0.50` | `0.01` |
| **G4** Speed Response (`REQ-4.1`) | `forward_scale` | `Fwd scale` | Gain multiplier (`×`) | `1.00` | `0.10–2.00` | `0.02` |
| **G4** Speed Response (`REQ-4.2`) | `left_scale` | `Strafe scale` | Gain multiplier (`×`) | `1.00` | `0.10–2.00` | `0.02` |
| **G4** Spin Response (`REQ-3.1`) | `turn_ccw_scale` | `Turn CCW scale` | Gain multiplier (`×`) | `1.00` | `0.10–2.00` | `0.02` |
| **G4** Spin Response (`REQ-3.1`) | `turn_cw_scale` | `Turn CW scale` | Gain multiplier (`×`) | `1.00` | `0.10–2.00` | `0.02` |
| **G5** Dynamic Look-Ahead (`REQ-6.1`, `REQ-6.2`) | `lag_ms` | `Delay (ms)` | Milliseconds (`ms`) | `0.0` | `0–300` | `10` |

- **Zero-Command & Secondary-Trim Guarantees:**
  - `u == 0` always outputs strictly `0.0` (`REQ-1.2`), so nonzero deadbands never cause idle creep.
  - Secondary trims (`cross_*` and `spin_trim`) are added **after** primary-axis deadband lifting (`REQ-2.2`, `REQ-2.3`), so small drift/yaw trims remain smooth and proportional without jumping across the perpendicular axis's pull-away deadband.
  - **F5 Auto 3-Wheel Anti-Saturation (`REQ-5.1`, `REQ-5.2`):** Whenever 2 or more compensated axes are active and peak effort across the `(300°, 60°, 180°)` omniwheels exceeds `1.0`, `ManualCompensator` scales `(forward, left, turn)` down by the same factor `1 / peak` to preserve heading and turn-to-translation ratio.

---

## 3. Complete Symptom-to-Parameter Handbook (`FM-1`–`FM-10`)

| Failure Mode | Field Symptom & Scenarios | Physical Root Cause | Target Parameter(s) | Step-by-Step Tuning Procedure |
| :--- | :--- | :--- | :--- | :--- |
| **FM-1** Low-speed static friction stall & startup lurch | Motors hum or fail to move on gentle commands (`UC1a`, `UC1b`, `UC3a`), then lurch abruptly at higher stick deflection | Motor brush & omniwheel roller static friction, carpet resistance, and extra ball contact resistance | **G1** `deadband_forward`, `deadband_backward`, `deadband_left`, `deadband_right`, `deadband_ccw`, `deadband_cw` (`%`) | Command a gentle nudge (`~0.05–0.10`) in one direction at a time. Raise that direction's deadband by `+0.01` (`1%`) until the robot just breaks static friction smoothly without lurching (typical values: `0.10–0.20`). Verify releasing stick (`0.0`) stops all wheels completely. |
| **FM-2** Diagonal translation without rotation | Robot translates in a straight line without body spin, but every translation direction angles off-axis (`UC2a`) | Residual AprilTag heading offset (after straightening visibly skewed tag by hand) or uniform wheel-mount twist | **G2** `trim_deg` (`°`) | First straighten any visibly skewed AprilTag by hand. Then drive pure forward (`W`): if the path angles **left** without body spin, add **positive** `trim_deg` in `+0.5°` steps; if it angles **right**, use **negative** `trim_deg`. |
| **FM-3** Straight drive curves into an arc | Robot gradually rotates CCW or CW while commanded straight forward, and curves the opposite yaw sense in reverse (`UC2a`, `UC2b`) | Thrust mismatch between `Motor L` (`300°`) and `Motor R` (`60°`), asymmetric carpet drag, or off-center ball resistance | **G3** `spin_trim` | Drive `1 m` straight forward (`W`). If the nose curves **CCW (left)**, decrease `spin_trim` in `-0.01` steps (e.g. `-0.04` to `-0.10`); if it curves **CW (right)**, increase `spin_trim` (`+0.01` steps). Re-check reverse (`S`)—`spin_trim` automatically flips sign for `forward < 0`. |
| **FM-4** Orthogonal creep / lateral drift during straight drive or strafe | After `FM-2` and `FM-3` are tuned, pure forward/backward still crabs sideways or pure left/right strafe creeps fore/aft (`UC2a`) | Directional omniwheel roller scrub, carpet grain, or thrust imbalance between rear `Motor 4` (`180°`) and front pair (`Motor L/R`) | **G2** `cross_forward`, `cross_backward`, `cross_left`, `cross_right` | On forward (`W`), if the robot crabs **right**, increase `cross_forward` (`+0.01` adds `+left` duty); if **left**, decrease `cross_forward`. Repeat in reverse (`S`) with `cross_backward`. On left strafe (`A`), if it creeps **backward**, increase `cross_left` (`+0.01` adds `+forward` duty); repeat on right strafe (`D`) with `cross_right`. |
| **FM-5** Ball loss under strafe slip, turn centrifugal force, curved dribbling, or hard braking | Ball pops loose from the front dribbler during lateral strafing, sharp spins, curved dribbling, or abrupt stops (`UC2b`, `UC3b`, `UC4b`, `UC5b`) | Lateral roller slip, centrifugal ejection during high yaw rate, and ball forward momentum outrunning dribbler backspin | **G4** (`left_scale`, `turn_ccw_scale`, `turn_cw_scale` in `With ball (b)`) + **G5** (`lag_ms` in `With ball (b)`) | Select **With ball (b)**. Soften `left_scale` and `turn_ccw_scale` / `turn_cw_scale` in `-0.02×` steps until lateral/rotational acceleration keeps the ball seated, and raise `lag_ms` (`+10–30 ms`) so closed-loop braking begins earlier and gentler. |
| **FM-6** In-place spin rate offset or CW/CCW spin asymmetry | Pure spin (`Q` vs `E`) starts unevenly or spins noticeably faster in one direction than the other (`UC3a`) | Directional motor brush timing bias, asymmetric omniwheel roller scrub, and directional pull-away threshold differences | **G1** (`deadband_ccw`, `deadband_cw`) + **G4** (`turn_ccw_scale`, `turn_cw_scale`) | First match gentle spin pull-away with `deadband_ccw` and `deadband_cw` (`0.01` steps). Then compare 1 full turn CCW (`Q`) vs CW (`E`) at moderate speed and adjust `turn_ccw_scale` / `turn_cw_scale` in `0.02×` steps until CW and CCW spin rates match. |
| **FM-7** Multi-axis 3-wheel saturation path distortion | Simultaneous translation and rotation (`UC4a`, `UC4b`) saturates one motor at `100%` PWM and distorts the curved trajectory | Combined translation + spin wheel effort exceeding `1.0` on one of the `300°/60°/180°` omniwheels | **F5 Auto Guard** (`mixing_guard = True`, `wheel_peak`, no manual knob) | Handled automatically in `ManualCompensator`: when 2+ axes are active and peak wheel effort exceeds `1.0`, all three body commands scale down proportionally (`1 / peak`) to preserve path curvature and spin ratio. |
| **FM-8** Late braking overshoot from vision/BLE/motor loop delay | In closed-loop `Follow sim` sprints (`UC5a`), braking starts too late and the robot crosses past the target waypoint | End-to-end camera exposure + PhotonVision + ZMQ + Bluetooth + motor response dead-time (`~80–200 ms`) | **G5** `lag_ms` (`ms`) | In **Unloaded (a)** with `Follow sim` active, command a `1.5 m` sprint-and-stop on the Simulator page. Increase `Delay (ms)` in `+10 ms` steps until the controller's look-ahead pose triggers braking on time without crossing the target. |
| **FM-9** Endpoint coasting & hunting from chassis/ball inertia | Robot coasts past the stop zone or oscillates back-and-forth around the target, worsening when carrying a ball (`UC5a`, `UC5b`) | Unmodeled chassis translational inertia, low omniwheel rolling resistance on carpet, and added coupled ball momentum | **G5** `lag_ms` (`ms`, independent `unloaded` / `with_ball` profiles) | Fine-tune `lag_ms` separately in **Unloaded (a)** and **With ball (b)** (`10 ms` steps, capped at `300 ms`; `with_ball` typically needs `+20–40 ms` more lead than `unloaded`) so the robot settles cleanly inside the arrival threshold without hunting. |
| **FM-10** Overall speed mismatch across robots or slower speed with ball | Steady speed differs across robots on the same command, or drops noticeably when dribbling due to ball drag and 4th dribbler motor load (`UC6a`, `UC6b`) | Battery voltage sag, motor Kv tolerance, 4th dribbler motor current draw on the shared battery rail, and ball-carpet friction | **G4** `forward_scale`, `left_scale`, `turn_ccw_scale`, `turn_cw_scale` (`×`) | In **Unloaded (a)**, adjust `forward_scale`, `left_scale`, and `turn_*_scale` (`0.02×` steps) so robots hold consistent commanded speed. In **With ball (b)**, raise `forward_scale` (e.g. `1.10–1.25×`) to offset ball resistance and dribbler current draw. |

---

## 4. Scope Boundary Note

Stage 1 intentionally focuses on transparent, deterministic per-robot manual calibration (`G1`–`G5`), automatic 3-wheel saturation protection (`F5`), and dual-condition (`unloaded` / `with_ball`) profile management (`F7`). Camera-driven **Robot test** (`RobotTest` page) remains available as an independent diagnostic measurement tool; assistive automatic profile fitting and Stage 2 multi-robot tactical role presets are reserved for future extension.
