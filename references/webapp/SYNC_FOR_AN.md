# 给安宁逸：网页基本代码接入说明

> 版本：2026-11-17 · 网页全中文 · 后端 mock 可跑 · 3×3 已通

## 1. 怎么跑（30 秒）

解压后进入包含 `webapp/` 的目录：

```powershell
python -m webapp.server --port 8765 --mock --open
```

浏览器打开 <http://127.0.0.1:8765/>。

依赖：Python 3.10+、`numpy`、`Pillow`。

```powershell
pip install -r webapp\requirements.txt
```

没有 `so101` 课程包也能跑：机械臂会自动回退到 `SimpleRobot`（关节是模拟值，接口不变）。  
如果把 `webapp/` 放在项目根目录（和 `coursework/` 同级），会自动加载 `so101` 的 mock 控制器，关节/末端是真实运动学算出来的。

## 2. 目录

```text
webapp/
├─ server.py          # HTTP + SSE + MJPEG + 命令分发 + 游戏循环
├─ game.py            # 井字棋/五子棋、Minimax、判胜
├─ robot.py           # so101 mock / 真机适配器
├─ vision.py          # 摄像头帧、棋盘/手势 mock、拍照
├─ events.py          # SSE 事件总线
├─ engine_example.py  # 外部井字棋引擎示例
├─ smoke_test.py      # 端到端冒烟测试
├─ contracts.md       # 完整接口约定
├─ start.bat          # Windows 双击启动
└─ static/            # 前端（HTML/CSS/JS）
```

## 3. 你的井字棋怎么接（推荐方式 A，不用改网页）

只需要写一个函数：

```python
# 你的 tictactoe.py
def choose_move(cells, player, size):
    # cells: size x size，0 空 / 1 X / 2 O
    # player: 1 或 2
    # 返回 0-based (row, col)；返回 None 就回退到内置 minimax
    ...
```

启动时挂上：

```powershell
python -m webapp.server --port 8765 --mock --engine path\to\tictactoe.py
```

网页的“开始对局 / AI 自对弈”会直接调用你的 `choose_move`。  
参考实现：[`webapp/engine_example.py`](engine_example.py)（先赢、再堵、再占中心/角）。

## 4. 方式 B：直接改内置

如果你想直接改代码：

- 落子决策：`webapp/game.py` → `GameService.pick_move()`（第 197 行左右）。
- 游戏循环：`webapp/server.py` → `App._loop()`（第 81 行左右），每 1.35 秒让 AI 走一步。
- 命令入口：`webapp/server.py` → `App.command()`（第 138 行左右）。
- 机械臂动作：`webapp/robot.py` → `RobotService`，其中 `place_stone()` 目前是演示手势，真实“棋盘坐标 → 机械臂坐标”需要你/李晶补。

如果你的 pipeline 是完整的“视觉 → 决策 → 机械臂”循环，不想只提供一个 `choose_move`，也可以：
1. 用 `POST /api/command` 驱动网页（`start_game / human_move / ai_move / move_tip / ...`）；
2. 或者把 pipeline 包成 `RobotService` / `VisionService` 的同名方法，网页不用改。

## 5. 关键接口

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/api/state` | 棋盘、机械臂、模式、安全、最近日志 |
| POST | `/api/command` | `{type, payload}`，见 `contracts.md` |
| GET | `/api/events` | SSE：`log / agent_step / cheat / voice / safety` |
| GET | `/api/video/front` | MJPEG 摄像头流 |

常用命令：

```json
{"type":"start_game","payload":{"mode":"ai_vs_ai","size":3,"first":1}}
{"type":"human_move","payload":{"row":1,"col":1}}
{"type":"set_mode","payload":{"mode":"leader"}}
{"type":"reset_game","payload":{}}
{"type":"estop","payload":{}}
```

完整字段见 [`contracts.md`](contracts.md)。

## 6. 当前状态 / 哪些是 mock

| 模块 | 状态 |
|---|---|
| 网页 | 全中文，五种面板、三种模式、快捷动作、语音文本、反作弊、急停、录像兜底 |
| 对弈 | 3×3 minimax 已通；15×15 启发式，等你接正式引擎 |
| 机械臂 | `so101` mock（真实运动学，不接串口）；`--hardware` 可切真机 |
| 摄像头 | PIL 模拟画面；装了 OpenCV 可切真摄像头 |
| 语音 | 文本 + 模拟麦克风；正式 ASR 待接 |
| 视觉/手势 | 前端假骨架；正式检测待接 |
| 反作弊 | 事件 + UI 特效；视觉异常检测待接 |

## 7. 注意

- 默认 `--mock`，不会驱动真机。真机：`--hardware --serial COM4`，现场必须有人守着。
- 同一时间只开一个真机实例，避免抢串口。
- 前端 `static/` 改动前在群里说一声，避免和我这边冲突。
- 自测：先起服务，再 `python webapp/smoke_test.py`；换端口用 `JARVIS_URL=http://127.0.0.1:8765 python webapp/smoke_test.py`。

## 8. 我这边下一步

1. 接你的 `tictactoe.py`，跑一局完整 3×3。
2. 你的 pipeline 稳定后切 15×15 五子棋。
3. 补“课程功能复现”页（presets / IK / voice / vision / photo-imitate）。
4. 最后做排版和现场演示脚本。

有问题直接发我报错截图或终端最后 20 行。
