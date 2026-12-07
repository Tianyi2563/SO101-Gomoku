# SO-101 JARVIS 网页基本代码（给安宁逸）

## 最快跑起来

解压后双击 **`start_web.bat`**，或在本目录执行：

```powershell
python -m webapp.server --port 8765 --mock --open
```

浏览器打开 <http://127.0.0.1:8765/>。

依赖：Python 3.10+、`numpy`、`Pillow`。

```powershell
pip install -r webapp\requirements.txt
```

## 你的井字棋怎么接（最省事）

写一个函数：

```python
def choose_move(cells, player, size):
    # cells: size x size，0 空 / 1 X / 2 O
    # 返回 0-based (row, col)；None 就回退到内置 minimax
    ...
```

启动时挂上：

```powershell
python -m webapp.server --port 8765 --mock --engine path\to\tictactoe.py
```

示例：`webapp/engine_example.py`。  
完整接入说明：`webapp/SYNC_FOR_AN.md`。  
接口字段：`webapp/contracts.md`。

## 目录

```text
start_web.bat          # 双击启动（模拟模式，8765）
webapp/
├─ server.py           # HTTP + SSE + MJPEG + 游戏循环
├─ game.py             # 井字棋/五子棋 + 内置 AI
├─ robot.py            # so101 mock / 真机适配器
├─ vision.py           # 摄像头/棋盘/手势 mock
├─ engine_example.py   # 外部井字棋引擎示例
├─ contracts.md        # 接口约定
├─ SYNC_FOR_AN.md      # 详细接入说明
├─ static/             # 前端（全中文）
└─ smoke_test.py       # 端到端自测
```

## 注意

- 默认 `--mock`，不会驱动真机；真机加 `--hardware --serial COM4`，现场必须有人守着。
- 没有 `so101` 课程包也能跑（机械臂用 `SimpleRobot` 回退）；把 `webapp/` 放在项目根目录（和 `coursework/` 同级）会自动加载 `so101` mock。
- 改前端 `static/` 前在群里说一声，避免和郝翔这边冲突。
