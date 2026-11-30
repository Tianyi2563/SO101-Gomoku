"""Interactive SO-101 follower calibration using the installed robot API.

This avoids a stale lerobot-calibrate.exe launcher copied from another venv.
Stop every other process using the serial port before running it.
"""
import argparse

from lerobot.robots.so_follower.so_follower import SOFollower
from lerobot.robots.so_follower.config_so_follower import SOFollowerRobotConfig


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', required=True)
    parser.add_argument('--robot-id', required=True)
    args = parser.parse_args()
    robot = SOFollower(SOFollowerRobotConfig(port=args.port, id=args.robot_id))
    try:
        robot.connect(calibrate=False)
        print('已连接；在下一个提示输入 c 并回车，才会重新标定。')
        robot.calibrate()
        print(f'标定完成：{robot.calibration_fpath}')
    finally:
        if robot.is_connected:
            robot.disconnect()


if __name__ == '__main__':
    main()
