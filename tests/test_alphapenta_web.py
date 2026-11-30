import json
import threading
import unittest
from http.server import ThreadingHTTPServer
from urllib.request import Request, urlopen

from apps.api.server import handler_for_lab
from src.so101.alphapenta.service import AlphaPentaService
from src.so101.core.service import JarvisService


class AlphaPentaTests(unittest.TestCase):
    def test_robot_black_opens_and_human_white_triggers_ai(self):
        game = AlphaPentaService()
        first = game.state()
        self.assertEqual(first['board_size'], 10)
        self.assertEqual(first['version'], 1)
        self.assertEqual(first['last_move'][2], 1)
        self.assertEqual(first['phase'], 'wait_human')
        self.assertFalse(first['hardware_connected'])
        result = game.human_move({'row': 4, 'col': 4})
        self.assertEqual(result['version'], 3)
        self.assertEqual(result['cells'][4][4], -1)
        self.assertEqual(result['robot_tasks'], 2)
        self.assertEqual(result['phase'], 'wait_human')
        with self.assertRaises(ValueError):
            game.human_move({'row': 4, 'col': 4})

    def test_pause_and_failure_recovery_never_replays_task(self):
        game = AlphaPentaService()
        game.pause()
        with self.assertRaises(ValueError):
            game.human_move({'row': 4, 'col': 4})
        game.resume()
        game.inject_failure()
        failed = game.human_move({'row': 4, 'col': 4})
        self.assertEqual(failed['phase'], 'paused')
        self.assertEqual(failed['version'], 2)  # white committed; failed black not committed
        tasks_before = failed['robot_tasks']
        recovered = game.resume()
        self.assertEqual(recovered['robot_tasks'], tasks_before)
        self.assertEqual(recovered['phase'], 'thinking')
        after = game.advance()
        self.assertEqual(after['version'], 3)
        self.assertEqual(after['robot_tasks'], tasks_before + 1)

    def test_alpha_page_and_api_share_service(self):
        robot = JarvisService(mock_cameras=True)
        game = AlphaPentaService()
        http = ThreadingHTTPServer(('127.0.0.1', 0), handler_for_lab(robot, game))
        threading.Thread(target=http.serve_forever, daemon=True).start()
        base = f'http://127.0.0.1:{http.server_port}'
        try:
            for path in ('/alphapenta', '/alphapenta/app.js', '/alphapenta/style.css', '/web/theme.css'):
                with urlopen(base + path) as response:
                    self.assertEqual(response.status, 200)
            with urlopen(base + '/api/alpha/state') as response:
                self.assertEqual(json.load(response)['version'], 1)
            request = Request(base + '/api/alpha/move', data=b'{"row":4,"col":4}',
                              headers={'Content-Type': 'application/json'}, method='POST')
            with urlopen(request) as response:
                self.assertEqual(json.load(response)['version'], 3)
            self.assertFalse(robot.session.arm.is_moving())
        finally:
            http.shutdown(); http.server_close(); robot.close()


if __name__ == '__main__':
    unittest.main()
