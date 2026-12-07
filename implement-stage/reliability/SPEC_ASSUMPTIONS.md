# Timed execution and diagnostics
ASK never; balanced/draft; 2026-11-17. Base 16e0c2663af180ab782cf500de5cd639705ad646, clean start.
Target: 定时轨迹执行接口、故障处理、诊断与推进系统。不连接设备、不自动上传。

| ID | Choice | Class | Source |
|---|---|---|---|
| R01 | 驱动分离发送目标与读取带host-monotonic时间的关节反馈；同步串口/传感调用只能在返回后判超时，不能承诺中断挂死IO，真机需配置底层超时/急停 | semantic | default |
| R02 | 固定周期重采样每个动作段、单调时钟排程；轻微延迟整体顺延后续目标，不追赶突发发送；单次延迟过阈值/总时限终止。调度非硬实时 | semantic | default |
| R03 | 执行前重新验证样本/插值后的限位、离散速度加速度、启动位置和FK残差；不做网格碰撞证明；硬件模式必须显式实测profile并提供IK | semantic | default |
| R04 | 超差/取消停止后续目标；仅在反馈新鲜且策略允许时尝试一次保持当前位置，不自动回原点/松爪/断扭矩；保持不等于硬件急停 | semantic | default |
| R05 | 夹爪动作在段终点到位后执行，打开按百分比反馈确认，抓取依赖显式非阻塞传感回调；缺失抓取检测时预检拒绝，不使用模拟恒真作为真机默认 | interface | default |
| R06 | 同driver默认共享控制锁；重复已尝试task_id拒绝再发；取消需显式reset。重启不重发仍由controller+journal负责 | interface | default |
| R07 | 新TimedTaskExecutor连接planner→轨迹生成→定时执行，与原TaskExecutor并存；产物完成只指动作，不代表视觉确认；执行报告可原子保存，写盘失败返回失败等待对账 | interface | default |
| R08 | diagnostics不连接硬件：检查依赖/10交点21mm配置/URDF/标定/执行profile/故障模拟，输出PASS/WARN/BLOCKED及下一步。推进分离软件检查与人工真机证据，simulation不能标作硬件通过 | semantic | default |
| R09 | 硬件profile模板不含虚构限位/速度/夹爪值，默认unverified；模拟profile明确simulation，不能冒充hardware。真实CLI仅显式硬件模式连接，不在本次运行 | interface | default |
| R10 | 进度条目绑定profile/calibration/board配置；人工证据标明operator_reported，配置改变需要重新核对；流程报告是工程检查，不是安全认证 | semantic | default |

# Ladder
F0 诊断CLI→占位smoke文件先运行。
F1 定时关节执行/时钟/反馈/取消/失败回归。
F2 夹爪/TaskExecutor/LeRobot适配/显式硬件入口。
F3 无硬件诊断与推进记录。
F4 模拟故障矩阵、累计回归、文档与新上下文复核。

# Clarifications after implementation
R11: 阶段时长向上取整为周期整数倍，插值仍映射源时间；超过100000重采样点拒绝。启动先稳定反馈，actual-send-time参考速度/加速度也检查。interface/default
R12: 软件检查可用--run-tests运行完整回归，否则只做快速诊断；真机证据仅操作者报告且检查结构/配置一致，不是真实性认证。interface/default
R13: standalone硬件CLI连接可能配置寄存器/扭矩，结束不自动卸扭矩；默认simulation，含grasp轨迹需应用提供真实传感回调，CLI不会伪造。semantic/default

# Run record / final
F0 smoke ran exit0. F1 first8 scheduler/fault tests passed. F2 real SO101 model→continuous trajectory→timed driver simulation and fake-LeRobot streaming interface passed. F3 system_check and progress CLI ran, software PASS, hardware configuration BLOCKED. F4 final full99 tests exit0 (data/diagnostics/reliability-final/regression.log), compileall exit0, timed CLI simulation and feedback probe ran.
11 deterministic fault cases matched expected codes. Fixed4 review findings; focused round2 independently ran4 regressions successfully. Same-family provisional, no hardware correctness claim.
Current evidence: data/diagnostics/reliability-final/system.json/system.md/progress.json/timed-simulation.json. Hardware stages remain pending; printed geometry, execution parameters and calibration still need measurement. Source stage R11-R13 clarify bounded resampling, regression switch, connection side effects and calibrated robot id.
No devices connected, no commit/push. Source changes retained for review. Existing physical/layout/collision/grasp-sensor limitations documented.
