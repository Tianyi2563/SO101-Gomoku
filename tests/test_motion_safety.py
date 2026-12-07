import json
import tempfile
import unittest
from pathlib import Path

from src.so101.motion.path_guard import MotionPathGuard
from src.so101.motion.service import MotionService
from src.so101.vision.external_click import click_to_base, fit_external_click


class MotionSafetyTests(unittest.TestCase):
    def test_hardware_path_fails_closed_and_checks_configured_obstacles(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            service = MotionService(False, None, root / 'presets.json')
            try:
                q = service.session.arm.state().q
                guard = MotionPathGuard(root / 'safety.json')
                with self.assertRaisesRegex(ValueError, '未配置'):
                    guard.check(service.session.model, q, q, hardware=True)
                self.assertTrue(guard.check(service.session.model, q, q, hardware=False)['path_clear'])
                profile = {'schema_version': 1, 'hardware_parameters_verified': True,
                           'workspace_min_mm': [-1000, -1000, -1000],
                           'workspace_max_mm': [1000, 1000, 1000], 'link_radius_mm': 10,
                           'forbidden_aabbs_mm': []}
                guard.path.write_text(json.dumps(profile), encoding='utf-8')
                self.assertTrue(guard.check(service.session.model, q, q, hardware=True)['path_clear'])
                tip = service.state()['tip_mm']
                profile['forbidden_aabbs_mm'] = [{'min': [v-3 for v in tip], 'max': [v+3 for v in tip]}]
                guard.path.write_text(json.dumps(profile), encoding='utf-8')
                with self.assertRaisesRegex(ValueError, '障碍物'):
                    guard.check(service.session.model, q, q, hardware=True)
            finally:
                service.close()

    def test_measured_external_click_requires_independent_accuracy_and_stays_in_hull(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            intrinsic = root / 'intrinsic.json'
            intrinsic.write_text(json.dumps({'image_size': [640, 480], 'matrix':
                [[600, 0, 320], [0, 600, 240], [0, 0, 1]], 'distortion': [0, 0, 0, 0, 0]}),
                encoding='utf-8')
            def sample(x, y, error=0):
                return {'pixel': [x, y], 'base_xy_mm': [x / 2 + error, y / 2], 'base_z_mm': 20}
            payload = {'plane_z_mm': 20,
                       'fit': [sample(100, 100), sample(500, 100), sample(500, 400), sample(100, 400)],
                       'validation': [sample(200, 200), sample(300, 250), sample(400, 300)]}
            output = root / 'click.json'
            result = fit_external_click(payload, intrinsic, output, [640, 480])
            self.assertTrue(result['validated'])
            xyz = click_to_base([300, 250], result, json.loads(intrinsic.read_text()), [640, 480])
            self.assertAlmostEqual(xyz[0], 150, places=2)
            self.assertAlmostEqual(xyz[1], 125, places=2)
            with self.assertRaisesRegex(ValueError, '已测标定区域'):
                click_to_base([30, 30], result, json.loads(intrinsic.read_text()), [640, 480])
            payload['validation'][0] = sample(200, 200, 8)
            self.assertFalse(fit_external_click(payload, intrinsic, output, [640, 480])['validated'])
            with self.assertRaisesRegex(ValueError, '独立验证'):
                click_to_base([300, 250], json.loads(output.read_text()),
                              json.loads(intrinsic.read_text()), [640, 480])


if __name__ == '__main__':
    unittest.main()
