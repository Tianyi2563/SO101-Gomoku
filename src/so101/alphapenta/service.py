"""10×10 Gomoku web session: real rules/AI, explicitly simulated camera and robot."""
from __future__ import annotations

import sys
import threading
from dataclasses import asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'src'))

from so101_gomoku.ai.alpha_beta import AlphaBetaEngine
from so101_gomoku.contracts.models import Cell, Move
from so101_gomoku.game.board import GameState
from so101_gomoku.orchestration.controller import GameController, Phase
from so101_gomoku.orchestration.simulation import SimulatedTable


class AlphaPentaService:
    """One in-memory demonstration game. All physical I/O remains disconnected."""

    def __init__(self):
        self.lock = threading.RLock()
        self.engine = AlphaBetaEngine()
        self.table = None
        self.controller = None
        self.manual_paused = False
        self.start()

    def start(self):
        with self.lock:
            state = GameState.empty(10)
            self.table = SimulatedTable(state)
            self.controller = GameController(
                self.table, self.engine, self.table, self.table.calibration_id,
                state=state, human_color=Cell.WHITE, search_time_s=.2, clock=self.table.clock)
            self.manual_paused = False
            self.controller.start()
            if self.controller.phase == Phase.THINKING:
                self.controller.run_turn()  # robot black opens, in simulation
            return self.state()

    def state(self):
        with self.lock:
            controller = self.controller
            game = controller.state
            decision = controller.last_decision
            winner = game.winner()
            return {
                'mode': 'OFFLINE_SIMULATION', 'hardware_connected': False,
                'board_size': game.size, 'cells': [[int(c) for c in row] for row in game.cells],
                'phase': controller.phase.value, 'manual_paused': self.manual_paused,
                'next_player': int(game.next_player), 'winner': int(winner) if winner else None,
                'finished': game.finished, 'version': game.version,
                'last_move': [game.last_move.row, game.last_move.col, int(game.last_move.color)] if game.last_move else None,
                'last_decision': asdict(decision) if decision else None,
                'pause_reason': controller.pause_reason,
                'pending_task': asdict(controller.pending_task) if controller.pending_task else None,
                'robot_tasks': len(self.table.tasks),
                'events': [self._event_view(e) for e in controller.events[-40:]],
            }

    @staticmethod
    def _event_view(event):
        return {k: event.get(k) for k in ('event','time','phase','game_version','move','reason','task_id','completed')
                if k in event}

    def human_move(self, payload):
        with self.lock:
            if self.manual_paused:
                raise ValueError('对局已暂停')
            if self.controller.phase != Phase.WAIT_HUMAN:
                raise ValueError('当前不接受人类落子')
            row, col = payload.get('row'), payload.get('col')
            if type(row) is not int or type(col) is not int:
                raise ValueError('行列必须为整数')
            self.table.human_move(Move(row, col, Cell.WHITE))
            self.controller.run_turn()  # confirms white; chooses and verifies black
            return self.state()

    def pause(self):
        with self.lock:
            self.manual_paused = True
            return self.state()

    def resume(self):
        with self.lock:
            if self.controller.phase == Phase.PAUSED:
                self.table.fail_execution = False
                self.controller.recover(robot_stopped=True)
            self.manual_paused = False
            return self.state()

    def advance(self):
        with self.lock:
            if self.manual_paused or self.controller.phase != Phase.THINKING:
                raise ValueError('当前没有可继续的 AI 回合')
            self.controller.run_turn()
            return self.state()

    def inject_failure(self):
        with self.lock:
            if self.controller.phase != Phase.WAIT_HUMAN:
                raise ValueError('只能在等待人类落子时注入下一步执行故障')
            self.table.fail_execution = True
            return {'armed': True, 'note': '下一次模拟机器人任务将失败并暂停'}
