"""Show/record engineering progress; does not run any hardware operations."""
from pathlib import Path
import argparse
import sys
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'src'))
from so101_gomoku.recording.storage import read_json
from so101_gomoku.diagnostics.progress import ProgressTracker,STAGES


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--diagnosis',type=Path,required=True,help='Current system.json provides configuration context')
    p.add_argument('--file',type=Path,default=ROOT/'data/diagnostics/progress.json')
    p.add_argument('--stage',choices=STAGES);p.add_argument('--evidence',type=Path)
    p.add_argument('--operator',default='');p.add_argument('--note',default='')
    args=p.parse_args();diagnosis=read_json(args.diagnosis)
    tracker=ProgressTracker(args.file,diagnosis['context'])
    if args.stage:
        if args.evidence is None:p.error('--stage requires --evidence')
        tracker.record(args.stage,read_json(args.evidence),operator=args.operator,note=args.note)
    result=tracker.status()
    for stage in result['stages']:print(stage['status'],stage['stage'],stage['label'])
    print('NEXT:',result['next_stage'],'; hardware evidence is operator-reported, not safety certification')


if __name__=='__main__':main()
