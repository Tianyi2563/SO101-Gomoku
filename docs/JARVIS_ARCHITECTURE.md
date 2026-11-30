# JARVIS 仓库与页面结构

更新：2026-11-18。本文件描述当前可运行代码，而非计划目录。

## 启动与页面

在仓库根目录运行：

```powershell
.venv/Scripts/python.exe -X utf8 scripts/demos/jarvis_web.py --mock-cameras
```

浏览器打开 `http://127.0.0.1:8765/`。顶部在 **JARVIS · 智能体** 与 **AlphaPenta · 五子棋** 两个模式间切换。JARVIS 采用顶栏与左侧五页导航：总览、运动控制、姿态与 IK、视觉与语音、Agent 工作台。运动与视觉语音的原有操作页作为嵌入页面保留，因此旧链接 `/motion`、`/lab` 也可单独打开。嵌入页和首页均访问同一个 `JarvisService` 实例；不会因多个浏览器页面打开第二个串口会话。AlphaPenta 页面位于 `/alphapenta`，采用独立的对局状态服务。

## 当前目录

```text
apps/
  web/                 统一五页导航、总览与状态栏
  api/                 HTTP 路由，静态页面、JSON、JPEG
  motion_web/          运动与姿态/IK 操作组件
  jarvis_lab/          视觉、语音与 Agent 操作组件
  alphapenta/          五子棋棋盘、回合控制与 AI 过程展示
src/so101/
  robot/session.py     原 SO-101 控制器的单会话入口
  motion/service.py    运动、FK/IK、姿态 JSON
  vision/camera.py     腕部/外部相机的共享采帧
  voice/asr.py         浏览器 WAV 解码与 ASR 桥接
  agent/provider.py    多模态模型服务请求
  agent/tools.py       Agent 受限工具 schema
  core/service.py      任务锁、状态、视觉/语音/Agent 编排
  alphapenta/service.py 复用原有棋规、Alpha-Beta 与回合控制器
scripts/demos/
  jarvis_web.py        统一启动入口
  motion_web.py        旧运动页兼容入口
data/presets/          本机姿态 JSON（被 Git 忽略）
data/calibration/      本机内参与手眼标定（被 Git 忽略）
data/sessions/         Agent trace（被 Git 忽略）
configs/               设备配置、模型环境变量示例
references/            原课程代码和旧网页，只作为可核对来源
```

`src/so101_gomoku/` 是原有五子棋项目代码；AlphaPenta 模式复用其中的棋规、Alpha-Beta 决策和回合控制器，使用 `SimulatedTable` 执行回合。JARVIS 的 `src/so101/` 通过 `src.so101` 包名引用，以免与 `references` 中的旧 `so101` 库重名；底层运动学、语音解析和黑球伺服仍复用该库。

## 交互与状态约定

- 顶栏与总览轮询同一后端的 `/api/state`、`/api/lab/state`；当前/目标关节区分显示。3D 视图是依据 URDF FK 生成的**三维关节骨架**，可转视角、拖关节预览；不是 STL 外壳或碰撞模型。
- 姿态库保存当前设备反馈值，写入 `data/presets/poses.json`；可搜索、重命名和执行。旧 `data/motion_web/presets.json` 首次运行时自动迁移。
- IK 工作空间可点击选 XY、拖动或滚轮改 Z，或者直接输入 XYZ；可达性、关节解和残差由后端计算，执行请求重新计算后下发。
- 黑球追踪、语音命令、Agent 与手动运动共用同一个机械臂会话；追踪/Agent 长任务通过任务锁阻止其他运动请求，停止按钮会请求中断并保持当前位置。
- 视觉与语音页包含内参采集及每张图重投影误差报告、腕部手眼求解及独立验证姿态残差。外部固定相机的 eye-to-hand 标定尚未实现。
- Agent 模型只拿到工具 schema，本地服务独立检查次数、幅度、状态/新画面和运动授权。每轮工具结果写入 `data/sessions/agent_trace.jsonl`。原始音频先经本地 ASR，再与新画面一起送到多模态模型；尚无模型原生音频协议适配。
- AlphaPenta 页面展示 10×10 交点棋盘、人执白落子、AI 黑棋应手、搜索统计和“观测→决策→执行→验证”事件。可暂停、新局和演示模拟执行失败后的显式恢复；页面持续显示“离线仿真”，不会向真机下发五子棋动作。

## 验证边界

Mock 功能测试、统一页面与 API 路由测试、JS 语法检查已通过。AlphaPenta 的棋规、决策和回合控制经离线测试；实体棋盘观测、取放与动作验证尚未接入此页面。JARVIS 尚未连接真实相机、麦克风、外部模型或机械臂复测。手眼求解结果不会自动代表精度达标；网页停止按钮为软件保持，不是硬件急停。三维骨架可供控制与讲解，实体碰撞检查仍缺。
