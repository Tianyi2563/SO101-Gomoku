"""JARVIS vision, voice and bounded multimodal agent on one SO-101 session."""
from __future__ import annotations

import argparse
import json
from .motion import handler_for, ROOT
from so101.vision import annotate

LAB = ROOT / 'apps/jarvis_lab'
WEB = ROOT / 'apps/web'
from src.so101.core.service import JarvisService, CAL_DATA
from src.so101.alphapenta.service import AlphaPentaService

ALPHA = ROOT / 'apps/alphapenta'


def handler_for_lab(service, game=None):
    game = game if game is not None else AlphaPentaService()
    Base = handler_for(service)
    class Handler(Base):
        def do_GET(self):
            path = self.path.split('?',1)[0]
            if path == '/api/alpha/state':
                return self.send_json(200, game.state())
            alpha_name = {'/alphapenta':'index.html', '/alphapenta/app.js':'app.js',
                          '/alphapenta/style.css':'style.css'}.get(path)
            if alpha_name:
                data = (ALPHA/alpha_name).read_bytes()
                self.send_response(200)
                self.send_header('Content-Type', {'index.html':'text/html','app.js':'text/javascript',
                                                  'style.css':'text/css'}[alpha_name]+'; charset=utf-8')
                self.send_header('Content-Length', str(len(data)))
                self.end_headers();self.wfile.write(data)
                return
            if path.startswith('/api/calibration/'):
                import re
                filename = path.rsplit('/',1)[-1]
                if not re.fullmatch(r'intrinsic_(wrist|external)_sample_[0-9]{2,3}\.jpg', filename):
                    return self.send_error(404)
                file = CAL_DATA / filename
                if not file.exists():
                    return self.send_error(404)
                data = file.read_bytes()
                self.send_response(200)
                self.send_header('Content-Type','image/jpeg')
                self.send_header('Content-Length',str(len(data)))
                self.end_headers();self.wfile.write(data)
                return
            portal_name = {'/':'index.html','/web/app.js':'app.js','/web/style.css':'style.css',
                           '/web/theme.css':'theme.css'}.get(path)
            if portal_name:
                data = (WEB/portal_name).read_bytes()
                self.send_response(200)
                self.send_header('Content-Type',{'index.html':'text/html','app.js':'text/javascript',
                                                 'style.css':'text/css','theme.css':'text/css'}[portal_name]+'; charset=utf-8')
                self.send_header('Content-Length',str(len(data)))
                self.end_headers();self.wfile.write(data)
                return
            if path == '/motion':
                self.path = '/'
                return super().do_GET()
            if path == '/api/lab/state':
                return self.send_json(200, service.lab_state())
            if path.startswith('/api/camera/'):
                name = path.rsplit('/',1)[-1]
                try:
                    image = service.camera.jpg(name, overlay=(lambda frame: annotate(frame,
                        service.detector.detect(frame), service.session.cfg.vision)) if 'overlay=1' in self.path else None)
                    self.send_response(200)
                    self.send_header('Content-Type','image/jpeg')
                    self.send_header('Cache-Control','no-store')
                    self.send_header('Content-Length',str(len(image)))
                    self.end_headers(); self.wfile.write(image)
                except (ValueError,RuntimeError) as exc:
                    self.send_json(400,{'error':str(exc)})
                return
            name = {'/lab':'index.html','/lab/app.js':'app.js','/lab/style.css':'style.css'}.get(path)
            if name:
                data = (LAB/name).read_bytes()
                self.send_response(200)
                self.send_header('Content-Type',{'index.html':'text/html','app.js':'text/javascript','style.css':'text/css'}[name]+'; charset=utf-8')
                self.send_header('Content-Length',str(len(data)))
                self.end_headers();self.wfile.write(data)
                return
            return super().do_GET()

        def do_POST(self):
            path = self.path.split('?',1)[0]
            if path == '/api/stop':
                service.cancel.set()
                service.session.arm.hold()
                return self.send_json(200, {'stopped': True})
            methods = {'/api/lab/ball':lambda p:service.detect_ball(p.get('camera','wrist')),
                       '/api/camera/external/calibrate-click':service.calibrate_external_click,
                       '/api/camera/external/click-preview':service.external_click_preview,
                       '/api/alpha/start':lambda p:game.start(),
                       '/api/alpha/move':game.human_move,
                       '/api/alpha/pause':lambda p:game.pause(),
                       '/api/alpha/resume':lambda p:game.resume(),
                       '/api/alpha/advance':lambda p:game.advance(),
                       '/api/alpha/inject-failure':lambda p:game.inject_failure(),
                       '/api/lab/track':service.track_ball,
                       '/api/lab/intrinsic/capture':service.capture_intrinsic,
                       '/api/lab/intrinsic/solve':service.solve_intrinsic,
                       '/api/lab/handeye/capture':service.capture_handeye,
                       '/api/lab/handeye/solve':lambda p:service.solve_handeye(),
                       '/api/lab/handeye/validate':lambda p:service.validate_handeye(),
                       '/api/lab/voice':service.voice_command,
                       '/api/lab/imitate':service.imitate,
                       '/api/lab/imitate/execute':lambda p:service.execute_imitation(),
                       '/api/lab/agent':service.agent_turn}
            if path not in methods and path != '/api/lab/asr':
                return super().do_POST()
            origin = self.headers.get('Origin')
            if origin and origin != f'http://{self.headers.get("Host")}':
                return self.send_json(403,{'error':'不接受跨站请求'})
            try:
                size = int(self.headers.get('Content-Length','0'))
                if size < 0 or size > 3_000_000:
                    raise ValueError('请求大小超限')
                raw = self.rfile.read(size)
                if path == '/api/lab/asr':
                    if self.headers.get('Content-Type') != 'audio/wav':
                        raise ValueError('需要 audio/wav')
                    result = service.transcribe_wav(raw)
                else:
                    if self.headers.get('Content-Type','').split(';')[0] != 'application/json':
                        raise ValueError('需要 application/json')
                    payload = json.loads(raw)
                    if not isinstance(payload,dict):
                        raise ValueError('请求必须是 JSON 对象')
                    result = methods[path](payload)
                return self.send_json(200,result)
            except (ValueError,KeyError,RuntimeError,json.JSONDecodeError) as exc:
                return self.send_json(400,{'error':str(exc)})
            except Exception as exc:
                return self.send_json(500,{'error':str(exc)})
    return Handler


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--hardware',action='store_true')
    parser.add_argument('--port')
    parser.add_argument('--robot-id', help='LeRobot 已标定设备 ID，例如 my_follower')
    parser.add_argument('--wrist-camera',type=int)
    parser.add_argument('--external-camera',type=int)
    parser.add_argument('--mock-cameras',action='store_true')
    parser.add_argument('--web-port',type=int,default=8765)
    args = parser.parse_args()
    if args.hardware and not args.port:
        parser.error('真机需指定 --port')
    service = JarvisService(args.hardware,args.port,args.wrist_camera,args.external_camera,args.mock_cameras,
                            robot_id=args.robot_id)
    from http.server import ThreadingHTTPServer
    server = ThreadingHTTPServer(('127.0.0.1',args.web_port),handler_for_lab(service))
    print(f'JARVIS http://127.0.0.1:{args.web_port}/')
    try:
        server.serve_forever()
    finally:
        server.server_close();service.close()


if __name__=='__main__':
    main()
