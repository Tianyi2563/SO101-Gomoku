"""Shared wrist/external camera source."""
import os
import threading
import cv2
import numpy as np

class CameraHub:
    def __init__(self, wrist: int | None, external: int | None, mock: bool):
        if wrist is not None and wrist == external and not mock:
            raise ValueError('腕部与外部相机必须使用不同设备编号')
        self.ids = {'wrist': wrist, 'external': external}
        self.mock = mock
        self.caps = {}
        self.lock = threading.RLock()
        if not mock:
            try:
                for name, index in self.ids.items():
                    if index is None:
                        continue
                    cap = cv2.VideoCapture(index, cv2.CAP_DSHOW if os.name == 'nt' else cv2.CAP_ANY)
                    if not cap.isOpened():
                        cap.release()
                        raise RuntimeError(f'{name} 相机 {index} 打不开')
                    self.caps[name] = cap
            except Exception:
                self.close()
                raise

    def frame(self, name):
        if name not in self.ids:
            raise ValueError('未知相机')
        with self.lock:
            if self.mock:
                frame = np.full((480, 640, 3), (210, 210, 210), np.uint8)
                cv2.circle(frame, (360, 230), 32, (0, 0, 0), -1)
                cv2.putText(frame, f'MOCK {name}', (18, 35), cv2.FONT_HERSHEY_SIMPLEX, .8, (0, 220, 240), 2)
                return frame
            if name not in self.caps:
                raise ValueError(f'{name} 相机未配置')
            ok, frame = self.caps[name].read()
            if not ok or frame is None:
                raise RuntimeError(f'{name} 相机读取失败')
            return frame

    def jpg(self, name, overlay=None):
        frame = self.frame(name)
        if overlay:
            frame = overlay(frame)
        ok, data = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 78])
        if not ok:
            raise RuntimeError('JPEG 编码失败')
        return data.tobytes()

    def close(self):
        for cap in self.caps.values():
            cap.release()


