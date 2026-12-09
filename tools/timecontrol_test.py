#!/usr/bin/env python3
"""Time-control stress test: WORSTFISH vs Stockfish at bullet/rapid clocks.

The test tracks WORSTFISH's clock the same way a GUI does: drain elapsed
wall time after every move, no freebies. Failure means WORSTFISH lost on
time, not on the board.

    python tools\\timecontrol_test.py
"""

from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import time

import chess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENGINE = [sys.executable, os.path.join(ROOT, "worstfish.py")]
SF_PATH = os.path.join(ROOT, "stockfish", "stockfish.exe")

CASES = [
    ("1+0 bullet", 1000, 0),
    ("2+1", 2000, 1000),
    ("3+0 blitz", 3000, 0),
    ("10+5", 10000, 5000),
]


class Uci:
    def __init__(self, argv: list[str], name: str) -> None:
        self.name = name
        self.proc = subprocess.Popen(argv, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, text=True, bufsize=1)
        self.q: queue.Queue[str | None] = queue.Queue()
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self) -> None:
        assert self.proc.stdout is not None
        for line in self.proc.stdout:
            self.q.put(line)
        self.q.put(None)

    def send(self, line: str) -> None:
        assert self.proc.stdin is not None
        self.proc.stdin.write(line + "\n")
        self.proc.stdin.flush()

    def read_until(self, token: str, timeout: float = 120.0) -> list[str]:
        deadline = time.monotonic() + timeout
        seen: list[str] = []
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"{self.name}: no {token}")
            try:
                line = self.q.get(timeout=remaining)
            except queue.Empty:
                raise TimeoutError(f"{self.name}: no {token}")
            if line is None:
                raise RuntimeError(f"{self.name}: exited")
            seen.append(line.rstrip())
            if line.startswith(token):
                return seen

    def handshake(self) -> None:
        self.send("uci")
        self.read_until("uciok", 30)
        self.send("isready")
        self.read_until("readyok", 30)

    def quit(self) -> None:
        try:
            self.send("quit")
            self.proc.wait(timeout=5)
        except Exception:
            self.proc.kill()


def run_case(label: str, wf: Uci, sf: Uci, initial_ms: int, inc_ms: int, plies: int) -> bool:
    board = chess.Board()
    moves: list[str] = []
    clock = {"w": float(initial_ms), "b": float(initial_ms)}
    worst = {"w": 0.0, "b": 0.0}
    flagged = False

    while not board.is_game_over(claim_draw=True) and len(moves) < plies:
        side = "w" if board.turn == chess.WHITE else "b"
        if clock[side] <= 0:
            flagged = True
            break

        engine = wf if side == "b" else sf
        cmd = "position startpos"
        if moves:
            cmd += " moves " + " ".join(moves)
        engine.send(cmd)

        start = time.monotonic()
        if side == "b":
            other = "w"
            engine.send(
                f"go wtime {int(clock['w'])} btime {int(clock['b'])} "
                f"winc {inc_ms} binc {inc_ms}"
            )
        else:
            engine.send("go depth 1")

        reply = engine.read_until("bestmove")
        elapsed = (time.monotonic() - start) * 1000.0
        uci = reply[-1].split()[1]

        clock[side] -= elapsed
        clock[side] += inc_ms
        if side == "b":
            worst["b"] = max(worst["b"], elapsed)
            if clock["b"] <= 0:
                flagged = True
                print(f"  {label}: FLAG after {len(moves)//2 + 1} moves, elapsed {elapsed:.0f} ms")
                break

        board.push_uci(uci)
        moves.append(uci)

    result = board.result(claim_draw=True) if board.is_game_over(claim_draw=True) else "*"
    print(f"  {label}: moves {len(moves)//2}, max WF move {worst['b']:.0f} ms, "
          f"WF clock {clock['b']:.0f} ms, result {result}, flagged {flagged}")
    return not flagged


def main() -> int:
    ok = True
    for label, ms, inc in CASES:
        print(f"case {label}")
        wf = Uci(ENGINE, "worstfish")
        sf = Uci([SF_PATH], "stockfish")
        wf.handshake()
        sf.handshake()
        sf.send("setoption name Threads value 2")
        sf.send("isready")
        sf.read_until("readyok")
        ok = run_case(label, wf, sf, ms, inc, 120) and ok
        wf.quit()
        sf.quit()

    print("PASS: no time losses" if ok else "FAIL: clock handling")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
