"""Open the existing course controller as the single owner of the robot port."""
from so101.session import open_session
from so101.config import ALL_MOTORS


def open_robot_session(config, hardware=False):
    return open_session(config, mock=not hardware, verbose=False)


def current_goal_action(arm, fallback):
    """Read the final queued motion goal, distinct from the servo's current command."""
    with arm._lock:
        motion = arm._motions[-1] if arm._motions else arm._current
        if motion is None:
            return dict(fallback)
        return {name: float(motion.q1[i]) for i, name in enumerate(ALL_MOTORS)}
