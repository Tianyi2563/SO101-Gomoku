# SO-101 三维模型、画面选点与真机路径门槛

## 当前可演示

- 运动页读取仓库内官方 `so101_new_calib.urdf` 和 13 个 STL，彩色模型跟随关节反馈，透明模型显示目标；拖模型关节或填写角度可下发运动。
- 姿态与 IK 页提供虚拟俯视 XY、局部侧视 XZ 点击选点；XYZ 数值、可达性、关节解、末端误差、路径预检和目标模型共用后端 `MotionService`。
- 外部真实相机选点接口已接入同一 IK 预览和执行按钮。Mock 模式及未通过实测验证的相机均锁定选点。腕部局部真实画面尚未接入点到基座坐标映射。

模型源自 [SO-ARM100 官方 SO-101 仿真目录](https://github.com/TheRobotStudio/SO-ARM100/tree/main/Simulation/SO101)，浏览器使用 [urdf-loaders](https://github.com/gkjohnson/urdf-loaders) 和 Three.js。`data/so101_urdf_validation.json` 只验证了离线 FK、IK、网格完整性，不证明真机关节零位、转向或夹爪几何已经核对。夹爪 0–100 到 URDF 角度目前是显示近似。

## 外部相机实景选点的现场流程

1. 固定外部相机和目标平面，完成真实相机内参标定；`data/calibration/intrinsic_external.json` 的分辨率必须与当前画面一致。
2. 在同一平面示教至少 4 个分布在目标区域边缘的拟合点，记录原图像素 `[u,v]` 和机器人基座坐标 `[x,y]`，单位毫米，并测量平面 Z。
3. 另外采集至少 3 个不同像素的独立验证点。向 `POST /api/camera/external/calibrate-click` 发送下面的 JSON；服务只在真实相机与真机模式接收，拟合采用去畸变像素和平面单应矩阵，验证最大误差要求不超过 5 mm。
4. `validated=true` 后，姿态与 IK 页显示真实外部相机画面。只能点在拟合点围成的区域内。点击返回 XYZ 和后端 IK/路径预览；用户再按“确认并执行目标”。移动相机、平面或改变分辨率后必须重做标定与验证。

```json
{
  "plane_z_mm": 20,
  "fit": [
    {"pixel": [100, 100], "base_xy_mm": [50, 50], "base_z_mm": 20},
    {"pixel": [500, 100], "base_xy_mm": [250, 50], "base_z_mm": 20},
    {"pixel": [500, 400], "base_xy_mm": [250, 200], "base_z_mm": 20},
    {"pixel": [100, 400], "base_xy_mm": [50, 200], "base_z_mm": 20}
  ],
  "validation": [
    {"pixel": [200, 200], "base_xy_mm": [100, 100], "base_z_mm": 20},
    {"pixel": [300, 250], "base_xy_mm": [150, 125], "base_z_mm": 20},
    {"pixel": [400, 300], "base_xy_mm": [200, 150], "base_z_mm": 20}
  ]
}
```

这些数值只说明接口格式，不能拿示例数据给真实设备解锁。平面映射只适用于同一个已测 Z 平面，不适用于任意深度物体或腕部移动相机。

## 真机运动门槛

将 `configs/robot/web_motion_safety.hardware.template.json` 复制到 `data/calibration/web_motion_safety.json`，实测填写基座坐标系中的工作区边界、连杆半径及棋盘/相机支架等障碍物包围盒，并在现场验证后将 `hardware_parameters_verified` 设为 `true`。未配置时网页关节、IK、相对移动、姿态库、语音和 Agent 的真机运动会拒绝执行。预检沿关节插值每 2° 采样，沿连杆每 10 mm 采样；检查末端工作区和配置的障碍盒。

此检查不能发现未配置的物体、人员和动态障碍，也不是完整网格连续碰撞检测。黑球追踪的底层视觉伺服尚未接入逐步路径检查，因此真机模式已禁用追踪。拍照模仿在执行前同样经过路径预检。

现场验收仍需逐轴低速核对零位、正方向、反馈与实体对应、夹爪开合和急停；再测量外部相机的实际定位误差，并对棋盘及设备做逐路径验证。

## 运行和构建

```powershell
.venv/Scripts/python.exe -X utf8 scripts/demos/jarvis_web.py --mock-cameras
cd apps/motion_web
pnpm install
node node_modules/esbuild/bin/esbuild robot3d.js --bundle --format=esm --target=es2020 --minify --outfile=robot3d.bundle.js
```

内置 bundle 已随网页代码放在 `apps/motion_web/robot3d.bundle.js`，正常运行无需重新构建。`pnpm install` 在本机因 esbuild 安装脚本限制可能返回非零；上面的直接构建命令已验证可用。
