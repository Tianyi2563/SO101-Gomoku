"""Local readiness checks only; never connects camera or robot."""
import argparse
from pathlib import Path
import sys
import subprocess
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'src'))
from so101_gomoku.diagnostics.system import inspect_system,save_system_report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--profile',type=Path);p.add_argument('--calibration',type=Path)
    p.add_argument('--output-dir',type=Path,default=ROOT/'data/diagnostics/latest')
    p.add_argument('--hardware-imports',action='store_true')
    p.add_argument('--require-hardware-ready',action='store_true')
    p.add_argument('--run-tests',action='store_true',help='Also run complete offline unittest suite')
    args=p.parse_args()
    report=inspect_system(ROOT,profile_path=args.profile,calibration_path=args.calibration,
                          include_hardware_imports=args.hardware_imports)
    if args.run_tests:
        args.output_dir.mkdir(parents=True,exist_ok=True)
        try:
            tests=subprocess.run([sys.executable,'-X','utf8','-m','unittest','discover','-s','tests','-v'],
                                 cwd=ROOT,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=120)
            output=tests.stdout+tests.stderr;passed=tests.returncode==0
            report['regression']={'requested':True,'exit_code':tests.returncode,'passed':passed}
        except subprocess.TimeoutExpired:
            output='Regression suite exceeded 120s timeout';passed=False
            report['regression']={'requested':True,'exit_code':None,'passed':False}
        (args.output_dir/'regression.log').write_text(output,encoding='utf-8')
        report['checks'].append({'id':'regression_suite','status':'PASS' if passed else 'BLOCKED',
                                'scope':'software','message':'完整离线回归'+('通过' if passed else '失败/超时'),
                                'next_step':'' if passed else '检查regression.log'})
        report['software_ready']=report['software_ready'] and passed
        report['hardware_configuration_ready']=report['hardware_configuration_ready'] and passed
        report['outcome']='pass' if report['software_ready'] else 'fail'
    save_system_report(args.output_dir,report)
    for c in report['checks']:print(f"{c['status']:7} {c['id']}: {c['message']}")
    print('software_ready:',report['software_ready'],'hardware_validated: False')
    if not report['software_ready'] or (args.require_hardware_ready and not report['hardware_configuration_ready']):raise SystemExit(2)


if __name__=='__main__':main()
