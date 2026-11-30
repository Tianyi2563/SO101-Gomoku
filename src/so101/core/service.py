"""JARVIS vision, voice and bounded multimodal agent on one SO-101 session."""
from __future__ import annotations

import base64
import json
import os
import threading
import time

import cv2
import numpy as np

from src.so101.motion.service import MotionService, ROOT, finite
from so101.voice import FasterWhisperAsr, parse_command  # noqa: E402
from so101.vision import BallDetector, annotate, VisualServo  # noqa: E402

CAL_DATA = ROOT / 'data/calibration'
SESSION_DATA = ROOT / 'data/sessions'


from src.so101.vision.camera import CameraHub
from src.so101.vision.external_click import fit_external_click, click_to_base
from src.so101.voice.asr import transcribe_wav
from src.so101.agent.provider import chat
from src.so101.agent.tools import schemas as agent_schemas


class JarvisService(MotionService):
    def __init__(self, hardware=False, port=None, wrist=None, external=None, mock_cameras=False,
                 presets_path=None, robot_id=None):
        super().__init__(hardware, port, presets_path=presets_path or ROOT / 'data/presets/poses.json',
                         robot_id=robot_id)
        try:
            self.camera = CameraHub(wrist, external, mock_cameras)
        except Exception:
            super().close()
            raise
        self.detector = BallDetector(self.session.cfg.vision)
        self.asr = FasterWhisperAsr(model_size=os.environ.get('JARVIS_ASR_MODEL', 'small'))
        self.records = {'wrist': [], 'external': []}
        self.handeye = []
        self.handeye_validation = []
        self.agent_history = []
        self.task_lock = threading.Lock()
        self.task_owner = None
        self.cancel = threading.Event()
        self.tracking = False
        self.last_task = None
        self.events = []
        CAL_DATA.mkdir(parents=True, exist_ok=True)
        SESSION_DATA.mkdir(parents=True, exist_ok=True)
        for filename, dest in [('handeye_samples_wrist.json', self.handeye),
                               ('handeye_validation_wrist.json', self.handeye_validation)]:
            path = CAL_DATA / filename
            if path.exists():
                dest.extend(json.loads(path.read_text(encoding='utf-8')))

    def close(self):
        self.camera.close()
        super().close()

    def _idle(self):
        if self.task_lock.locked() and self.task_owner != threading.get_ident():
            raise ValueError('视觉或 Agent 任务运行中')
        super()._idle()

    def lab_state(self):
        return {'cameras': {name: {'configured': self.camera.mock or name in self.camera.caps,
                                    'mock': self.camera.mock, 'id': index}
                            for name, index in self.camera.ids.items()},
                'intrinsic_samples': {k: len(v) for k, v in self.records.items()},
                'handeye_samples': len(self.handeye), 'handeye_validation_samples': len(self.handeye_validation),
                'tracking': self.tracking,
                'last_task': self.last_task,
                'model_configured': bool(os.environ.get('JARVIS_MODEL_KEY')),
                'external_click_ready': self.external_click_ready(),
                'recent_actions': self.events[-12:]}

    def external_click_ready(self):
        file = CAL_DATA / 'external_click_plane.json'
        intrinsic_file = CAL_DATA / 'intrinsic_external.json'
        if (not self.hardware or self.camera.mock or 'external' not in self.camera.caps
                or not file.is_file() or not intrinsic_file.is_file()):
            return False
        try:
            cal = json.loads(file.read_text(encoding='utf-8'))
            intrinsic = json.loads(intrinsic_file.read_text(encoding='utf-8'))
            return (cal.get('validated') is True and cal.get('source') == 'measured_external_camera'
                    and not intrinsic.get('mock') and cal.get('image_size') == intrinsic.get('image_size'))
        except (OSError, ValueError):
            return False

    def calibrate_external_click(self, payload):
        if not self.hardware or self.camera.mock:
            raise ValueError('外部相机点击标定必须使用真实相机和真机')
        frame = self.camera.frame('external')
        return fit_external_click(payload, CAL_DATA / 'intrinsic_external.json',
                                  CAL_DATA / 'external_click_plane.json',
                                  [frame.shape[1], frame.shape[0]])

    def external_click_preview(self, payload):
        if not self.external_click_ready():
            raise ValueError('外部相机平面映射尚未通过真实独立验证')
        frame = self.camera.frame('external')
        size = [frame.shape[1], frame.shape[0]]
        cal = json.loads((CAL_DATA / 'external_click_plane.json').read_text(encoding='utf-8'))
        intrinsic = json.loads((CAL_DATA / 'intrinsic_external.json').read_text(encoding='utf-8'))
        xyz = click_to_base(payload.get('pixel'), cal, intrinsic, size)
        return self.preview({'target_mm': xyz}) | {'pixel': payload['pixel'], 'source': 'external_camera'}

    def record(self, kind, detail):
        self.events.append({'ts': time.strftime('%H:%M:%S'), 'kind': kind, 'detail': detail})
        if len(self.events) > 100:
            del self.events[:-100]

    def move_joints(self, payload):
        result = super().move_joints(payload)
        self.record('joint_move', payload.get('degrees'))
        return result

    def move_ik(self, payload):
        result = super().move_ik(payload)
        self.record('ik_move', payload.get('target_mm'))
        return result

    def nudge(self, payload):
        result = super().nudge(payload)
        self.record('nudge', {'axis': payload.get('axis'), 'cm': payload.get('cm')})
        return result

    def play_preset(self, payload):
        result = super().play_preset(payload)
        self.record('preset', payload.get('name'))
        return result

    def detect_ball(self, name='wrist'):
        frame = self.camera.frame(name)
        d = self.detector.detect(frame)
        return {'found': bool(d.found), 'center': list(d.center) if d.center else None,
                'radius_px': round(d.radius, 2), 'camera': name,
                'mock': self.camera.mock, 'size': [frame.shape[1], frame.shape[0]]}

    def capture_intrinsic(self, payload):
        name = payload.get('camera', 'wrist')
        if name not in self.records:
            raise ValueError('未知相机')
        cols, rows = int(payload.get('cols', 9)), int(payload.get('rows', 6))
        square_mm = finite(payload.get('square_mm', 20), 'square_mm')
        if not 3 <= cols <= 20 or not 3 <= rows <= 20 or not 1 <= square_mm <= 100:
            raise ValueError('标定板参数超范围')
        frame = self.camera.frame(name)
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        found, corners = cv2.findChessboardCorners(gray, (cols, rows))
        if not found:
            raise ValueError('未找到完整棋盘格内角点；请调整画面后重拍')
        corners = cv2.cornerSubPix(gray, corners, (11, 11), (-1, -1),
                                   (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_MAX_ITER, 30, .001))
        obj = np.zeros((cols * rows, 3), np.float32)
        obj[:, :2] = np.mgrid[0:cols, 0:rows].T.reshape(-1, 2) * square_mm
        sample = {'object': obj, 'image': corners, 'size': gray.shape[::-1],
                  'square_mm': square_mm, 'pattern': [cols, rows]}
        if self.records[name] and (self.records[name][0]['pattern'] != sample['pattern'] or
                                   self.records[name][0]['size'] != sample['size']):
            raise ValueError('标定板规格或图像尺寸与已有样本不一致')
        self.records[name].append(sample)
        preview = frame.copy()
        cv2.drawChessboardCorners(preview, (cols, rows), corners, True)
        filename = f'intrinsic_{name}_sample_{len(self.records[name]):02d}.jpg'
        cv2.imwrite(str(CAL_DATA / filename), preview)
        return {'samples': len(self.records[name]), 'corners': cols * rows,
                'size': sample['size'], 'preview_url': '/api/calibration/' + filename}

    def solve_intrinsic(self, payload):
        name = payload.get('camera', 'wrist')
        if name not in self.records:
            raise ValueError('未知相机')
        samples = self.records[name]
        if len(samples) < 8:
            raise ValueError('至少采集 8 张不同角度/位置的标定板照片')
        rms, matrix, dist, rvecs, tvecs = cv2.calibrateCamera(
            [s['object'] for s in samples], [s['image'] for s in samples], samples[0]['size'], None, None)
        per_view = []
        for sample, rv, tv in zip(samples, rvecs, tvecs):
            projected, _ = cv2.projectPoints(sample['object'], rv, tv, matrix, dist)
            per_view.append(float(np.sqrt(np.mean(np.sum((projected.reshape(-1,2)-sample['image'].reshape(-1,2))**2, axis=1)))))
        result = {'camera': name, 'rms_px': float(rms), 'matrix': matrix.tolist(),
                  'distortion': dist.reshape(-1).tolist(), 'image_size': samples[0]['size'],
                  'samples': len(samples), 'per_view_rms_px': per_view, 'mock': self.camera.mock}
        (CAL_DATA / f'intrinsic_{name}.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
        return result

    def capture_handeye(self, payload):
        if payload.get('camera', 'wrist') != 'wrist':
            raise ValueError('当前只支持腕部相机手眼标定')
        if self.camera.mock:
            raise ValueError('手眼标定必须使用真实相机和真实机械臂')
        if not self.hardware:
            raise ValueError('手眼标定必须使用真机反馈')
        if self.session.arm.is_moving():
            raise ValueError('机械臂运动中，等待停止再采样')
        name = 'wrist'
        intrinsic_file = CAL_DATA / 'intrinsic_wrist.json'
        if not intrinsic_file.exists():
            raise ValueError('请先完成腕部相机内参标定')
        cal = json.loads(intrinsic_file.read_text(encoding='utf-8'))
        cols, rows = int(payload.get('cols', 9)), int(payload.get('rows', 6))
        square_mm = finite(payload.get('square_mm', 20), 'square_mm')
        frame = self.camera.frame(name)
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        if list(gray.shape[::-1]) != cal['image_size']:
            raise ValueError('采样分辨率与内参标定不一致')
        found, corners = cv2.findChessboardCorners(gray, (cols, rows))
        if not found:
            raise ValueError('未找到完整标定板角点')
        corners = cv2.cornerSubPix(gray, corners, (11, 11), (-1, -1),
                                   (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_MAX_ITER, 30, .001))
        obj = np.zeros((cols * rows, 3), np.float32)
        obj[:, :2] = np.mgrid[0:cols, 0:rows].T.reshape(-1, 2) * square_mm / 1000
        ok, rv, tv = cv2.solvePnP(obj, corners, np.asarray(cal['matrix']), np.asarray(cal['distortion']))
        if not ok:
            raise ValueError('PnP 求解失败')
        rot, _ = cv2.Rodrigues(rv)
        tool = self.session.model.fk(self.session.arm.state().q)
        sample = {'gripper_to_base': tool.tolist(), 'target_to_camera':
                  np.block([[rot, tv], [np.zeros((1, 3)), np.ones((1, 1))]]).tolist()}
        target_list = self.handeye_validation if payload.get('validation') else self.handeye
        target_list.append(sample)
        file = 'handeye_validation_wrist.json' if payload.get('validation') else 'handeye_samples_wrist.json'
        (CAL_DATA / file).write_text(json.dumps(target_list, indent=2), encoding='utf-8')
        return {'samples': len(target_list), 'validation': bool(payload.get('validation'))}

    def solve_handeye(self):
        if len(self.handeye) < 8:
            raise ValueError('至少采集 8 个分散且有旋转变化的真实姿态')
        g = [np.asarray(s['gripper_to_base']) for s in self.handeye]
        t = [np.asarray(s['target_to_camera']) for s in self.handeye]
        r, v = cv2.calibrateHandEye([x[:3,:3] for x in g], [x[:3,3] for x in g],
                                    [x[:3,:3] for x in t], [x[:3,3] for x in t])
        result = {'camera_to_gripper': np.block([[r, v.reshape(3,1)],
                                                 [np.zeros((1,3)), np.ones((1,1))]]).tolist(),
                  'samples': len(g), 'method': 'OpenCV Tsai', 'validated': False}
        (CAL_DATA / 'handeye_wrist.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
        return result

    def validate_handeye(self):
        if not self.handeye_validation:
            raise ValueError('请采集至少一个独立验证姿态')
        path = CAL_DATA / 'handeye_wrist.json'
        if not path.exists():
            raise ValueError('请先求解手眼标定')
        result = json.loads(path.read_text(encoding='utf-8'))
        c2g = np.asarray(result['camera_to_gripper'])
        def base_target(sample):
            return np.asarray(sample['gripper_to_base']) @ c2g @ np.asarray(sample['target_to_camera'])
        reference = base_target(self.handeye[0])
        errors = []
        for sample in self.handeye_validation:
            t = base_target(sample)
            translation = float(np.linalg.norm(t[:3,3]-reference[:3,3])*1000)
            relative = reference[:3,:3].T @ t[:3,:3]
            rotation = float(np.degrees(np.arccos(np.clip((np.trace(relative)-1)/2,-1,1))))
            errors.append({'translation_mm': translation, 'rotation_deg': rotation})
        result['validation'] = errors
        result['validation_performed'] = True
        path.write_text(json.dumps(result, indent=2), encoding='utf-8')
        return {'validation': errors, 'note': '独立姿态残差；请结合实物精度需求判断是否可用'}

    def transcribe_wav(self, raw):
        return transcribe_wav(self.asr, raw)

    def voice_command(self, payload):
        text = str(payload.get('text', '')).strip()
        if not text:
            raise ValueError('文本为空')
        cmd = parse_command(text, self.presets, default_distance_mm=self.session.cfg.ik.step_mm)
        result = {'text': text, 'intent': cmd.intent, 'description': cmd.describe(),
                  'source': cmd.source, 'executed': False}
        if not payload.get('execute'):
            return result
        with self.lock:
            if cmd.intent == 'stop':
                self.cancel.set()
                self.session.arm.hold()
            else:
                self._idle()
                if cmd.intent == 'pose' and cmd.target:
                    self.play_preset({'name': cmd.target, 'duration_s': 2})
                elif cmd.intent == 'action' and cmd.target in self.presets.actions:
                    previous = self.session.arm.state().q
                    for pose_name, _ in self.presets.actions[cmd.target].steps:
                        goal = self.session.jmap.action_to_urdf(self.presets.poses[pose_name].action)
                        self.path_guard.check(self.session.model, previous, goal, hardware=self.hardware)
                        previous = goal
                    self.presets.play_action(self.session.arm, cmd.target, wait=False)
                elif cmd.intent == 'home':
                    self.play_preset({'name': next(iter(self.presets.poses)), 'duration_s': 2})
                elif cmd.intent == 'gripper' and cmd.gripper_value is not None:
                    self.session.arm.set_gripper(cmd.gripper_value)
                elif cmd.intent == 'move' and cmd.direction and cmd.distance_mm:
                    if cmd.distance_mm > 50:
                        raise ValueError('语音单次移动上限 5 cm')
                    axis = 'xyz'[int(np.argmax(np.abs(cmd.direction)))]
                    sign = float(np.sign(cmd.direction['xyz'.index(axis)]))
                    self.nudge({'axis': axis, 'cm': sign * cmd.distance_mm / 10,
                                'duration_s': 2})
                else:
                    raise ValueError('无法安全执行该意图')
            result['executed'] = True
            self.record('voice', {'intent': cmd.intent, 'text': text})
        return result

    def track_ball(self, payload):
        if self.hardware:
            raise ValueError('真机黑球追踪尚未接入逐步路径与动态障碍检查')
        steps = payload.get('steps', 3)
        if isinstance(steps, bool) or not isinstance(steps, int) or not 1 <= steps <= 3:
            raise ValueError('追踪步数必须是 1–3 的整数')
        if not self.task_lock.acquire(blocking=False):
            raise ValueError('已有视觉任务运行中')
        self.task_owner = threading.get_ident()
        try:
            if self.session.arm.is_moving():
                raise ValueError('机械臂正在运动')
            self.cancel.clear()
            self.tracking = True
            self.last_task = {'kind': 'track_ball', 'status': 'running'}
            class Adapter:
                def __init__(self, camera, cancel): self.camera, self.cancel = camera, cancel
                def read(self):
                    if self.cancel.is_set():
                        raise RuntimeError('追踪已停止')
                    return self.camera.frame('wrist')
            servo = VisualServo(self.session.arm, self.session.model, self.session.cfg.vision)
            converged = servo.run(Adapter(self.camera, self.cancel), max_iterations=steps, show_window=False)
            result = {'converged': bool(converged), 'steps': [vars(s) for s in servo.history],
                      'mock': self.camera.mock or not self.hardware}
            self.last_task = {'kind': 'track_ball', 'status': 'done', 'result': result}
            self.record('track_ball', {'converged': bool(converged), 'steps': len(servo.history)})
            return result
        finally:
            if self.cancel.is_set():
                self.session.arm.hold()
            self.tracking = False
            self.task_owner = None
            self.task_lock.release()

    def model_chat(self, messages, tools=None):
        return chat(messages, tools)

    def imitate(self, payload):
        image = self.camera.jpg(payload.get('camera', 'external'))
        prompt = ('识别照片中真实人物的手臂姿态。只输出 JSON：'
                  '{"description":"中文描述","arm_visible":true或false,"joints":{'
                  '"shoulder_pan":数值,"shoulder_lift":数值,"elbow_flex":数值,'
                  '"wrist_flex":数值,"wrist_roll":数值,"gripper":数值}}。'
                  '关节数值是 LeRobot 校准归一化值，不是角度；前五轴范围 -95 到 95，夹爪 0 到 100。'
                  '看不到真实人物手臂时 arm_visible=false；不要把机器人本身当成人。')
        content = [{'type': 'text', 'text': prompt}, {'type': 'image_url',
                   'image_url': {'url': 'data:image/jpeg;base64,' + base64.b64encode(image).decode()}}]
        response = self.model_chat([{'role': 'user', 'content': content}])
        raw = response.get('content')
        if not isinstance(raw, str):
            raise ValueError('视觉模型未返回文本 JSON')
        data = json.loads(raw[raw.find('{'):raw.rfind('}')+1])
        description, visible, joints = data.get('description'), data.get('arm_visible'), data.get('joints')
        if not isinstance(description,str) or not isinstance(visible,bool):
            raise ValueError('视觉模型未返回有效姿态描述')
        if not visible:
            self.imitation = {'description': description, 'arm_visible': False, 'action': None,
                              'captured_at': time.time(), 'camera': payload.get('camera', 'external')}
            return self.imitation
        if not isinstance(joints,dict):
            raise ValueError('视觉模型未返回有效关节姿态')
        if set(joints) != {'shoulder_pan','shoulder_lift','elbow_flex','wrist_flex','wrist_roll','gripper'}:
            raise ValueError('视觉模型关节字段不完整')
        joints = {name: finite(value,name) for name,value in joints.items()}
        for name,value in joints.items():
            low, high = (0,100) if name=='gripper' else (-95,95)
            if not low <= value <= high:
                raise ValueError(f'{name} 超出姿态范围')
        self.imitation = {'description': description, 'arm_visible': visible, 'action': joints,
                          'captured_at': time.time(), 'camera': payload.get('camera', 'external')}
        return self.imitation

    def execute_imitation(self):
        plan = getattr(self, 'imitation', None)
        if not plan or not plan['arm_visible'] or time.time() - plan['captured_at'] > 60:
            raise ValueError('没有 60 秒内有效的人体姿态预览')
        with self.lock:
            self._idle()
            if self.hardware:
                current = self.session.arm.state().action
                large = [name for name, target in plan['action'].items()
                         if abs(target - current[name]) > (15 if name == 'gripper' else 20)]
                if large:
                    raise ValueError('模仿目标相对当前真机姿态变化过大：' + ', '.join(large))
            goal = self.session.jmap.action_to_urdf(plan['action'])
            self.path_guard.check(self.session.model, self.session.arm.state().q, goal,
                                  hardware=self.hardware)
            self.session.arm.move_to(plan['action'], duration=3)
        self.record('imitation', plan['description'])
        return {'accepted': True, 'description': plan['description']}

    def agent_turn(self, payload):
        if not self.task_lock.acquire(blocking=False):
            raise ValueError('已有任务运行中')
        self.task_owner = threading.get_ident()
        self.cancel.clear()
        try:
            utterance = str(payload.get('text', '')).strip()
            if not utterance:
                raise ValueError('Agent 输入为空')
            picture = self.camera.jpg('wrist')
            captured_at = time.time()
            img = 'data:image/jpeg;base64,' + base64.b64encode(picture).decode()
            schemas = agent_schemas()
            messages = [{'role':'system','content':'你是SO-101语音视觉助手。只依据新画面和真实工具结果回答。运动前必须查状态并观察画面。用户未要求运动时不要运动。每轮最多一次小幅运动。不要从二维照片推断精确可抓取坐标。工具失败时说明失败。'},
                        {'role':'user','content':[{'type':'text','text':utterance}, {'type':'image_url','image_url':{'url':img}}]}]
            trace = []
            state_seen = scene_seen = moved = False
            for _ in range(5):
                response = self.model_chat(messages, schemas)
                calls = response.get('tool_calls') or []
                if not calls:
                    answer = response.get('content') or ''
                    break
                messages.append(response)
                for call in calls:
                    fn = (call.get('function') or {}).get('name')
                    try:
                        args = json.loads((call.get('function') or {}).get('arguments') or '{}')
                        if not isinstance(args, dict):
                            raise ValueError('工具参数必须是对象')
                    except (ValueError, TypeError):
                        args = None
                    if args is None:
                        result = {'error': '工具参数不是有效 JSON 对象'}
                    elif fn == 'get_robot_state' and not args:
                        result = self.state(); state_seen = True
                    elif fn == 'observe_scene' and not args:
                        result = {'camera': 'wrist', 'captured_at': captured_at,
                                  'note': '本轮新拍摄腕部画面已随用户消息提供'}; scene_seen = True
                    elif fn == 'list_presets' and not args:
                        result = self.list_presets()
                    elif fn == 'stop_motion' and not args:
                        self.cancel.set()
                        self.session.arm.hold(); result = {'stopped': True}
                    elif fn in ('move_to_pose','move_tip'):
                        if self.cancel.is_set() or not payload.get('allow_motion') or moved or not state_seen or not scene_seen:
                            result = {'error': '运动未授权，或缺少状态/新画面，或已达到本轮运动次数'}
                        else:
                            try:
                                if fn == 'move_to_pose' and set(args)=={'name'}:
                                    result = self.play_preset({'name':args['name'],'duration_s':2})
                                elif fn == 'move_tip' and set(args)=={'axis','cm'} and abs(finite(args['cm'],'cm'))<=2:
                                    result = self.nudge({'axis':args['axis'],'cm':args['cm'],'duration_s':2})
                                else: raise ValueError('工具参数非法')
                                settled = self.session.arm.wait_until_settled(timeout=8)
                                result = {**result, 'settled': settled, 'feedback': self.state()}
                                if not settled:
                                    self.session.arm.hold()
                                    result['error'] = '运动未在限定时间内确认到位'
                                moved = True
                            except ValueError as exc: result = {'error':str(exc)}
                    else:
                        result = {'error':'未知工具或参数'}
                    trace.append({'tool':fn,'args':args,'result':result})
                    messages.append({'role':'tool','tool_call_id':call['id'], 'content':json.dumps(result,ensure_ascii=False)})
            else:
                answer = '已达到工具调用轮数上限。'
            entry = {'input':utterance,'answer':answer,'trace':trace,
                     'observed_frame': {'camera':'wrist','captured_at':captured_at,'mock':self.camera.mock},
                     'final_robot_state': self.state(), 'mock':not self.hardware or self.camera.mock}
            self.agent_history.append(entry)
            self.record('agent', {'input': utterance, 'tools': [x['tool'] for x in trace]})
            with (SESSION_DATA/'agent_trace.jsonl').open('a',encoding='utf-8') as trace_file:
                trace_file.write(json.dumps(entry,ensure_ascii=False)+'\n')
            return entry
        finally:
            self.task_owner = None
            self.task_lock.release()


