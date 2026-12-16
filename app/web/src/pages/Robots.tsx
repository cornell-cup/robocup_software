import { useEffect, useState } from "react";
import { Card } from "../components/Card";
import { CommandReadout, driverOptions } from "../components/DriveCard";
import { Segmented } from "../components/Segmented";
import { api } from "../lib/api";
import { type Command, type Driver, SPEEDS, setDriver, setSpeed, useDriving } from "../lib/drive";
import { setRobots, useRobots } from "../lib/robots";
import { useSim } from "../lib/sim";
import { toasts } from "../lib/toast";
import type {
  CalibrationCondition,
  CalibrationMode,
  ManualCalibration,
  RealRobot,
  RealRobotsStatus,
} from "../lib/types";
import { useSavedState } from "../lib/useSavedState";
import "../styles/robots.css";

// Robots advertise only the first 8 characters of their name.
const NAME_LENGTH = 8;

type CalibrationDraft = Record<keyof ManualCalibration, string>;

interface FieldSpec {
  key: keyof ManualCalibration;
  label: string;
  unit: string;
  min: number;
  max: number;
  step: string;
}

const DEFAULT_MANUAL: ManualCalibration = {
  deadband_forward: 0.0,
  deadband_backward: 0.0,
  deadband_left: 0.0,
  deadband_right: 0.0,
  deadband_ccw: 0.0,
  deadband_cw: 0.0,
  trim_deg: 0.0,
  cross_forward: 0.0,
  cross_backward: 0.0,
  cross_left: 0.0,
  cross_right: 0.0,
  spin_trim: 0.0,
  forward_scale: 1.0,
  left_scale: 1.0,
  turn_ccw_scale: 1.0,
  turn_cw_scale: 1.0,
  lag_ms: 0.0,
};

const G1_DEADBAND_FIELDS: FieldSpec[] = [
  { key: "deadband_forward", label: "Fwd +", unit: "% duty (0.00–0.45)", min: 0.0, max: 0.45, step: "0.01" },
  { key: "deadband_backward", label: "Back −", unit: "% duty (0.00–0.45)", min: 0.0, max: 0.45, step: "0.01" },
  { key: "deadband_left", label: "Left +", unit: "% duty (0.00–0.45)", min: 0.0, max: 0.45, step: "0.01" },
  { key: "deadband_right", label: "Right −", unit: "% duty (0.00–0.45)", min: 0.0, max: 0.45, step: "0.01" },
  { key: "deadband_ccw", label: "CCW +", unit: "% duty (0.00–0.45)", min: 0.0, max: 0.45, step: "0.01" },
  { key: "deadband_cw", label: "CW −", unit: "% duty (0.00–0.45)", min: 0.0, max: 0.45, step: "0.01" },
];

const G2_STEER_FIELD: FieldSpec = {
  key: "trim_deg",
  label: "Steer trim (°)",
  unit: "°",
  min: -30.0,
  max: 30.0,
  step: "0.5",
};

const G2_CROSS_FIELDS: FieldSpec[] = [
  { key: "cross_forward", label: "Cross Fwd", unit: "ratio", min: -0.3, max: 0.3, step: "0.01" },
  { key: "cross_backward", label: "Cross Back", unit: "ratio", min: -0.3, max: 0.3, step: "0.01" },
  { key: "cross_left", label: "Cross Left", unit: "ratio", min: -0.3, max: 0.3, step: "0.01" },
  { key: "cross_right", label: "Cross Right", unit: "ratio", min: -0.3, max: 0.3, step: "0.01" },
];

const G3_SPIN_FIELD: FieldSpec = {
  key: "spin_trim",
  label: "Spin trim",
  unit: "ratio",
  min: -0.5,
  max: 0.5,
  step: "0.01",
};

const G4_SCALE_FIELDS: FieldSpec[] = [
  { key: "forward_scale", label: "Fwd scale", unit: "×", min: 0.1, max: 2.0, step: "0.02" },
  { key: "left_scale", label: "Strafe scale", unit: "×", min: 0.1, max: 2.0, step: "0.02" },
  { key: "turn_ccw_scale", label: "Turn CCW scale", unit: "×", min: 0.1, max: 2.0, step: "0.02" },
  { key: "turn_cw_scale", label: "Turn CW scale", unit: "×", min: 0.1, max: 2.0, step: "0.02" },
];

const G5_LAG_FIELD: FieldSpec = {
  key: "lag_ms",
  label: "Delay (ms)",
  unit: "ms",
  min: 0.0,
  max: 300.0,
  step: "10",
};

const ALL_FIELD_SPECS: FieldSpec[] = [
  ...G1_DEADBAND_FIELDS,
  G2_STEER_FIELD,
  ...G2_CROSS_FIELDS,
  G3_SPIN_FIELD,
  ...G4_SCALE_FIELDS,
  G5_LAG_FIELD,
];

function toDraftStrings(cal: ManualCalibration): CalibrationDraft {
  return {
    deadband_forward: String(cal.deadband_forward),
    deadband_backward: String(cal.deadband_backward),
    deadband_left: String(cal.deadband_left),
    deadband_right: String(cal.deadband_right),
    deadband_ccw: String(cal.deadband_ccw),
    deadband_cw: String(cal.deadband_cw),
    trim_deg: String(cal.trim_deg),
    cross_forward: String(cal.cross_forward),
    cross_backward: String(cal.cross_backward),
    cross_left: String(cal.cross_left),
    cross_right: String(cal.cross_right),
    spin_trim: String(cal.spin_trim),
    forward_scale: String(cal.forward_scale),
    left_scale: String(cal.left_scale),
    turn_ccw_scale: String(cal.turn_ccw_scale),
    turn_cw_scale: String(cal.turn_cw_scale),
    lag_ms: String(cal.lag_ms),
  };
}

function parseValidatedManual(
  draft: CalibrationDraft,
): { ok: true; value: ManualCalibration } | { ok: false; error: string } {
  const parsed: Partial<ManualCalibration> = {};
  for (const spec of ALL_FIELD_SPECS) {
    const raw = (draft[spec.key] ?? "").trim();
    if (raw === "") {
      return { ok: false, error: `${spec.label} cannot be empty (${spec.min} to ${spec.max}).` };
    }
    const num = Number(raw);
    if (!Number.isFinite(num)) {
      return { ok: false, error: `${spec.label} must be a valid number (${spec.min} to ${spec.max}).` };
    }
    if (num < spec.min - 1e-9 || num > spec.max + 1e-9) {
      return {
        ok: false,
        error: `${spec.label} must be between ${spec.min} and ${spec.max} (${spec.unit}).`,
      };
    }
    parsed[spec.key] = num;
  }
  return { ok: true, value: parsed as ManualCalibration };
}

export interface CalibratePayload {
  mode?: CalibrationMode;
  condition?: CalibrationCondition;
  manual?: ManualCalibration;
}

export function Robots() {
  const { connected, robots, simUp } = useRobots();
  const { drivers, speed, pads, sent } = useDriving();
  const sim = useSim();
  const numSim = sim.world?.field?.num_robots ?? 6;
  const blueSize = sim.world?.field?.team_blue_size ?? 3;

  const [recent, setRecent] = useSavedState<string[]>("robots.recent", []);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [found, setFound] = useState<{ name: string; rssi: number }[] | null>(null);
  const [scanning, setScanning] = useState(false);

  async function call(path: string, body: unknown) {
    setBusy(true);
    try {
      const st = await api.post<RealRobotsStatus>(path, body);
      setRobots(st.robots, st.sim_up);
      return true;
    } catch (e) {
      toasts.error(e);
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function add(n: string) {
    n = n.trim();
    if (!n) return;
    if (await call("/robots/add", { name: n })) {
      setName("");
      setRecent((r) => [n, ...r.filter((x) => x !== n)].slice(0, 8));
    }
  }

  async function remove(n: string) {
    if (await call("/robots/remove", { name: n })) setDriver(n, "");
  }

  async function follow(n: string, simRobot: number | null) {
    if (await call("/robots/follow", { name: n, sim_robot: simRobot })) {
      if (simRobot !== null) setDriver(n, "");
    }
  }

  async function calibrate(n: string, opts: CalibratePayload) {
    await call("/robots/calibrate", { name: n, ...opts });
  }

  async function scan() {
    setScanning(true);
    try {
      setFound((await api.post<{ devices: { name: string; rssi: number }[] }>("/robots/scan")).devices);
    } catch (e) {
      toasts.error(e);
    } finally {
      setScanning(false);
    }
  }

  const notAdded = recent.filter((n) => !robots.some((r) => r.name === n));
  const named = found?.filter((d) => d.name !== "(no name)") ?? [];

  return (
    <div className="page robots-page">
      <section className="main-panel">
        <header className="robots-head">
          <h1>Robots</h1>
          <span className="muted">
            {!connected ? "Can't reach the app server"
              : robots.length === 0 ? "None added yet"
              : `${robots.filter((r) => r.connected).length} of ${robots.length} connected`}
          </span>
        </header>
        <div className="robot-list">
          {robots.length === 0 ? (
            <div className="robots-empty">
              <h3>No robots yet</h3>
              <p className="muted">
                Switch an XRP on (running <code>robot/firmware/robot.py</code>) and add it by its{" "}
                <code>ROBOT_NAME</code>, or scan for it. This computer needs Bluetooth on.
              </p>
            </div>
          ) : (
            robots.map((r) => (
              <RobotRow
                key={r.name}
                robot={r}
                driver={drivers[r.name] ?? ""}
                pads={pads}
                command={sent[r.name]}
                simUp={simUp}
                numSim={numSim}
                blueSize={blueSize}
                taken={new Set(robots.filter((o) => o.name !== r.name && o.follow !== null).map((o) => o.follow!))}
                busy={busy}
                onFollow={(rid) => follow(r.name, rid)}
                onCalibrate={(opts) => calibrate(r.name, opts)}
                onRemove={() => remove(r.name)}
              />
            ))
          )}
        </div>
      </section>

      <aside className="side">
        <Card title="Add a robot">
          <form className="stack" onSubmit={(e) => { e.preventDefault(); add(name); }}>
            <div className="row">
              <input className="input mono" style={{ flex: 3 }} placeholder="XRP-01" maxLength={NAME_LENGTH} value={name} onChange={(e) => setName(e.target.value)} />
              <button className="btn primary" type="submit" disabled={busy || !name.trim()}>Add</button>
            </div>
            {notAdded.length > 0 && (
              <div className="name-chips">
                {notAdded.map((n) => (
                  <button key={n} type="button" className="btn sm" disabled={busy} onClick={() => add(n)}>+ {n}</button>
                ))}
              </div>
            )}
            <button type="button" className="btn block" disabled={scanning} onClick={scan}>
              {scanning ? "Scanning…" : "Scan for robots nearby"}
            </button>
            {found && (
              named.length === 0 ? (
                <p className="note">Nothing with a name nearby. Is the robot on?</p>
              ) : (
                <ul className="found">
                  {named.map((d) => (
                    <li key={d.name}>
                      <span className="mono">{d.name}</span>
                      <span className="dim mono">{d.rssi} dBm</span>
                      <button
                        type="button"
                        className="btn sm"
                        disabled={busy || d.name.length > NAME_LENGTH || robots.some((r) => r.name === d.name)}
                        onClick={() => add(d.name)}
                      >
                        {robots.some((r) => r.name === d.name) ? "Added" : "Add"}
                      </button>
                    </li>
                  ))}
                </ul>
              )
            )}
            <small className="dim">
              Only one program can hold a robot's link: quit <code>python -m laptop</code> for a robot before adding it here.
            </small>
          </form>
        </Card>

        <Card title="Driving by hand">
          <div className="stack">
            <label className="field">
              <span>Keyboard speed</span>
              <Segmented options={SPEEDS} value={speed} onChange={setSpeed} />
            </label>
            <p className="keys">Keyboard: W A S D move, Q E turn, Space dribbler, 1–3 speed.</p>
            <p className="keys">
              Gamepad: left stick moves, right stick turns, A (Cross) runs the dribbler.{" "}
              {pads.some(Boolean) ? `${pads.filter(Boolean).length} connected.` : "None yet: press a button on one to show it here."}
            </p>
            <p className="note">
              The <a href="#/tracking">Tracking</a> page has a Drive card too, to drive while you watch the camera.
              Each robot stops by itself a quarter second after its driver goes quiet: a closed tab, a lost gamepad.
            </p>
          </div>
        </Card>

        <Card title="Following the sim" aside={simUp ? <><span className="dot ok" />Sim sending</> : <><span className="dot" />No sim</>}>
          <div className="stack">
            <p className="note">
              A following robot takes the commands the simulator computes for its sim robot: strategy, or a click or
              W A S D on the <a href="#/sim">Simulator</a> page.
            </p>
            <p className="note">
              It only moves while the camera sees it, so start the sim with robots from the <b>Live camera</b>, and give its
              tag to the same sim robot (<i>Tag → robot</i>). The tag's heading must point at the dribbler: set the
              tracker's heading offset if it doesn't.
            </p>
          </div>
        </Card>
      </aside>
    </div>
  );
}

function RobotRow({
  robot: r, driver, pads, command, simUp, numSim, blueSize, taken, busy, onFollow, onCalibrate, onRemove,
}: {
  robot: RealRobot;
  driver: Driver;
  pads: (string | null)[];
  command: Command | undefined;
  simUp: boolean;
  numSim: number;
  blueSize: number;
  taken: Set<number>;
  busy: boolean;
  onFollow: (rid: number | null) => void;
  onCalibrate: (opts: CalibratePayload) => void;
  onRemove: () => void;
}) {
  const following = r.follow !== null;
  const calMode: CalibrationMode = r.calibration_mode === "manual" ? "manual" : "off";
  const activeCond: CalibrationCondition = r.active_condition === "with_ball" ? "with_ball" : "unloaded";
  const savedActive: ManualCalibration =
    r.calibration_profiles?.[activeCond] ?? r.manual_calibration ?? DEFAULT_MANUAL;
  const serverSignature = `${activeCond}:${JSON.stringify(savedActive)}`;

  const [draft, setDraft] = useState<CalibrationDraft>(() => toDraftStrings(savedActive));

  useEffect(() => {
    setDraft(toDraftStrings(savedActive));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [serverSignature]);

  const link = r.connected ? "Connected"
    : r.state === "connecting" ? "Connecting…"
    : r.state === "retrying" ? "Not connected, retrying"
    : "Searching…";

  function updateField(key: keyof ManualCalibration, raw: string) {
    setDraft((prev) => ({ ...prev, [key]: raw }));
  }

  function handleApply() {
    const res = parseValidatedManual(draft);
    if (!res.ok) {
      toasts.push("error", res.error);
      return;
    }
    onCalibrate({ mode: "manual", condition: activeCond, manual: res.value });
  }

  function renderNumberField(spec: FieldSpec, minWidth = 84) {
    return (
      <label key={spec.key} style={{ flex: 1, minWidth }}>
        <small className="dim">{spec.label}</small>
        <input
          className="input mono"
          type="number"
          step={spec.step}
          min={spec.min}
          max={spec.max}
          value={draft[spec.key]}
          disabled={busy || r.testing}
          onChange={(e) => updateField(spec.key, e.target.value)}
        />
      </label>
    );
  }

  return (
    <article className={`robot-row${r.moving ? " moving" : ""}`}>
      <header>
        <span className={`dot${r.connected ? " ok" : r.error ? " red" : " warn pulse"}`} />
        <h2 className="mono">{r.name}</h2>
        <span className="muted">{link}</span>
        <button className="btn sm ghost" disabled={busy || r.testing} onClick={onRemove} title="Stop it and disconnect">Remove</button>
      </header>
      {r.error && !r.connected && <p className="note error">{r.error}</p>}
      {r.testing && (
        <p className="note">In a motion test: the <a href="#/robot-test">Robot test</a> page is driving it. Abort the test there to drive it here.</p>
      )}

      <Segmented
        options={[
          { value: "hand", label: "By hand", title: "Keyboard or gamepad on this page" },
          { value: "sim", label: "Follow sim", title: "Take the simulator's commands for one sim robot" },
        ]}
        value={following ? "sim" : "hand"}
        onChange={(v) => onFollow(v === "sim" ? (Array.from({ length: numSim }, (_, i) => i).find((i) => !taken.has(i)) ?? 0) : null)}
      />

      {following ? (
        <>
          <div className="sim-chips">
            {Array.from({ length: numSim }, (_, i) => (
              <button
                key={i}
                className={`sim-chip ${i < blueSize ? "blue" : "red"}${i === r.follow ? " on" : ""}`}
                disabled={busy || taken.has(i)}
                onClick={() => onFollow(i)}
                title={taken.has(i) ? "Another robot follows it" : `Follow sim robot ${i}`}
              >
                {i}
              </button>
            ))}
          </div>
          <p className="follow-state">
            {!simUp ? <><span className="dot" />Stopped: the simulator isn't running</>
              : r.tracked ? <><span className="dot ok" />Following sim robot {r.follow}: the camera sees it</>
              : <><span className="dot warn" />Stopped: the camera doesn't see sim robot {r.follow}</>}
          </p>
        </>
      ) : (
        <>
          <label className="field">
            <span>Driven by</span>
            <Segmented options={driverOptions(pads, driver)} value={driver} onChange={(d) => setDriver(r.name, d)} />
          </label>
          <CommandReadout command={command} driver={driver} />
        </>
      )}

      <div className="stack" style={{ marginTop: "0.35rem" }}>
        <label className="field">
          <span>Motion calibration</span>
          <Segmented
            options={[
              { value: "off", label: "Off", title: "Send raw uncalibrated commands (saved profiles are preserved)" },
              { value: "manual", label: "Manual tune", title: "Apply per-robot Stage 1 manual calibration (G1–G5)" },
            ]}
            value={calMode}
            onChange={(m) => {
              if (m === "off") onCalibrate({ mode: "off" });
              else onCalibrate({ mode: "manual", condition: activeCond });
            }}
          />
        </label>

        {calMode === "manual" && (
          <div
            className="stack"
            style={{
              gap: "0.55rem",
              padding: "0.6rem 0.7rem",
              borderRadius: 6,
              background: "rgba(255,255,255,0.03)",
            }}
          >
            <div className="row" style={{ justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "0.5rem" }}>
              <label className="field" style={{ margin: 0 }}>
                <span>Condition</span>
                <Segmented
                  options={[
                    { value: "unloaded", label: "Unloaded (a)", title: "Free-running calibration profile without ball" },
                    { value: "with_ball", label: "With ball (b)", title: "Dribbling / ball-carrying calibration profile" },
                  ]}
                  value={activeCond}
                  onChange={(c) => onCalibrate({ mode: "manual", condition: c as CalibrationCondition })}
                />
              </label>
              <small className="dim mono">
                Active [{activeCond === "with_ball" ? "With ball (b)" : "Unloaded (a)"}]:
                {" "}Fwd {savedActive.forward_scale.toFixed(2)}× · Strafe {savedActive.left_scale.toFixed(2)}×
                {" "}· CCW/CW {savedActive.turn_ccw_scale.toFixed(2)}/{savedActive.turn_cw_scale.toFixed(2)}×
                {" "}· Trim {savedActive.trim_deg.toFixed(1)}° · Spin {savedActive.spin_trim.toFixed(2)}
                {" "}· Lead {Math.round(savedActive.lag_ms)} ms
              </small>
            </div>

            <div className="stack" style={{ gap: "0.25rem" }}>
              <small className="dim">
                <b>G1 Low-Speed Start — Deadband</b> (%, 0.00–0.45 PWM duty, step 0.01; 0 stays strictly stopped)
              </small>
              <div className="row" style={{ gap: "0.45rem", flexWrap: "wrap" }}>
                {G1_DEADBAND_FIELDS.map((spec) => renderNumberField(spec, 78))}
              </div>
            </div>

            <div className="stack" style={{ gap: "0.25rem" }}>
              <small className="dim">
                <b>G2 Straight-Line Trim</b> (Steer −30.0°..+30.0° step 0.5°; Cross-translation −0.30..+0.30 step 0.01)
              </small>
              <div className="row" style={{ gap: "0.45rem", flexWrap: "wrap" }}>
                {renderNumberField(G2_STEER_FIELD, 96)}
                {G2_CROSS_FIELDS.map((spec) => renderNumberField(spec, 84))}
              </div>
            </div>

            <div className="stack" style={{ gap: "0.25rem" }}>
              <small className="dim">
                <b>G3 Straight-Run Rotation Trim</b> (−0.50..+0.50 turn ratio per unit speed, step 0.01)
              </small>
              <div className="row" style={{ gap: "0.45rem", flexWrap: "wrap" }}>
                {renderNumberField(G3_SPIN_FIELD, 120)}
              </div>
            </div>

            <div className="stack" style={{ gap: "0.25rem" }}>
              <small className="dim">
                <b>G4 Speed Response</b> (×, 0.10–2.00 gain multiplier, step 0.02, default 1.00×)
              </small>
              <div className="row" style={{ gap: "0.45rem", flexWrap: "wrap" }}>
                {G4_SCALE_FIELDS.map((spec) => renderNumberField(spec, 105))}
              </div>
            </div>

            <div className="stack" style={{ gap: "0.25rem" }}>
              <small className="dim">
                <b>G5 Dynamic Look-Ahead</b> (ms, 0–300 ms loop delay, step 10 ms; 3-wheel saturation guard active)
              </small>
              <div className="row" style={{ gap: "0.5rem", flexWrap: "wrap", alignItems: "flex-end" }}>
                {renderNumberField(G5_LAG_FIELD, 120)}
                <button
                  type="button"
                  className="btn sm"
                  disabled={busy || r.testing}
                  title="Load neutral uncalibrated values into the editor before clicking Apply"
                  onClick={() => setDraft(toDraftStrings(DEFAULT_MANUAL))}
                >
                  Reset defaults
                </button>
                <button
                  type="button"
                  className="btn sm primary"
                  disabled={busy || r.testing}
                  onClick={handleApply}
                >
                  Apply to {activeCond === "with_ball" ? "With ball (b)" : "Unloaded (a)"}
                </button>
              </div>
            </div>
          </div>
        )}
      </div>
    </article>
  );
}
