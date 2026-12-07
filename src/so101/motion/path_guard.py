"""Conservative sampled path guard for web commands; not a collision engine."""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np


def _bounds(values, name):
    if not isinstance(values, list) or len(values) != 3 or not all(
            isinstance(v, (int, float)) and math.isfinite(v) for v in values):
        raise ValueError(f'{name} 必须是三个有限毫米数值')
    return np.asarray(values, dtype=float)


class MotionPathGuard:
    """Samples interpolated joints and conservative link points against configured boxes.

    Hardware commands need a locally measured profile. This cannot certify swept
    mesh collisions or detect people and objects that were not entered in it.
    """

    def __init__(self, path: Path):
        self.path = path

    def status(self, hardware):
        if not hardware:
            return {'mode': 'model_only', 'hardware_path_ready': False}
        try:
            self._profile(True)
            return {'mode': 'configured_workspace_and_aabb', 'hardware_path_ready': True}
        except (ValueError, OSError, json.JSONDecodeError):
            return {'mode': 'blocked_pending_site_validation', 'hardware_path_ready': False}

    def _profile(self, hardware):
        if not hardware:
            return None
        if not self.path.is_file():
            raise ValueError('真机路径检查未配置：请先测量工作区与障碍物')
        profile = json.loads(self.path.read_text(encoding='utf-8'))
        if profile.get('schema_version') != 1 or profile.get('hardware_parameters_verified') is not True:
            raise ValueError('真机路径检查配置尚未现场验证')
        low = _bounds(profile.get('workspace_min_mm'), 'workspace_min_mm')
        high = _bounds(profile.get('workspace_max_mm'), 'workspace_max_mm')
        if np.any(low >= high):
            raise ValueError('工作区上下界无效')
        radius = profile.get('link_radius_mm')
        if not isinstance(radius, (int, float)) or not math.isfinite(radius) or not 0 < radius <= 100:
            raise ValueError('link_radius_mm 无效')
        zones = []
        raw = profile.get('forbidden_aabbs_mm')
        if not isinstance(raw, list):
            raise ValueError('forbidden_aabbs_mm 必须是数组')
        for i, box in enumerate(raw):
            if not isinstance(box, dict):
                raise ValueError(f'障碍物 {i} 无效')
            a, b = _bounds(box.get('min'), f'障碍物 {i} min'), _bounds(box.get('max'), f'障碍物 {i} max')
            if np.any(a >= b):
                raise ValueError(f'障碍物 {i} 边界无效')
            zones.append((a, b))
        return low, high, float(radius), zones

    def check(self, model, start_q, goal_q, *, hardware):
        profile = self._profile(hardware)
        start = np.asarray(start_q, dtype=float)
        goal = np.asarray(goal_q, dtype=float)
        if start.shape != goal.shape or not np.isfinite(start).all() or not np.isfinite(goal).all():
            raise ValueError('路径关节角无效')
        # At most 2 degrees per sample, including the two endpoints.
        steps = max(2, int(np.ceil(np.max(np.abs(goal-start)) / math.radians(2))) + 1)
        for i in range(steps):
            q = start + (goal-start) * i / (steps-1)
            tip, frames = model.fk_all(q)
            xyz = np.asarray(tip[:3, 3], dtype=float) * 1000
            if not np.isfinite(xyz).all():
                raise ValueError('路径 FK 无效')
            if profile is None:
                continue
            low, high, radius, zones = profile
            if np.any(xyz < low) or np.any(xyz > high):
                raise ValueError(f'路径离开已验证末端工作区（采样 {i+1}/{steps}）')
            # Check each link segment, except the fixed base point, at 10 mm spacing.
            points = [np.asarray(f[:3, 3], dtype=float) * 1000 for f in frames]
            points.append(xyz)
            for a, b in zip(points[:-1], points[1:]):
                count = max(2, int(np.ceil(np.linalg.norm(b-a)/10)) + 1)
                for t in np.linspace(0, 1, count):
                    p = a + (b-a)*t
                    if any(np.all(p >= lo-radius) and np.all(p <= hi+radius) for lo, hi in zones):
                        raise ValueError(f'路径碰到配置的障碍物包围盒（采样 {i+1}/{steps}）')
        return {'path_clear': True, 'path_samples': steps,
                'check_level': 'configured_workspace_and_aabb' if hardware else 'model_only',
                'note': '离散采样与保守包围盒检查；未验证动态障碍及完整网格碰撞' if hardware
                        else '仅模型内路径采样；不代表真机无碰撞'}
