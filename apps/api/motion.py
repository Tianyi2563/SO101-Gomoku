"""SO-101 motion web console. Run with --mock (default) or --hardware --port COMx."""
from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from src.so101.motion.service import MotionService, ROOT, finite, duration
STATIC = ROOT / 'apps/motion_web'
ROBOT_ASSETS = ROOT / 'assets/robot/so101'


def handler_for(service):
    class Handler(BaseHTTPRequestHandler):
        def send_json(self, status, obj):
            body = json.dumps(obj, ensure_ascii=False).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = urlparse(self.path).path
            try:
                if path == '/api/state':
                    return self.send_json(200, service.state())
                if path == '/api/model':
                    return self.send_json(200, service.model_points())
                if path == '/api/presets':
                    return self.send_json(200, service.list_presets())
                if path == '/web/theme.css':
                    data = (ROOT / 'apps/web/theme.css').read_bytes()
                    self.send_response(200)
                    self.send_header('Content-Type', 'text/css; charset=utf-8')
                    self.send_header('Content-Length', str(len(data)))
                    self.end_headers(); self.wfile.write(data)
                    return
                if path.startswith('/robot-assets/'):
                    relative = path[len('/robot-assets/'):]
                    allowed = relative == 'so101_new_calib.urdf' or (
                        relative.startswith('assets/') and relative.count('/') == 1
                        and relative.endswith('.stl') and relative[7:].replace('_','').replace('-','').replace('.','').isalnum())
                    file = ROBOT_ASSETS / relative
                    if not allowed or not file.is_file():
                        return self.send_error(404)
                    data = file.read_bytes()
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/xml' if relative.endswith('.urdf') else 'model/stl')
                    self.send_header('Content-Length', str(len(data)))
                    self.end_headers(); self.wfile.write(data)
                    return
                name = {'/': 'index.html', '/app.js': 'app.js', '/style.css': 'style.css',
                        '/robot3d.bundle.js': 'robot3d.bundle.js'}.get(path)
                if not name:
                    return self.send_error(404)
                data = (STATIC / name).read_bytes()
                self.send_response(200)
                self.send_header('Content-Type', {'index.html':'text/html', 'app.js':'text/javascript',
                                                  'style.css':'text/css', 'robot3d.bundle.js':'text/javascript'}[name] + '; charset=utf-8')
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            except Exception as exc:
                self.send_json(500, {'error': str(exc)})

        def do_POST(self):
            origin = self.headers.get('Origin')
            if origin and origin != f'http://{self.headers.get("Host")}':
                return self.send_json(403, {'error': '不接受跨站控制请求'})
            if self.headers.get('Content-Type', '').split(';')[0] != 'application/json':
                return self.send_json(415, {'error': '需要 application/json'})
            methods = {'/api/joints': service.move_joints, '/api/model/preview': service.model_points,
                       '/api/ik/preview': service.preview,
                       '/api/ik/move': service.move_ik, '/api/ik/nudge': service.nudge,
                       '/api/presets': service.save_preset, '/api/presets/play': service.play_preset,
                       '/api/presets/rename': service.rename_preset}
            path = urlparse(self.path).path
            if path == '/api/stop':
                service.session.arm.hold()
                return self.send_json(200, {'stopped': True})
            if path not in methods:
                return self.send_error(404)
            try:
                size = int(self.headers.get('Content-Length', '0'))
                if size > 16384:
                    raise ValueError('请求过大')
                payload = json.loads(self.rfile.read(size))
                if not isinstance(payload, dict):
                    raise ValueError('请求必须是 JSON 对象')
                self.send_json(200, methods[path](payload))
            except (ValueError, KeyError, json.JSONDecodeError) as exc:
                self.send_json(400, {'error': str(exc)})
            except Exception as exc:
                self.send_json(500, {'error': str(exc)})
    return Handler


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--hardware', action='store_true')
    parser.add_argument('--port')
    parser.add_argument('--robot-id', help='Use the calibration saved for this robot ID')
    parser.add_argument('--listen', default='127.0.0.1')
    parser.add_argument('--web-port', type=int, default=8765)
    args = parser.parse_args()
    if args.hardware and (not args.port or args.listen not in ('127.0.0.1', 'localhost')):
        parser.error('真机模式必须指定 --port，且只允许本机监听')
    service = MotionService(args.hardware, args.port, robot_id=args.robot_id)
    server = ThreadingHTTPServer((args.listen, args.web_port), handler_for(service))
    print(f'运动控制台 http://{args.listen}:{args.web_port}  mode={"HARDWARE" if args.hardware else "MOCK"}')
    try:
        server.serve_forever()
    finally:
        server.server_close()
        service.close()


if __name__ == '__main__':
    main()
