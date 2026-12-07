"""Trajectory JSON loading and feedback probes with no implicit connection."""
from dataclasses import asdict
import time
import math
import numpy as np
from so101_gomoku.robot.planning.trajectory import Trajectory,TrajectorySample
from so101_gomoku.recording.storage import read_json
from .timed import JointFeedback


def load_trajectory(path):
    data=read_json(path)
    if data.get('schema_version')!=1 or data.get('mode')!='OFFLINE_MODEL_ONLY':
        raise ValueError('Expected explicit model trajectory schema1')
    samples=tuple(TrajectorySample(s['time_s'],np.asarray(s['pose'],float),s['joints_deg'],s['stage'],
                s.get('gripper'),np.asarray(s['fk_pose'],float) if s.get('fk_pose') is not None else None) for s in data['samples'])
    return Trajectory(samples,data.get('report',{}))


def probe_feedback(driver,profile,*,samples=10,clock=time.monotonic,sleep=time.sleep):
    if type(samples) is not int or samples<2:raise ValueError('Need >=2 feedback samples')
    if getattr(driver,'mode',None)!=profile.mode:raise ValueError('Driver/profile mode mismatch')
    records=[];previous=float('-inf');bounds=np.asarray(profile.limits_deg)
    for _ in range(samples):
        start=clock();feedback=driver.read_feedback();end=clock()
        if not isinstance(feedback,JointFeedback):raise ValueError('Missing feedback')
        if (not math.isfinite(feedback.captured_at) or not 0<=end-feedback.captured_at<=profile.feedback_timeout_s
                or feedback.captured_at<=previous or end-start>profile.feedback_timeout_s):
            raise ValueError('Feedback stale, repeated or slow')
        values=np.array([feedback.positions_deg[n] for n in profile.joint_names],float)
        if not np.isfinite(values).all() or np.any(values<bounds[:,0]) or np.any(values>bounds[:,1]):
            raise ValueError('Feedback missing/nonfinite/outside limits')
        if feedback.torque_enabled is False:raise ValueError('Torque reported disabled')
        records.append({'feedback':asdict(feedback),'latency_s':end-start})
        previous=feedback.captured_at;sleep(profile.period_s)
    return {'schema_version':1,'kind':'feedback_probe','backend':driver.mode,'outcome':'pass',
            'profile':profile.to_dict(),'calibration_id':profile.calibration_id,
            'target_command_count':0,'samples':records,
            'notes':['Host timestamps, not device-side sensor timestamps','Connection may configure motor registers/torque']}
