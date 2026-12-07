# Web ↔ 机器人 ↔ 棋局 接口约定 v1.0

> 目的：让郝翔的网页、李晶的机器人整合层、负责人的下棋模块**可以并行开发**。
> 规则：先有 mock，后有真机；接口冻结后只加字段，不删字段、不改单位。
>
> **v1 实现状态（2026-11-16）**：`webapp/server.py` 已按本文件实现。v1 用 **SSE `/api/events` + 500ms 轮询 `/api/state`**，WebSocket 作为后续升级；命令响应不回显 `id`。

## 0. 角色与边界

| 角色 | 负责 | 不负责 |
|---|---|---|
| 郝翔（Web） | 页面、交互、摄像头展示、日志、演示视频、反作弊 UI | IK、视觉识别、下棋算法、串口 |
| 李晶（整合） | `RobotAdapter`、`VisionAdapter`、把旧代码跑通、真机/ mock 切换 | 网页布局、棋局规则 |
| 下棋负责人 | `GameAdapter`、棋盘坐标→机械臂坐标、防作弊状态机 | 网页、摄像头页面 |
| 共同 | 本文件、`--mock` 数据、每周联调 | — |

**最重要的原则：网页只认 JSON，不 import 任何机械臂/视觉代码。**

---

## 1. 运行方式

```powershell
# 只跑网页（mock，不需要任何后端）
cd webapp\static
python -m http.server 8765

# 接后端（李晶提供）
python -m webapp.server --mock          # 假数据
python -m webapp.server --hardware      # 真机，必须现场确认
```

默认地址 `http://127.0.0.1:8765`；端口可配。

---

## 2. 数据模型

### 2.1 棋盘 `Board`

```json
{
  "size": 3,
  "win_length": 3,
  "cells": [[0,0,0],[0,1,0],[2,0,0]],
  "turn": 2,
  "winner": 0,
  "last_move": [1,1],
  "win_line": [],
  "moves": 3
}
```

- `cells[r][c]`：`0` 空、`1` X（AI）、`2` O（人类）。
- `winner`：`0` 未结束、`1` X 胜、`2` O 胜、`-1` 平局。
- `size`：`3`（井字棋）或 `15`（五子棋）；`win_length` 对应 `3` / `5`。
- 坐标从 0 开始；网页显示时 +1。

### 2.2 机器人 `RobotState`

```json
{
  "connected": true,
  "mock": true,
  "moving": false,
  "joints": {
    "shoulder_pan": 12.3,
    "shoulder_lift": 40.1,
    "elbow_flex": -60.2,
    "wrist_flex": 20.0,
    "wrist_roll": 0.0,
    "gripper": 45.0
  },
  "tip_mm": [120.5, 40.2, 80.1],
  "gripper": 45.0,
  "temperature_c": null
}
```

- 关节单位是 **LeRobot 校准归一化值**（约 -100..100），**不是角度**。网页只展示，不换算。
- `tip_mm` 是基座坐标系末端位置，单位 mm。
- `temperature_c` 没有就 `null`，网页显示 `—`。

### 2.3 事件 `Event`

```json
{
  "seq": 1024,
  "ts": "2026-11-16T19:00:00.000+08:00",
  "kind": "agent_step",
  "data": { "step": "decision", "title": "选择 (7,7)", "tool": "ai_move", "args": {} }
}
```

`kind` 取值：`log`、`agent_step`、`game`、`cheat`、`safety`、`robot`、`voice`。

---

## 3. HTTP API

### `GET /api/health`

```json
{ "ok": true, "version": "1.0", "mock": true, "so101": true, "camera": false }
```

### `GET /api/state`

返回网页首屏需要的全部状态：

```json
{
  "mode": "ai_vs_ai",
  "running": true,
  "paused": false,
  "board": { "...": "见 2.1" },
  "robot": { "...": "见 2.2" },
  "cameras": [
    { "id": "front", "name": "正面相机", "fps": 12 },
    { "id": "wrist", "name": "腕部相机", "fps": 12 }
  ],
  "agent": { "thinking": false, "last_tool": "ai_move", "summary": "..." },
  "gesture": { "hand": false, "gesture": "none", "confidence": 0.0 },
  "safety": { "estop": false, "within_limits": true, "cheat_level": 0 },
  "events_tail": []
}
```

网页每 500ms 轮询一次；SSE 只推事件，不推全量状态。

### `POST /api/command`

统一命令入口。请求：

```json
{ "id": "c-8f3a", "type": "start_game", "payload": { "mode": "ai_vs_ai", "size": 3, "first": 1 } }
```

响应：

```json
{ "ok": true, "accepted": true }
```

同步命令会直接返回结果（例如 `human_move` 返回 `{ok, board}`）；异步动作返回 `accepted`，结果通过 SSE / 状态轮询推送。`id` 可选，v1 不回显。

命令清单：

| type | payload | 说明 |
|---|---|---|
| `start_game` | `{mode,size,first}` | 新开一局；`first` 1=AI 先手，2=人类先手 |
| `pause_game` | `{}` | 暂停 |
| `resume_game` | `{}` | 继续 |
| `reset_game` | `{}` | 重置棋盘 |
| `human_move` | `{row,col}` | 人类落子（Leader/Gesture 模式） |
| `ai_move` | `{}` | 让 AI 走一步（调试/演示用） |
| `set_mode` | `{mode}` | `ai_vs_ai` / `leader` / `gesture` |
| `place_stone` | `{row,col,player}` | 直接让机械臂在指定格落子（负责人/调试用） |
| `move_pose` | `{name}` | 预设姿态，如 `home` / `stand` |
| `move_tip` | `{direction,distance_mm}` | `direction`: `forward/back/left/right/up/down` |
| `set_gripper` | `{value}` | 0–100 |
| `home` | `{}` | 回安全位 |
| `stop` | `{}` | 停止运动并锁存 |
| `estop` | `{}` | 急停；必须绕过队列，立即执行 |
| `voice_text` | `{text}` | 文本指令（语音识别后的结果） |
| `listen` | `{seconds}` | 录一句并识别，结果走 `voice` 事件 |
| `speak` | `{text}` | TTS |
| `cheat_event` | `{level}` | 1/2/3，触发反作弊 UI 与动作 |
| `capture_photo` | `{camera}` | 拍照，返回 `photo` 事件 |
| `run_demo` | `{demo_id}` | 复现课程功能，见 §6 |

> **v1 已实现**：`start_game`、`pause_game`、`resume_game`、`reset_game`、`human_move`、`ai_move`、`set_mode`、`move_pose/home/wave/nod`、`move_tip`、`set_gripper`、`stop`、`estop`、`clear_estop`、`voice_text`、`listen`、`cheat_event`、`capture_photo`。
> `place_stone` 目前是演示手势（真实棋盘→机械臂映射由负责人补）；`speak`、`run_demo` 下一版实现。

错误码（HTTP 400/409/423）：

```json
{ "ok": false, "code": "estop_latched", "message": "急停未复位" }
```

常见 `code`：`bad_request`、`estop_latched`、`not_your_turn`、`illegal_move`、`robot_busy`、`hardware_unavailable`、`not_a_bundle`。

### `GET /api/video/{camera}`

返回 `multipart/x-mixed-replace` 的 MJPEG。`camera` 取 `front` / `wrist`；分辨率建议 640×480，JPEG 质量 70，15–30 FPS。

### `GET /api/events`

SSE 长连接（v1 使用它，不要求 WS）。格式：

```text
event: log
data: {"ts":"...","text":"AI 落子 X → (1, 1)","level":"agent"}

event: agent_step
data: {"step":"action","title":"落子 (1,1)","tool":"place_stone"}

event: cheat
data: {"level":1}

event: voice
data: {"speaker":"robot","text":"好的，开局。","reply":"好的，开局。"}

event: safety
data: {"estop":false}
```

`kind`：`log`、`agent_step`、`cheat`、`voice`、`safety`。网页断线后 EventSource 自动重连，再用 `/api/state` 补齐。

### `WS /ws`（后续）

v1 未实现；如果以后需要双向低延迟，再按原设计加 WebSocket，SSE 可以保留作为降级。

---

## 4. Python 适配器（李晶实现）

```python
from typing import Protocol

class RobotAdapter(Protocol):
    def state(self) -> dict: ...
    def move_to_pose(self, name: str, duration: float | None = None) -> dict: ...
    def move_tip(self, direction: str, distance_mm: float) -> dict: ...
    def set_gripper(self, value: float) -> dict: ...
    def home(self) -> dict: ...
    def stop(self) -> dict: ...
    def place_stone(self, row: int, col: int, player: int) -> dict: ...
    def pick_stone(self, player: int) -> dict: ...
```

`place_stone` / `pick_stone` 是**棋局专用**：棋盘坐标 → 机械臂坐标的映射由李晶/负责人完成，网页永远不传关节角。

```python
class VisionAdapter(Protocol):
    def capture(self, camera: str) -> bytes: ...              # JPEG
    def detect_board(self, camera: str) -> dict: ...          # {cells, confidence, corners}
    def detect_gesture(self, camera: str) -> dict: ...        # {hand, landmarks, gesture}
```

`detect_board` 返回的 `cells` 直接是 2.1 的二维数组；`confidence` 0–1；`corners` 是棋盘四角像素坐标，网页用来画透视框。

```python
class VoiceAdapter(Protocol):
    def listen(self, seconds: float = 3.0) -> dict: ...        # {text, confidence}
    def speak(self, text: str) -> dict: ...                   # {ok}
```

```python
class GameAdapter(Protocol):
    def new_game(self, mode: str, size: int, first: int) -> dict: ...
    def state(self) -> dict: ...                              # 2.1
    def human_move(self, row: int, col: int) -> dict: ...
    def ai_move(self) -> dict: ...
    def cheat_event(self, level: int) -> dict: ...
```

**v1 的外部引擎接入口**（给安宁逸的井字棋/pipeline）：

```python
def choose_move(cells: list[list[int]], player: int, size: int) -> tuple[int, int] | None:
    ...
```

- `cells`：`size x size`，0 空 / 1 X / 2 O。
- `player`：1 或 2。
- 返回 0-based `(row, col)`；返回 `None` 或非法格就回退到内置引擎。
- 启动：`python -m webapp.server --engine path\to\tictactoe.py`。
- 示例：`webapp/engine_example.py`。

**Mock 必须和真机同形状。** 没有硬件的日子，用 `MockRobot` 返回插值关节、`MockVision` 返回脚本棋盘、`MockGame` 返回合法落点；网页照常开发。

---

## 5. 安全约束（后端强制，不靠前端）

1. `estop` 不排队：直接调用 `arm.hold()` 并置锁存位；所有后续运动命令返回 `estop_latched`。
2. 任何运动前检查 `estop`、`robot.connected`、关节限位、单次位移上限。
3. `place_stone` 只接受 `0 <= row,col < size`，且目标格为空。
4. 同一时刻只允许一个运动命令；并发返回 `robot_busy`。
5. 网页的「Mock/Hardware」只是显示；真正的模式由后端启动参数决定，前端不能切换。
6. 反作弊第三级的「毁棋盘」只做 UI 特效或安全预设动作，**不能真的砸棋盘/超限运动**。

---

## 6. 课程功能复现（`run_demo`）

`demo_id` 与旧代码的对应：

| demo_id | 内容 | 入口 |
|---|---|---|
| `presets` | 预设姿态 / 预设动作 | `app_1_1_presets.py` |
| `ik` | 末端直线 / 逆运动学 | `app_1_2_ik.py` |
| `voice` | 语音指令 → 动作 | `app_2_1_voice.py` |
| `vision_ball` | 黑球视觉闭环 | `app_2_2_vision.py` |
| `photo_imitate` | 拍照 → VLM → 六关节模仿 | `so101_demo/vision_imitation.py` |
| `llm_tools` | 文本 → LLM tool call → 挥手/点头 | `so101_demo/action_agent.py` |
| `llm_scene` | 腕部相机 + 语音 + 受限工具调用 | `so101_demo/scene_agent.py` |

`run_demo` 返回：

```json
{ "ok": true, "demo_id": "presets", "steps": 3, "log": "..." }
```

网页把 `steps` 渲染成执行日志；过程事件走 SSE（v1）；`run_demo` 本身下一版实现。

---

## 7. 版本与冻结

- `contract: "1.0"`；字段只增不删，单位不变。
- **第 3 天结束前冻结**；冻结后新增字段必须双方确认。
- 接口变更记录在本文件末尾：

| 日期 | 版本 | 变更 | 人 |
|---|---|---|---|
| 2026-11-16 | 1.0 | 初稿 | 郝翔 |
