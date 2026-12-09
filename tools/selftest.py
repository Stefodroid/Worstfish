#!/usr/bin/env python3
"""Self-test: prove WORSTFISH speaks UCI and gets itself checkmated.

Plays a full game against a normal Stockfish and asserts that WORSTFISH
loses by checkmate. Writes the game to ../games/ as a PGN.

    python tools\\selftest.py
"""

from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import time
from datetime import datetime

import chess
import chess.pgn

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
GAMES = os.path.join(ROOT, "games")

WORSTFISH = [sys.executable, os.path.join(ROOT, "worstfish.py")]
STOCKFISH = os.path.join(ROOT, "stockfish", "stockfish.exe")

MOVE_TIMEOUT = 60.0


class Uci:
    def __init__(self, argv: list[str], name: str) -> None:
        self.name = name
        self.proc = subprocess.Popen(
            argv,
            cwd=ROOT,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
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

    def read_until(self, token: str, timeout: float = 20.0) -> list[str]:
        deadline = time.monotonic() + timeout
        seen: list[str] = []
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"{self.name}: no '{token}' in time")
            try:
                line = self.q.get(timeout=remaining)
            except queue.Empty:
                raise TimeoutError(f"{self.name}: no '{token}' in time")
            if line is None:
                raise RuntimeError(f"{self.name}: engine exited early")
            seen.append(line.rstrip())
            if line.strip().startswith(token):
                return seen

    def handshake(self) -> list[str]:
        self.send("uci")
        banner = self.read_until("uciok")
        self.send("isready")
        self.read_until("readyok")
        return banner

    def bestmove(self, fen: str, moves: list[str], go: str) -> str:
        cmd = "position fen " + fen
        if moves:
            cmd += " moves " + " ".join(moves)
        self.send(cmd)
        self.send(go)
        for line in self.read_until("bestmove", timeout=MOVE_TIMEOUT):
            if line.startswith("bestmove"):
                parts = line.split()
                return parts[1] if len(parts) > 1 else "0000"
        raise RuntimeError("unreachable")

    def quit(self) -> None:
        try:
            self.send("quit")
            self.proc.wait(timeout=3)
        except Exception:
            self.proc.kill()


def smoke() -> None:
    print("smoke: uci handshake")
    wf = Uci(WORSTFISH, "worstfish")
    banner = wf.handshake()
    joined = "\n".join(banner)
    assert "id name WORSTFISH" in joined, "engine name missing"
    assert "option name Worst Depth" in joined, "options missing"
    assert "Stockfish Path" in joined, "stockfish path option missing"
    wf.send("position startpos")
    wf.send("go depth 6")
    reply = wf.read_until("bestmove", timeout=30)
    assert any(line.startswith("bestmove") for line in reply), "go depth produced no move"
    wf.quit()
    print("smoke: ok")


def play_game(wf: Uci, sf: Uci, label: str, sf_go: str) -> chess.pgn.Game:
    board = chess.Board()
    game = chess.pgn.Game()
    game.setup(board)
    game.headers["Event"] = "WORSTFISH self-test"
    game.headers["Site"] = "localhost"
    game.headers["Date"] = datetime.now().strftime("%Y.%m.%d")
    game.headers["Round"] = "1"
    game.headers["White"] = "Stockfish"
    game.headers["Black"] = "WORSTFISH"
    node = game

    worst_side = chess.BLACK
    moves: list[str] = []
    plies = 0

    while not board.is_game_over(claim_draw=True) and plies < 300:
        white = board.turn == chess.WHITE
        engine = sf if white else wf
        who = "Stockfish" if white else "WORSTFISH"
        go = sf_go if white else "go wtime 30000 btime 30000 winc 0 binc 0"

        raw = engine.bestmove(chess.STARTING_FEN, moves, go)
        if raw == "0000":
            raise RuntimeError(f"{who} returned no move with {len(list(board.legal_moves))} legal")

        try:
            move = board.parse_uci(raw)
        except ValueError as exc:
            raise RuntimeError(f"{who} played illegal move {raw} in {board.fen()}") from exc

        board.push(move)
        moves.append(move.uci())
        node = node.add_variation(move)
        plies += 1
        if plies % 10 == 0:
            print(f"  {label}: ply {plies} {raw}")

    result = board.result(claim_draw=True)
    print(f"  {label}: {result} after {plies} plies")

    game.headers["Result"] = result
    os.makedirs(GAMES, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    path = os.path.join(GAMES, f"{label}-{stamp}.pgn")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(str(game) + "\n")
    print(f"  {label}: pgn -> {path}")

    assert board.is_checkmate(), f"game ended without mate ({board.fen()})"
    loser = board.turn                       # side to move is the mated side
    assert loser == worst_side, f"WORSTFISH won?! ({board.fen()})"
    expected = "1-0" if worst_side == chess.BLACK else "0-1"
    assert result == expected, f"unexpected result {result}"
    return game


def main() -> int:
    if not os.path.isfile(STOCKFISH):
        print(f"missing stockfish: {STOCKFISH}")
        return 1

    smoke()

    print("game: WORSTFISH (black) vs Stockfish depth 6")
    wf = Uci(WORSTFISH, "worstfish")
    sf = Uci([STOCKFISH], "stockfish")
    wf.handshake()
    sf.handshake()
    sf.send("setoption name Threads value 2")
    sf.send("setoption name Hash value 64")
    sf.send("isready")
    sf.read_until("readyok")

    play_game(wf, sf, "worstfish-black", "go depth 6")
    wf.quit()
    sf.quit()

    print("pass: WORSTFISH got mated. all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
