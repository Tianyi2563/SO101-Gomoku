"""Camera + board perception adapter.

Today: a generated mock frame (PIL) so the web UI has a live-looking feed
without a camera.  If OpenCV + a camera are available, real frames are used.
Replace `detect_board` with Li Jing's vision adapter when it lands.
"""
from __future__ import annotations

import io
import threading
import time
from datetime import datetime
from pathlib import Path

try:  # Pillow is present in the bundled runtime; keep the import optional.
    from PIL import Image, ImageDraw, ImageFont
except Exception:  # pragma: no cover
    Image = ImageDraw = ImageFont = None


class VisionService:
    def __init__(self, game, camera: int = 0) -> None:
        self.game = game
        self.camera = camera
        self._lock = threading.Lock()
        self._cv2 = None
        self._cap = None
        self._font = None
        self._font_small = None
        self._load_fonts()
        self._open_camera()

    def _load_fonts(self) -> None:
        if ImageFont is None:
            return
        for path in ("C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/msyhbd.ttc",
                     "C:/Windows/Fonts/simhei.ttf"):
            try:
                self._font = ImageFont.truetype(path, 16)
                self._font_small = ImageFont.truetype(path, 12)
                return
            except Exception:
                continue
        try:
            self._font = ImageFont.truetype("C:/Windows/Fonts/consola.ttf", 16)
            self._font_small = ImageFont.truetype("C:/Windows/Fonts/consola.ttf", 12)
        except Exception:
            self._font = ImageFont.load_default()
            self._font_small = ImageFont.load_default()

    def _open_camera(self) -> None:
        try:
            import cv2  # type: ignore

            cap = cv2.VideoCapture(self.camera, cv2.CAP_DSHOW)
            if not cap.isOpened():
                cap.release()
                cap = cv2.VideoCapture(self.camera)
            if cap.isOpened():
                self._cv2 = cv2
                self._cap = cap
        except Exception:
            self._cv2 = None
            self._cap = None

    @property
    def has_camera(self) -> bool:
        return self._cap is not None

    # ---------------------------------------------------------------- frames
    def frame(self, cam: str = "front") -> bytes:
        if self._cap is not None and self._cv2 is not None:
            try:
                ok, frame = self._cap.read()
                if ok and frame is not None:
                    ok, encoded = self._cv2.imencode(".jpg", frame, [self._cv2.IMWRITE_JPEG_QUALITY, 72])
                    if ok:
                        return encoded.tobytes()
            except Exception:
                pass
        return self._mock_frame(cam)

    def _mock_frame(self, cam: str) -> bytes:
        if Image is None:
            return b""
        width, height = 640, 480
        image = Image.new("RGB", (width, height), (5, 8, 15))
        draw = ImageDraw.Draw(image)

        # subtle camera grid
        for x in range(0, width, 32):
            draw.line((x, 0, x, height), fill=(11, 18, 30))
        for y in range(0, height, 32):
            draw.line((0, y, width, y), fill=(11, 18, 30))

        # table
        draw.rectangle((26, 300, width - 26, height - 30), fill=(12, 18, 28), outline=(30, 44, 66))

        board = self.game.snapshot()
        size = board["size"]
        side = 300 if cam == "front" else 360
        left = (width - side) // 2
        top = (height - side) // 2 + 6
        draw.rectangle((left - 10, top - 10, left + side + 10, top + side + 10), fill=(20, 28, 42), outline=(53, 224, 255))
        cell = side / size

        for i in range(size + 1):
            x = left + i * cell
            y = top + i * cell
            draw.line((x, top, x, top + side), fill=(70, 90, 120), width=1 if size > 3 else 2)
            draw.line((left, y, left + side, y), fill=(70, 90, 120), width=1 if size > 3 else 2)

        # Pieces are drawn by the browser canvas (HUD overlay); the camera frame
        # only provides the physical board and arms so the two do not double up.

        if cam == "front":
            # two decorative arm silhouettes
            draw.line([(60, 470), (150, 330), (235, 360)], fill=(90, 110, 140), width=10, joint="curve")
            draw.line([(width - 60, 470), (width - 150, 330), (width - 235, 360)], fill=(90, 110, 140), width=10, joint="curve")
            for x, y in ((150, 330), (235, 360), (width - 150, 330), (width - 235, 360)):
                draw.ellipse((x - 6, y - 6, x + 6, y + 6), fill=(200, 120, 50))

        # labels
        draw.text((18, 16), f"模拟摄像头 {'01' if cam == 'front' else '02'}", font=self._font, fill=(53, 224, 255))
        draw.text((18, 38), "SO-101 JARVIS · 640×480 · 12 帧/秒", font=self._font_small, fill=(120, 150, 190))
        draw.text((width - 190, 16), datetime.now().strftime("%H:%M:%S"), font=self._font, fill=(200, 215, 235))
        turn = "AI" if board["turn"] == 1 or self.game.mode == "ai_vs_ai" else "人类"
        draw.text((18, height - 34), f"{board['size']}×{board['size']} · 轮到：{turn} · 步数：{board['moves']}",
                  font=self._font_small, fill=(180, 200, 220))

        buffer = io.BytesIO()
        image.save(buffer, format="JPEG", quality=72)
        return buffer.getvalue()

    # ---------------------------------------------------------------- perception
    def detect_board(self) -> dict:
        state = self.game.snapshot()
        return {
            "size": state["size"],
            "cells": state["cells"],
            "confidence": 0.98,
            "corners": [[0.18, 0.16], [0.82, 0.16], [0.82, 0.84], [0.18, 0.84]],
        }

    def detect_gesture(self, mode: str, running: bool) -> dict:
        active = mode == "gesture" and running
        return {
            "hand": active,
            "gesture": "open" if active else "none",
            "landmarks": [],
            "confidence": 0.9 if active else 0.0,
        }

    def capture(self, cam: str = "front") -> dict:
        folder = Path(__file__).resolve().parent / "captured_photos"
        folder.mkdir(exist_ok=True)
        path = folder / f"{cam}_{datetime.now():%Y%m%d_%H%M%S}.jpg"
        data = self.frame(cam)
        if data:
            path.write_bytes(data)
        return {"ok": bool(data), "path": str(path), "camera": cam}

    def close(self) -> None:
        if self._cap is not None:
            try:
                self._cap.release()
            except Exception:
                pass
            self._cap = None
