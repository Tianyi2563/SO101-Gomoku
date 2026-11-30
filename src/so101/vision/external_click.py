"""Measured planar external-camera click map; never enabled by mock data."""
from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np


def _point(sample, key):
    value = sample.get(key)
    if not isinstance(value, list) or len(value) != 2:
        raise ValueError(f'{key} 必须是两个数值')
    point = np.asarray(value, dtype=float)
    if not np.isfinite(point).all():
        raise ValueError(f'{key} 含无效数值')
    return point


def fit_external_click(payload, intrinsic_path: Path, output_path: Path, image_size):
    if not intrinsic_path.is_file():
        raise ValueError('请先完成外部相机内参标定')
    intrinsic = json.loads(intrinsic_path.read_text(encoding='utf-8'))
    if intrinsic.get('mock') or intrinsic.get('image_size') != list(image_size):
        raise ValueError('外部相机内参与当前真实画面不匹配')
    fit, validation = payload.get('fit'), payload.get('validation')
    if not isinstance(fit, list) or len(fit) < 4 or not isinstance(validation, list) or len(validation) < 3:
        raise ValueError('至少需要 4 个拟合点和 3 个独立验证点')
    try:
        height = float(payload.get('plane_z_mm'))
    except (TypeError, ValueError):
        raise ValueError('平面高度必须是已测毫米数值') from None
    if not np.isfinite(height):
        raise ValueError('平面高度无效')
    try:
        if any(abs(float(s.get('base_z_mm', height))-height) > 1 for s in fit+validation):
            raise ValueError('样本必须位于同一已测平面')
    except (TypeError, ValueError):
        raise ValueError('样本高度必须位于同一已测平面') from None
    k = np.asarray(intrinsic['matrix'], dtype=float)
    dist = np.asarray(intrinsic['distortion'], dtype=float)
    pixels = np.asarray([_point(s, 'pixel') for s in fit], dtype=np.float64)
    bases = np.asarray([_point(s, 'base_xy_mm') for s in fit], dtype=np.float64)
    if len({tuple(p) for p in pixels}) < 4 or len({tuple(p) for p in bases}) < 4:
        raise ValueError('拟合点不能重复')
    undistorted = cv2.undistortPoints(pixels.reshape(-1,1,2), k, dist, P=k).reshape(-1,2)
    h, inliers = cv2.findHomography(undistorted, bases, cv2.RANSAC, 3)
    if h is None or np.linalg.cond(h) > 1e10:
        raise ValueError('平面映射求解不稳定')
    val_pixels = np.asarray([_point(s, 'pixel') for s in validation], dtype=np.float64)
    val_bases = np.asarray([_point(s, 'base_xy_mm') for s in validation], dtype=np.float64)
    if np.any(np.all(np.isclose(val_pixels[:, None, :], pixels[None, :, :], atol=1), axis=2)):
        raise ValueError('独立验证点不能重复使用拟合点')
    val_undistorted = cv2.undistortPoints(val_pixels.reshape(-1,1,2), k, dist, P=k)
    projected = cv2.perspectiveTransform(val_undistorted, h).reshape(-1,2)
    errors = np.linalg.norm(projected-val_bases, axis=1)
    if np.any(~np.isfinite(errors)):
        raise ValueError('独立验证结果无效')
    threshold = 5.0
    result = {'schema_version': 1, 'camera': 'external', 'image_size': list(image_size),
              'plane_z_mm': height, 'homography': h.tolist(),
              'fit_pixels': pixels.tolist(), 'fit_points': len(fit),
              'validation_points': len(validation), 'validation_error_mm': errors.tolist(),
              'max_error_mm': float(max(errors)), 'threshold_mm': threshold,
              'validated': bool(max(errors) <= threshold), 'source': 'measured_external_camera'}
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(result, indent=2), encoding='utf-8')
    return result


def click_to_base(pixel, calibration, intrinsic, image_size):
    if not calibration.get('validated') or calibration.get('source') != 'measured_external_camera':
        raise ValueError('外部相机点击标定未通过独立验证')
    if calibration['image_size'] != list(image_size) or intrinsic['image_size'] != list(image_size):
        raise ValueError('画面分辨率已变化，请重新标定')
    p = _point({'pixel': pixel}, 'pixel')
    if np.any(p < 0) or np.any(p >= image_size):
        raise ValueError('点击位置超出画面')
    fit_pixels = np.asarray(calibration.get('fit_pixels', []), dtype=np.float32)
    if fit_pixels.ndim != 2 or fit_pixels.shape[1:] != (2,) or len(fit_pixels) < 4:
        raise ValueError('标定数据缺少选点范围，请重新标定')
    hull = cv2.convexHull(fit_pixels)
    if cv2.pointPolygonTest(hull, tuple(map(float, p)), False) < 0:
        raise ValueError('点击位置超出已测标定区域')
    k = np.asarray(intrinsic['matrix'], dtype=float)
    undistorted = cv2.undistortPoints(p.reshape(1,1,2), k,
                                     np.asarray(intrinsic['distortion'], dtype=float), P=k)
    xy = cv2.perspectiveTransform(undistorted, np.asarray(calibration['homography'], dtype=float)).reshape(2)
    return [float(xy[0]), float(xy[1]), float(calibration['plane_z_mm'])]
