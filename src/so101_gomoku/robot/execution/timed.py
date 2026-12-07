"""Feedback-checked timed targets with explicit cancellation and failure reports.

Python/OS/serial IO are not hard real-time. A blocked synchronous callback cannot
be forcibly interrupted here; real devices need independent stop and IO timeouts.
"""
from dataclasses import dataclass, asdict
from threading import Lock, Event
import math
import time
import numpy as np
from so101_gomoku.contracts.models import ExecutionResult
from so101_gomoku.calibration.transforms import validate_transform
from so101_gomoku.robot.planning.trajectory import _rates, interpolate_pose


@dataclass(frozen=True)
class JointFeedback:
    positions_deg: dict
    captured_at: float
    gripper_percent: float | None = None
    torque_enabled: bool | None = None


class ExecutionFault(Exception):
    def __init__(self, code, detail):
        super().__init__(detail);self.code=code


@dataclass(frozen=True)
class PreparedSegment:
    times: np.ndarray
    joints: np.ndarray
    stage: str
    gripper: str | None


def prepare_segments(trajectory, profile, ik=None):
    """Recheck content and uniform per-segment interpolation before commands."""
    samples=trajectory.samples;names=profile.joint_names
    if len(samples)<2 or samples[0].gripper is not None:raise ValueError('Need >=2 samples, initial sample has no action')
    times=np.array([s.time_s for s in samples],float)
    if not np.isfinite(times).all() or times[0]!=0 or np.any(np.diff(times)<=0):
        raise ValueError('Trajectory time must start at zero and strictly increase')
    if times[-1]>=profile.total_timeout_s:raise ValueError('Trajectory exceeds total time budget')
    if any(set(s.joints_deg)!=set(names) or s.gripper not in (None,'open','grasp') for s in samples):
        raise ValueError('Joint names or gripper action invalid')
    q=np.array([[s.joints_deg[name] for name in names] for s in samples],float)
    bounds=np.asarray(profile.limits_deg)
    if not np.isfinite(q).all() or np.any(q<bounds[:,0]) or np.any(q>bounds[:,1]):
        raise ValueError('Trajectory violates configured joint limits')
    if profile.mode=='hardware' and ik is None:raise ValueError('Hardware execution requires model FK validation')
    if ik is not None and tuple(ik.joint_names)!=tuple(names):raise ValueError('IK/profile joint order mismatch')
    def check_pose(target,joints):
        target=validate_transform(target)
        low,high=profile.workspace_min_m,profile.workspace_max_m
        if low is not None and (np.any(target[:3,3]<low) or np.any(target[:3,3]>high)):
            raise ValueError('Target TCP outside configured workspace')
        if ik is not None:
            actual=validate_transform(ik.solver.forward_kinematics(joints))
            if low is not None and (np.any(actual[:3,3]<low) or np.any(actual[:3,3]>high)):
                raise ValueError('FK TCP outside configured workspace')
            position=np.linalg.norm(actual[:3,3]-target[:3,3])
            if ik.orientation_mode=='all':
                angle=np.arccos(np.clip((np.trace(target[:3,:3].T@actual[:3,:3])-1)/2,-1,1))
            else:
                axis='XYZ'.index(ik.orientation_mode)
                angle=np.arccos(np.clip(np.dot(target[:3,axis],actual[:3,axis]),-1,1))
            if position>ik.position_tol or angle>ik.orientation_tol:raise ValueError('FK residual invalidates stored trajectory')
    for s in samples:
        if not s.stage:raise ValueError('Named stages required')
        check_pose(s.pose,[s.joints_deg[n] for n in names])
    endpoints=[i for i,s in enumerate(samples) if s.gripper is not None or i==len(samples)-1]
    segments=[];cursor=0
    for end in endpoints:
        duration=times[end]-times[cursor]
        count=max(1,int(np.ceil(duration/profile.period_s)))
        if sum(len(s.times) for s in segments)+count+1>100000:
            raise ValueError('Resampled trajectory exceeds 100000 point budget')
        local=np.arange(count+1,dtype=float)*profile.period_s
        source_times=local/local[-1]*duration+times[cursor]
        interpolated=np.stack([np.interp(source_times,times[cursor:end+1],q[cursor:end+1,j]) for j in range(len(names))],axis=1)
        velocity,acceleration=_rates(local,interpolated)
        if np.any(velocity>np.asarray(profile.velocity_deg_s)*(1+1e-6)) or np.any(acceleration>np.asarray(profile.acceleration_deg_s2)*(1+1e-6)):
            raise ValueError('Resampled reference exceeds velocity/acceleration limits')
        if ik is not None:
            for t,joints in zip(source_times,interpolated):
                index=max(0,min(len(samples)-2,int(np.searchsorted(times,t,side='right')-1)))
                fraction=float(np.clip((t-times[index])/(times[index+1]-times[index]),0,1))
                target=interpolate_pose(samples[index].pose,samples[index+1].pose,fraction)
                check_pose(target,joints)
        segments.append(PreparedSegment(local,interpolated,samples[end].stage,samples[end].gripper))
        cursor=end
    if sum(s.times[-1] for s in segments)>=profile.total_timeout_s:
        raise ValueError('Retimed trajectory exceeds total deadline')
    return tuple(segments)


class TimedTrajectoryExecutor:
    def __init__(self, driver, profile, *, ik=None, grasp_sensor=None, control_lock=None,
                 clock=time.monotonic, sleep=time.sleep, report_sink=None):
        self.driver,self.profile,self.ik=driver,profile,ik
        self.grasp_sensor,self.clock,self.sleep,self.report_sink=grasp_sensor,clock,sleep,report_sink
        self.lock=control_lock or getattr(driver,'control_lock',None) or Lock()
        self.cancel_event=Event();self._attempted=set();self.last_report=None

    def request_cancel(self):self.cancel_event.set()

    def reset_cancel(self):
        if not self.lock.acquire(blocking=False):raise RuntimeError('Cannot reset cancellation during execution')
        try:self.cancel_event.clear()
        finally:self.lock.release()

    def _check(self):
        if self.cancel_event.is_set():raise ExecutionFault('CANCELLED','Cancellation requested')
        if self.clock()-self._started>self.profile.total_timeout_s:
            raise ExecutionFault('TOTAL_TIMEOUT','Execution exceeded total deadline')

    def _wait_until(self, deadline):
        while self.clock()<deadline:
            self._check();self.sleep(min(self.profile.period_s,deadline-self.clock()))
        self._check()

    def _feedback(self):
        self._check();before=self.clock()
        try:feedback=self.driver.read_feedback()
        except Exception as exc:raise ExecutionFault('FEEDBACK_ERROR',str(exc)) from exc
        now=self.clock();self._check()
        if now-before>self.profile.feedback_timeout_s:
            raise ExecutionFault('FEEDBACK_TIMEOUT','Synchronous feedback returned too late')
        if (not isinstance(feedback,JointFeedback) or not math.isfinite(feedback.captured_at)
                or feedback.captured_at>now+1e-6 or now-feedback.captured_at>self.profile.feedback_timeout_s):
            raise ExecutionFault('STALE_FEEDBACK','Feedback timestamp is stale or invalid')
        if self._last_feedback is not None and feedback.captured_at<=self._last_feedback.captured_at:
            raise ExecutionFault('STALE_FEEDBACK','Feedback timestamp did not advance')
        names=self.profile.joint_names
        if any(name not in feedback.positions_deg or not math.isfinite(feedback.positions_deg[name]) for name in names):
            raise ExecutionFault('INVALID_FEEDBACK','Missing/nonfinite joint feedback')
        actual=np.array([feedback.positions_deg[n] for n in names]);bounds=np.asarray(self.profile.limits_deg)
        if np.any(actual<bounds[:,0]) or np.any(actual>bounds[:,1]):raise ExecutionFault('FEEDBACK_LIMIT','Measured joints outside profile limits')
        if feedback.torque_enabled is False:raise ExecutionFault('TORQUE_DISABLED','Motor torque reported disabled')
        self._last_feedback=feedback
        return feedback

    def _track(self, feedback, target, tolerance):
        if any(abs(feedback.positions_deg[n]-target[n])>tolerance for n in self.profile.joint_names):
            raise ExecutionFault('TRACKING_ERROR','Joint feedback deviates from previous command')

    def _send(self,target):
        self._check();self._sent_any=True;start=self.clock()
        try:sent=self.driver.send_joint_targets(target)
        except Exception as exc:raise ExecutionFault('COMMAND_ERROR',str(exc)) from exc
        self._check()
        if self.clock()-start>self.profile.feedback_timeout_s:
            raise ExecutionFault('COMMAND_TIMEOUT','Synchronous command returned too late')
        if not isinstance(sent,dict) or any(not math.isclose(sent.get(n,float('nan')),v,abs_tol=1e-6) for n,v in target.items()):
            raise ExecutionFault('COMMAND_CLIPPED','Driver did not accept exact reference')

    def _settle(self,target):
        end=self.clock()+self.profile.settle_timeout_s;count=0
        while self.clock()<=end:
            feedback=self._feedback();self._track(feedback,target,self.profile.tracking_error_deg)
            if self.clock()>end:raise ExecutionFault('SETTLE_TIMEOUT','Endpoint feedback exceeded settle deadline')
            within=all(abs(feedback.positions_deg[n]-target[n])<=self.profile.settle_tolerance_deg for n in target)
            count=count+1 if within else 0
            if count>=self.profile.settle_samples:return
            self._wait_until(self.clock()+self.profile.period_s)
        raise ExecutionFault('SETTLE_TIMEOUT','Endpoint did not settle')

    def _gripper(self,action,target):
        value=self.profile.open_percent if action=='open' else self.profile.close_percent
        self._check();before=self.clock()
        entry={'action':action,'percent':value,'requested_at_s':before-self._started,'status':'requested'}
        self._actions.append(entry)
        try:self.driver.command_gripper(value)
        except Exception as exc:raise ExecutionFault('GRIPPER_COMMAND',str(exc)) from exc
        if self.clock()-before>self.profile.feedback_timeout_s:raise ExecutionFault('GRIPPER_TIMEOUT','Gripper command returned too late')
        end=before+self.profile.gripper_timeout_s
        while self.clock()<=end:
            feedback=self._feedback();self._track(feedback,target,self.profile.tracking_error_deg)
            if action=='open':
                if feedback.gripper_percent is None or not math.isfinite(feedback.gripper_percent):
                    raise ExecutionFault('GRIPPER_FEEDBACK','Gripper position feedback missing')
                accepted=abs(feedback.gripper_percent-value)<=self.profile.gripper_tolerance_percent
            else:
                before=self.clock()
                accepted=self.grasp_sensor(feedback)
                if self.clock()-before>self.profile.feedback_timeout_s:raise ExecutionFault('SENSOR_TIMEOUT','Grasp sensor callback returned too late')
                self._check()
                if type(accepted) is not bool:raise ExecutionFault('GRASP_SENSOR','Grasp callback must return bool')
            if self.clock()>end:raise ExecutionFault('GRASP_TIMEOUT' if action=='grasp' else 'GRIPPER_TIMEOUT','Confirmation exceeded gripper deadline')
            if accepted:
                entry['status']='confirmed';entry['confirmed_at_s']=self.clock()-self._started
                return
            self._wait_until(self.clock()+self.profile.period_s)
        raise ExecutionFault('GRASP_TIMEOUT' if action=='grasp' else 'GRIPPER_TIMEOUT','Gripper action not confirmed')

    def _hold(self,code):
        unreliable={'FEEDBACK_ERROR','FEEDBACK_TIMEOUT','STALE_FEEDBACK','INVALID_FEEDBACK','FEEDBACK_LIMIT','TORQUE_DISABLED','TOTAL_TIMEOUT'}
        if not self._sent_any or not self.profile.hold_on_failure or code in unreliable:
            return {'attempted':False,'reason':'No motion or reliable fresh feedback/policy unavailable'}
        try:
            before=self.clock();feedback=self.driver.read_feedback();now=self.clock()
            if (now-before>self.profile.feedback_timeout_s or not isinstance(feedback,JointFeedback)
                    or not math.isfinite(feedback.captured_at) or not 0<=now-feedback.captured_at<=self.profile.feedback_timeout_s
                    or (self._last_feedback is not None and feedback.captured_at<=self._last_feedback.captured_at)
                    or feedback.torque_enabled is False):
                return {'attempted':False,'reason':'Fresh stop feedback unavailable'}
            positions=np.array([feedback.positions_deg[n] for n in self.profile.joint_names],float)
            bounds=np.asarray(self.profile.limits_deg)
            if not np.isfinite(positions).all() or np.any(positions<bounds[:,0]) or np.any(positions>bounds[:,1]):
                return {'attempted':False,'reason':'Fresh stop feedback invalid'}
            target={n:feedback.positions_deg[n] for n in self.profile.joint_names}
            sent=self.driver.send_joint_targets(target)
            ok=isinstance(sent,dict) and all(math.isclose(sent.get(n,float('nan')),v,abs_tol=1e-6) for n,v in target.items())
            return {'attempted':True,'accepted':ok,'joints_deg':target,'note':'Best-effort position hold, NOT emergency stop'}
        except Exception as exc:return {'attempted':True,'accepted':False,'reason':str(exc)}

    def execute(self,task_id,trajectory):
        if not self.lock.acquire(blocking=False):return ExecutionResult(task_id,False,'busy','CONTROL_BUSY')
        try:return self._execute_locked(task_id,trajectory)
        finally:self.lock.release()

    def _execute_locked(self,task_id,trajectory):
        """Internal: caller owns shared driver lock across planning and execution."""
        self._started=self.clock();self._last_feedback=None;self._sent_any=False;stage='preflight'
        self._actions=[]
        trace=[];hold={'attempted':False};extension=0.;max_late=0.;code='OK';detail=''
        interrupted=None
        try:
            self._check()
            if not isinstance(task_id,str) or not task_id or task_id in self._attempted:
                raise ExecutionFault('DUPLICATE_TASK','Missing/already attempted task id')
            if getattr(self.driver,'mode',None)!=self.profile.mode:
                raise ExecutionFault('BACKEND_MISMATCH','Driver and execution profile modes differ')
            segments=prepare_segments(trajectory,self.profile,self.ik)
            actions=[s.gripper for s in segments if s.gripper]
            if actions and (self.profile.open_percent is None or self.profile.close_percent is None):
                raise ExecutionFault('GRIPPER_CONFIG','Explicit calibrated gripper values required')
            if 'grasp' in actions and not callable(self.grasp_sensor):
                raise ExecutionFault('GRASP_SENSOR','Grasp confirmation callback required before moving')
            feedback=self._feedback()
            initial=dict(zip(self.profile.joint_names,map(float,segments[0].joints[0])))
            self._track(feedback,initial,self.profile.initial_tolerance_deg)
            self._settle(initial)
            self._track(self._last_feedback,initial,self.profile.initial_tolerance_deg)
            self._attempted.add(task_id)
            previous=initial
            for segment in segments:
                stage=segment.stage;origin=self.clock()
                last_sent=origin if trace else None
                last_velocity=np.zeros(len(self.profile.joint_names));last_dt=self.profile.period_s
                for index,t in enumerate(segment.times):
                    if trace and index==0:continue
                    due=origin+float(t)
                    self._wait_until(due)
                    feedback=self._feedback();self._track(feedback,previous,self.profile.tracking_error_deg)
                    late=max(0.,self.clock()-due);max_late=max(max_late,late)
                    if late>self.profile.max_tick_lateness_s:raise ExecutionFault('LATE_TICK','Control tick late; refusing catch-up burst')
                    origin+=late;extension+=late
                    target=dict(zip(self.profile.joint_names,map(float,segment.joints[index])))
                    sent_at=self.clock()
                    if last_sent is not None:
                        dt=sent_at-last_sent
                        if dt<=0:raise ExecutionFault('CLOCK_ERROR','Nonpositive command time interval')
                        velocity=np.array([target[n]-previous[n] for n in self.profile.joint_names])/dt
                        acceleration=(velocity-last_velocity)/((dt+last_dt)/2)
                        if (np.any(np.abs(velocity)>np.asarray(self.profile.velocity_deg_s)*(1+1e-6))
                                or np.any(np.abs(acceleration)>np.asarray(self.profile.acceleration_deg_s2)*(1+1e-6))):
                            raise ExecutionFault('COMMAND_RATE','Actual send-time reference exceeds configured rates')
                    else:
                        velocity=np.zeros(len(self.profile.joint_names));dt=self.profile.period_s
                    entry={'stage':stage,'reference_time_s':float(t),'sent_at_s':sent_at-self._started,
                           'joints_deg':target,'feedback_deg':feedback.positions_deg,'lateness_s':late,'status':'attempted_unconfirmed'}
                    trace.append(entry);self._send(target);entry['status']='accepted'
                    previous=target;last_sent=sent_at;last_velocity=velocity;last_dt=dt
                self._settle(previous)
                if segment.gripper:self._gripper(segment.gripper,previous)
        except ExecutionFault as exc:
            code,detail=exc.code,str(exc);hold=self._hold(code)
        except KeyboardInterrupt:
            self.cancel_event.set();code,detail='CANCELLED','Keyboard interrupt'
            hold=self._hold(code)
        except Exception as exc:
            code,detail='INVALID_PLAN_OR_CALLBACK',f'{type(exc).__name__}: {exc}';hold=self._hold(code)
        except BaseException as exc:
            interrupted=exc;code,detail='INTERRUPTED',type(exc).__name__;hold=self._hold(code)
        finally:
            result=ExecutionResult(task_id,code=='OK','motion_completed' if code=='OK' else stage,
                                   '' if code=='OK' else f'{code}: {detail}',False)
            report={'schema_version':1,'kind':'timed_execution','task_id':task_id,'backend':getattr(self.driver,'mode',None),
                    'outcome':'pass' if result.completed else 'fail',
                    'profile_id':self.profile.profile_id,'calibration_id':self.profile.calibration_id,
                    'profile':self.profile.to_dict(),
                    'model_checked':self.ik is not None,'workspace_checked':self.profile.workspace_min_m is not None,
                    'result':asdict(result),'fault_code':code,'elapsed_s':self.clock()-self._started,
                    'schedule_extension_s':extension,'max_tick_lateness_s':max_late,'hold':hold,'trace':trace,'actions':self._actions,
                    'notes':['Soft timing, synchronous IO timeouts detected only on return',
                             'No collision certification or guaranteed emergency stop','Visual confirmation still required']}
            if self.report_sink is not None:
                try:self.report_sink(report)
                except Exception as exc:
                    result=ExecutionResult(task_id,False,'reporting',f'REPORT_WRITE_FAILED: {exc}')
                    report['result']=asdict(result);report['fault_code']='REPORT_WRITE_FAILED'
                    report['outcome']='fail'
            self.last_report=report
        if interrupted is not None:raise interrupted
        return result
