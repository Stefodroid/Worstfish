#!/usr/bin/env python3
"""Quality audit: how far below Stockfish's best move is WORSTFISH playing?

For a set of positions it asks WORSTFISH for a move, then asks Stockfish
how much that move loses compared to the best move. Prints a table.

    python tools\\quality.py
"""

from __future__ import annotations

import os
import queue
import random
import subprocess
import sys
import threading
import time

import chess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENGINE = [sys.executable, os.path.join(ROOT, "worstfish.py")]
SF_PATH = os.path.join(ROOT, "stockfish", "stockfish.exe")

POSITIONS = [
    chess.STARTING_FEN,
    "r1bqkbnr/pppp1ppp/2n5/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R b KQkq - 3 3",
    "rnbqkb1r/pp2pppp/2p2n2/3p4/2PP4/2N2N2/PP2PPPP/R1BQKB1R w KQkq - 0 5",
    "r1bq1rk1/pp2bppp/2n1pn2/3p4/3P4/2NBPN2/PP3PPP/R1BQ1RK1 w - - 2 9",
    "2rq1rk1/pp1bbppp/2n1pn2/3p4/3P4/1PNBPN2/PB3PPP/2RQ1RK1 w - - 0 11",
    "4rrk1/pp1n1ppp/2pb4/8/3P4/2N1PN2/PP3PPP/2R2RK1 b - - 0 15",
    "8/2p2ppk/1p1b3p/p2p4/P2P3P/1P4P1/2P2P2/3R2K1 w - - 0 25",
    "2r3k1/5pp1/p2p3p/1p2n3/4P3/1B3P2/PP4PP/R5K1 w - - 0 30",
    "6k1/5pp1/7p/8/8/1Q3P2/5P1P/6K1 w - - 0 40",
    "r4rk1/1pp2ppp/p1np4/4p3/2B1P3/2P2N2/PP1P1PPP/R2R2K1 b - - 0 12",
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
            seen.append(line.strip())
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


def best_and_after(sf: Uci, fen: str, depth: int) -> tuple[str, int | None, int | None]:
    """Returns (best move, best score, score after the best move)."""
    sf.send(f"position fen {fen}")
    sf.send(f"go depth {depth} multipv 2")
    best = None
    scores: dict[int, tuple[str, int, str]] = {}
    for line in sf.read_until("bestmove"):
        parts = line.split()
        if line.startswith("bestmove"):
            best = parts[1]
        if " multipv " in line and " score " in line:
            try:
                idx = int(parts[parts.index("multipv") + 1])
                kind = parts[parts.index("score") + 1]
                val = int(parts[parts.index("score") + 2])
                pv = parts[parts.index("pv") + 1]
                scores[idx] = (kind, val, pv)
            except (ValueError, IndexError):
                pass
    return best or "0000", scores


def main() -> int:
    random.seed(7)
    wf = Uci(ENGINE, "worstfish")
    sf = Uci([SF_PATH], "stockfish")
    wf.handshake()
    sf.handshake()
    sf.send("setoption name Threads value 2")
    sf.send("isready")
    sf.read_until("readyok")

    losses: list[int] = []
    for i, fen in enumerate(POSITIONS, 1):
        board = chess.Board(fen)

        wf.send(f"position fen {fen}")
        wf.send("go depth 16")
        move = wf.read_until("bestmove")[-1].split()[1]

        best, scores = best_and_after(sf, fen, 18)
        best_score = None
        if 1 in scores and scores[1][0] == "cp":
            best_score = scores[1][1]

        after_fen = board.fen()
        board.push_uci(move)
        sf.send(f"position fen {board.fen()}")
        sf.send("go depth 18 multipv 1")
        line = sf.read_until("bestmove")[-1]
        parts = line.split()
        reply = parts[1] if len(parts) > 1 else "none"

        after_score = None
        try:
            sf.send(f"position fen {board.fen()}")
            sf.send("go depth 18")
            for l in sf.read_until("bestmove"):
                if " score cp " in l:
                    after_score = -int(l.split("score cp ")[1].split()[0])
        except Exception:
            pass

        loss = None
        if best_score is not None and after_score is not None:
            loss = best_score - after_score
            losses.append(loss)

        tag = "?" if loss is None else ("BLUNDER" if loss >= 200 else "mistake" if loss >= 75 else "small")
        print(f"{i:02d} {move} vs best {best}  loss {loss} centipawns  [{tag}]")

    wf.quit()
    sf.quit()

    if losses:
        avg = sum(losses) / len(losses)
        print(f"\nmean centipawn loss: {avg:.0f}  min {min(losses)}  max {max(losses)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

