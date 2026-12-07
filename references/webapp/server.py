"""SO-101 JARVIS web backend — stdlib only, no pip install required.

Run:
    python -m webapp.server --port 8765 --mock --open
    python -m webapp.server --hardware --serial COM4 --camera 0

It serves the static dashboard, a small JSON API, SSE events, and MJPEG
camera streams.  Robot motion goes through `RobotService`, which uses the
existing `so101` mock controller when available.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import mimetypes
import queue
import random
import sys
import threading
import time
import webbrowser
from collections import deque
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from webapp.events import EventBus
    from webapp.game import GameService
    from webapp.robot import RobotService, find_so101_dir
    from webapp.vision import VisionService
else:
    from .events import EventBus
    from .game import GameService
    from .robot import RobotService, find_so101_dir
    from .vision import VisionService


STATIC_DIR = Path(__file__).resolve().parent / "static"


class App:
    def __init__(self, mock: bool = True, serial: str = "COM4", camera: int = 0, engine=None) -> None:
        self.bus = EventBus()
        self.robot = RobotService(mock=mock, port=serial)
        self.game = GameService(engine=engine)
        self.vision = VisionService(self.game, camera=camera)
        self.engine = engine
        self.mode = "ai_vs_ai"
        self.estop = False
        self.cheat_level = 0
        self.logs: deque[dict] = deque(maxlen=200)
        self.agent = {"thinking": False, "last_tool": "", "summary": ""}
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="game-loop", daemon=True)
        self._thread.start()
        self.log("JARVIS 后端已启动", "ok")
        self.log(f"机械臂：{'模拟' if mock else '真机'} · so101：{'已加载' if self.robot.arm else '回退'}", "info")

    # ---------------------------------------------------------------- events
    def log(self, text: str, level: str = "info") -> None:
        entry = {
            "ts": datetime.now().astimezone().isoformat(timespec="milliseconds"),
            "text": text,
            "level": level,
        }
        self.logs.append(entry)
        self.bus.publish("log", entry)

    def agent_step(self, step: str, title: str, tool: str = "") -> None:
        self.agent = {"thinking": True, "last_tool": tool, "summary": title}
        self.bus.publish("agent_step", {"step": step, "title": title, "tool": tool})

    def game_event(self) -> None:
        self.bus.publish("game", self.game.snapshot())

    # ---------------------------------------------------------------- loop
    def _loop(self) -> None:
        while not self._stop.wait(0.15):
            if self.estop:
                continue
            try:
                if not self.game.should_ai_move():
                    continue
                result = self.game.ai_move()
                row, col, player = result["row"], result["col"], result["player"]
                self.robot.place_stone(row, col, player)
                label = "X" if player == 1 else "O"
                self.log(f"AI 落子 {label} → ({row + 1}, {col + 1})", "agent")
                self.agent_step("action", f"落子 ({row + 1}, {col + 1})", "place_stone")
                self.game_event()
                board = result["board"]
                if board["winner"]:
                    if board["winner"] == -1:
                        self.log("对局结束：平局", "ok")
                    else:
                        self.log(f"对局结束：{'X' if board['winner'] == 1 else 'O'} 获胜", "ok")
                    self.agent_step("verify", "视觉复核棋盘，确认结果", "detect_board")
            except Exception as exc:  # keep the demo alive; log instead of crashing
                self.log(f"对局循环异常：{exc}", "err")

    # ---------------------------------------------------------------- state
    def snapshot(self) -> dict:
        game = self.game.snapshot()
        return {
            "mode": self.mode,
            "running": game["running"],
            "paused": game["paused"],
            "board": {
                "size": game["size"],
                "win_length": game["win_length"],
                "cells": game["cells"],
                "turn": game["turn"],
                "winner": game["winner"],
                "last_move": game["last_move"],
                "win_line": game["win_line"],
                "moves": game["moves"],
            },
            "robot": self.robot.state(),
            "cameras": [
                {"id": "front", "name": "正面相机", "fps": 12},
                {"id": "wrist", "name": "腕部相机", "fps": 12},
            ],
            "agent": dict(self.agent),
            "gesture": self.vision.detect_gesture(self.mode, game["running"]),
            "safety": {
                "estop": self.estop,
                "within_limits": True,
                "cheat_level": self.cheat_level,
            },
            "events_tail": list(self.logs)[-20:],
        }

    # ---------------------------------------------------------------- commands
    def command(self, type_: str, payload: dict | None = None) -> dict:
        payload = payload if isinstance(payload, dict) else {}
        try:
            if type_ == "estop":
                return self._estop()
            if type_ == "clear_estop":
                self.estop = False
                self.bus.publish("safety", {"estop": False})
                self.log("急停已复位", "ok")
                return {"ok": True}
            if self.estop:
                return {"ok": False, "code": "estop_latched", "message": "急停未复位"}

            if type_ == "start_game":
                mode = str(payload.get("mode", self.mode))
                size = int(payload.get("size", self.game.size))
                first = int(payload.get("first", 1))
                self.mode = mode
                self.game.set_mode(mode)
                board = self.game.start(mode=mode, size=size, first=first)
                self.log(f"新对局开始 · {label_of_mode(mode)} · {size}×{size}", "ok")
                self.agent_step("perception", "初始化棋盘，读取相机与机械臂状态", "detect_board")
                self.bus.publish("game", board)
                return {"ok": True, "accepted": True, "board": board}

            if type_ == "pause_game":
                self.game.pause()
                self.log("已暂停", "warn")
                self.game_event()
                return {"ok": True}

            if type_ == "resume_game":
                self.game.resume()
                self.log("继续对局", "ok")
                self.game_event()
                return {"ok": True}

            if type_ == "reset_game":
                self.game.reset()
                self.cheat_level = 0
                self.log("棋盘已重置", "ok")
                self.agent_step("verify", "棋盘复位", "reset")
                self.game_event()
                return {"ok": True, "board": self.game.snapshot()}

            if type_ == "human_move":
                board = self.game.human_move(int(payload["row"]), int(payload["col"]))
                row, col = int(payload["row"]), int(payload["col"])
                self.log(f"人类落子 O → ({row + 1}, {col + 1})", "ok")
                self.agent_step("verify", f"确认人类落子 ({row + 1}, {col + 1})", "detect_board")
                self.bus.publish("game", board)
                return {"ok": True, "board": board}

            if type_ == "ai_move":
                result = self.game.ai_move()
                row, col, player = result["row"], result["col"], result["player"]
                self.robot.place_stone(row, col, player)
                self.log(f"AI 落子 {'X' if player == 1 else 'O'} → ({row + 1}, {col + 1})", "agent")
                self.agent_step("action", f"落子 ({row + 1}, {col + 1})", "place_stone")
                self.bus.publish("game", result["board"])
                return {"ok": True, **result}

            if type_ == "set_mode":
                mode = str(payload.get("mode", "ai_vs_ai"))
                self.mode = mode
                self.game.set_mode(mode)
                self.game.reset()
                self.log(f"模式切换 → {label_of_mode(mode)}", "agent")
                self.agent_step("decision", f"切换到 {label_of_mode(mode)}")
                self.game_event()
                return {"ok": True}

            if type_ in ("move_pose", "home", "wave", "nod"):
                name = "home" if type_ == "home" else str(payload.get("name", type_))
                if type_ == "wave":
                    result = self.robot.wave()
                elif type_ == "nod":
                    result = self.robot.nod()
                else:
                    result = self.robot.move_to_pose(name)
                self.log(f"机械臂动作：{type_}", "info")
                self.agent_step("action", f"执行 {type_}", type_)
                return result

            if type_ == "move_tip":
                direction = str(payload.get("direction", "forward"))
                distance = float(payload.get("distance_mm", 20))
                result = self.robot.move_tip(direction, distance)
                self.log(f"末端移动：{direction} {distance:.0f} mm", "info")
                return result

            if type_ == "set_gripper":
                value = float(payload.get("value", 50))
                result = self.robot.set_gripper(value)
                self.log(f"夹爪 → {value:.0f}", "info")
                return result

            if type_ == "place_stone":
                result = self.robot.place_stone(int(payload["row"]), int(payload["col"]),
                                                int(payload.get("player", 1)))
                self.agent_step("action", "执行落子动作", "place_stone")
                return result

            if type_ == "stop":
                self.robot.stop()
                self.game.pause()
                self.log("已停止运动", "warn")
                return {"ok": True}

            if type_ == "cheat_event":
                level = max(1, min(3, int(payload.get("level", self.cheat_level + 1))))
                self.cheat_level = level
                self.bus.publish("cheat", {"level": level})
                self.robot.pulse(f"cheat:{level}", 1.2)
                texts = {1: "检测到棋子位置异常 · 正在纠正",
                         2: "第二次违规 · 机械臂阻止继续落子",
                         3: "第三次违规 · 进入破防模式"}
                self.log(texts[level], "warn" if level == 1 else "err")
                if level >= 2:
                    self.game.pause()
                return {"ok": True, "level": level}

            if type_ == "voice_text":
                return self.voice_text(str(payload.get("text", "")))

            if type_ == "listen":
                text = random.choice(["开始一局人机对战", "向前移动五厘米", "举起右手", "最帅的是谁", "暂停"])
                return {"ok": True, "text": text}

            if type_ == "capture_photo":
                result = self.vision.capture(str(payload.get("camera", "front")))
                self.log(f"拍照：{result.get('path', '')}", "info")
                return result

            return {"ok": False, "code": "unknown_command", "message": f"未知命令 {type_}"}
        except KeyError as exc:
            return {"ok": False, "code": "bad_request", "message": f"缺少参数 {exc}"}
        except ValueError as exc:
            return {"ok": False, "code": "bad_request", "message": str(exc)}
        except Exception as exc:
            self.log(f"命令 {type_} 失败：{exc}", "err")
            return {"ok": False, "code": "internal", "message": str(exc)}

    # ---------------------------------------------------------------- voice
    def voice_text(self, text: str) -> dict:
        text = (text or "").strip()
        if not text:
            return {"ok": False, "code": "bad_request", "message": "空指令"}
        self.bus.publish("voice", {"speaker": "human", "text": text})
        self.log(f"语音：{text}", "info")
        self.agent_step("perception", f"识别语音：{text}", "listen")

        reply = ""
        if any(k in text for k in ("最帅", "谁最帅")):
            reply = "当然是助教老师。"
            self.robot.wave()
            self.agent_step("action", "触发敬礼动作", "wave")
        elif any(k in text for k in ("紧张", "害怕")):
            reply = "我不紧张，我只怕被拔电源。"
        elif any(k in text for k in ("开始", "开局")):
            result = self.command("start_game", {"mode": self.mode, "size": self.game.size,
                                                 "first": int(self.game.first)})
            reply = "好的，开局。" if result.get("ok") else result.get("message", "开局失败")
        elif "暂停" in text:
            self.command("pause_game", {})
            reply = "已暂停。"
        elif "继续" in text:
            self.command("resume_game", {})
            reply = "继续。"
        elif any(k in text for k in ("重置", "重开")):
            self.command("reset_game", {})
            reply = "棋盘已重置。"
        elif any(k in text for k in ("回家", "回中位", "复位")):
            self.command("home", {})
            reply = "回到安全位。"
        elif "挥手" in text:
            self.command("wave", {})
            reply = "挥手。"
        elif "点头" in text:
            self.command("nod", {})
            reply = "点头。"
        elif "张开" in text:
            self.command("set_gripper", {"value": 85})
            reply = "夹爪张开。"
        elif any(k in text for k in ("夹住", "闭合")):
            self.command("set_gripper", {"value": 10})
            reply = "夹爪闭合。"
        elif any(k in text for k in ("前进", "向前")):
            self.command("move_tip", {"direction": "forward", "distance_mm": 20})
            reply = "向前 20 毫米。"
        elif "后退" in text:
            self.command("move_tip", {"direction": "back", "distance_mm": 20})
            reply = "向后 20 毫米。"
        elif "向左" in text:
            self.command("move_tip", {"direction": "left", "distance_mm": 20})
            reply = "向左 20 毫米。"
        elif "向右" in text:
            self.command("move_tip", {"direction": "right", "distance_mm": 20})
            reply = "向右 20 毫米。"
        elif "向上" in text:
            self.command("move_tip", {"direction": "up", "distance_mm": 20})
            reply = "向上 20 毫米。"
        elif "向下" in text:
            self.command("move_tip", {"direction": "down", "distance_mm": 20})
            reply = "向下 20 毫米。"
        elif "作弊" in text:
            self.command("cheat_event", {"level": min(3, self.cheat_level + 1)})
            reply = "检测到异常。"
        elif any(k in text for k in ("你好", "hello", "hi")):
            reply = "你好，我是 SO-101 JARVIS。"
        else:
            reply = f"收到：{text}"
            self.agent_step("decision", f"解析指令：{text}")

        self.agent_step("verify", "完成", "voice")
        self.bus.publish("voice", {"speaker": "robot", "text": reply, "reply": reply})
        return {"ok": True, "reply": reply}

    def _estop(self) -> dict:
        self.estop = True
        self.game.pause()
        self.robot.stop()
        self.bus.publish("safety", {"estop": True})
        self.log("紧急停止已触发：所有运动停止", "err")
        return {"ok": True, "estop": True}

    def close(self) -> None:
        self._stop.set()
        self.robot.close()
        self.vision.close()


def label_of_mode(mode: str) -> str:
    return {"ai_vs_ai": "AI 自对弈", "leader": "主从遥操作", "gesture": "手势控制"}.get(mode, mode)


def load_engine(path: str):
    """Load an external `choose_move(cells, player, size)` from a Python file."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("jarvis_external_engine", path)
    if spec is None or spec.loader is None:
        raise ValueError(f"无法加载引擎：{path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    choose_move = getattr(module, "choose_move", None)
    if not callable(choose_move):
        raise ValueError(f"{path} 里没有可调用的 choose_move(cells, player, size)")
    return choose_move


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"
    server_version = "SO101Jarvis/1.0"

    @property
    def app(self) -> App:
        return self.server.app  # type: ignore[attr-defined]

    def log_message(self, fmt: str, *args) -> None:
        return

    # ---------------------------------------------------------------- helpers
    def send_json(self, obj: dict, status: int = 200) -> None:
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def read_json(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0 or length > 1_000_000:
                return {}
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception:
            return {}

    # ---------------------------------------------------------------- GET
    def do_GET(self) -> None:
        path = urlparse(self.path).path
        try:
            if path == "/api/health":
                self.send_json({
                    "ok": True,
                    "version": "1.0",
                    "mock": self.app.robot.mock,
                    "so101": self.app.robot.arm is not None,
                    "camera": self.app.vision.has_camera,
                })
                return
            if path == "/api/state":
                self.send_json(self.app.snapshot())
                return
            if path == "/api/events":
                self.stream_events()
                return
            if path.startswith("/api/video/"):
                cam = path.rsplit("/", 1)[-1] or "front"
                self.stream_mjpeg(cam)
                return
            if path == "/favicon.ico":
                self.send_response(204)
                self.end_headers()
                return
            if path.startswith("/static/"):
                path = path[len("/static"):]
            self.serve_file(path)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:
            try:
                self.send_json({"ok": False, "code": "internal", "message": str(exc)}, 500)
            except Exception:
                pass

    # ---------------------------------------------------------------- POST
    def do_POST(self) -> None:
        path = urlparse(self.path).path
        try:
            if path == "/api/command":
                body = self.read_json()
                result = self.app.command(str(body.get("type", "")), body.get("payload") or {})
                self.send_json(result)
                return
            if path == "/api/voice/listen":
                text = random.choice(["开始一局人机对战", "向前移动五厘米", "最帅的是谁", "暂停"])
                self.send_json({"ok": True, "text": text})
                return
            self.send_json({"ok": False, "code": "not_found", "message": path}, 404)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:
            try:
                self.send_json({"ok": False, "code": "internal", "message": str(exc)}, 500)
            except Exception:
                pass

    # ---------------------------------------------------------------- static
    def serve_file(self, path: str) -> None:
        rel = unquote(path.lstrip("/")) or "index.html"
        target = (STATIC_DIR / rel).resolve()
        try:
            target.relative_to(STATIC_DIR.resolve())
        except ValueError:
            self.send_json({"ok": False, "code": "forbidden"}, 403)
            return
        if not target.is_file():
            self.send_json({"ok": False, "code": "not_found", "message": rel}, 404)
            return
        data = target.read_bytes()
        ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        if target.suffix == ".html":
            ctype = "text/html; charset=utf-8"
        elif target.suffix == ".css":
            ctype = "text/css; charset=utf-8"
        elif target.suffix == ".js":
            ctype = "application/javascript; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    # ---------------------------------------------------------------- streams
    def stream_events(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()
        bus = self.app.bus
        q = bus.subscribe()
        try:
            self.wfile.write(b": connected\n\n")
            self.wfile.flush()
            while True:
                try:
                    event = q.get(timeout=15)
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
                    continue
                payload = json.dumps(event["data"], ensure_ascii=False)
                frame = f"event: {event['kind']}\ndata: {payload}\n\n".encode("utf-8")
                self.wfile.write(frame)
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            bus.unsubscribe(q)

    def stream_mjpeg(self, cam: str) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()
        try:
            while True:
                jpg = self.app.vision.frame(cam)
                if not jpg:
                    time.sleep(0.2)
                    continue
                self.wfile.write(b"--frame\r\n")
                self.wfile.write(b"Content-Type: image/jpeg\r\n")
                self.wfile.write(f"Content-Length: {len(jpg)}\r\n\r\n".encode("ascii"))
                self.wfile.write(jpg)
                self.wfile.write(b"\r\n")
                self.wfile.flush()
                time.sleep(0.08)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, addr, app: App):
        super().__init__(addr, Handler)
        self.app = app


def main() -> int:
    parser = argparse.ArgumentParser(description="SO-101 JARVIS web backend")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--hardware", action="store_true", help="connect the real arm instead of mock")
    parser.add_argument("--serial", default="COM4", help="serial port for --hardware")
    parser.add_argument("--camera", type=int, default=0)
    parser.add_argument("--engine", help="Python file exposing choose_move(cells, player, size)")
    parser.add_argument("--open", action="store_true", help="open the dashboard in the default browser")
    args = parser.parse_args()

    engine = None
    if args.engine:
        try:
            engine = load_engine(args.engine)
        except Exception as exc:
            print(f"引擎加载失败：{exc}", file=sys.stderr)
            return 1

    mock = not args.hardware
    try:
        app = App(mock=mock, serial=args.serial, camera=args.camera, engine=engine)
        server = Server((args.host, args.port), app)
    except OSError as exc:
        print(f"无法监听 {args.host}:{args.port}：{exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"启动失败：{exc}", file=sys.stderr)
        return 1

    url_host = "127.0.0.1" if args.host in ("0.0.0.0", "::") else args.host
    url = f"http://{url_host}:{args.port}/"
    print("SO-101 JARVIS 后端")
    print(f"  {url}")
    print(f"  模式：{'模拟' if mock else '真机'} · 摄像头：{'真实' if app.vision.has_camera else '模拟'}")
    print(f"  so101：{find_so101_dir() or '未找到（使用回退机械臂）'}")
    print(f"  引擎：{args.engine if args.engine else '内置（Minimax / 启发式）'}")
    print("  按 Ctrl+C 停止")
    if args.open:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n正在停止…")
    finally:
        server.server_close()
        app.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
