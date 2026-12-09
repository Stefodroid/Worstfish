#!/usr/bin/env python3
"""Measure per-move time: python tools\\timing.py [moves]"""
import os
import subprocess
import sys
import time

import chess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENGINE = [sys.executable, os.path.join(ROOT, "worstfish.py")]
SF = os.path.join(ROOT, "stockfish", "stockfish.exe")


class Uci:
    def __init__(self, argv):
        self.p = subprocess.Popen(argv, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, text=True, bufsize=1)

    def send(self, c):
        self.p.stdin.write(c + "\n")
        self.p.stdin.flush()

    def until(self, tok):
        while True:
            line = self.p.stdout.readline()
            if not line:
                raise SystemExit("EOF")
            if line.startswith(tok):
                return line.strip()


def main():
    plies = int(sys.argv[1]) if len(sys.argv) > 1 else 6
    wf, sf = Uci(ENGINE), Uci([SF])
    for e in (wf, sf):
        e.send("uci")
        e.until("uciok")
        e.send("isready")
        e.until("readyok")
    sf.send("setoption name Threads value 2")
    sf.send("isready")
    sf.until("readyok")

    board = chess.Board()
    moves = []
    for ply in range(plies):
        who = "worstfish" if board.turn == chess.BLACK else "stockfish"
        engine = wf if who == "worstfish" else sf
        cmd = "position startpos"
        if moves:
            cmd += " moves " + " ".join(moves)
        engine.send(cmd)
        engine.send("go depth 8" if who == "stockfish" else "go movetime 100")
        t = time.time()
        raw = engine.until("bestmove").split()[1]
        dt = time.time() - t
        board.push_uci(raw)
        moves.append(raw)
        print(f"ply {ply + 1:02d} {who:9s} {raw} {dt:6.2f}s")
        if board.is_game_over(claim_draw=True):
            print(f"game over: {board.result(claim_draw=True)}")
            break
    wf.send("quit")
    sf.send("quit")


if __name__ == "__main__":
    main()
