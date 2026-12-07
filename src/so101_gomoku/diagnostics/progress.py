"""Evidence-based engineering progress, not a hardware safety authorization."""
from pathlib import Path
import json
import time
import math
from so101_gomoku.recording.storage import read_json,atomic_json
from so101_gomoku.calibration.workflow import validate_calibration
from so101_gomoku.recording.session import replay_session


STAGES=('software','feedback','calibration','hover','single_pick','closed_loop','reliability')
LABELS={'software':'软件与故障模拟','feedback':'真机连接和反馈','calibration':'实测棋盘标定',
        'hover':'安全高度空载运动','single_pick':'单次取放与视觉确认','closed_loop':'完整实体回合','reliability':'重复与密集场景验收'}


def canonical(value):return json.loads(json.dumps(value,allow_nan=False))


class ProgressTracker:
    def __init__(self,path,context):
        self.path=Path(path);self.context=canonical(context)
        self.data=read_json(path) if self.path.exists() else {'schema_version':1,'context':self.context,'records':[]}
        if self.data.get('schema_version')!=1:raise ValueError('Unsupported progress schema')

    def status(self):
        entries=[];last={r['stage']:r for r in self.data['records']}
        context_ok=self.context==self.data['context'];previous=None
        for stage in STAGES:
            record=last.get(stage)
            if not context_ok:state='STALE'
            elif previous is not None and previous['status']!='PASS':state='BLOCKED'
            elif record is None:state='PENDING'
            elif record['outcome']!='pass':state='FAILED'
            elif previous is not None and record['sequence']<previous['sequence']:state='STALE'
            else:state='PASS'
            entry={'stage':stage,'label':LABELS[stage],'status':state,'sequence':record['sequence'] if record else -1,
                   'assurance':record.get('assurance') if record else None}
            entries.append(entry);previous=entry
        return {'context_matches':context_ok,'stages':entries,
                'next_stage':next((e['stage'] for e in entries if e['status']!='PASS'),None),
                'note':'Hardware stages are operator-reported evidence, not independent safety certification'}

    def _execution(self,report):
        if (report.get('kind')!='timed_execution' or report.get('backend')!='hardware'
                or report.get('result',{}).get('completed') is not True
                or canonical(report.get('profile'))!=self.context['execution_profile']
                or report.get('calibration_id')!=self.context['calibration']['calibration_id']
                or report.get('outcome')!='pass' or report.get('fault_code')!='OK'
                or len(report.get('trace',[]))<2 or any(t.get('status')!='accepted' for t in report.get('trace',[]))):
            raise ValueError('Need matching successful hardware execution report')

    def _session_counts(self,directory):
        data=replay_session(directory);meta=data['metadata'];cfg=meta.get('configuration',{})
        if (cfg.get('backend')!='hardware' or cfg.get('camera_source')!='hardware'
                or cfg.get('workflow_context')!=self.context or meta['human_color']!=-1):
            raise ValueError('Need declared hardware robot/camera session matching current context')
        if data['checkpoint']['pending_task'] is not None or data['checkpoint']['phase'] not in ('wait_human','finished'):
            raise ValueError('Session has unresolved task/pause')
        events=[r['event']['event'] for r in data['records'] if r['kind']=='event']
        return events.count('human_committed'),events.count('robot_committed')

    def record(self,stage,evidence,*,operator='',note=''):
        if stage not in STAGES:raise ValueError('Unknown progress stage')
        current=self.status()
        if not current['context_matches']:raise ValueError('Configuration changed; start a new progress file for new context')
        index=STAGES.index(stage)
        if index and current['stages'][index-1]['status']!='PASS':raise ValueError('Previous stage has not passed')
        outcome=evidence.get('outcome','pass')
        if stage not in ('software','calibration') and 'outcome' not in evidence:
            raise ValueError('Hardware evidence must explicitly report pass/fail')
        if stage=='calibration':
            board=self.context.get('board') or {}
            profile=self.context.get('execution_profile') or {}
            outcome='pass' if (evidence.get('measurement_source')=='manual_input' and evidence.get('spacing_verified') is True
                    and evidence.get('within_validation_limit') is True and evidence.get('calibration_id')==profile.get('calibration_id')
                    and evidence.get('intersections')==board.get('intersections') and evidence.get('spacing_m')==board.get('spacing_m')
                    and not board.get('requires_printed_xy_spacing_measurement',True)) else 'fail'
        if outcome not in ('pass','fail'):raise ValueError('Explicit pass/fail outcome required')
        if stage=='software':
            required={'dependency_numpy','dependency_scipy','dependency_cv2','dependency_ikpy','board_geometry','robot_model','fault_matrix'}
            checks={c['id']:c for c in evidence.get('checks',[])}
            if (evidence.get('kind')!='system_check' or evidence.get('context')!=self.context
                    or not required.issubset(checks)):
                raise ValueError('Need system_check report for current context')
            if outcome=='pass' and (not evidence.get('software_ready') or any(checks[k]['status']!='PASS' for k in required)):
                raise ValueError('Software checks did not pass')
            assurance='automatic_software_checks'
        else:
            if not operator.strip():raise ValueError('Hardware evidence requires operator attribution')
            profile=self.context.get('execution_profile') or {}
            if profile.get('mode')!='hardware' or profile.get('hardware_parameters_verified') is not True:
                raise ValueError('Simulation/unverified profiles cannot mark hardware stages passed')
            if stage=='calibration':
                calibration=validate_calibration(evidence)
                if canonical(calibration)!=self.context['calibration']:
                    raise ValueError('Calibration evidence differs from current context')
                if outcome=='pass' and (calibration['measurement_source']!='manual_input' or not calibration['spacing_verified']
                        or not calibration['within_validation_limit'] or calibration['calibration_id']!=profile['calibration_id']
                        or calibration['intersections']!=self.context['board']['intersections']
                        or calibration['spacing_m']!=self.context['board']['spacing_m']
                        or self.context['board'].get('requires_printed_xy_spacing_measurement',True)):
                    raise ValueError('Calibration/printed dimensions not measured and validated')
            elif stage=='feedback':
                if (evidence.get('kind')!='feedback_probe' or evidence.get('backend')!='hardware'
                        or canonical(evidence.get('profile'))!=profile or evidence.get('target_command_count')!=0
                        or (outcome=='pass' and len(evidence.get('samples',[]))<2)):
                    raise ValueError('Need actual hardware feedback probe report, not simulation')
                if outcome=='pass':
                    last=float('-inf')
                    for sample in evidence['samples']:
                        if not isinstance(sample,dict) or not isinstance(sample.get('feedback'),dict):
                            raise ValueError('Feedback evidence samples malformed')
                        feedback=sample['feedback'];positions=feedback.get('positions_deg',{})
                        stamp=feedback.get('captured_at');latency=sample.get('latency_s')
                        if (not isinstance(stamp,(int,float)) or not math.isfinite(stamp) or stamp<=last
                                or not isinstance(latency,(int,float)) or not 0<=latency<=profile['feedback_timeout_s']
                                or feedback.get('torque_enabled') is False):
                            raise ValueError('Feedback evidence timing/torque invalid')
                        for name,bounds in zip(profile['joint_names'],profile['limits_deg']):
                            value=positions.get(name)
                            if not isinstance(value,(int,float)) or not math.isfinite(value) or not bounds[0]<=value<=bounds[1]:
                                raise ValueError('Feedback evidence joints incomplete/outside bounds')
                        last=stamp
            else:
                if evidence.get('backend')!='hardware' or canonical(evidence.get('context'))!=self.context:
                    raise ValueError('Hardware evidence/context mismatch')
                if outcome=='pass':
                    if stage=='hover':self._execution(evidence)
                    elif stage=='single_pick':
                        self._execution(evidence['execution_report'])
                        actions=evidence['execution_report'].get('actions',[])
                        grasp_indices=[i for i,a in enumerate(actions) if a['action']=='grasp' and a['status']=='confirmed']
                        release_indices=[i for i,a in enumerate(actions) if a['action']=='open' and a['status']=='confirmed']
                        if (not any(o>g for g in grasp_indices for o in release_indices)
                                or evidence.get('post_placement_verified') is not True):
                            raise ValueError('Need verified grasp, release and post-placement observation')
                    elif stage in ('closed_loop','reliability'):
                        human,robot=self._session_counts(evidence['session_directory'])
                        if human<1 or robot<2:raise ValueError('Need robot black -> human white -> robot black')
                        if stage=='reliability':
                            trials=evidence['trials']
                            if (len(trials)<20 or any(type(t['success']) is not bool for t in trials)
                                    or any(not isinstance(t.get('trial_id'),str) or not t['trial_id'] for t in trials)
                                    or len({t['trial_id'] for t in trials})!=len(trials)
                                    or sum(t['success'] for t in trials)/len(trials)<.9
                                    or human<5 or robot<6 or evidence.get('dense_scene_passed') is not True):
                                raise ValueError('Need >=20 trials / >=90%, >=5 alternating rounds and dense scene')
            assurance='operator_reported_hardware_not_independently_verified'
        entry={'sequence':len(self.data['records']),'stage':stage,'outcome':outcome,'operator':operator,
               'note':note,'recorded_at':time.time(),'assurance':assurance,'evidence':canonical(evidence)}
        updated=canonical(self.data);updated['records'].append(entry)
        atomic_json(self.path,updated);self.data=updated
        return self.status()
