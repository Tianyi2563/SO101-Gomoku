# JARVIS 视觉、语音与 Agent 工作台

## 启动

在仓库根目录运行 Mock 演示（模拟机械臂与模拟双相机）：

```powershell
.venv/Scripts/python.exe -X utf8 scripts/demos/jarvis_web.py --mock-cameras
```

打开 http://127.0.0.1:8765/ 进入统一五页首页；`/lab` 和 `/motion` 是可单独打开的组件页面。所有页面共用同一个 SO-101 会话。

真实相机、Mock 机械臂：

```powershell
.venv/Scripts/python.exe -X utf8 scripts/demos/jarvis_web.py --wrist-camera 0 --external-camera 1
```

真机必须指定经过核对的串口；网页只在本机监听：

```powershell
.venv/Scripts/python.exe -X utf8 scripts/demos/jarvis_web.py --hardware --port COM5 --wrist-camera 0 --external-camera 1
```

麦克风使用浏览器录制单声道 WAV，后端接已有 `FasterWhisperAsr`。首次识别需有本地模型或可下载模型；可用 `JARVIS_ASR_MODEL` 指定模型名或本地模型目录。浏览器麦克风权限需要允许 localhost。

## 模型配置

拍照模仿和 Agent 需要兼容 `chat/completions` 的多模态模型服务，并支持 `image_url`；Agent 还要求支持 `tools`/function calling。配置写在进程环境变量，不经网页传递密钥：

```powershell
$env:JARVIS_MODEL_URL='https://<provider>/chat/completions'
$env:JARVIS_MODEL_NAME='<支持图像与工具调用的模型名>'
$env:JARVIS_MODEL_KEY='<密钥>'
```

目前语音路线是 **浏览器录音 → 本地 ASR → 文本及腕部相机新帧 → 模型 → 受限工具**。这是视觉语音端到端的系统链路；没有直接把原始音频送进 Qwen-Omni，也未验证特定服务商的音频协议。普通语音命令使用 `so101.voice.parse_command`；开放式对话和工具调用使用独立 Agent 页。

## 功能与边界

- 腕部/外部相机：浏览器每 350 ms 请求 JPEG，可选黑球叠层。未配置相机时显示失败，不伪装为真画面。
- 内参标定：棋盘格角点采集，至少 8 张，OpenCV `calibrateCamera`，结果写入 `data/calibration/intrinsic_<camera>.json`。建议独立验证重投影误差。
- 腕部手眼标定：先完成腕部内参，再在固定棋盘格前采集至少 8 个真机姿态，使用机器人 FK、PnP 和 `calibrateHandEye`；样本及求解结果写本地 JSON。求解结果初始 `validated=false`，使用前须独立位姿验证。外部固定相机需要单独的 eye-to-hand 流程，当前未实现。
- 黑球追踪：复用已有 `BallDetector`、`VisualServo`；每次最多 3 步，返回实际是否收敛。模拟画面只是功能演练。
- 拍照模仿：模型给候选 LeRobot 归一化姿态；字段与范围校验后，页面先显示预览，60 秒内可执行。模型输出不等同于经碰撞验证的安全轨迹。
- Agent：每轮读取腕部新画面；工具限于状态、观察、姿态列表、执行已有姿态、单次 ±2 cm 末端移动、停止。必须勾选运动授权，且本轮先查状态和画面才可运动；最多一次运动。工具调用结果落盘到 `data/sessions/agent_trace.jsonl`。
- 网页“停止运动”调用软件 `hold()`；不等同于硬件急停。当前不存在环境碰撞检测。

## 已验证

Mock 下双相机 HTTP 画面、黑球检测、语音规则解析、拍照模仿 JSON 校验、Agent 工具回传轨迹以及网页路由通过测试。真实相机标定采集、ASR 麦克风端到端、模型服务调用、真机视觉伺服和实体手眼精度尚需现场验证。

