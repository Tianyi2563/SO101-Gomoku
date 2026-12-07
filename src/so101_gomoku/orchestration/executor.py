"""Connect controller tasks to the existing geometric planner and primitive."""
from so101_gomoku.contracts.models import ExecutionResult


class TaskExecutor:
    def __init__(self, planner, primitive, calibration_id):
        self.planner, self.primitive, self.calibration_id = planner, primitive, calibration_id

    def execute(self, task):
        if task.calibration_id != self.calibration_id:
            return ExecutionResult(task.task_id, False, 'planning', 'Calibration mismatch')
        try:
            waypoints = self.planner(task)
        except Exception as exc:
            return ExecutionResult(task.task_id, False, 'planning', f'{type(exc).__name__}: {exc}')
        return self.primitive.execute(task.task_id, waypoints)


class TimedTaskExecutor:
    """Planner -> checked continuous trajectory -> timed feedback execution."""
    def __init__(self, planner, ik, timed_executor, trajectory_constraints):
        self.planner,self.ik,self.timed=planner,ik,timed_executor
        self.constraints=trajectory_constraints
        self.last_trajectory=None

    def execute(self,task):
        from so101_gomoku.robot.planning.trajectory import generate_trajectory
        if task.calibration_id!=self.timed.profile.calibration_id:
            return ExecutionResult(task.task_id,False,'planning','Calibration mismatch')
        if not self.timed.lock.acquire(blocking=False):
            return ExecutionResult(task.task_id,False,'busy','CONTROL_BUSY')
        try:
            try:
                feedback=self.timed.driver.read_feedback()
                current=[feedback.positions_deg[name] for name in self.ik.joint_names]
                waypoints=self.planner(task)
                self.last_trajectory=generate_trajectory(self.ik,current,waypoints,**self.constraints)
            except Exception as exc:
                return ExecutionResult(task.task_id,False,'planning',f'{type(exc).__name__}: {exc}')
            return self.timed._execute_locked(task.task_id,self.last_trajectory)
        finally:self.timed.lock.release()
