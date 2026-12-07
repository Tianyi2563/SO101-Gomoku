import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
import unittest
import tempfile
import copy
from dataclasses import replace
from so101_gomoku.diagnostics.scenarios import run_fault_matrix
from so101_gomoku.diagnostics.system import inspect_system,save_system_report
from so101_gomoku.diagnostics.progress import ProgressTracker
from so101_gomoku.robot.execution.profile import load_execution_profile
from so101_gomoku.robot.execution.simulation import SimulationClock,SimulatedTimedDriver
from so101_gomoku.robot.execution.io import probe_feedback
from so101_gomoku.recording.storage import read_json


class DiagnosticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.diagnosis=inspect_system(ROOT)

    def test_fault_matrix_and_no_fake_hardware_readiness(self):
        report=run_fault_matrix()
        self.assertTrue(report['all_matched']);self.assertEqual(len(report['cases']),11)
        self.assertTrue(self.diagnosis['software_ready'])
        self.assertFalse(self.diagnosis['hardware_configuration_ready'])
        self.assertFalse(self.diagnosis['device_connected'])
        with tempfile.TemporaryDirectory() as d:
            save_system_report(d,self.diagnosis)
            self.assertTrue((Path(d)/'system.md').exists())

    def test_progress_rejects_simulation_hardware_claims_and_changed_context(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'progress.json';tracker=ProgressTracker(p,self.diagnosis['context'])
            tracker.record('software',self.diagnosis)
            self.assertEqual(tracker.status()['next_stage'],'feedback')
            with self.assertRaises(ValueError):
                tracker.record('feedback',{'kind':'feedback_probe','backend':'simulation','samples':[1,2]},operator='test')
            with self.assertRaises(ValueError):tracker.record('hover',{'backend':'hardware'},operator='test')
            changed=copy.deepcopy(self.diagnosis['context']);changed['board']['spacing_m']=.022
            stale=ProgressTracker(p,changed)
            self.assertFalse(stale.status()['context_matches'])
            with self.assertRaises(ValueError):stale.record('software',self.diagnosis)

    def test_profile_template_is_deliberately_not_executable(self):
        with self.assertRaises((ValueError,TypeError)):
            load_execution_profile(ROOT/'configs/robot/execution.hardware.template.json')

    def test_probe_has_zero_target_commands(self):
        profile=load_execution_profile(ROOT/'configs/robot/execution.simulation.json')
        clock=SimulationClock();driver=SimulatedTimedDriver(dict.fromkeys(profile.joint_names,0.),clock)
        report=probe_feedback(driver,profile,samples=3,clock=clock,sleep=clock.sleep)
        self.assertEqual(report['target_command_count'],0);self.assertEqual(driver.commands,[])
        driver.stale_s=1.
        with self.assertRaises(ValueError):probe_feedback(driver,profile,samples=2,clock=clock,sleep=clock.sleep)

    def test_progress_disk_failure_does_not_mark_pass_in_memory(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as d:
            tracker=ProgressTracker(Path(d)/'progress.json',self.diagnosis['context'])
            with patch('so101_gomoku.diagnostics.progress.atomic_json',side_effect=OSError('disk full')):
                with self.assertRaises(OSError):tracker.record('software',self.diagnosis)
            self.assertEqual(tracker.status()['stages'][0]['status'],'PENDING')

    def test_new_upstream_failure_invalidates_downstream_progress(self):
        with tempfile.TemporaryDirectory() as d:
            tracker=ProgressTracker(Path(d)/'progress.json',self.diagnosis['context'])
            tracker.record('software',self.diagnosis)
            failed=copy.deepcopy(self.diagnosis);failed['outcome']='fail';failed['software_ready']=False
            tracker.record('software',failed)
            self.assertEqual(tracker.status()['stages'][0]['status'],'FAILED')
            self.assertEqual(tracker.status()['stages'][1]['status'],'BLOCKED')

    def test_calibration_spacing_mismatch_cannot_pass_progress(self):
        # Operator-reported unit fixtures only; not a real hardware acceptance test.
        from tests.test_calibration_workflow import synthetic_points
        from so101_gomoku.calibration.workflow import fit_dataset
        profile=load_execution_profile(ROOT/'configs/robot/execution.simulation.json')
        hardware=replace(profile,profile_id='UNITTEST-ONLY',mode='hardware',hardware_parameters_verified=True,
                         workspace_min_m=(-1.,-1.,-1.),workspace_max_m=(1.,1.,1.)).to_dict()
        points=synthetic_points();points['measurement_source']='manual_input';points['spacing_verified']=True
        calibration=fit_dataset(points,calibration_id=hardware['calibration_id'])
        for spacing,expected in ((.021,'PASS'),(.022,'FAILED')):
            with tempfile.TemporaryDirectory() as d:
                context=copy.deepcopy(self.diagnosis['context'])
                context['board']['spacing_m']=spacing;context['board']['requires_printed_xy_spacing_measurement']=False
                context['execution_profile']=hardware;context['calibration']=calibration
                from so101_gomoku.diagnostics.progress import canonical
                context=canonical(context)
                diagnosis=copy.deepcopy(self.diagnosis);diagnosis['context']=context
                tracker=ProgressTracker(Path(d)/'progress.json',context);tracker.record('software',diagnosis)
                feedback={'kind':'feedback_probe','backend':'hardware','outcome':'pass','profile':hardware,
                          'target_command_count':0,'samples':[{'latency_s':.001,'feedback':{'positions_deg':dict.fromkeys(profile.joint_names,0.),
                           'captured_at':float(i),'torque_enabled':True}} for i in range(2)]}
                tracker.record('feedback',feedback,operator='UNITTEST')
                tracker.record('calibration',calibration,operator='UNITTEST')
                self.assertEqual(tracker.status()['stages'][2]['status'],expected)
