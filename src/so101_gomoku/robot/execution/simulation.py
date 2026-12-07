"""Deterministic scheduler/IO fault simulator, not robot dynamics."""
from threading import Lock
from .timed import JointFeedback


class SimulationClock:
    def __init__(self):self.now=0.;self.oversleep_s=0.;self.on_sleep=None
    def __call__(self):return self.now
    def sleep(self,seconds):
        self.now+=max(0.,seconds)+self.oversleep_s
        if self.on_sleep:self.on_sleep(self.now)


class SimulatedTimedDriver:
    mode='simulation'
    def __init__(self,joints,clock):
        self.joints=dict(joints);self.clock=clock;self.control_lock=Lock();self.commands=[]
        self.gripper_percent=90.;self.gripper_commands=[]
        self.feedback_delay_s=0.;self.command_delay_s=0.;self.stale_s=0.
        self.frozen=False;self.missing_joint=None;self.clipped=False;self.feedback_error=False
    def read_feedback(self):
        self.clock.now+=self.feedback_delay_s+1e-6  # Distinct simulated host completion times.
        if self.feedback_error:raise OSError('Injected serial failure')
        positions=self.joints.copy()
        if self.missing_joint:positions.pop(self.missing_joint,None)
        return JointFeedback(positions,self.clock()-self.stale_s,self.gripper_percent,True)
    def send_joint_targets(self,targets):
        self.commands.append({'time_s':self.clock(),'targets':dict(targets)})
        self.clock.now+=self.command_delay_s
        sent={name:value+(1. if self.clipped else 0.) for name,value in targets.items()}
        if not self.frozen:self.joints.update(sent)
        return sent
    def command_gripper(self,percent):
        self.gripper_commands.append(percent);self.gripper_percent=percent
