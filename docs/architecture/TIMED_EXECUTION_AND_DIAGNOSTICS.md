# 定时执行、诊断与推进流程

2026-11-17。已实现真实驱动接口和执行流程，但本轮只运行模拟与模型测试，没有连接相机/机械臂，也不宣称硬实时、碰撞安全或实物可靠性达标。

## 一、整体路径

`真实/模拟反馈 → planner → 连续轨迹 → 重采样预检 → 启动位置确认 → 定时发关节目标 → 每周期反馈核对 → 段终点稳定 → 夹爪确认 → 执行报告 → controller新视觉确认 → 提交棋步`

新TimedTaskExecutor可替换原TaskExecutor作为controller的robot接口。旧PickAndPlace端点执行方式保留，应用需显式选择新分支，不会偷偷切换。

## 二、现在可直接运行的无硬件检查

```powershell
# 环境/配置/URDF/11类故障模拟；--hardware-imports只导入库，不连接设备
.venv/Scripts/python.exe -X utf8 scripts/diagnostics/system_check.py --hardware-imports --run-tests --output-dir data/diagnostics/current

# 查看推进清单；不提供--stage不会改进度
.venv/Scripts/python.exe -X utf8 scripts/diagnostics/progress.py --diagnosis data/diagnostics/current/system.json --file data/diagnostics/current-progress.json

# 将当前软件检查证据记入推进记录（不是批准真机阶段）
.venv/Scripts/python.exe -X utf8 scripts/diagnostics/progress.py --diagnosis data/diagnostics/current/system.json --file data/diagnostics/current-progress.json --stage software --evidence data/diagnostics/current/system.json
```

报告system.json含详细检查、故障矩阵和当前配置context；system.md适合直接阅读。--run-tests额外运行完整离线回归，结果保存在regression.log；不加此参数只做快速诊断，不代表已跑全套测试。

目前预计软件检查通过，但真机配置仍阻塞：打印尺寸未实测、当前执行参数是simulation、缺少真实棋盘标定。这些阻塞不能用模拟成功替代。--require-hardware-ready会在真机配置不完整时退出2；即使配置检查通过，hardware_validated仍为false。

## 三、定时执行参数与接口

- `configs/robot/execution.simulation.json`：只用于模拟的参考参数。
- `configs/robot/execution.hardware.template.json`：故意保留null和hardware_parameters_verified=false，不能直接执行；必须填写实测关节限位、速度/加速度、工作区、容差等，并核对所有时间预算。
- `robot/execution/profile.py`：配置校验。
- `robot/execution/timed.py`：定时执行与报告。
- `robot/execution/io.py`：轨迹加载、反馈探测。
- `LeRobotDriver.read_feedback()/send_joint_targets()`：反馈和单次目标发送分离，发送不等待动作完成，但串口IO本身仍同步。

默认以profile.period_s（示例20ms）重新采样每个动作段；段时长向上取整为周期整数倍，不会为了凑终点而把周期缩短。源轨迹时间映射到顺延后的段；重新检查关节限位、离散速度/加速度和每个新样本的FK误差/工作区。过大轨迹超过100000点会拒绝。

调度使用单调时钟。小延迟会将后续目标整体顺延，不压缩间隔追赶；记录schedule_extension_s，超过单次延迟阈值或总时限会终止。还检查实际发送时间下的参考速度/加速度。Python、Windows和串口不是硬实时系统，参数必须在真机上测定。

执行前需要当前反馈匹配轨迹起点，稳定确认后才发目标。每周期检查新反馈（主机完成时间严格前进）、限位、前一目标跟踪误差；终点需连续多个反馈处于容差内。缓存/缺失/超时反馈拒绝继续。

夹爪动作只在段终点稳定后执行。打开通过百分比反馈确认；抓取必须提供可调用、快速返回bool的grasp_sensor(feedback)，否则在运动前拒绝。False/字符串等无效配置不会等到闭爪后才报错。当前独立CLI不提供虚构的抓取传感器，含grasp的轨迹必须通过应用接入真实传感接口。

## 四、取消和失败

- `executor.request_cancel()`请求取消；`reset_cancel()`只允许非执行期间显式重置。
- Ctrl+C不会被记为成功。
- 超差/超时/反馈故障/取消后停止后续轨迹目标，不自动松爪、回原点、重启扭矩或重试。
- 只有策略允许并能重新取得可信新反馈时，尝试一次位置保持。这个保持目标来自新的实际关节读数，不使用过时位置作为回退目标。
- 无新鲜反馈/总超时等情况下报告无法保持，不继续尝试。位置保持不等于硬件急停；底层IO若挂死，Python只能等其返回后检测超时，需设备层超时与独立急停。
- 同driver实例共享控制锁，锁覆盖初始反馈、规划和执行；忙时不会先偷偷读串口。不同进程/不同driver实例的全局硬件独占不在此锁保证内。
- 已尝试task_id在同执行器实例内拒绝重复发送；跨进程重启仍使用既有journal/controller暂停对账，不自动续跑。

执行报告含profile、task/calibration ID、逐目标发送/反馈/延迟、夹爪动作确认、故障码和保持尝试。报告保存失败时返回失败，不能当作棋局已确认；controller仍需新视觉观测后才能提交。

## 五、运行模拟定时执行

下面命令使用已保存的SO101模型短路径，模拟电机立即跟踪，不代表真实伺服动力学；report路径必须未存在，避免覆盖不确定的执行结果。

```powershell
.venv/Scripts/python.exe -X utf8 scripts/diagnostics/run_timed_trajectory.py --backend simulation --profile configs/robot/execution.simulation.json --trajectory data/offline-tools/final-20261117/MODEL_ONLY_trajectory.json --report data/diagnostics/my-timed-simulation.json

.venv/Scripts/python.exe -X utf8 scripts/diagnostics/run_timed_trajectory.py --backend simulation --profile configs/robot/execution.simulation.json --probe-feedback --report data/diagnostics/my-feedback-simulation.json
```

新报告旁先写入`.intent.json`，不自动续跑；已有report或intent时要求使用新路径并先核对原结果。simulation和hardware profile不能互换。模拟反馈探测结果也不能标记真机反馈阶段通过。

## 六、以后接真机的分阶段流程

| 阶段 | 先做什么 | 留下什么证据 | 通过后下一步 |
|---|---|---|---|
| software | 无硬件诊断、故障矩阵、完整回归 | system.json/regression.log | 准备实测参数 |
| feedback | 显式连接、读反馈，不发关节/夹爪目标 | hardware feedback_probe报告 | 标定与配置核对 |
| calibration | 测格距、采点、独立验证 | manual_input来源、spacing_verified、误差合格、尺寸/格距/ID一致的标定文件 | 空载安全高度运动 |
| hover | 小范围空载，验证朝向/启动位置/连续跟踪/取消 | 当前配置的成功hardware timed_execution报告 | 固定取料 |
| single_pick | 真抓取、释放、撤离观察位、视觉确认 | hardware_trial，执行报告中抓取确认后有释放确认，post_placement_verified=true | 实体回合 |
| closed_loop | 黑先→人类白→黑，任何失败暂停 | 声明真实机器人与相机的有效journal会话，至少1人类+2机器人提交 | 连续与重复测试 |
| reliability | ≥20次取放且≥90%，≥5完整交替回合，密集落子 | 含唯一trial_id的记录、真实会话、dense_scene_passed | 演示/网页接入 |

人工真机证据必须有operator署名；软件通过与人工报告硬件通过分开标注，不是独立安全认证。系统检查数据一致性，不能独立证明操作者声明的实物事实。

记录命令格式：

```powershell
.venv/Scripts/python.exe -X utf8 scripts/diagnostics/progress.py --diagnosis 当前system.json --file 对应progress.json --stage feedback --evidence 实际反馈报告.json --operator 操作者 --note 本次记录说明
```

各阶段有前置依赖。配置context包含board、execution_profile和calibration完整数据；变化后旧记录显示STALE，需新进度文件与重新核对。重录上游阶段也会使较旧下游记录待复核。若先探测反馈再生成新标定，后续请在新context下重做无运动反馈探测，避免沿用旧配置证据。

hardware_trial手动汇总格式需包含kind='hardware_trial'、backend='hardware'、context（与当前诊断完全一致）、outcome='pass'或'fail'，以及对应阶段字段。closed_loop/reliability的session_directory需指向有效journal，其metadata.configuration需声明backend='hardware'、camera_source='hardware'、workflow_context为当前context。不会自动把合成会话当成物理证据。

## 七、真实驱动入口：本轮未运行

先填写、验证硬件profile，并保证现场可独立停止。--robot-id需指定已标定的LeRobot机器人ID，不能拿执行profile的版本名代替电机标定文件ID。连接LeRobot可能配置PID/扭矩寄存器；“反馈探测不发目标”不等于“连接完全无副作用”。CLI显式保持disconnect时不自动卸扭矩，避免自动失去支撑；是否切断电源/扭矩由现场处置。

```powershell
# 仅供完成实际参数核对后使用；COMx/文件名为待替换占位
.venv/Scripts/python.exe -X utf8 scripts/diagnostics/run_timed_trajectory.py --backend hardware --profile 实测执行配置.json --port COMx --robot-id 已标定机器人ID --probe-feedback --report 新反馈报告.json

# 真机运动额外要求匹配的真实标定、已测打印尺寸和有效模型轨迹
.venv/Scripts/python.exe -X utf8 scripts/diagnostics/run_timed_trajectory.py --backend hardware --profile 实测执行配置.json --calibration 实测棋盘标定.json --port COMx --robot-id 已标定机器人ID --trajectory 已检查轨迹.json --report 新执行报告.json
```

这些命令不会由system_check/progress自动调用。真正下棋可按以下方式连接已有controller：

```python
# driver由应用显式连接；profile为已核对参数，所有IO属于同一driver/锁
stream = TimedTrajectoryExecutor(driver, profile, ik=ik,
    grasp_sensor=真实非阻塞抓取传感函数, report_sink=保存执行报告的函数)
robot = TimedTaskExecutor(实测几何planner, ik, stream, 保守轨迹约束)
controller = GameController(真实BoardObserver, engine, robot, profile.calibration_id, journal=journal)
```

planner应包含固定供料、抬升、目标、释放、撤退。尚未提供的实测几何/传感函数不能用模拟恒真回调代替。轨迹碰撞仍未实现，有限采样检查不等于自碰撞、邻棋碰撞或扫掠安全。

## 八、本轮证据与下一步

新增故障测试覆盖：重复反馈、延迟反馈/命令、偏差、裁剪、取消/Ctrl+C、迟到确认、抓取超时、忙锁、起点不符、配置冲突、错误标定格距，以及日志/报告写入失败。官方SO101模型经连续轨迹→重采样→定时接口→模拟驱动路径已通过。

当前仍需真实数据：关节实测限位和速度范围、TCP/零位、打印格距、基座标定、固定供料位置、抓取传感和相机图像。诊断报告中的BLOCKED是待补信息，不应改成PASS掩盖。


最终诊断：99项完整离线测试通过；11类模拟故障结果匹配。当前software_ready=true，hardware_configuration_ready=false，hardware_validated=false。最新可读报告data/diagnostics/reliability-final/system.md；推进记录显示下一阶段为feedback。未进行硬件验收。
