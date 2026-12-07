import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import unittest
from dataclasses import replace
import numpy as np
from so101_gomoku.robot.execution.profile import ExecutionProfile
from so101_gomoku.robot.execution.timed import TimedTrajectoryExecutor,prepare_segments
from so101_gomoku.robot.execution.simulation import SimulationClock,SimulatedTimedDriver
from so101_gomoku.robot.planning.trajectory import Trajectory,TrajectorySample


def profile():
    return ExecutionProfile('sim-test','simulation','sim-cal',('j',),((-10.,10.),),(1.,),(10.,),
                            .02,.1,.02,.01,2,.08,.03,3.,.3,.2,2.,90.,5.)


def trajectory(action=None):
    samples=[]
    for i in range(11):
        u=i/10;s=10*u**3-15*u**4+6*u**5
        samples.append(TrajectorySample(.2*u,np.eye(4),{'j':.02*s},'target',action if i==10 else None))
    return Trajectory(tuple(samples),{'mode':'TEST_MODEL'})


class TimedExecutionTests(unittest.TestCase):
    def make(self,**kwargs):
        clock=SimulationClock();driver=SimulatedTimedDriver({'j':0.},clock)
        engine=TimedTrajectoryExecutor(driver,profile(),clock=clock,sleep=clock.sleep,**kwargs)
        return clock,driver,engine

    def test_schedule_success_and_no_visual_claim(self):
        clock,driver,engine=self.make()
        result=engine.execute('t',trajectory())
        self.assertTrue(result.completed,result.reason);self.assertFalse(result.visual_confirmed)
        self.assertAlmostEqual(driver.joints['j'],.02)
        intervals=np.diff([item['time_s'] for item in driver.commands])
        self.assertTrue(np.all(intervals>=.02-1e-9))
        self.assertFalse(engine.execute('t',trajectory()).completed)

    def test_cancel_holds_fresh_position_no_gripper_open(self):
        clock,driver,engine=self.make()
        clock.on_sleep=lambda now:engine.request_cancel() if now>=.06 else None
        result=engine.execute('cancel',trajectory('open'))
        self.assertFalse(result.completed);self.assertEqual(engine.last_report['fault_code'],'CANCELLED')
        self.assertTrue(engine.last_report['hold']['attempted'])
        self.assertEqual(driver.gripper_commands,[])
        engine.reset_cancel();self.assertFalse(engine.cancel_event.is_set())

    def test_feedback_faults_before_motion(self):
        for attribute,value,code in [('stale_s',1.,'STALE_FEEDBACK'),('missing_joint','j','INVALID_FEEDBACK'),
                                     ('feedback_delay_s',.1,'FEEDBACK_TIMEOUT'),('feedback_error',True,'FEEDBACK_ERROR')]:
            _,driver,engine=self.make();setattr(driver,attribute,value)
            self.assertFalse(engine.execute(attribute,trajectory()).completed)
            self.assertEqual(engine.last_report['fault_code'],code)
            self.assertEqual(driver.commands,[])

    def test_late_tick_never_bursts(self):
        clock,driver,engine=self.make();clock.oversleep_s=.05
        self.assertFalse(engine.execute('late',trajectory()).completed)
        self.assertEqual(engine.last_report['fault_code'],'LATE_TICK')
        self.assertLess(len(engine.last_report['trace']),4)

    def test_gripper_confirmation_required_and_timeout(self):
        _,driver,engine=self.make()
        self.assertFalse(engine.execute('no-sensor',trajectory('grasp')).completed)
        self.assertEqual(driver.commands,[])
        _,driver,engine=self.make(grasp_sensor=lambda feedback:False)
        self.assertFalse(engine.execute('grasp-timeout',trajectory('grasp')).completed)
        self.assertEqual(engine.last_report['fault_code'],'GRASP_TIMEOUT')
        self.assertEqual(driver.gripper_commands,[5.])
        _,driver,engine=self.make(grasp_sensor=lambda feedback:True)
        self.assertTrue(engine.execute('grasp',trajectory('grasp')).completed)

    def test_clipping_report_error_and_mode_mismatch(self):
        _,driver,engine=self.make();driver.clipped=True
        self.assertFalse(engine.execute('clipped',trajectory()).completed)
        self.assertEqual(engine.last_report['fault_code'],'COMMAND_CLIPPED')
        self.assertEqual(engine.last_report['trace'][0]['status'],'attempted_unconfirmed')
        _,driver,engine=self.make(report_sink=lambda report:(_ for _ in ()).throw(OSError('disk')))
        self.assertFalse(engine.execute('disk',trajectory()).completed)
        self.assertEqual(engine.last_report['fault_code'],'REPORT_WRITE_FAILED')
        _,driver,engine=self.make();driver.mode='hardware'
        self.assertFalse(engine.execute('mode',trajectory()).completed)
        self.assertEqual(driver.commands,[])

    def test_invalid_plan_limits_and_resampling_rate(self):
        _,driver,engine=self.make()
        bad=Trajectory((TrajectorySample(0.,np.eye(4),{'j':0.},'s'),TrajectorySample(.001,np.eye(4),{'j':5.},'end')), {})
        self.assertFalse(engine.execute('rate',bad).completed)
        self.assertEqual(driver.commands,[])
        with self.assertRaises(ValueError):replace(profile(),mode='hardware')

    def test_tracking_failure_and_shared_lock(self):
        _,driver,engine=self.make();driver.frozen=True
        engine.profile=replace(profile(),tracking_error_deg=.005)
        self.assertFalse(engine.execute('frozen',trajectory()).completed)
        self.assertEqual(engine.last_report['fault_code'],'TRACKING_ERROR')
        driver.control_lock.acquire()
        try:self.assertEqual(engine.execute('busy',trajectory()).reason,'CONTROL_BUSY')
        finally:driver.control_lock.release()

    def test_keyboard_interrupt_does_not_report_success(self):
        _,driver,engine=self.make()
        send=driver.send_joint_targets;count=0
        def interrupt(target):
            nonlocal count
            send(target);count+=1
            if count==1:raise KeyboardInterrupt()
            return target
        driver.send_joint_targets=interrupt
        self.assertFalse(engine.execute('interrupt',trajectory()).completed)
        self.assertEqual(engine.last_report['fault_code'],'CANCELLED')
        self.assertFalse(engine.last_report['result']['completed'])

    def test_repeated_feedback_and_start_mismatch(self):
        from so101_gomoku.robot.execution.timed import JointFeedback
        clock,driver,engine=self.make()
        driver.read_feedback=lambda:JointFeedback({'j':0.},0.,90.,True)
        self.assertFalse(engine.execute('cached',trajectory()).completed)
        self.assertEqual(engine.last_report['fault_code'],'STALE_FEEDBACK')
        self.assertEqual(driver.commands,[])
        _,driver,engine=self.make();driver.joints['j']=1.
        self.assertFalse(engine.execute('wrong-start',trajectory()).completed)
        self.assertEqual(driver.commands,[])

    def test_late_feedback_cannot_satisfy_settle_deadline(self):
        _,driver,engine=self.make();driver.feedback_delay_s=.03
        engine.profile=replace(profile(),settle_timeout_s=.02,settle_samples=1)
        self.assertFalse(engine.execute('settle-late',trajectory()).completed)
        self.assertEqual(engine.last_report['fault_code'],'SETTLE_TIMEOUT')
        self.assertEqual(driver.commands,[])

    def test_late_sensor_cannot_confirm_after_grasp_deadline(self):
        clock,driver,engine=self.make()
        engine.profile=replace(profile(),gripper_timeout_s=.01)
        def sensor(feedback):clock.now+=.02;return True
        engine.grasp_sensor=sensor
        self.assertFalse(engine.execute('late-sensor',trajectory('grasp')).completed)
        self.assertEqual(engine.last_report['fault_code'],'GRASP_TIMEOUT')

    def test_invalid_callback_is_rejected_before_any_motion(self):
        for callback in (False,'sensor',0):
            _,driver,engine=self.make(grasp_sensor=callback)
            self.assertFalse(engine.execute(str(callback),trajectory('grasp')).completed)
            self.assertEqual(driver.commands,[]);self.assertEqual(driver.gripper_commands,[])

    def test_rounding_never_shortens_period(self):
        _,driver,engine=self.make()
        points=(TrajectorySample(0.,np.eye(4),{'j':0.},'a'),
                TrajectorySample(.02000001,np.eye(4),{'j':.00001},'b'))
        self.assertTrue(engine.execute('just-over-period',Trajectory(points,{})).completed)
        self.assertTrue(np.all(np.diff([c['time_s'] for c in driver.commands])>=.02-1e-9))
