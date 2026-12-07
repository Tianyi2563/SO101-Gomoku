"""Robot adapter: real `so101` mock backend when available, otherwise a tiny fallback.

The web layer only sees `state()` and the motion methods.  Li Jing can replace the
inside with the real hardware adapter without touching the HTTP server.
"""
from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path

JOINTS = ("shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll", "gripper")

HOME = {name: 0.0 for name in JOINTS}
HOME["gripper"] = 40.0
STAND = {"shoulder_pan": 0.0, "shoulder_lift": 40.0, "elbow_flex": -60.0,
         "wrist_flex": 30.0, "wrist_roll": 0.0, "gripper": 40.0}

VECTORS = {
    "forward": (1.0, 0.0, 0.0),
    "back": (-1.0, 0.0, 0.0),
    "left": (0.0, 1.0, 0.0),
    "right": (0.0, -1.0, 0.0),
    "up": (0.0, 0.0, 1.0),
    "down": (0.0, 0.0, -1.0),
}


def find_so101_dir() -> Path | None:
    here = Path(__file__).resolve().parent
    candidates = [
        os.environ.get("SO101_ARM_DIR"),
        here.parent / "coursework" / "coursework" / "具身智能引论" / "so101_arm" / "so101_arm",
        here.parent / "coursework" / "具身智能引论" / "so101_arm" / "so101_arm",
        Path.home() / "Documents" / "ChatGPT" / "LEROBOT" / "so101_arm",
    ]
    for candidate in candidates:
        if not candidate:
            continue
        path = Path(candidate)
        if (path / "so101" / "session.py").is_file():
            return path
    return None


class SimpleRobot:
    """Dependency-free fallback used when the course package is not importable."""

    def __init__(self) -> None:
        self.joints = dict(HOME)
        self._lock = threading.Lock()
        self._pulse_until = 0.0
        self._last_action = ""

    def state(self) -> dict:
        with self._lock:
            joints = dict(self.joints)
        return {
            "connected": True,
            "mock": True,
            "moving": time.monotonic() < self._pulse_until,
            "joints": {k: round(v, 2) for k, v in joints.items()},
            "tip_mm": [390.0, 0.0, 226.0],
            "gripper": round(joints["gripper"], 1),
            "temperature_c": None,
            "last_action": self._last_action,
        }

    def pulse(self, label: str, duration: float = 0.6) -> None:
        with self._lock:
            self._pulse_until = time.monotonic() + duration
            self._last_action = label

    def move_to_pose(self, name: str) -> dict:
        target = {"home": HOME, "stand": STAND, "wave": STAND, "nod": STAND}.get(name)
        if target is None:
            return {"ok": False, "code": "unknown_pose", "message": f"未知姿态 {name}"}
        self._animate(dict(target), f"pose:{name}")
        return {"ok": True, "accepted": True, "label": f"pose:{name}"}

    def _animate(self, target: dict, label: str) -> None:
        def run() -> None:
            with self._lock:
                start = dict(self.joints)
            steps = 20
            for i in range(1, steps + 1):
                with self._lock:
                    for k in JOINTS:
                        self.joints[k] = start[k] + (target[k] - start[k]) * i / steps
                time.sleep(0.02)
            with self._lock:
                self._last_action = label
        threading.Thread(target=run, daemon=True).start()

    def move_tip(self, direction: str, distance_mm: float) -> dict:
        self.pulse(f"tip:{direction}:{distance_mm:.0f}mm", 0.6)
        return {"ok": True, "accepted": True, "label": f"tip:{direction}"}

    def set_gripper(self, value: float) -> dict:
        value = max(0.0, min(100.0, float(value)))
        with self._lock:
            self.joints["gripper"] = value
        self.pulse(f"gripper:{value:.0f}", 0.4)
        return {"ok": True, "accepted": True, "label": "gripper"}

    def home(self) -> dict:
        return self.move_to_pose("home")

    def wave(self) -> dict:
        self.pulse("wave", 1.0)
        return {"ok": True, "accepted": True, "label": "wave"}

    def nod(self) -> dict:
        self.pulse("nod", 1.0)
        return {"ok": True, "accepted": True, "label": "nod"}

    def place_stone(self, row: int, col: int, player: int) -> dict:
        self.pulse(f"place:{row},{col}", 0.8)
        return {"ok": True, "accepted": True, "label": "place_stone"}

    def stop(self) -> dict:
        with self._lock:
            self._pulse_until = 0.0
        return {"ok": True, "stopped": True}

    def close(self) -> None:
        pass


class RobotService:
    def __init__(self, mock: bool = True, port: str = "COM4") -> None:
        self.mock = mock
        self.port = port
        self._lock = threading.RLock()
        self._busy = False
        self._pulse_until = 0.0
        self._last_action = ""
        self._last_state: dict | None = None
        self._error: str | None = None
        self._session = None
        self.arm = None
        self.fallback = SimpleRobot()

        if mock:
            if not self._open_so101(mock=True):
                self.arm = None
        else:
            if not self._open_so101(mock=False):
                raise RuntimeError(
                    "无法打开真机机械臂。请确认已安装 lerobot、串口正确（--port），"
                    "并用 SO101_ARM_DIR 指向课程项目目录。"
                )

    def _open_so101(self, mock: bool) -> bool:
        base = find_so101_dir()
        if base is None:
            return False
        try:
            if str(base) not in sys.path:
                sys.path.insert(0, str(base))
            from so101.config import AppConfig
            from so101.session import open_session

            cfg = AppConfig.load(base / "config.json")
            cfg.robot.port = self.port
            self._session = open_session(cfg, mock=mock, verbose=False)
            self.arm = self._session.arm
            self._last_action = "so101 session ready"
            return True
        except Exception as exc:  # pragma: no cover - depends on local environment
            self._error = str(exc)
            self._session = None
            self.arm = None
            return False

    # ---------------------------------------------------------------- state
    def state(self) -> dict:
        if self.arm is None:
            return self.fallback.state()
        try:
            st = self.arm.state()
            joints = {name: round(float(st.action.get(name, 0.0)), 2) for name in JOINTS}
            state = {
                "connected": True,
                "mock": self.mock,
                "moving": bool(st.moving) or self._busy or time.monotonic() < self._pulse_until,
                "joints": joints,
                "tip_mm": [round(float(v) * 1000.0, 1) for v in st.tip],
                "gripper": round(float(st.action.get("gripper", 0.0)), 1),
                "temperature_c": None,
                "last_action": self._last_action,
            }
            self._last_state = state
            return state
        except Exception as exc:
            self._error = str(exc)
            if self._last_state is not None:
                return {**self._last_state, "moving": False, "error": self._error}
            return self.fallback.state()

    # ---------------------------------------------------------------- motion
    def _spawn(self, fn, label: str) -> dict:
        with self._lock:
            if self._busy:
                return {"ok": False, "code": "robot_busy", "message": "机械臂正在执行上一个动作"}
            self._busy = True
            self._last_action = label

        def run() -> None:
            try:
                fn()
            except Exception as exc:  # pragma: no cover - hardware dependent
                self._error = str(exc)
            finally:
                with self._lock:
                    self._busy = False
                self._pulse_until = 0.0

        threading.Thread(target=run, daemon=True).start()
        return {"ok": True, "accepted": True, "label": label}

    def move_to_pose(self, name: str) -> dict:
        if self.arm is None:
            return self.fallback.move_to_pose(name)
        targets = {"home": HOME, "stand": STAND}
        target = targets.get(name)
        if target is None:
            return {"ok": False, "code": "unknown_pose", "message": f"未知姿态 {name}"}
        return self._spawn(lambda: self.arm.move_to(target, duration=1.0, wait=True), f"pose:{name}")

    def wave(self) -> dict:
        if self.arm is None:
            return self.fallback.wave()

        def run() -> None:
            base = dict(self.arm.state().action)
            for delta in (12.0, -12.0, 12.0, 0.0):
                target = dict(base)
                target["shoulder_pan"] = base["shoulder_pan"] + delta
                self.arm.move_to(target, duration=0.3, wait=True)

        return self._spawn(run, "wave")

    def nod(self) -> dict:
        if self.arm is None:
            return self.fallback.nod()

        def run() -> None:
            base = dict(self.arm.state().action)
            for delta in (10.0, -10.0, 10.0, 0.0):
                target = dict(base)
                target["wrist_flex"] = base["wrist_flex"] + delta
                self.arm.move_to(target, duration=0.3, wait=True)

        return self._spawn(run, "nod")

    def move_tip(self, direction: str, distance_mm: float) -> dict:
        vector = VECTORS.get(direction)
        if vector is None:
            return {"ok": False, "code": "bad_direction", "message": f"未知方向 {direction}"}
        distance_mm = max(1.0, min(50.0, float(distance_mm)))
        if self.arm is None:
            return self.fallback.move_tip(direction, distance_mm)

        def run() -> None:
            self.arm.move_tip_by(vector, distance_mm / 1000.0, duration=0.7)

        return self._spawn(run, f"tip:{direction}:{distance_mm:.0f}mm")

    def set_gripper(self, value: float) -> dict:
        value = max(0.0, min(100.0, float(value)))
        if self.arm is None:
            return self.fallback.set_gripper(value)
        return self._spawn(lambda: self.arm.set_gripper(value, duration=0.4, wait=True), f"gripper:{value:.0f}")

    def home(self) -> dict:
        if self.arm is None:
            return self.fallback.home()
        return self._spawn(lambda: self.arm.move_to(HOME, duration=1.2, wait=True), "home")

    def place_stone(self, row: int, col: int, player: int) -> dict:
        if self.arm is None:
            return self.fallback.place_stone(row, col, player)

        def run() -> None:
            # Demo gesture only. The real board->arm mapping belongs to the chess lead.
            base = dict(self.arm.state().action)
            target = dict(base)
            target.update({"shoulder_lift": 35.0, "elbow_flex": -55.0,
                           "wrist_flex": 20.0, "gripper": 70.0})
            self.arm.move_to(target, duration=0.5, wait=True)
            self.arm.set_gripper(15.0, duration=0.25, wait=True)
            self.arm.move_to(base, duration=0.5, wait=True)

        return self._spawn(run, f"place:{row},{col}:{player}")

    def pulse(self, label: str, duration: float = 0.6) -> None:
        self._last_action = label
        self._pulse_until = time.monotonic() + duration

    def stop(self) -> dict:
        self._pulse_until = 0.0
        if self.arm is None:
            return self.fallback.stop()
        try:
            self.arm.hold()
        except Exception as exc:
            self._error = str(exc)
        return {"ok": True, "stopped": True}

    def close(self) -> None:
        if self._session is not None:
            try:
                self._session.close()
            except Exception:
                pass
