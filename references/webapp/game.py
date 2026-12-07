"""Board game logic for the SO-101 JARVIS web console.

Pure-Python, no dependencies. 3x3 uses minimax; 15x15 uses a small
pattern heuristic so the demo can run without waiting for the real engine.
The real Gomoku engine (owner: the chess lead) replaces `pick_move`.
"""
from __future__ import annotations

import random
import threading
import time


EMPTY = 0
X = 1
O = 2

DIRS = ((1, 0), (0, 1), (1, 1), (1, -1))


class GameService:
    def __init__(self, mode: str = "ai_vs_ai", size: int = 3, first: int = 1, engine=None):
        self._lock = threading.RLock()
        self.mode = mode
        self.size = size
        self.win_length = 3 if size == 3 else 5
        self.first = first
        self.cells = self._empty()
        self.turn = first
        self.winner = 0
        self.win_line: list[list[int]] = []
        self.last_move: list[int] | None = None
        self.moves = 0
        self.running = False
        self.paused = False
        self.last_move_at = time.monotonic()
        # Optional external engine: callable(cells, player, size) -> (row, col) | None.
        # This is the seam for 安宁逸's tic-tac-toe / pipeline; see engine_example.py.
        self.engine = engine
        self.last_engine_error: str | None = None

    # ---------------------------------------------------------------- state
    def _empty(self):
        return [[EMPTY for _ in range(self.size)] for _ in range(self.size)]

    def state(self) -> dict:
        with self._lock:
            return {
                "size": self.size,
                "win_length": self.win_length,
                "cells": [row[:] for row in self.cells],
                "turn": self.turn,
                "winner": self.winner,
                "last_move": list(self.last_move) if self.last_move else None,
                "win_line": [list(p) for p in self.win_line],
                "moves": self.moves,
            }

    def snapshot(self) -> dict:
        with self._lock:
            return {**self.state(), "running": self.running, "paused": self.paused}

    # ---------------------------------------------------------------- control
    def start(self, mode: str | None = None, size: int | None = None, first: int | None = None) -> dict:
        with self._lock:
            if mode is not None:
                self.mode = mode
            if size is not None:
                self.size = int(size)
                self.win_length = 3 if self.size == 3 else 5
            if first is not None:
                self.first = 1 if int(first) == 1 else 2
            self.cells = self._empty()
            self.turn = self.first
            self.winner = 0
            self.win_line = []
            self.last_move = None
            self.moves = 0
            self.running = True
            self.paused = False
            self.last_move_at = time.monotonic()
            return self.snapshot()

    def pause(self) -> dict:
        with self._lock:
            if self.running:
                self.running = False
                self.paused = True
            return self.snapshot()

    def resume(self) -> dict:
        with self._lock:
            if self.paused and not self.winner:
                self.running = True
                self.paused = False
                self.last_move_at = time.monotonic()
            return self.snapshot()

    def reset(self) -> dict:
        with self._lock:
            self.cells = self._empty()
            self.turn = 1
            self.winner = 0
            self.win_line = []
            self.last_move = None
            self.moves = 0
            self.running = False
            self.paused = False
            return self.snapshot()

    def set_mode(self, mode: str) -> None:
        with self._lock:
            self.mode = mode

    # ---------------------------------------------------------------- moves
    def human_move(self, row: int, col: int) -> dict:
        with self._lock:
            self._require_playable()
            if self.mode == "ai_vs_ai":
                raise ValueError("AI vs AI 模式下不接受人工落子")
            if self.turn != O:
                raise ValueError("还没轮到人类落子")
            self._place(int(row), int(col), O)
            self.last_move_at = time.monotonic()
            return self.snapshot()

    def ai_move(self) -> dict:
        with self._lock:
            self._require_playable()
            if self.mode != "ai_vs_ai" and self.turn != X:
                raise ValueError("还没轮到 AI 落子")
            move = self.pick_move()
            player = self.turn
            self._place(move[0], move[1], player)
            self.last_move_at = time.monotonic()
            return {
                "ok": True,
                "row": move[0],
                "col": move[1],
                "player": player,
                "board": self.snapshot(),
            }

    def should_ai_move(self, interval: float = 1.35) -> bool:
        with self._lock:
            if not self.running or self.paused or self.winner:
                return False
            if self.mode != "ai_vs_ai" and self.turn != X:
                return False
            return time.monotonic() - self.last_move_at >= interval

    def _require_playable(self) -> None:
        if not self.running or self.paused:
            raise ValueError("对局未开始")
        if self.winner:
            raise ValueError("对局已结束")

    def _place(self, row: int, col: int, player: int) -> None:
        if not (0 <= row < self.size and 0 <= col < self.size):
            raise ValueError("落子超出棋盘")
        if self.cells[row][col] != EMPTY:
            raise ValueError("该格已有棋子")
        self.cells[row][col] = player
        self.moves += 1
        self.last_move = [row, col]
        winner, line = self._check()
        if winner:
            self.winner = winner
            self.win_line = line
            self.running = False
        elif self.moves == self.size * self.size:
            self.winner = -1
            self.running = False
        else:
            self.turn = O if player == X else X

    def _check(self) -> tuple[int, list[list[int]]]:
        n = self.size
        k = self.win_length
        for r in range(n):
            for c in range(n):
                v = self.cells[r][c]
                if not v:
                    continue
                for dr, dc in DIRS:
                    line = [[r, c]]
                    rr, cc = r + dr, c + dc
                    while 0 <= rr < n and 0 <= cc < n and self.cells[rr][cc] == v:
                        line.append([rr, cc])
                        rr += dr
                        cc += dc
                    if len(line) >= k:
                        return v, line
        return 0, []

    # ---------------------------------------------------------------- AI
    def pick_move(self) -> tuple[int, int]:
        if self.engine is not None:
            try:
                move = self.engine([row[:] for row in self.cells], self.turn, self.size)
                if move is not None:
                    row, col = int(move[0]), int(move[1])
                    if 0 <= row < self.size and 0 <= col < self.size and not self.cells[row][col]:
                        self.last_engine_error = None
                        return row, col
                    self.last_engine_error = f"engine returned occupied/out-of-range cell {move!r}"
            except Exception as exc:
                self.last_engine_error = str(exc)
        if self.size == 3:
            return self._pick_tictactoe()
        return self._pick_gomoku()

    def _pick_tictactoe(self) -> tuple[int, int]:
        flat = [v for row in self.cells for v in row]
        player = self.turn
        result = self._search(flat, player, 0)
        if result[1] >= 0:
            return divmod(result[1], 3)
        empty = [(r, c) for r in range(3) for c in range(3) if not self.cells[r][c]]
        return random.choice(empty)

    def _search(self, flat: list[int], player: int, depth: int) -> tuple[int, int]:
        winner = self._flat_winner(flat)
        if winner == X:
            return 10 - depth, -1
        if winner == O:
            return depth - 10, -1
        if all(flat):
            return 0, -1
        best_score = -10_000 if player == X else 10_000
        best_idx = -1
        for idx, value in enumerate(flat):
            if value:
                continue
            flat[idx] = player
            score, _ = self._search(flat, O if player == X else X, depth + 1)
            flat[idx] = EMPTY
            if player == X:
                if score > best_score:
                    best_score, best_idx = score, idx
            elif score < best_score:
                best_score, best_idx = score, idx
        return best_score, best_idx

    @staticmethod
    def _flat_winner(flat: list[int]) -> int:
        lines = ((0, 1, 2), (3, 4, 5), (6, 7, 8), (0, 3, 6), (1, 4, 7), (2, 5, 8), (0, 4, 8), (2, 4, 6))
        for a, b, c in lines:
            if flat[a] and flat[a] == flat[b] == flat[c]:
                return flat[a]
        return 0

    def _pick_gomoku(self) -> tuple[int, int]:
        n = self.size
        me = self.turn
        opp = O if me == X else X
        center = (n - 1) / 2
        best: tuple[int, int] | None = None
        best_score = -1e9
        for r in range(n):
            for c in range(n):
                if self.cells[r][c]:
                    continue
                score = 0.0
                for dr, dc in DIRS:
                    mine = theirs = 0
                    for step in range(-4, 5):
                        if step == 0:
                            continue
                        rr, cc = r + dr * step, c + dc * step
                        if not (0 <= rr < n and 0 <= cc < n):
                            continue
                        value = self.cells[rr][cc]
                        weight = 5 - abs(step)
                        if value == me:
                            mine += weight
                        elif value == opp:
                            theirs += weight
                    score += mine * 2.0 + theirs * 1.4
                    if mine >= 16:
                        score += 120
                    if theirs >= 16:
                        score += 100
                score -= (abs(r - center) + abs(c - center)) * 0.35
                score += random.random() * 1.5
                if score > best_score:
                    best_score = score
                    best = (r, c)
        return best or (int(center), int(center))
