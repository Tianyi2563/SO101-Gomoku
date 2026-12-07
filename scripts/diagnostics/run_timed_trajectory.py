"""Explicit simulation/hardware timed execution. Default backend is simulation.

Hardware mode is never entered by system_check. No automatic resume/retry.
"""
from pathlib import Path
import argparse
import sys
from uuid import uuid4
import time
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'src'))
from so101_gomoku.recording.storage import atomic_json,read_json
from so101_gomoku.calibration.workflow import load_calibration
from so101_gomoku.robot.execution.profile import load_execution_profile
from so101_gomoku.robot.execution.timed import TimedTrajectoryExecutor,prepare_segments
from so101_gomoku.robot.execution.simulation import SimulationClock,SimulatedTimedDriver
from so101_gomoku.robot.execution.io import load_trajectory,probe_feedback
from so101_gomoku.robot.kinematics.ikpy_kinematics import IKPyKinematics,SO101_JOINTS
from so101_gomoku.robot.kinematics.adapter import IKAdapter


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--backend',choices=['simulation','hardware'],default='simulation')
    p.add_argument('--profile',type=Path,required=True)
    p.add_argument('--trajectory',type=Path);p.add_argument('--calibration',type=Path)
    p.add_argument('--port');p.add_argument('--robot-id',help='Existing calibrated LeRobot robot id, separate from profile version')
    p.add_argument('--probe-feedback',action='store_true')
    p.add_argument('--report',type=Path,required=True)
    args=p.parse_args();profile=load_execution_profile(args.profile)
    if profile.mode!=args.backend:p.error('Backend must match profile; no automatic conversion')
    if tuple(profile.joint_names)!=SO101_JOINTS:p.error('CLI supports exactly five SO101 arm joints')
    trajectory=None
    calibration=load_calibration(args.calibration) if args.calibration is not None else None
    context={'board':read_json(ROOT/'configs/board/physical_board.json'),
             'execution_profile':read_json(args.profile),'calibration':calibration}
    if not args.probe_feedback:
        if args.trajectory is None:p.error('--trajectory required for motion')
        trajectory=load_trajectory(args.trajectory)
    solver=IKPyKinematics(ROOT/'assets/robot/so101/so101_new_calib.urdf')
    ik=IKAdapter(solver,SO101_JOINTS,profile.limits_deg,1e-4,1e-3)
    if trajectory is not None:
        prepare_segments(trajectory,profile,ik)
        if any(s.gripper=='grasp' for s in trajectory.samples):
            p.error('Grasp requires an application-provided sensor callback; standalone CLI does not invent one')
    driver=None;clock=time.monotonic;sleep=time.sleep
    if args.backend=='hardware':
        if not args.port:p.error('Explicit --port required for hardware')
        if not args.robot_id:p.error('Explicit calibrated --robot-id required; profile_id is not a motor calibration id')
        if trajectory is not None:
            if args.calibration is None:p.error('Motion needs --calibration; probe-only does not move targets')
            board=context['board']
            if (calibration['measurement_source']!='manual_input' or not calibration['spacing_verified']
                    or not calibration['within_validation_limit'] or calibration['calibration_id']!=profile.calibration_id
                    or calibration['intersections']!=board['intersections'] or calibration['spacing_m']!=board['spacing_m']
                    or board.get('requires_printed_xy_spacing_measurement',True)):
                p.error('Need matching measured board dimensions/calibration, not synthetic/FK examples')
        from lerobot.robots.so_follower import SO101FollowerConfig
        from so101_gomoku.robot.drivers.lerobot_driver import LeRobotDriver
        config=SO101FollowerConfig(port=args.port,id=args.robot_id,use_degrees=True,cameras={},
                                   disable_torque_on_disconnect=False,max_relative_target=None)
        driver=LeRobotDriver(config,profile.settle_tolerance_deg,profile.gripper_tolerance_percent)
    else:
        clock=SimulationClock();sleep=clock.sleep
        initial=trajectory.samples[0].joints_deg if trajectory is not None else dict.fromkeys(profile.joint_names,0.)
        driver=SimulatedTimedDriver(initial,clock)
    task_id=str(uuid4())
    intent=args.report.with_suffix(args.report.suffix+'.intent.json')
    if args.report.exists() or intent.exists():p.error('Use a fresh report path; inspect prior intent/result before new motion')
    atomic_json(intent,{'schema_version':1,'kind':'execution_invocation','task_id':task_id,
                       'backend':args.backend,'profile':profile.to_dict(),'operation':'probe' if args.probe_feedback else 'motion',
                       'robot_id':args.robot_id,'port':args.port,
                       'status':'pending_result','notes':'No automatic resume; inspect physical board before retry'})
    connected=False
    def save_report(report):
        report['context']=context
        atomic_json(args.report,report)
    try:
        if args.backend=='hardware':driver.connect();connected=True
        if args.probe_feedback:
            report=probe_feedback(driver,profile,clock=clock,sleep=sleep)
            save_report(report)
            print('Feedback probe passed; no arm/gripper target commands sent')
        else:
            engine=TimedTrajectoryExecutor(driver,profile,ik=ik,clock=clock,sleep=sleep,
                                            report_sink=save_report)
            result=engine.execute(task_id,trajectory)
            print('completed:',result.completed,'reason:',result.reason,'backend:',args.backend)
            if not result.completed:raise SystemExit(2)
    except Exception as exc:
        save_report({'schema_version':1,'kind':'feedback_probe' if args.probe_feedback else 'timed_execution',
                     'backend':args.backend,'profile':profile.to_dict(),'calibration_id':profile.calibration_id,
                     'outcome':'fail','error':f'{type(exc).__name__}: {exc}','target_command_count':0,
                     'samples':[],'result':{'completed':False},'fault_code':'CONNECT_OR_RUN_ERROR'})
        raise
    finally:
        if connected:driver.disconnect()  # Config deliberately preserves torque, no automatic release.


if __name__=='__main__':main()
