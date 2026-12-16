// Shapes the server sends. The world state is simulation_node's own message.

export interface FieldInfo {
  width: number;
  height: number;
  goal_y_min: number;
  goal_y_max: number;
  robot_radius: number;
  ball_radius: number;
  team_blue_size: number;
  num_robots: number;
  is_default: boolean;
}

export interface Robot {
  x: number;
  y: number;
  angle: number;
  vx?: number;
  vy?: number;
  stale?: boolean;
  source?: string;
  tag?: number | null;
}

export interface Ball {
  x: number;
  y: number;
  vx?: number;
  vy?: number;
  stale?: boolean;
  source?: string;
}

export interface Game {
  half: number;
  time_remaining: number;
  /** Seconds per half; missing from a sim older than the game controls. */
  half_duration?: number;
  paused?: boolean;
  half_over: boolean;
  phase: string;
  winner: "blue" | "red" | "draw" | null;
  ball_stuck_seq: number;
  ball_stuck_enabled: boolean;
}

export interface World {
  t: number;
  score: { blue: number; red: number };
  last_goal: { seq: number; team: string; score: { blue: number; red: number } } | null;
  game: Game;
  ball: Ball;
  robots: Record<string, Robot>;
  field?: FieldInfo;
  vision?: Record<string, any>;
}

/** What FieldView draws: a sim world, or one made from the tracker's output. */
export interface FieldScene {
  field?: FieldInfo;
  ball: Ball | null;
  robots: Record<string, Robot>;
}

export interface Controls {
  strategy: boolean;
  dribble: boolean;
  rl_kick: boolean;
}

/** A shape a team's code drew this frame (world.draw, strategy/core/drawing.py). Field metres. */
export type Shape = { color: string; robot?: number } & (
  | { kind: "point"; at: [number, number] }
  | { kind: "line" | "arrow"; from: [number, number]; to: [number, number] }
  | { kind: "circle"; at: [number, number]; radius: number }
  | { kind: "text"; at: [number, number]; text: string }
);
/** Colour ("blue" / "red") -> the shapes that team's code drew. */
export type Drawings = Record<string, Shape[]>;
/** Colour -> "robot 2" / "team" -> name -> value, from world.show(name, value). */
export type Shown = Record<string, Record<string, Record<string, string>>>;

export interface WorldMessage {
  type: "world";
  up: boolean;
  world: World | null;
  attackers: string[];
  drawings?: Drawings;
  shown?: Shown;
  controls: Controls;
  manual_error: string | null;
}

export type Mode = "pd" | "time" | "mpc";

/** Where a robot was last sent, drawn until it gets there. */
export interface Pin {
  robot: number;
  x: number;
  y: number;
  fromX: number | null;
  fromY: number | null;
  /** The controller's colour, as the pygame window drew its pin. */
  color: string;
}

export type SimCommand =
  | { type: "target"; robot: number; x: number; y: number; mode: Mode }
  | { type: "drive"; robot: number; vx: number; vy: number; w: number }      // field directions
  | { type: "drive"; robot: number; forward: number; left: number; w: number } // the robot's own frame
  | { type: "kick"; robot: number }
  | { type: "strategy" | "dribble" | "rl_kick" | "ball_stuck_reset"; enabled: boolean }
  | { type: "pause"; paused: boolean }
  | { type: "new_game" }
  | { type: "half_duration"; seconds: number };

export interface SimProcessStatus {
  running: boolean;
  pid: number | null;
  exit_code: number | null;
  options: {
    strategy?: boolean;
    color?: string;
    field?: number[] | null;
    vision?: string | null;
    /** Team files (the Code page) playing a side: { blue: "my_team.py" }. */
    teams?: Record<string, string>;
  };
}

export interface Detection {
  id: number;
  corners: number[][];
  center: number[];
}

export type CheckGrade = "PASS" | "WARN" | "FAIL" | "SKIP";

export interface CalibCheck {
  active: boolean;
  /** The last finished check, until another starts. */
  summary: {
    verdict: "PASS" | "WARN" | "FAIL";
    values: {
      pos_rms_mm: number;
      pos_max_mm: number;
      heading_max_deg: number;
      off_plane_median_mm: number;
      jitter_mm: number;
      detection_min_pct: number;
    };
    worst_point: number[];
    n_points: number;
    n_skipped: number;
    diagnosis: string[];
    report: string;
    checked_at: number;
  } | null;
  index?: number;
  total?: number;
  /** Field coordinates, metres, as the trackers report them. */
  targets?: number[][];
  /** The same spots in raw image pixels, for the overlay. */
  targets_px?: number[][] | null;
  count?: number;
  frames?: number;
  ready?: boolean;
  message?: string;
  live_mm?: number | null;
  placement?: string;
  results?: { x: number; y: number; skipped: boolean; err_mm: number | null; heading_err_deg: number | null; grade: CheckGrade }[];
}

export interface LensFit {
  rms_px: number;
  fx: number;
  fy: number;
  cx: number;
  cy: number;
  dist: number[];
}

/** PhotonVision's lens calibration next to a re-solve of its own snapshots. */
export interface LensReview {
  /** False when PhotonVision's settings aren't on this machine to read. */
  available: boolean;
  error?: string;
  camera?: string;
  size?: number[];
  snapshots?: number;
  photonvision?: LensFit;
  resolved?: LensFit;
  /** The re-solve is clearly better: worth installing. */
  better?: boolean;
  /** Board corners found in each ninth of the picture, top row first. */
  coverage?: number[][];
  missed?: string[];
}

export interface CalibStatus {
  state: "disconnected" | "connecting" | "connected" | "error";
  error: string | null;
  /** PhotonVision's cameras, when it has several and none was picked. */
  cameras: string[] | null;
  capturing: boolean;
  captured: number;
  setup: {
    tag_size: number;
    field: number[];
    layout: Record<string, number[]>;
    min_frames: number;
    max_frames: number;
    sequential: boolean;
    split?: number;
    part?: number;
    method?: "tags" | "one" | "click";
  } | null;
  /** Clicking the corners: each point's pixel on the still picture, or null. */
  clicks?: (number[] | null)[];
  /** Changes with each still picture taken to click on. */
  snapshot_id?: number;
  /** How many cameras share the field, and which section (1 = the -x end) this one covers. */
  split: number;
  part: number;
  /** Several cameras: every field_pose_<camera>.json saved so far. */
  saved_cameras?: { name: string; path: string; exists: boolean; field?: number[] | null; origin?: number[] | null; modified?: number; error?: string }[];
  /** Several cameras: whether those files share one field size and one origin. */
  cameras_agree?: { field: boolean; origin: boolean };
  /** Several cameras: the live overlap check. */
  overlap?: {
    cameras: string[];
    live: string[];
    tag_size: number;
    tag_height: number;
    tags: { id: number; apart_mm: number; n: number; now: Record<string, number[]> | null }[];
    worst_mm: number | null;
  };
  /** One tag at a time: where the capture is. */
  corners?: {
    index: number;
    total: number;
    count: number;
    per_corner: number;
    ready: boolean;
    status: "no_tag" | "several" | "at_previous" | "moving" | "capturing" | "ready" | "done" | null;
    captured: number[][];
  };
  rate: number;
  camera?: {
    name: string;
    size: number[];
    fx: number;
    /** How the resolution is known; "guessed" may well be wrong. */
    size_from?: "set" | "announced" | "remembered" | "guessed";
    source: string;
    stream: string | null;
    host: string | null;
  };
  detections: Detection[];
  result?: {
    from: "calibrated" | "saved";
    source: string;
    field: number[];
    origin: number[] | null;
    frames: number | null;
    rotation_spread_deg: number | null;
    translation_spread_mm: number | null;
    reproj_px: number | null;
    max_reproj_px: number | null;
    /** One tag at a time: how far each corner's tag lands from where it was put, mm. */
    fit_mm: (number | null)[] | null;
    camera_height_m: number;
  };
  overlay?: {
    outline: number[][][];
    centre_lines: number[][][];
    snaps: number[][];
    origin: number[];
    x_axis: number[];
    y_axis: number[];
  };
  /** The accuracy check (verify-calibration): one tag on 9 tape-measured spots. */
  check?: CalibCheck;
  saved: {
    path: string;
    exists: boolean;
    /** Several cameras and nothing connected: which file is unknown until a camera is. */
    needs_camera?: boolean;
    source?: string;
    field?: number[] | null;
    origin?: number[] | null;
    modified?: number;
    error?: string;
  };
  saved_to?: string;
}

export interface PhotonVisionStatus {
  folder: string;
  installed: boolean;
  jar: string | null;
  java: string | null;
  java_bundled: boolean;
  version: string | null;
  photonlibpy: string | null;
  version_mismatch: boolean;
  running: boolean;
  ours: boolean;
  exit_code: number | null;
  up: boolean;
  state: "running" | "external" | "starting" | "stopped";
  failure: string | null;
  setup_hints: string[];
  /** The right jar, or a Java of its own, is missing from the folder. */
  needs_download: boolean;
  /** Why this machine can't download PhotonVision, else null. */
  no_download: string | null;
  /** macOS: no released jar, so the download builds it from source instead. */
  from_source: boolean;
  install: {
    state: "idle" | "starting" | "working" | "done" | "error";
    step?: string | null;
    got?: number | null;
    total?: number | null;
    error?: string | null;
  };
  ui: string;
}

export interface BallStatus {
  state: "disconnected" | "connecting" | "connected" | "error";
  error: string | null;
  stream: { url: string; size: number[] } | null;
  profile: {
    name: string;
    radius_mm: number;
    note: string;
    threshold: number;
    s_min: number;
    h_spread: number;
    s_spread: number;
    sampled: boolean;
    sample_px: number;
    hue: number | null;
  };
  stats: { mask_pct?: number; blobs?: number; looks_right?: boolean };
  saved: {
    path: string;
    error?: string;
    profiles: {
      name: string;
      radius_mm: number;
      hue: number;
      threshold: number;
      s_min: number;
      created: string;
      note: string;
    }[];
  };
  saved_to?: string;
}

export interface SceneHues {
  bins: { h0: number; share: number }[];
  ball_hue: number | null;
}

/** One frame of track-combined's output (its build_state_doc). */
export interface TrackingDoc {
  t_capture: number;
  field: { width: number; height: number; x0: number; y0: number };
  tags: {
    id: number; x: number; y: number; theta_deg: number; speed: number;
    visible: boolean; lost?: boolean; inside?: boolean; age?: number;
  }[];
  ball: { x: number; y: number; z?: number; speed?: number; visible: boolean; grounded?: boolean; resting?: boolean } | null;
  stats: {
    fps?: number; latency_ms?: number; photon_latency_ms?: number;
    capture_dropped?: number; photon_skipped?: number; ball_dropouts?: number;
    /** What the tracker's keys have set (track-combined --control). */
    view?: { grid: boolean; trails: boolean; mask: boolean; mode: "floor" | "wall"; ball_min_conc: number };
    /** Several cameras: each one's own numbers. */
    cameras?: Record<string, { fps: number; photon_latency_ms: number; tags_seen: number[]; ball_visible: boolean }>;
    /** Several cameras: tag id -> metres apart the cameras put it, for tags two of them see. */
    camera_disagreement_m?: Record<string, number>;
  };
}

/** The tracker's newest output, as status's "live" and the tracking socket send it. */
export interface TrackingLive {
  up: boolean;
  age_s: number | null;
  n: number;
  doc: TrackingDoc | null;
}

export interface TrackingStatus {
  process: {
    running: boolean;
    pid: number | null;
    exit_code: number | null;
    options: { tag_size?: number; ball_profile?: string; recording?: string | null; synthetic_field?: boolean };
  };
  live: TrackingLive;
  /** Field calibrations in vision/calib the tracker can load. */
  field_poses: string[];
}

export interface Recording {
  name: string;
  path: string;
  size_kb: number;
  modified: number;
}

// ── real robots (Robots page) ───────────────────────────────────────────

export type CalibrationMode = "off" | "manual";
export type CalibrationCondition = "unloaded" | "with_ball";

export interface ManualCalibration {
  deadband_forward: number;
  deadband_backward: number;
  deadband_left: number;
  deadband_right: number;
  deadband_ccw: number;
  deadband_cw: number;
  trim_deg: number;
  cross_forward: number;
  cross_backward: number;
  cross_left: number;
  cross_right: number;
  spin_trim: number;
  forward_scale: number;
  left_scale: number;
  turn_ccw_scale: number;
  turn_cw_scale: number;
  lag_ms: number;
}

export interface RealRobot {
  name: string;
  /** the Bluetooth link: searching, connecting, connected, retrying */
  state: string;
  connected: boolean;
  error: string | null;
  /** the newest command is not "stopped" */
  moving: boolean;
  command_age_s: number | null;
  /** the sim robot it follows, or null when driven by hand */
  follow: number | null;
  /** following: whether the camera sees it right now (it only moves then) */
  tracked: boolean | null;
  /** under a motion test: nothing else may drive it */
  testing?: boolean;
  /** active Stage 1 calibration mode: off or manual student tuning */
  calibration_mode?: CalibrationMode;
  /** active operating condition profile: unloaded (a) or with_ball (b) */
  active_condition?: CalibrationCondition;
  /** active condition's saved manual tuning parameters */
  manual_calibration?: ManualCalibration | null;
  /** saved dual-condition parameter sets preserved on disk */
  calibration_profiles?: Record<CalibrationCondition, ManualCalibration>;
  /** active closed-loop look-ahead delay in ms when calibration_mode === "manual" */
  calibration_lag_ms?: number | null;
}

// ── motion tests (the Robot test page) ─────────────────────────────────────

export interface MotionTestInfo {
  name: string;
  label: string;
  spin: boolean;
  /** the way it drives in the robot's own frame: 0 forward, 90 left; null for a spin */
  direction_deg: number | null;
  /** +1 counter-clockwise, -1 clockwise, 0 straight */
  turn: number;
  distance_m: number;
  angle_deg: number;
}

export interface MotionCatalog {
  tests: MotionTestInfo[];
  speeds: number[];
  max_repeats: number;
}

/** [x, y, heading in degrees], field metres */
export type Pose = [number, number, number];

/** What one run measured (robot/laptop/motion_profile.py RunResult). */
export interface MotionResult {
  test: string;
  speed: number;
  moved: boolean;
  reaction_s: number | null;
  rise_s: number | null;
  rate: number | null;
  accel: number | null;
  along_m: number | null;
  drift_m: number | null;
  drift_per_m: number | null;
  direction_error_deg: number | null;
  heading_change_deg: number | null;
  max_deviation_m: number | null;
  coast_m: number | null;
  coast_s: number | null;
  longest_gap_s: number | null;
  notes: string[];
}

export type RunEnd = "reached" | "timeout" | "tag_lost" | "edge" | "no_room" | "aborted";

export interface MotionRecord {
  test: string;
  speed: number;
  repeat: number;
  ended: RunEnd | null;
  start: Pose | null;
  /** how old the camera's messages were when they came, on average */
  camera_latency_s: number | null;
  result: MotionResult | null;
  /** [seconds from the command, x, y, heading in degrees] */
  path: [number, number, number, number][];
}

export type RunnerState = "idle" | "starting" | "returning" | "reposition" | "running" | "done" | "aborted" | "error";

export interface RunnerStatus {
  state: RunnerState;
  message: string;
  robot: string;
  tag_id: number | null;
  done: number;
  total: number;
  field: { width: number; height: number; x0?: number; y0?: number } | null;
  /** the robot's shape the runner measures with */
  body: Body;
  /** how far inside the field the body's corners are kept, metres */
  margin_m: number;
  /** the start spot of the run in progress: where it drives back to */
  home: Pose | null;
  /** where the robot is now (its centre), whatever it's doing */
  pose: Pose | null;
  current: {
    test: string;
    label: string;
    speed: number;
    repeat: number;
    start: Pose | null;
    path: [number, number][];
  } | null;
}

/** A robot's footprint and where its tag sits (robot/laptop/motion_runner.py Body). */
export interface Body {
  length_m: number;
  width_m: number;
  /** whether the tag's position was measured, not just taken as centred */
  tag_known: boolean;
  tag_forward_m: number;
  tag_left_m: number;
}

/** Where the spins put the tag (motion_report.tag_offset()). */
export interface TagOffset {
  /** the whole offset: what to enter as the tag's position */
  forward_m: number;
  left_m: number;
  /** beyond the position the runs used */
  off_forward_m: number;
  off_left_m: number;
  off_by_m: number;
  /** that position was measured: what's left is the robot turning off-centre */
  known: boolean;
  runs: number;
}

export interface MotionStatus {
  running: boolean;
  fake: boolean;
  started: number | null;
  error: string | null;
  /** the session's profile is built (fetch it from /motion-test/report) */
  report_ready: boolean;
  /** where it was saved, robot/profiles/<robot>/<file>; null for the fake robot */
  report_file: string | null;
  runner: RunnerStatus | null;
  records: MotionRecord[];
  records_from: number;
}

export interface RealRobotsStatus {
  robots: RealRobot[];
  /** robot_node is publishing commands for real robots */
  sim_up: boolean;
}

export interface RobotDrive {
  type: "drive";
  name: string;
  forward: number;
  left: number;
  turn: number;
  dribble: boolean;
}

export type Grade = "good" | "fair" | "poor" | null;

/** One graded ability in a profile (robot/laptop/motion_report.py). */
export interface Ability {
  key: string;
  label: string;
  grade: Grade;
  value: string;
  detail: string;
}

/** One test at one speed, averaged over its repeats. */
export interface ByTest {
  test: string;
  label: string;
  speed: number;
  runs: number;
  reached: number;
  moved: number;
  drift_m: number | null;
  drift_sd_m: number | null;
  drift_per_m: number | null;
  heading_change_deg: number | null;
  rate: number | null;
  rate_sd: number | null;
  reaction_s: number | null;
  rise_s: number | null;
  max_deviation_m: number | null;
  coast_m: number | null;
}

export interface MotionReport {
  version: number;
  robot: string;
  tag_id: number | null;
  fake: boolean;
  started: number | null;
  finished: number | null;
  state: string | null;
  speeds: number[];
  tests: string[];
  repeats: number;
  body: Body | null;
  tag_offset: TagOffset | null;
  abilities: Ability[];
  findings: string[];
  by_test: ByTest[];
  /** what it does at full command (robot/laptop/motion_report.py hardware()) */
  hardware: Hardware;
  /** real against the simulated robot, measured the same way; null without the sim */
  vs_sim: VsSimRow[] | null;
  records: MotionRecord[];
}

export interface Hardware {
  top_speed: number | null;
  accel: number | null;
  stop_m: number | null;
  damping: number | null;
  strafe_speed: number | null;
  turn_rate: number | null;
  turn_accel: number | null;
  camera_latency_ms: number | null;
}

export interface VsSimRow {
  key: string;
  label: string;
  unit: string;
  digits: number;
  real: number | null;
  sim: number | null;
  ratio: number | null;
  /** what to set in sim/config.py */
  suggest: string | null;
}

/** A saved profile in the list: enough to pick one. */
export interface SavedReport {
  robot: string;
  file: string;
  started: number | null;
  speeds: number[];
  tests: string[];
  runs: number;
  grades: Record<string, Grade>;
}
