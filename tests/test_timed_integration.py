import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
import unittest
import tempfile
import numpy as np
from so101_gomoku.robot.execution.profile import load_execution_profile
from so101_gomoku.robot.execution.timed import TimedTrajectoryExecutor
from so101_gomoku.robot.execution.simulation import SimulationClock,SimulatedTimedDriver
from so101_gomoku.robot.kinematics.ikpy_kinematics import IKPyKinematics,SO101_JOINTS
from so101_gomoku.robot.kinematics.adapter import IKAdapter
from so101_gomoku.robot.planning.pick_place_plan import Waypoint
from so101_gomoku.orchestration.executor import TimedTaskExecutor
from so101_gomoku.contracts.models import RobotTask,Move,Cell
from so101_gomoku.recording.storage import atomic_json,read_json


class TimedIntegrationTests(unittest.TestCase):
    def test_real_model_to_streaming_and_saved_report(self):
        profile=load_execution_profile(ROOT/'configs/robot/execution.simulation.json')
        solver=IKPyKinematics(ROOT/'assets/robot/so101/so101_new_calib.urdf')
        ik=IKAdapter(solver,SO101_JOINTS,profile.limits_deg,1e-4,1e-3)
        clock=SimulationClock();driver=SimulatedTimedDriver(dict.fromkeys(SO101_JOINTS,0.),clock)
        goal=solver.forward_kinematics([.5,0,0,0,0])
        constraints=dict(max_linear_speed_m_s=.02,max_angular_speed_rad_s=.2,
                         joint_speed_deg_s=np.array(profile.velocity_deg_s)*.5,
                         joint_accel_deg_s2=np.array(profile.acceleration_deg_s2)*.25)
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'execution.json'
            timed=TimedTrajectoryExecutor(driver,profile,ik=ik,clock=clock,sleep=clock.sleep,
                                          report_sink=lambda report:atomic_json(path,report))
            bridge=TimedTaskExecutor(lambda task:[Waypoint('model-end',goal)],ik,timed,constraints)
            task=RobotTask('model-stream',Move(5,5,Cell.BLACK),0,profile.calibration_id)
            result=bridge.execute(task)
            self.assertTrue(result.completed,result.reason)
            self.assertFalse(result.visual_confirmed)
            self.assertTrue(read_json(path)['model_checked'])
            self.assertGreater(len(driver.commands),10)
            self.assertFalse(bridge.execute(task).completed)
            reads=[];original=driver.read_feedback
            driver.read_feedback=lambda:(reads.append('read') or original())
            driver.control_lock.acquire()
            try:self.assertEqual(bridge.execute(RobotTask('busy',task.move,0,profile.calibration_id)).reason,'CONTROL_BUSY')
            finally:driver.control_lock.release()
            self.assertEqual(reads,[])

    def test_hardware_driver_streaming_interface_without_connecting(self):
        from types import SimpleNamespace
        from so101_gomoku.robot.drivers.lerobot_driver import LeRobotDriver
        class Robot:
            def get_observation(self):return {f'{n}.pos':0. for n in SO101_JOINTS}|{'gripper.pos':90.}
            def send_action(self,targets):return targets
        driver=LeRobotDriver(SimpleNamespace(use_degrees=True),.1,1.)
        driver.robot=Robot()
        feedback=driver.read_feedback()
        self.assertEqual(tuple(feedback.positions_deg),SO101_JOINTS)
        self.assertEqual(driver.send_joint_targets(dict.fromkeys(SO101_JOINTS,.1)),dict.fromkeys(SO101_JOINTS,.1))
        with self.assertRaises(ValueError):driver.send_joint_targets({'gripper':0.})
