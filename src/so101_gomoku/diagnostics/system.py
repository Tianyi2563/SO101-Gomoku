"""No device connection: local dependencies, configuration, model and faults."""
import importlib
import time
from pathlib import Path
from so101_gomoku.recording.storage import read_json,atomic_json
from so101_gomoku.calibration.board_geometry import BoardGeometry
from so101_gomoku.calibration.workflow import load_calibration
from so101_gomoku.robot.execution.profile import load_execution_profile
from .scenarios import run_fault_matrix


def inspect_system(root,*,profile_path=None,calibration_path=None,include_hardware_imports=False):
    root=Path(root);checks=[]
    def add(key,status,scope,message,next_step=''):
        checks.append({'id':key,'status':status,'scope':scope,'message':message,'next_step':next_step})
    for name in ('numpy','scipy','cv2','ikpy'):
        try:
            module=importlib.import_module(name);add('dependency_'+name,'PASS','software',str(getattr(module,'__version__','available')))
        except Exception as exc:add('dependency_'+name,'BLOCKED','software',str(exc),'安装项目需要的依赖后重试')
    board=None
    try:
        board=read_json(root/'configs/board/physical_board.json')
        geometry=BoardGeometry(board['intersections'],board['spacing_m'])
        if geometry.size!=10 or board.get('squares')!=9:raise ValueError('Expected 9 squares / 10 intersections')
        add('board_geometry','PASS','software',f'{geometry.size} intersections, {geometry.span_m*1000:.1f}mm provisional span')
        if board.get('requires_printed_xy_spacing_measurement',True):
            add('printed_dimensions','BLOCKED','hardware','21mm格距仍为近似输入','测量打印后X/Y间距并更新标记')
        else:add('printed_dimensions','PASS','hardware','配置标明已测打印尺寸（需人工负责其真实性）')
    except Exception as exc:add('board_geometry','BLOCKED','software',str(exc),'修正棋盘配置')
    try:
        from so101_gomoku.robot.kinematics.ikpy_kinematics import IKPyKinematics
        solver=IKPyKinematics(root/'assets/robot/so101/so101_new_calib.urdf')
        solver.forward_kinematics([0]*5)
        add('robot_model','PASS','software','官方SO101模型可加载；不代表实物零位正确')
    except Exception as exc:add('robot_model','BLOCKED','software',str(exc),'检查URDF和IKPy')
    try:
        faults=run_fault_matrix()
        add('fault_matrix','PASS' if faults['all_matched'] else 'BLOCKED','software',
            f"{sum(c['matched'] for c in faults['cases'])}/{len(faults['cases'])} simulated cases matched")
    except Exception as exc:
        faults={'error':str(exc)};add('fault_matrix','BLOCKED','software',str(exc),'修复定时执行回归')
    profile=None;raw_profile=None
    if profile_path is None:
        profile_path=root/'configs/robot/execution.simulation.json'
    try:
        raw_profile=read_json(profile_path);profile=load_execution_profile(profile_path)
        if profile.mode=='hardware':add('execution_profile','PASS','hardware','实测参数配置完整，仍需人工核验实际设备')
        else:add('execution_profile','BLOCKED','hardware','当前为simulation配置，不能用于真机','填写execution.hardware.template.json并实测核对')
    except Exception as exc:add('execution_profile','BLOCKED','hardware',str(exc),'补齐实测限位/速度/工作区，不使用模拟值代替')
    calibration=None
    if calibration_path is None:
        add('board_calibration','BLOCKED','hardware','尚未提供真实棋盘到基座标定','采集真实拟合与独立验证点')
    else:
        try:
            calibration=load_calibration(calibration_path)
            valid=(calibration['measurement_source']=='manual_input' and calibration['spacing_verified']
                   and calibration['within_validation_limit'] and board is not None
                   and calibration['intersections']==board['intersections'] and calibration['spacing_m']==board['spacing_m']
                   and profile is not None and calibration['calibration_id']==profile.calibration_id)
            add('board_calibration','PASS' if valid else 'BLOCKED','hardware',
                '标定数据/配置相符' if valid else '标定未满足实测来源、尺寸、阈值或ID一致性',
                '' if valid else '合成/FK示例不能作为真实精度证据')
        except Exception as exc:add('board_calibration','BLOCKED','hardware',str(exc),'重新检查标定报告')
    if include_hardware_imports:
        try:importlib.import_module('lerobot.robots.so_follower');add('hardware_imports','PASS','hardware','驱动导入成功；未连接设备')
        except Exception as exc:add('hardware_imports','BLOCKED','hardware',str(exc),'修复LeRobot运行环境')
    else:add('hardware_imports','BLOCKED','hardware','尚未探测LeRobot导入','使用--hardware-imports做纯导入检查（不连接）')
    software_ready=all(c['status']=='PASS' for c in checks if c['scope']=='software')
    hardware_configuration_ready=software_ready and all(c['status']=='PASS' for c in checks if c['scope']=='hardware')
    context={'board':board,'execution_profile':raw_profile,'calibration':calibration}
    return {'schema_version':1,'kind':'system_check','backend':'offline','created_at':time.time(),
            'outcome':'pass' if software_ready else 'fail',
            'software_ready':software_ready,'hardware_configuration_ready':hardware_configuration_ready,
            'hardware_validated':False,'device_connected':False,'checks':checks,'fault_matrix':faults,'context':context,
            'next_steps':[c['next_step'] for c in checks if c['status']=='BLOCKED' and c['next_step']],
            'notes':['Configuration checks are not physical acceptance','No camera or serial connection made']}


def save_system_report(directory,report):
    directory=Path(directory);atomic_json(directory/'system.json',report)
    lines=['# 系统诊断','',f"软件检查：{'通过' if report['software_ready'] else '未通过'}；真机配置：{'完整待实测' if report['hardware_configuration_ready'] else '仍有阻塞'}。没有连接设备。",'',
           '| 检查 | 范围 | 状态 | 结果/下一步 |','|---|---|---|---|']
    for c in report['checks']:
        message=(c['message']+' '+c['next_step']).replace('|','/').replace('\n',' ')
        lines.append(f"| {c['id']} | {c['scope']} | {c['status']} | {message} |")
    lines+=['','模拟故障矩阵不是真机验证；诊断通过不意味着碰撞安全或硬实时保证。']
    (directory/'system.md').write_text('\n'.join(lines),encoding='utf-8')
