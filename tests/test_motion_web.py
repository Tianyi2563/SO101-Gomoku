import importlib.util
import tempfile
import time
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('motion_web', ROOT / 'scripts/demos/motion_web.py')
motion_web = importlib.util.module_from_spec(spec)
spec.loader.exec_module(motion_web)


class MotionWebTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.service = motion_web.MotionService(False, None, Path(self.tmp.name) / 'presets.json')

    def tearDown(self):
        self.service.close()
        self.tmp.cleanup()

    def test_joint_move_and_local_preset(self):
        before = self.service.state()
        self.assertFalse(before['hardware'])
        self.service.move_joints({'degrees': {'shoulder_pan': 5}, 'duration_s': .3})
        self.assertTrue(self.service.session.arm.wait_until_settled(timeout=3))
        after = self.service.state()
        self.assertAlmostEqual(after['joints'][0]['degrees'], 5, delta=1)
        self.service.save_preset({'name': '展示姿态'})
        self.assertTrue((Path(self.tmp.name) / 'presets.json').exists())
        self.assertIn('展示姿态', [p['name'] for p in self.service.list_presets()])
        self.service.rename_preset({'old': '展示姿态', 'new': '展示姿态二'})
        self.assertIn('展示姿态二', [p['name'] for p in self.service.list_presets()])
        self.service.play_preset({'name': '展示姿态二', 'duration_s': .3})
        from so101.presets import PresetStore
        reloaded = PresetStore.load(Path(self.tmp.name) / 'presets.json', create_default=False)
        self.assertIn('展示姿态二', reloaded.poses)

    def test_feedback_is_distinct_from_command_and_fk_matches_tip(self):
        self.service.move_joints({'degrees': {'shoulder_pan': 20}, 'duration_s': 1.5})
        during = self.service.state()
        self.assertGreater(abs(during['joints'][0]['target_action']-during['joints'][0]['action']), 1)
        self.assertTrue(during['moving'])
        tip = self.service.model_points()['points_mm'][-1]
        self.assertAlmostEqual(tip[0], during['tip_mm'][0], delta=.1)
        self.service.session.arm.hold()

    def test_ik_preview_and_rejection(self):
        tip = self.service.state()['tip_mm']
        result = self.service.preview({'target_mm': tip})
        self.assertTrue(result['reachable'])
        self.assertEqual(len(self.service.model_points()['points_mm']), 7)
        self.assertFalse(self.service.preview({'target_mm': [10000, 0, 0]})['reachable'])
        with self.assertRaises(ValueError):
            self.service.move_ik({'target_mm': [10000, 0, 0]})
        with self.assertRaises(ValueError):
            self.service.nudge({'axis': 'x', 'cm': 20})
        with self.assertRaises(ValueError):
            self.service.move_joints({'degrees': {'shoulder_pan': 999}})


if __name__ == '__main__':
    unittest.main()
