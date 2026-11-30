import importlib.util
import json
import tempfile
import threading
import unittest
import io
import wave
import cv2
import numpy as np
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('jarvis_web', ROOT/'scripts/demos/jarvis_web.py')
jarvis = importlib.util.module_from_spec(spec)
spec.loader.exec_module(jarvis)


class JarvisTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_cal = jarvis.JarvisService.capture_intrinsic.__globals__['CAL_DATA']
        self.old_sessions = jarvis.JarvisService.agent_turn.__globals__['SESSION_DATA']
        jarvis.JarvisService.capture_intrinsic.__globals__['CAL_DATA'] = Path(self.tmp.name)
        jarvis.JarvisService.agent_turn.__globals__['SESSION_DATA'] = Path(self.tmp.name)
        self.svc = jarvis.JarvisService(mock_cameras=True, presets_path=Path(self.tmp.name)/'presets.json')

    def tearDown(self):
        self.svc.close()
        jarvis.JarvisService.capture_intrinsic.__globals__['CAL_DATA'] = self.old_cal
        jarvis.JarvisService.agent_turn.__globals__['SESSION_DATA'] = self.old_sessions
        self.tmp.cleanup()

    def test_camera_voice_and_calibration_guard(self):
        self.assertTrue(self.svc.detect_ball()['found'])
        result = self.svc.voice_command({'text':'挥手','execute':False})
        self.assertEqual(result['intent'],'action')
        self.assertFalse(result['executed'])
        with self.assertRaises(ValueError):
            self.svc.capture_handeye({})
        with self.assertRaises(ValueError):
            self.svc.track_ball({'steps': 0})
        with self.assertRaises(ValueError):
            self.svc.track_ball({'steps': 99})

    def test_wav_decode_and_handeye_validation_math(self):
        class FakeAsr:
            def transcribe(self, audio, rate):
                self.samples, self.rate = len(audio), rate
                return '挥手'
            def describe(self): return 'fake-asr'
        asr = FakeAsr()
        self.svc.asr = asr
        data = io.BytesIO()
        with wave.open(data, 'wb') as wav:
            wav.setnchannels(1); wav.setsampwidth(2); wav.setframerate(16000)
            wav.writeframes(b'\0\0' * 1600)
        self.assertEqual(self.svc.transcribe_wav(data.getvalue())['text'], '挥手')
        self.assertEqual(asr.samples, 1600)
        identity = [[1,0,0,0],[0,1,0,0],[0,0,1,0],[0,0,0,1]]
        shifted = [[1,0,0,.003],[0,1,0,0],[0,0,1,0],[0,0,0,1]]
        self.svc.handeye = [{'gripper_to_base': identity, 'target_to_camera': identity}]
        self.svc.handeye_validation = [{'gripper_to_base': shifted, 'target_to_camera': identity}]
        (Path(self.tmp.name)/'handeye_wrist.json').write_text(json.dumps({'camera_to_gripper': identity}), encoding='utf-8')
        result = self.svc.validate_handeye()
        self.assertAlmostEqual(result['validation'][0]['translation_mm'], 3)

    def test_intrinsic_capture_and_report_from_synthetic_board(self):
        board = np.full((480, 640), 220, np.uint8)
        for row in range(7):
            for col in range(10):
                color = 0 if (row + col) % 2 else 255
                cv2.rectangle(board, (140+col*30, 120+row*30),
                              (140+(col+1)*30, 120+(row+1)*30), color, -1)
        source = np.float32([[140,120],[440,120],[440,330],[140,330]])
        frames = []
        for i in range(8):
            shift = i * 2
            dest = np.float32([[140+shift,120+i],[440-shift,118+i*2],
                               [438-i,330-shift],[140+i,330+i]])
            warp = cv2.warpPerspective(board, cv2.getPerspectiveTransform(source,dest),
                                       (640,480), borderValue=220)
            frames.append(cv2.cvtColor(warp,cv2.COLOR_GRAY2BGR))
        self.svc.camera.frame = lambda name: frames.pop(0)
        for i in range(8):
            result = self.svc.capture_intrinsic({'camera':'wrist','cols':9,'rows':6,'square_mm':20})
            self.assertEqual(result['samples'], i+1)
            self.assertTrue((Path(self.tmp.name)/f'intrinsic_wrist_sample_{i+1:02d}.jpg').exists())
        report = self.svc.solve_intrinsic({'camera':'wrist'})
        self.assertEqual(len(report['per_view_rms_px']),8)
        self.assertTrue(np.isfinite(report['rms_px']))

    def test_imitation_preview_and_agent_trace(self):
        def fake_chat(messages, tools=None):
            if tools:
                if any(m.get('role') == 'tool' for m in messages):
                    return {'content':'已读取机械臂状态。'}
                return {'content':None,'tool_calls':[{'id':'one','function':{'name':'get_robot_state','arguments':'{}'}}]}
            return {'content':json.dumps({'description':'举手','arm_visible':True,'joints':{
                'shoulder_pan':0,'shoulder_lift':5,'elbow_flex':-10,'wrist_flex':0,'wrist_roll':0,'gripper':30}})}
        self.svc.model_chat = fake_chat
        pose = self.svc.imitate({'camera':'external'})
        self.assertEqual(pose['action']['shoulder_lift'],5)
        self.assertTrue(self.svc.execute_imitation()['accepted'])
        self.assertTrue(self.svc.session.arm.wait_until_settled(timeout=5))
        turn = self.svc.agent_turn({'text':'查询状态','allow_motion':False})
        self.assertEqual(turn['trace'][0]['tool'],'get_robot_state')
        self.assertIn('已读取',turn['answer'])

    def test_agent_rejects_motion_without_authorization(self):
        def fake_chat(messages, tools=None):
            if any(m.get('role') == 'tool' for m in messages):
                return {'content':'动作未执行。'}
            return {'content':None,'tool_calls':[
                {'id':'s','function':{'name':'get_robot_state','arguments':'{}'}},
                {'id':'v','function':{'name':'observe_scene','arguments':'{}'}},
                {'id':'m','function':{'name':'move_tip','arguments':'{"axis":"x","cm":1}'}}]}
        self.svc.model_chat = fake_chat
        before = self.svc.state()['tip_mm']
        result = self.svc.agent_turn({'text':'向前移动一厘米','allow_motion':False})
        self.assertIn('error', result['trace'][-1]['result'])
        self.assertEqual(self.svc.state()['tip_mm'], before)
        self.assertEqual(result['observed_frame']['camera'],'wrist')

    def test_agent_authorized_motion_returns_feedback(self):
        def fake_chat(messages, tools=None):
            if any(m.get('role') == 'tool' for m in messages):
                return {'content':'已根据工具结果回答。'}
            return {'content':None,'tool_calls':[
                {'id':'s','function':{'name':'get_robot_state','arguments':'{}'}},
                {'id':'v','function':{'name':'observe_scene','arguments':'{}'}},
                {'id':'m','function':{'name':'move_to_pose','arguments':'{"name":"stand"}'}}]}
        self.svc.model_chat = fake_chat
        result = self.svc.agent_turn({'text':'先观察，然后回到立正姿态','allow_motion':True})
        motion = result['trace'][-1]['result']
        self.assertTrue(motion['settled'])
        self.assertIn('feedback', motion)

    def test_agent_stop_latches_remaining_turn(self):
        def fake_chat(messages, tools=None):
            if any(m.get('role') == 'tool' for m in messages):
                return {'content':'已停止。'}
            return {'content':None,'tool_calls':[
                {'id':'s','function':{'name':'get_robot_state','arguments':'{}'}},
                {'id':'v','function':{'name':'observe_scene','arguments':'{}'}},
                {'id':'x','function':{'name':'stop_motion','arguments':'{}'}},
                {'id':'m','function':{'name':'move_to_pose','arguments':'{"name":"stand"}'}}]}
        self.svc.model_chat = fake_chat
        result = self.svc.agent_turn({'text':'停止','allow_motion':True})
        self.assertIn('error', result['trace'][-1]['result'])

    def test_imitation_hardware_delta_guard(self):
        self.svc.imitation = {'description':'测试','arm_visible':True,'captured_at':__import__('time').time(),
                              'action':{name:95 for name in ['shoulder_pan','shoulder_lift','elbow_flex',
                                'wrist_flex','wrist_roll']} | {'gripper':100}}
        self.svc.hardware = True
        with self.assertRaises(ValueError):
            self.svc.execute_imitation()

    def test_imitation_no_person_and_invalid_agent_tool_args(self):
        self.svc.model_chat = lambda messages, tools=None: {'content':
            '{"description":"只有桌面","arm_visible":false}'}
        result = self.svc.imitate({'camera':'external'})
        self.assertFalse(result['arm_visible'])
        with self.assertRaises(ValueError):
            self.svc.execute_imitation()
        def fake_chat(messages, tools=None):
            if any(m.get('role') == 'tool' for m in messages):
                return {'content':'工具参数无效，未运动。'}
            return {'content':None,'tool_calls':[
                {'id':'bad','function':{'name':'move_tip','arguments':'[1,2]'}}]}
        self.svc.model_chat = fake_chat
        result = self.svc.agent_turn({'text':'查看环境','allow_motion':True})
        self.assertIn('error', result['trace'][0]['result'])

    def test_http_routes(self):
        http = ThreadingHTTPServer(('127.0.0.1',0),jarvis.handler_for_lab(self.svc))
        threading.Thread(target=http.serve_forever,daemon=True).start()
        base = f'http://127.0.0.1:{http.server_port}'
        try:
            for path in ('/','/web/app.js','/web/style.css','/motion','/lab','/lab/app.js','/lab/style.css','/api/lab/state','/api/camera/wrist'):
                with urlopen(base+path) as r:
                    self.assertEqual(r.status,200)
            req = Request(base+'/api/lab/ball',data=b'{}',headers={'Content-Type':'application/json'},method='POST')
            with urlopen(req) as r:
                self.assertTrue(json.load(r)['found'])
        finally:
            http.shutdown();http.server_close()


if __name__=='__main__':
    unittest.main()
