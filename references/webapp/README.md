# SO-101 JARVIS — Web 控制台

这是「SO-101 双臂多模态棋类交互智能体」的 **交互网页 + Python 后端**，对应 proposal 第 3 页的「交互式 JARVIS Web 平台」。

现在有两种运行方式：

| 方式 | 用途 | 需要什么 |
|---|---|---|
| **后端模式（推荐）** | 真实状态、真/假机械臂、摄像头流、AI 对弈、SSE 日志 | Python + numpy + Pillow |
| **纯静态模式** | 只改前端、看布局、现场没网时兜底 | 浏览器 |

![screenshot](screenshot-live.png)

---

## 1. 30 秒跑起来（后端模式）

```powershell
cd D:\DSHworkspace\so101_project
python -m webapp.server --port 8765 --mock --open
```

浏览器会自动打开 <http://127.0.0.1:8765/>。

也可以双击 `start.bat`（Windows）。

**真机模式**（确认机械臂周围安全后再用）：

```powershell
python -m webapp.server --port 8765 --hardware --serial COM4 --camera 0
```

`--serial` 换成设备管理器里的 COM 号；`--camera` 是腕部/正面摄像头编号。

> 没有 `lerobot` / `opencv` 也能跑：机械臂走 `so101` 的 mock 后端，摄像头用 PIL 生成模拟画面。

## 2. 纯静态模式（不改后端时）

```powershell
cd D:\DSHworkspace\so101_project\webapp\static
python -m http.server 8766
```

打开 <http://127.0.0.1:8766/>。页面检测不到 `/api/health` 时会自动退回本地 mock。

---

## 3. 今天已经能用的基本功能

- **三种模式**：AI vs AI / Leader Teleop / Gesture Control，切换会同步到后端并重开一局。
- **开始 / 暂停 / 重置**：后端真实计时；AI 每 1.35 秒走一步。
- **3×3 井字棋**：Minimax，能下满、能判胜负/平局。
- **15×15 五子棋**：棋盘渲染 + 启发式落子（正式引擎由下棋负责人替换）。
- **机械臂状态**：真实 `so101` mock 的 6 个关节、末端 mm、夹爪开度；不是正弦动画了。
- **机械臂动作**：`home`、`wave`、`nod`、`set_gripper`、`move_tip` 都能从后端执行（mock 模式）。
- **语音文本**：输入框/麦克风按钮 → 后端意图解析 → 动作/回复；支持“开始/暂停/重置/挥手/点头/夹爪/前后左右上下/最帅/紧张”等。
- **反作弊**：三级事件；第一级纠正、第二级暂停、第三级破防 UI。
- **日志/事件**：后端 SSE 推送 `log / agent_step / cheat / voice / safety`；前端 500ms 轮询状态。
- **摄像头**：`/api/video/front` 返回 MJPEG（当前是 PIL 模拟画面；有 OpenCV 摄像头时自动用真画面）。
- **拍照**：`capture_photo` 把当前帧存到 `webapp/captured_photos/`。
- **急停**：前端按钮 → 后端 `arm.hold()` + 锁存；再次点击复位。
- **Demo 视频兜底 / 录制模式**：现场断硬件时用。

## 4. 哪些还是 mock

| 模块 | 现在 | 接真后 |
|---|---|---|
| 机械臂 | `so101` mock 后端（真实运动学/插值，不接串口） | 李晶把 `RobotService` 切到 `--hardware` |
| 摄像头 | PIL 生成画面；有 OpenCV 时用真摄像头 | 真摄像头 + 棋盘识别框 |
| 棋盘识别 | 直接用后端棋局状态 | 李晶 `VisionAdapter.detect_board` |
| AI 落子 | 3×3 minimax / 15×15 启发式 | 下棋负责人的正式引擎 |
| 语音识别 | 文本输入 + 模拟麦克风 | `so101.voice` 的 faster-whisper |
| 手势 | 前端画的假骨架 | MediaPipe / 负责人手势模块 |
| 反作弊 | 事件 + UI 特效 | 视觉异常检测 + 负责人状态机 |

## 5. 目录

```
webapp/
├─ server.py          # HTTP + SSE + MJPEG + 命令分发 + 游戏循环
├─ game.py            # 井字棋/五子棋、Minimax、判胜
├─ robot.py           # so101 mock / 真机适配器、动作封装
├─ vision.py          # 摄像头帧、棋盘/手势 mock、拍照
├─ events.py          # SSE 事件总线
├─ smoke_test.py      # 端到端冒烟测试
├─ engine_example.py  # 外部井字棋引擎示例（--engine）
├─ start.bat          # Windows 双击启动（mock，8765）
├─ requirements.txt   # numpy + Pillow（可选 opencv/lerobot）
├─ contracts.md       # 与李晶 / 下棋负责人的接口约定
├─ static/
│  ├─ index.html      # 五个面板
│  ├─ style.css       # 深色 JARVIS 主题
│  ├─ app.js          # 前端状态机 + 后端桥接 + 本地兜底
│  └─ media/          # 放 demo.mp4
├─ screenshot-live.png
├─ screenshot-gomoku.png
└─ README.md
```

## 6. 后端 API 速查

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/health` | `{ok, mock, so101, camera}` |
| GET | `/api/state` | 模式、棋盘、机器人、相机、安全、最近日志 |
| POST | `/api/command` | `{type, payload}`；见下 |
| GET | `/api/events` | SSE：`log / agent_step / cheat / voice / safety` |
| GET | `/api/video/{front\|wrist}` | MJPEG |
| POST | `/api/voice/listen` | 模拟一句识别结果 |

常用命令：

```json
{"type":"start_game","payload":{"mode":"ai_vs_ai","size":3,"first":1}}
{"type":"human_move","payload":{"row":1,"col":1}}
{"type":"pause_game","payload":{}}
{"type":"reset_game","payload":{}}
{"type":"set_mode","payload":{"mode":"gesture"}}
{"type":"wave","payload":{}}
{"type":"move_tip","payload":{"direction":"forward","distance_mm":20}}
{"type":"set_gripper","payload":{"value":60}}
{"type":"voice_text","payload":{"text":"最帅的是谁"}}
{"type":"cheat_event","payload":{"level":1}}
{"type":"estop","payload":{}}
```

完整字段见 [contracts.md](contracts.md)。

## 7. 自测

```powershell
# 先启动服务（另一个窗口）
python -m webapp.server --port 8766 --mock

# 再跑冒烟测试
python webapp\smoke_test.py
```

应看到 `SMOKE OK`，覆盖 health、AI 对弈、Leader 落子、语音彩蛋、作弊事件、拍照。

## 8. 接入安宁逸的井字棋 / pipeline

如果他已经写好一个“给定棋盘、返回落点”的函数，只需要：

```python
# 他的文件，例如 tictactoe.py
def choose_move(cells, player, size):
    # cells: size x size，0 空 / 1 X / 2 O
    # player: 1 或 2
    # 返回 0-based (row, col)；返回 None 就回退到内置引擎
    ...
```

然后启动：

```powershell
python -m webapp.server --port 8765 --mock --engine path\to\tictactoe.py
```

仓库里有一个可运行的最小示例：[engine_example.py](engine_example.py)。它会优先赢、其次堵、再占中心/角，适合先验证接口。

如果他写的是完整 pipeline（视觉 → 决策 → 机械臂），不想只做一个 `choose_move`，也可以：
- 用 `POST /api/command` 驱动网页（`start_game / human_move / ai_move / move_tip / ...`）；
- 或者把 pipeline 包成 `RobotService` / `VisionService` 的同名方法，网页不用改。

## 9. 下一周要做的

1. **李晶**：把 `RobotService` 的 `place_stone` 换成“棋盘坐标 → 机械臂坐标”的真实映射；把 `VisionService.detect_board` 换成真识别。
2. **下棋负责人**：把 `GameService.pick_move` 换成正式引擎；3×3 先保稳，15×15 作为扩展。
3. **郝翔**：在现有页面上加“课程功能复现”标签页（presets / IK / voice / vision / photo-imitate），把旧 demo 包成 `run_demo` 命令。
4. 所有人：保持 `contracts.md` 的字段不变；新增字段只加不删。

## 10. 演示辅助参数

- `?demo=1`：自动开一局 AI vs AI，方便录屏。
- `?board=15`：直接打开 15×15。
- `?nofeed=1`：不加载 MJPEG（截图/排查用）。
- `?nosse=1`：不连 SSE（截图/排查用）。
- `?v=2`：强制刷新缓存。

## 11. 现场演示建议

1. 提前 10 分钟启动，确认顶部 `BACKEND` 和 `MOCK/HARDWARE` 标识。
2. 先放 30 秒录像，再切现场；现场只演一个完整闭环。
3. 反作弊三级放在最后。
4. 任何异常：`Esc` 急停 → `Demo Video Fallback` → 继续讲。

## 12. 常见问题

**Q：`python` 找不到 numpy / Pillow？**
A：用项目自己的 `.venv`，或 `pip install -r webapp\requirements.txt`。

**Q：真机不动？**
A：先用 `--mock` 确认页面和棋局正常；真机需要 `lerobot`、正确 COM 口、12V 供电，并先跑旧项目的 `check_calib.py`。

**Q：摄像头黑屏？**
A：没有 OpenCV 时用 PIL 模拟画面，这是正常的；接真摄像头需要 `pip install opencv-python` 并确认 `--camera` 编号。

**Q：为什么不用 FastAPI/React？**
A：今天的目标是“零依赖跑起来 + 现场不出错”。标准库 HTTP + 原生 JS 没有安装/构建风险；接口稳定后再换框架不迟。
