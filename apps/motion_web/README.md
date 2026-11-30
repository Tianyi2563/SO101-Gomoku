# JARVIS 运动控制台（第一阶段）

从仓库根目录运行：

```powershell
.venv/Scripts/python.exe -X utf8 scripts/demos/motion_web.py
```

单独启动时打开 http://127.0.0.1:8765/。统一 JARVIS 入口请运行 `scripts/demos/jarvis_web.py --mock-cameras`，在首页五页导航内使用运动页。默认是 Mock，不连接设备。

真机需使用已核对的端口与电机标定，在机械臂旁运行：

```powershell
.venv/Scripts/python.exe -X utf8 scripts/demos/motion_web.py --hardware --port COM5
```

程序复用 `references/coursework/具身智能引论/so101_arm/so101_arm/so101` 的控制器、LeRobot 后端、URDF、IK、轨迹与预设库。网页每 250 ms 拉取反馈状态；滑块和侧视图的肩/肘控制点可拖动，松开后发送目标；数值输入为 URDF 角度，夹爪为 LeRobot 归一化值 0..100。侧视图是关节示意，并非碰撞模型。执行结果始终从反馈值读取。

预设保存在 `data/presets/poses.json`，首次运行创建默认姿态；“保存当前姿态”保存的是设备反馈值。IK 可在 XY 平面点选，或输入基座坐标系 X/Y/Z（mm）预览，再执行。相对位移输入 cm，单次限制在 ±5 cm。IK 只判断模型内位置可达性和限位；没有环境碰撞检查。运动中的冲突命令会被拒绝，“停止运动”调用软件 `hold()`，不等同物理急停。

当前验证：Mock 下的关节移动、IK 可达/不可达、姿态保存与读取测试，以及 HTTP 页面/API 冒烟测试。真机连接、零位/方向/TCP、实际末端精度和网页现场运动尚未验收。

