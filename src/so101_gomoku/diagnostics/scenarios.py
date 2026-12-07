"""Fast deterministic fault exercises; simulated IO, no hardware/dynamics."""
from dataclasses import replace
import numpy as np
from so101_gomoku.robot.execution.profile import ExecutionProfile
from so101_gomoku.robot.execution.timed import TimedTrajectoryExecutor
from so101_gomoku.robot.execution.simulation import SimulationClock,SimulatedTimedDriver
from so101_gomoku.robot.planning.trajectory import Trajectory,TrajectorySample


def run_fault_matrix():
    results=[]
    settings=[('normal','OK'),('stale','STALE_FEEDBACK'),('missing','INVALID_FEEDBACK'),
              ('slow_feedback','FEEDBACK_TIMEOUT'),('serial_failure','FEEDBACK_ERROR'),
              ('late_tick','LATE_TICK'),('cancel','CANCELLED'),('clipping','COMMAND_CLIPPED'),
              ('tracking','TRACKING_ERROR'),('grasp_timeout','GRASP_TIMEOUT'),('settle_timeout','SETTLE_TIMEOUT')]
    for name,expected in settings:
        profile=ExecutionProfile('FAULT-SIM','simulation','SIM',('j',),((-10.,10.),),(1.,),(10.,),
            .02,.1,.02,.01,2,.08,.03,3.,.1,.15,2.,90.,5.)
        clock=SimulationClock();driver=SimulatedTimedDriver({'j':0.},clock)
        engine=TimedTrajectoryExecutor(driver,profile,clock=clock,sleep=clock.sleep,grasp_sensor=lambda f:False)
        if name=='stale':driver.stale_s=1.
        if name=='missing':driver.missing_joint='j'
        if name=='slow_feedback':driver.feedback_delay_s=.2
        if name=='serial_failure':driver.feedback_error=True
        if name=='late_tick':clock.oversleep_s=.05
        if name=='cancel':clock.on_sleep=lambda now:engine.request_cancel() if now>=.08 else None
        if name=='clipping':driver.clipped=True
        if name=='tracking':driver.frozen=True;engine.profile=replace(profile,tracking_error_deg=.005)
        if name=='settle_timeout':driver.frozen=True;engine.profile=replace(profile,settle_tolerance_deg=.001)
        samples=[]
        for i in range(11):
            u=i/10;s=10*u**3-15*u**4+6*u**5
            samples.append(TrajectorySample(.2*u,np.eye(4),{'j':.02*s},'simulated',
                'grasp' if i==10 and name=='grasp_timeout' else None))
        outcome=engine.execute(name,Trajectory(tuple(samples),{}))
        code=engine.last_report['fault_code']
        results.append({'case':name,'expected':expected,'observed':code,'matched':code==expected,
                        'completed':outcome.completed,'commands':len(driver.commands),'report':engine.last_report})
    return {'kind':'fault_matrix','backend':'simulation','all_matched':all(r['matched'] for r in results),'cases':results}
