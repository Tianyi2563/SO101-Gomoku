"""Example external tic-tac-toe engine for the JARVIS web console.

This is the seam for 安宁逸's basic tic-tac-toe / pipeline.  Implement:

    choose_move(cells, player, size) -> (row, col) | None

- `cells`: `size x size` list, 0 empty / 1 X / 2 O.
- `player`: 1 or 2, whose turn it is.
- return 0-based (row, col); return None to fall back to the built-in engine.

Run the dashboard with this engine:

    python -m webapp.server --port 8765 --mock --engine webapp/engine_example.py
"""
from __future__ import annotations

import random

LINES = ((0, 1, 2), (3, 4, 5), (6, 7, 8),
         (0, 3, 6), (1, 4, 7), (2, 5, 8),
         (0, 4, 8), (2, 4, 6))


def _winner(cells):
    flat = [value for row in cells for value in row]
    for a, b, c in LINES:
        if flat[a] and flat[a] == flat[b] == flat[c]:
            return flat[a]
    return 0


def _empty(cells):
    return [(r, c) for r in range(len(cells)) for c in range(len(cells)) if not cells[r][c]]


def choose_move(cells, player, size):
    if size != 3:
        return None  # let the built-in Gomoku heuristic handle 15x15
    work = [row[:] for row in cells]
    opponent = 2 if player == 1 else 1

    # 1) win now
    for r, c in _empty(work):
        work[r][c] = player
        won = _winner(work) == player
        work[r][c] = 0
        if won:
            return r, c

    # 2) block the opponent
    for r, c in _empty(work):
        work[r][c] = opponent
        won = _winner(work) == opponent
        work[r][c] = 0
        if won:
            return r, c

    # 3) center, then corners, then random
    if not work[1][1]:
        return 1, 1
    for r, c in ((0, 0), (0, 2), (2, 0), (2, 2)):
        if not work[r][c]:
            return r, c
    options = _empty(work)
    return random.choice(options) if options else None
