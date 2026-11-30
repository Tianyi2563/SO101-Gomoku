"""SO-101 motion web console. Run with --mock (default) or --hardware --port COMx."""
from __future__ import annotations

import argparse
import json
import math
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[3]
COURSE = ROOT / 'references/coursework/具身智能引论/so101_arm/so101_arm'
sys.path.insert(0, str(COURSE))
from so101.config import AppConfig, ALL_MOTORS  # noqa: E402
from src.so101.robot.session import open_robot_session, current_goal_action  # noqa: E402
from so101.kinematics import ik_dls  # noqa: E402
from so101.presets import PresetStore  # noqa: E402
from src.so101.motion.path_guard import MotionPathGuard

STATIC = ROOT / 'apps/motion_web'
PRESETS = ROOT / 'data/presets/poses.json'
SAFETY_PROFILE = ROOT / 'data/calibration/web_motion_safety.json'


class MotionService:
    def __init__(self, hardware: bool, port: str | None, presets_path: Path = PRESETS,
                 robot_id: str | None = None):
        cfg = AppConfig.load(COURSE / 'config.json')
        if port:
            cfg.robot.port = port
        if robot_id:
            cfg.robot.id = robot_id
        self.session = open_robot_session(cfg, hardware=hardware)
        self.hardware = hardware
        self.lock = threading.RLock()
        self.path_guard = MotionPathGuard(SAFETY_PROFILE)
        presets_path.parent.mkdir(parents=True, exist_ok=True)
        old_presets = ROOT / 'data/motion_web/presets.json'
        if presets_path == PRESETS and not presets_path.exists() and old_presets.exists():
            presets_path.write_bytes(old_presets.read_bytes())
        self.presets = PresetStore.load(presets_path, model=self.session.model, jmap=self.session.jmap)

    def close(self):
        self.session.close()

    def state(self):
        with self.lock:
            st = self.session.arm.state()
            goal = current_goal_action(self.session.arm, st.commanded)
            goal_q = self.session.jmap.action_to_urdf(goal)
            names = self.session.jmap.motor_names
            limits = self.session.jmap.action_limits(margin_deg=1)
            return {'hardware': self.hardware, 'moving': st.moving,
                    'path_guard': self.path_guard.status(self.hardware),
                    'joints': [{'name': n, 'action': st.action[n], 'command_action': st.commanded[n],
                                'target_action': goal[n],
                                'target_degrees': math.degrees(goal_q[i]),
                                'degrees': math.degrees(st.q[i]),
                                'min_deg': math.degrees(float(self.session.model.movable_joints[i].lower)),
                                'max_deg': math.degrees(float(self.session.model.movable_joints[i].upper))}
                               for i, n in enumerate(names)] +
                              [{'name': 'gripper', 'action': st.action['gripper'],
                                'command_action': st.commanded['gripper'],
                                'target_action': goal['gripper'], 'target_degrees': None,
                                'degrees': None,
                                'min_deg': 0, 'max_deg': 100}],
                    'tip_mm': [round(float(x) * 1000, 2) for x in st.tip],
                    'action_limits': {n: [float(limits[0][i]), float(limits[1][i])] for i, n in enumerate(names)}}

    def model_points(self, payload=None):
        with self.lock:
            q = self.session.arm.state().q.copy()
            angles = (payload or {}).get('degrees', {})
            if not isinstance(angles, dict):
                raise ValueError('degrees 必须是对象')
            for i, name in enumerate(self.session.jmap.motor_names):
                if name in angles:
                    value = math.radians(finite(angles[name], name))
                    joint = self.session.model.movable_joints[i]
                    if not joint.lower <= value <= joint.upper:
                        raise ValueError(f'{name} 超出模型限位')
                    q[i] = value
            tip, frames = self.session.model.fk_all(q)
            points = [[0.0, 0.0, 0.0]] + [list(map(float, f[:3, 3] * 1000)) for f in frames]
            points.append(list(map(float, tip[:3, 3] * 1000)))
            return {'points_mm': points, 'joint_names': list(self.session.jmap.motor_names)}

    def _idle(self):
        if self.session.arm.is_moving():
            raise ValueError('机械臂正在运动，请等待到位或先停止')

    def move_joints(self, payload):
        with self.lock:
            self._idle()
            angles = payload.get('degrees')
            if not isinstance(angles, dict) or not angles:
                raise ValueError('需要 degrees 对象')
            unknown = set(angles) - set(self.session.jmap.motor_names) - {'gripper'}
            if unknown:
                raise ValueError('未知关节：' + ', '.join(sorted(unknown)))
            st = self.session.arm.state()
            q = st.q.copy()
            for i, n in enumerate(self.session.jmap.motor_names):
                if n in angles:
                    deg = finite(angles[n], n)
                    joint = self.session.model.movable_joints[i]
                    if not math.degrees(joint.lower) + 1 <= deg <= math.degrees(joint.upper) - 1:
                        raise ValueError(f'{n} 超出软限位')
                    q[i] = math.radians(deg)
            target = self.session.jmap.urdf_to_action(q)
            if 'gripper' in angles:
                target['gripper'] = finite(angles['gripper'], 'gripper')
                if not 0 <= target['gripper'] <= 100:
                    raise ValueError('夹爪范围为 0..100')
            self.path_guard.check(self.session.model, st.q, q, hardware=self.hardware)
            self.session.arm.move_to(target, duration=duration(payload))
            return {'accepted': True}

    def preview(self, payload):
        with self.lock:
            self._idle()
            target = payload.get('target_mm')
            if not isinstance(target, list) or len(target) != 3:
                raise ValueError('target_mm 必须是 [x,y,z]')
            xyz = [finite(v, 'target_mm') / 1000 for v in target]
            st = self.session.arm.state()
            sol = ik_dls(self.session.model, xyz, st.q,
                         damping=self.session.cfg.ik.damping,
                         tol=self.session.cfg.ik.tol_mm / 1000,
                         limit_margin=math.radians(self.session.cfg.ik.limit_margin_deg))
            result = {'reachable': bool(sol.ok), 'error_mm': round(sol.error * 1000, 3),
                      'iterations': sol.iterations, 'reason': sol.reason,
                      'target_mm': target}
            if sol.ok:
                result['degrees'] = {n: round(math.degrees(float(q)), 2)
                                     for n, q in zip(self.session.jmap.motor_names, sol.q)}
                try:
                    result.update(self.path_guard.check(self.session.model, st.q, sol.q,
                                                        hardware=self.hardware))
                except ValueError as exc:
                    result.update({'path_clear': False, 'path_reason': str(exc)})
            return result

    def move_ik(self, payload):
        with self.lock:
            result = self.preview(payload)
            if not result['reachable']:
                raise ValueError('目标不可达：' + result['reason'])
            if not result.get('path_clear'):
                raise ValueError('路径检查未通过：' + result.get('path_reason', '未知原因'))
            self.move_joints({'degrees': result['degrees'], 'duration_s': payload.get('duration_s', 2)})
            return result | {'accepted': True}

    def nudge(self, payload):
        with self.lock:
            st = self.session.arm.state()
            axis = payload.get('axis')
            if axis not in ('x', 'y', 'z'):
                raise ValueError('axis 应为 x/y/z')
            delta_cm = finite(payload.get('cm'), 'cm')
            if abs(delta_cm) > 5 or delta_cm == 0:
                raise ValueError('单次位移需在 ±5 cm 内且不为 0')
            target = [round(float(v) * 1000, 3) for v in st.tip]
            target['xyz'.index(axis)] += delta_cm * 10
            return self.move_ik({'target_mm': target, 'duration_s': payload.get('duration_s', 2)})

    def list_presets(self):
        with self.lock:
            return [{'name': p.name, 'label': p.label, 'action': p.action}
                    for p in self.presets.poses.values()]

    def save_preset(self, payload):
        with self.lock:
            name = str(payload.get('name', '')).strip()
            if not name or len(name) > 40 or any(c in name for c in '\\/:*?"<>|'):
                raise ValueError('姿态名称需为 1–40 字且不含路径符号')
            if name in self.presets.poses:
                raise ValueError('名称已存在')
            st = self.session.arm.state()
            self.presets.record(name, st.action, label=name)
            return {'saved': name}

    def play_preset(self, payload):
        with self.lock:
            self._idle()
            name = str(payload.get('name', ''))
            if name not in self.presets.poses:
                raise ValueError('姿态不存在')
            st = self.session.arm.state()
            goal = self.session.jmap.action_to_urdf(self.presets.poses[name].action)
            self.path_guard.check(self.session.model, st.q, goal, hardware=self.hardware)
            self.presets.play_pose(self.session.arm, name, duration=duration(payload), wait=False)
            return {'accepted': True}

    def rename_preset(self, payload):
        with self.lock:
            old = str(payload.get('old', '')).strip()
            new = str(payload.get('new', '')).strip()
            if old not in self.presets.poses:
                raise ValueError('原姿态不存在')
            if not new or len(new) > 40 or any(c in new for c in '\\/:*?"<>|'):
                raise ValueError('新姿态名称需为 1–40 字且不含路径符号')
            if new != old and new in self.presets.poses:
                raise ValueError('新名称已存在')
            pose = self.presets.poses.pop(old)
            pose.name = new
            pose.label = new
            self.presets.poses[new] = pose
            for action in self.presets.actions.values():
                action.steps = [(new if name == old else name, seconds) for name, seconds in action.steps]
            self.presets.save()
            return {'renamed': [old, new]}


def finite(value, name):
    if isinstance(value, bool):
        raise ValueError(name + ' 必须是有限数字')
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(name + ' 必须是有限数字') from None
    if not math.isfinite(number):
        raise ValueError(name + ' 必须是有限数字')
    return number


def duration(payload):
    value = finite(payload.get('duration_s', 2), 'duration_s')
    if not 0.2 <= value <= 15:
        raise ValueError('duration_s 应在 0.2–15 秒')
    return value


