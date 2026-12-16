"""The real XRP robots, from the browser.

Each robot added here gets a Bluetooth link (robot/laptop's Fleet, the same
code as `python -m laptop`). A robot is driven one of two ways:

- by hand: the Robots page sends drive commands over the WebSocket;
- following a sim robot: it takes the commands the sim's robot_node computes
  for that robot (robot/laptop/sim_follow.py), so strategy and the click /
  WASD controls on the Simulator page drive the real robot, closed-loop
  through the camera. It only moves while the camera sees it.

Either way the Fleet stops a robot whose commands stop coming. A robot under
a motion test (motion_test.py) is reserved: nothing else drives it meanwhile. Only one
program can hold a robot's Bluetooth link: close `python -m laptop` for a
robot before adding it here.
"""

from __future__ import annotations

import json
import logging
import math
import re
import sys
import threading
from pathlib import Path
from typing import Any

from .procs import CommandError

ROBOT_DIR = Path(__file__).resolve().parents[4] / "robot"
PROFILES_DIR = ROBOT_DIR / "profiles"
ROBOT_NAME = re.compile(r"^[A-Za-z0-9_-]{1,8}$")
CALIB_MODES = ("off", "manual")
#: How often a following robot gets the sim's newest command.
FOLLOW_HZ = 50
logger = logging.getLogger(__name__)


def _laptop():
    """robot/laptop, the robot driver. Not an installed package, so it is
    imported from the folder, as sim.py imports the sim's config."""
    if str(ROBOT_DIR) not in sys.path:
        sys.path.insert(0, str(ROBOT_DIR))
    import laptop.calibration
    import laptop.fleet
    import laptop.protocol
    import laptop.robot_link
    import laptop.sim_follow

    return laptop


class RealRobots:
    def __init__(self, bridge: Any = None) -> None:
        laptop = _laptop()
        self._bridge = bridge
        self._calibration_mod = laptop.calibration
        self._protocol = laptop.protocol
        self._sim_follow = laptop.sim_follow
        self._describe = laptop.robot_link.describe_error
        self.fleet = laptop.fleet.Fleet(log=lambda line: print(f"robots: {line}"))
        self._follow: dict[str, int | None] = {}  # name -> sim robot id, None = by hand
        self._calib_modes: dict[str, str] = {}  # name -> "off" | "manual"
        self._active_conditions: dict[str, str] = {}  # name -> "unloaded" | "with_ball"
        self._condition_profiles: dict[str, dict[str, Any]] = {}  # name -> {cond: ManualCompensator}
        self._compensators: dict[str, Any] = {}  # name -> active ManualCompensator when mode == "manual"
        self._reserved: set[str] = set()  # robots under a motion test
        self._lock = threading.Lock()  # for _follow & calibration: the follower thread reads them
        self._feed: Any = None  # SimFeed, made and polled on the follower thread
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._follow_sim, name="robots-follow",
                                        daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._stop.set()
        self._thread.join(timeout=2.0)
        self.fleet.close()

    # -- the list -----------------------------------------------------------

    def _default_profiles_locked(self) -> dict[str, Any]:
        return {
            cond: self._calibration_mod.ManualCompensator()
            for cond in self._calibration_mod.CONDITIONS
        }

    def add(self, name: str) -> None:
        clean = name.strip() if isinstance(name, str) else ""
        if not ROBOT_NAME.fullmatch(clean):
            raise CommandError(
                f"invalid robot name {name!r}; expected 1-8 characters of [A-Za-z0-9_-]"
            )
        try:
            self.fleet.add(clean)
        except ValueError as e:
            raise CommandError(str(e)) from None
        with self._lock:
            self._follow.setdefault(clean, None)
            if clean not in self._condition_profiles:
                self._calib_modes[clean] = "off"
                self._active_conditions[clean] = "unloaded"
                self._condition_profiles[clean] = self._default_profiles_locked()
                self._restore_saved_calibration_locked(clean)
        self._sync_bridge_latencies()

    def remove(self, name: str) -> None:
        self._check(name)
        self._not_reserved(name)
        with self._lock:
            self._follow.pop(name, None)
            self._calib_modes.pop(name, None)
            self._active_conditions.pop(name, None)
            self._condition_profiles.pop(name, None)
            self._rebuild_compensators_locked()
        self._sync_bridge_latencies()
        self.fleet.remove(name)

    def _config_path(self, name: str) -> Path:
        if not isinstance(name, str) or not ROBOT_NAME.fullmatch(name):
            raise CommandError(
                f"invalid robot name {name!r}; expected 1-8 characters of [A-Za-z0-9_-]"
            )
        return PROFILES_DIR / name / "calibration.json"

    def _persist_calibration_locked(self, name: str) -> None:
        mode = self._calib_modes.get(name, "off")
        active_cond = self._active_conditions.get(name, "unloaded")
        profs = self._condition_profiles.get(name) or self._default_profiles_locked()
        payload = {
            "mode": mode,
            "active_condition": active_cond,
            "profiles": {
                cond: profs[cond].to_dict()
                for cond in self._calibration_mod.CONDITIONS
            },
        }
        try:
            cfg_path = self._config_path(name)
            cfg_path.parent.mkdir(parents=True, exist_ok=True)
            cfg_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        except OSError:
            pass

    def _restore_saved_calibration_locked(self, name: str) -> None:
        cfg_path = self._config_path(name)
        if not cfg_path.is_file():
            return
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            if not isinstance(cfg, dict):
                raise ValueError("calibration.json root must be an object")
            raw_mode = cfg.get("mode", "off")
            if raw_mode == "profile":
                raise ValueError("legacy 'profile' calibration mode is no longer supported")
            if not isinstance(raw_mode, str) or raw_mode not in CALIB_MODES:
                raise ValueError(f"invalid mode {raw_mode!r}")

            active_cond = cfg.get("active_condition", "unloaded")
            if not isinstance(active_cond, str) or active_cond not in self._calibration_mod.CONDITIONS:
                raise ValueError(f"invalid active_condition {active_cond!r}")

            parsed_profiles = self._default_profiles_locked()
            if "profiles" in cfg:
                raw_profs = cfg["profiles"]
                if not isinstance(raw_profs, dict):
                    raise ValueError("'profiles' must be an object")
                for cond in self._calibration_mod.CONDITIONS:
                    if cond in raw_profs and raw_profs[cond] is not None:
                        if not isinstance(raw_profs[cond], dict):
                            raise ValueError(f"profile {cond!r} must be an object")
                        parsed_profiles[cond] = self._calibration_mod.ManualCompensator(
                            **raw_profs[cond]
                        )
            elif "manual" in cfg and cfg["manual"] is not None:
                if not isinstance(cfg["manual"], dict):
                    raise ValueError("'manual' must be an object")
                parsed_profiles["unloaded"] = self._calibration_mod.ManualCompensator(
                    **cfg["manual"]
                )

            self._calib_modes[name] = raw_mode
            self._active_conditions[name] = active_cond
            self._condition_profiles[name] = parsed_profiles
            self._rebuild_compensators_locked()
        except Exception as e:
            # REQ-7.3: Corrupt or out-of-bounds calibration.json logs a clear warning
            # and falls back to safe uncalibrated defaults without crashing.
            self._calib_modes[name] = "off"
            self._active_conditions[name] = "unloaded"
            self._condition_profiles[name] = self._default_profiles_locked()
            self._rebuild_compensators_locked()
            msg = (
                f"could not restore saved calibration for {name} "
                f"(corrupt or invalid calibration.json: {e}); "
                f"falling back to uncalibrated defaults"
            )
            logger.warning(msg)
            print(f"robots: warning: {msg}")

    def _sync_bridge_latencies(self) -> None:
        if self._bridge is None:
            return
        with self._lock:
            lat_map: dict[int, float] = {}
            for rname, rid in self._follow.items():
                if rid is None:
                    continue
                comp = self._compensators.get(rname)
                if comp is not None and comp.latency_s > 0:
                    lat_map[rid] = comp.latency_s
        self._bridge.set_robot_latencies(lat_map)

    def _rebuild_compensators_locked(self) -> None:
        comps: dict[str, Any] = {}
        for rname, mode in self._calib_modes.items():
            if mode == "manual":
                cond = self._active_conditions.get(rname, "unloaded")
                profs = self._condition_profiles.get(rname)
                if profs and cond in profs:
                    comps[rname] = profs[cond]
        self._compensators = comps

    def calibrate(
        self,
        name: str,
        *,
        mode: str | None = None,
        condition: str | None = None,
        manual: dict[str, Any] | None = None,
    ) -> None:
        """Configure per-robot manual calibration, switch condition ('unloaded' / 'with_ball'), or disable."""
        self._check(name)
        if mode is not None and (not isinstance(mode, str) or mode not in CALIB_MODES):
            raise CommandError(f"calibration mode must be 'off' or 'manual', got {mode!r}")
        if condition is not None and (
            not isinstance(condition, str) or condition not in self._calibration_mod.CONDITIONS
        ):
            raise CommandError(
                f"condition must be 'unloaded' or 'with_ball', got {condition!r}"
            )
        if manual is not None and not isinstance(manual, dict):
            raise CommandError("manual must be an object of tuning parameters")

        parsed_mc = None
        if manual is not None:
            try:
                parsed_mc = self._calibration_mod.ManualCompensator(**manual)
            except (TypeError, ValueError) as e:
                raise CommandError(f"invalid manual calibration: {e}") from None

        with self._lock:
            profs = self._condition_profiles.setdefault(name, self._default_profiles_locked())
            if mode is None and condition is None and parsed_mc is None:
                # Bare calibrate(name): disable compensation while preserving saved condition profiles.
                self._calib_modes[name] = "off"
            else:
                target_cond = condition or self._active_conditions.get(name, "unloaded")
                if condition is not None:
                    self._active_conditions[name] = condition
                if parsed_mc is not None:
                    profs[target_cond] = parsed_mc
                    self._active_conditions[name] = target_cond
                if mode is not None:
                    self._calib_modes[name] = mode
                elif condition is not None or parsed_mc is not None:
                    self._calib_modes[name] = "manual"
            self._rebuild_compensators_locked()
            self._persist_calibration_locked(name)
        self._sync_bridge_latencies()

    def reserve(self, name: str) -> None:
        """Keep everything else off `name` (a motion test is driving it). It
        must be connected and driven by hand, not following the sim."""
        self._check(name)
        with self._lock:
            if name in self._reserved:
                raise CommandError(f"{name} is already being tested")
            if self._follow.get(name) is not None:
                raise CommandError(f"{name} follows sim robot {self._follow[name]}; "
                                   f"switch it to driving by hand first")
            self._reserved.add(name)
        self.fleet.stop(name)

    def release(self, name: str) -> None:
        with self._lock:
            self._reserved.discard(name)
        self.fleet.stop(name)

    def follow(self, name: str, sim_robot: int | None) -> None:
        """Have a robot follow sim robot `sim_robot`, or None to drive it by hand."""
        self._check(name)
        self._not_reserved(name)
        if sim_robot is not None and not 0 <= sim_robot < 64:
            raise CommandError("sim robot must be a robot number from the Simulator page")
        with self._lock:
            if sim_robot is not None and any(
                    other != name and rid == sim_robot for other, rid in self._follow.items()):
                raise CommandError(f"another robot already follows sim robot {sim_robot}")
            self._follow[name] = sim_robot
        self._sync_bridge_latencies()
        self.fleet.stop(name)

    def scan(self) -> list[dict[str, Any]]:
        try:
            found = self.fleet.scan()
        except Exception as e:  # BLE errors vary by platform: radio off, no adapter
            raise CommandError(f"Bluetooth scan failed: {self._describe(e)}") from None
        return [{"name": name, "rssi": rssi} for rssi, name in found]

    def status(self) -> dict[str, Any]:
        feed = self._feed
        sim_up = feed is not None and feed.up
        robots = []
        with self._lock:
            cal_modes = dict(self._calib_modes)
            act_conds = dict(self._active_conditions)
            cond_profs = {
                k: dict(v) for k, v in self._condition_profiles.items()
            }
            comps = dict(self._compensators)
        for r in self.fleet.status():
            rname = r["name"]
            rid = self._follow.get(rname)
            command = feed.command(rid) if feed is not None and rid is not None else None
            mode = cal_modes.get(rname, "off")
            active_cond = act_conds.get(rname, "unloaded")
            profs = cond_profs.get(rname) or {
                cond: self._calibration_mod.ManualCompensator()
                for cond in self._calibration_mod.CONDITIONS
            }
            active_mc = profs[active_cond]
            comp = comps.get(rname)
            lag_ms = round(comp.lag_ms, 1) if comp is not None else None
            robots.append({
                **r,
                "follow": rid,
                "testing": rname in self._reserved,
                "tracked": None if rid is None else bool(command and command.get("tracked")),
                "calibration_mode": mode,
                "active_condition": active_cond,
                "manual_calibration": active_mc.to_dict(),
                "calibration_profiles": {
                    cond: profs[cond].to_dict()
                    for cond in self._calibration_mod.CONDITIONS
                },
                "calibration_lag_ms": lag_ms,
            })
        return {"robots": robots, "sim_up": sim_up}

    # -- driving by hand ----------------------------------------------------

    def drive(self, cmd: dict[str, Any]) -> str:
        """One drive command from the page: name, forward, left, turn (each
        -1..1, in the robot's own frame, turn counter-clockwise), dribble.
        Returns the robot's name."""
        name = str(cmd.get("name", ""))
        self._check(name)
        self._not_reserved(name)
        if self._follow.get(name) is not None:
            raise CommandError(f"{name} follows sim robot {self._follow[name]}; "
                               f"switch it to driving by hand first")
        raw_f = cmd.get("forward", 0)
        raw_l = cmd.get("left", 0)
        raw_t = cmd.get("turn", 0)
        for raw_v in (raw_f, raw_l, raw_t):
            if isinstance(raw_v, bool) or not isinstance(raw_v, (int, float)) or not math.isfinite(raw_v):
                raise CommandError("forward, left and turn must be finite numbers")
        f_val, l_val, t_val = float(raw_f), float(raw_l), float(raw_t)
        with self._lock:
            comp = self._compensators.get(name)
        if comp is not None:
            try:
                f_val, l_val, t_val = comp(f_val, l_val, t_val)
            except ValueError as e:
                raise CommandError(str(e)) from None
        axes = self._protocol.body_axes(f_val, l_val, t_val)
        buttons = [self._sim_follow.DRIBBLER_BUTTON] if cmd.get("dribble") else []
        try:
            self.fleet.drive(name, axes, buttons)
        except KeyError:
            raise CommandError(f"{name} was just removed") from None
        return name

    def stop(self, names: set[str]) -> None:
        for name in names:
            if self._follow.get(name) is None and name not in self._reserved:
                self.fleet.stop(name)

    def _check(self, name: str) -> None:
        if name not in self._follow:
            raise CommandError(f"no robot {name!r} -- add it first")

    def _not_reserved(self, name: str) -> None:
        if name in self._reserved:
            raise CommandError(f"{name} is in a motion test; abort it on the Robot test page first")

    # -- following the sim (its own thread: the ZMQ socket lives here) --------

    def _follow_sim(self) -> None:
        self._feed = feed = self._sim_follow.SimFeed()
        try:
            while not self._stop.wait(1.0 / FOLLOW_HZ):
                feed.poll()
                with self._lock:
                    following = list(self._follow.items())
                    comps = dict(self._compensators)
                for name, rid in following:
                    if rid is None:
                        continue
                    axes, buttons = feed.input(rid, compensator=comps.get(name))
                    try:
                        self.fleet.drive(name, axes, buttons)
                    except KeyError:
                        pass  # removed meanwhile
        finally:
            feed.close()
