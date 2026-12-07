"""Explicit execution parameters; simulation values are not hardware defaults."""
from dataclasses import dataclass, asdict
from pathlib import Path
import math
import numpy as np
from so101_gomoku.recording.storage import read_json


@dataclass(frozen=True)
class ExecutionProfile:
    profile_id: str
    mode: str
    calibration_id: str
    joint_names: tuple
    limits_deg: tuple
    velocity_deg_s: tuple
    acceleration_deg_s2: tuple
    period_s: float
    tracking_error_deg: float
    initial_tolerance_deg: float
    settle_tolerance_deg: float
    settle_samples: int
    feedback_timeout_s: float
    max_tick_lateness_s: float
    total_timeout_s: float
    settle_timeout_s: float
    gripper_timeout_s: float
    gripper_tolerance_percent: float
    open_percent: float | None = None
    close_percent: float | None = None
    hold_on_failure: bool = True
    hardware_parameters_verified: bool = False
    workspace_min_m: tuple | None = None
    workspace_max_m: tuple | None = None

    def __post_init__(self):
        if self.mode not in ('simulation','hardware') or not self.profile_id or not self.calibration_id:
            raise ValueError('Mode, profile id and calibration id required')
        n=len(self.joint_names)
        if not n or len(set(self.joint_names))!=n or any(not isinstance(x,str) or not x for x in self.joint_names):
            raise ValueError('Unique named joints required')
        bounds=np.asarray(self.limits_deg,float)
        if bounds.shape!=(n,2) or not np.isfinite(bounds).all() or np.any(bounds[:,0]>=bounds[:,1]):
            raise ValueError('Finite per-joint lower/upper limits required')
        for values in (self.velocity_deg_s,self.acceleration_deg_s2):
            a=np.asarray(values,float)
            if a.shape!=(n,) or not np.isfinite(a).all() or np.any(a<=0):
                raise ValueError('Positive per-joint rate limits required')
        for name in ('period_s','tracking_error_deg','initial_tolerance_deg','settle_tolerance_deg',
                     'feedback_timeout_s','max_tick_lateness_s','total_timeout_s','settle_timeout_s',
                     'gripper_timeout_s','gripper_tolerance_percent'):
            value=getattr(self,name)
            if not isinstance(value,(int,float)) or not math.isfinite(value) or value<=0:
                raise ValueError(f'Positive finite {name} required')
        if type(self.settle_samples) is not int or self.settle_samples<1:
            raise ValueError('Positive settle sample count required')
        if type(self.hold_on_failure) is not bool or type(self.hardware_parameters_verified) is not bool:
            raise ValueError('Boolean policy fields required')
        for value in (self.open_percent,self.close_percent):
            if value is not None and (not math.isfinite(value) or not 0<=value<=100):
                raise ValueError('Gripper values must be percentages')
        if self.open_percent is not None and self.close_percent is not None and self.close_percent>=self.open_percent:
            raise ValueError('Close percentage must be below open percentage')
        if self.mode=='hardware' and not self.hardware_parameters_verified:
            raise ValueError('Hardware parameters must be measured and explicitly verified')
        if self.workspace_min_m is not None or self.workspace_max_m is not None or self.mode=='hardware':
            low,high=np.asarray(self.workspace_min_m,float),np.asarray(self.workspace_max_m,float)
            if low.shape!=(3,) or high.shape!=(3,) or not np.isfinite([low,high]).all() or np.any(low>=high):
                raise ValueError('Hardware requires explicit measured TCP workspace bounds')

    def to_dict(self):return {'schema_version':1,**asdict(self)}


def profile_from_dict(data):
    if data.get('schema_version')!=1:raise ValueError('Unsupported execution profile schema')
    fields={k:v for k,v in data.items() if k!='schema_version'}
    for name in ('joint_names','limits_deg','velocity_deg_s','acceleration_deg_s2'):
        if not isinstance(fields.get(name),(list,tuple)):
            raise ValueError(f'{name} must be populated with explicit measured values')
        fields[name]=tuple(tuple(x) if isinstance(x,list) else x for x in fields[name])
    return ExecutionProfile(**fields)


def load_execution_profile(path):return profile_from_dict(read_json(Path(path)))
