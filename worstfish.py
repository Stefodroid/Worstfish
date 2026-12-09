#!/usr/bin/env python3
"""
WORSTFISH - a UCI engine that plays the worst move on the board.

Stockfish does the thinking; WORSTFISH picks the most self-destructive
move it can find and plays it. Time controls, `go depth`, `movetime`,
`infinite`, `stop` and the usual engine options all behave like a normal
UCI engine - it just uses its search time to find new ways to lose.

Protocol: UCI (stdin/stdout). No external API, no network at runtime.
"""

from __future__ import annotations

import json
import os
import queue
import random
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor, wait

import chess

NAME = "WORSTFISH"
VERSION = "1.3.3"
AUTHOR = "killywilly"

MATE_BASE = 100_000
MATE_FILTER = int(MATE_BASE * 0.9)
TIME_CAP = 15.0

DEFAULT_CONFIG = {
    "stockfish_path": os.path.join("stockfish", "stockfish.exe"),
    "probe_depth": 7,
    "worst_depth": 30,
    "candidates": 16,
    "avoid_best_centipawns": 25,
    "workers": 3,
    "hash_mb": 128,
    "threads": 2,
    "random_centipawns": 6,
    "suicide_weight": 60,
    "check_bonus": 20,
    "move_overhead_ms": 30,
}

MPV_RE = re.compile(
    r"^info\b.*?\bmultipv (\d+)\b.*?\bscore (cp|mate) (-?\d+)\b.*?\bpv (\S+)"
)
SCORE_RE = re.compile(r"^info\b.*?\bscore (cp|mate) (-?\d+)\b")


def script_dir() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def log(msg: str) -> None:
    try:
        sys.stderr.write(f"[worstfish] {msg}\n")
        sys.stderr.flush()
    except Exception:
        pass


def uci_score(kind: str, value: int, pov: int = 1) -> int:
    """Convert a UCI score to centipawns from the given point of view."""
    if kind == "cp":
        return pov * value
    magnitude = MATE_BASE - abs(value)
    return pov * magnitude if value > 0 else -pov * magnitude


class EngineError(RuntimeError):
    pass


class Stockfish:
    """Synchronous wrapper over one Stockfish process."""

    def __init__(self, path: str, threads: int, hash_mb: int) -> None:
        self.path = path
        self.threads = threads
        self.hash_mb = hash_mb
        self.proc: subprocess.Popen[str] | None = None
        self.q: queue.Queue[str | None] = queue.Queue()
        self._start()

    def _start(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            return
        if not os.path.isfile(self.path):
            raise EngineError(f"stockfish binary not found: {self.path}")

        flags = 0
        if os.name == "nt":
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

        self.q = queue.Queue()
        self.proc = subprocess.Popen(
            [self.path],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            creationflags=flags,
        )
        threading.Thread(target=self._pump, name="sf-reader", daemon=True).start()

        self.send("uci")
        self.expect("uciok", timeout=15)
        self.configure(self.threads, self.hash_mb)
        self.send("isready")
        self.expect("readyok", timeout=15)

    def _pump(self) -> None:
        proc = self.proc
        if proc is None or proc.stdout is None:
            self.q.put(None)
            return
        for line in proc.stdout:
            self.q.put(line)
        self.q.put(None)

    def close(self) -> None:
        if self.proc is None:
            return
        try:
            if self.proc.poll() is None:
                self.send("quit")
                self.proc.wait(timeout=3)
        except Exception:
            try:
                self.proc.kill()
            except Exception:
                pass
        finally:
            self.proc = None

    def configure(self, threads: int, hash_mb: int) -> None:
        self.threads = max(1, int(threads))
        self.hash_mb = max(1, int(hash_mb))
        self.send(f"setoption name Threads value {self.threads}")
        self.send(f"setoption name Hash value {self.hash_mb}")

    def send(self, cmd: str) -> None:
        if self.proc is None or self.proc.stdin is None:
            raise EngineError("stockfish process is gone")
        if self.proc.poll() is not None:
            raise EngineError("stockfish process exited")
        try:
            self.proc.stdin.write(cmd + "\n")
            self.proc.stdin.flush()
        except OSError as exc:
            raise EngineError(f"stockfish write failed: {exc}") from exc

    def _readline(self, timeout: float) -> str:
        try:
            line = self.q.get(timeout=timeout)
        except queue.Empty as exc:
            raise EngineError("stockfish timed out") from exc
        if line is None:
            raise EngineError("stockfish closed its output")
        return line

    def _try_line(self, timeout: float) -> str | None:
        try:
            line = self.q.get(timeout=timeout)
        except queue.Empty:
            return None
        if line is None:
            raise EngineError("stockfish closed its output")
        return line

    def expect(self, token: str, timeout: float = 15.0) -> None:
        deadline = time.monotonic() + timeout
        while True:
            remaining = max(0.001, deadline - time.monotonic())
            if self._readline(remaining).strip() == token:
                return

    def multipv_search(self, fen: str, depth: int, multipv: int,
                       movetime_ms: int | None = None) -> tuple[str | None, dict[int, tuple[str, int, str]]]:
        multipv = max(1, min(256, int(multipv)))
        self.send(f"setoption name MultiPV value {multipv}")
        self.send(f"position fen {fen}")
        go = f"go depth {max(1, int(depth))}"
        if movetime_ms is not None and movetime_ms > 0:
            go += f" movetime {int(movetime_ms)}"
        self.send(go)

        scores: dict[int, tuple[str, int, str]] = {}
        best: str | None = None
        deadline = time.monotonic() + 300.0
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise EngineError("root search timed out")
            line = self._readline(remaining)
            if line.startswith("bestmove"):
                parts = line.split()
                best = parts[1] if len(parts) > 1 else None
                if best in ("(none)", "0000"):
                    best = None
                break
            m = MPV_RE.match(line)
            if m:
                rank = int(m.group(1))
                move = m.group(4)
                if move not in ("(none)", "0000"):
                    scores[rank] = (m.group(2), int(m.group(3)), move)
        return best, scores

    def evaluate(self, fen: str, depth: int, timeout: float | None = None,
                 abort=None) -> tuple[str, int] | None:
        self.send("setoption name MultiPV value 1")
        self.send(f"position fen {fen}")
        self.send(f"go depth {max(1, int(depth))}")

        wall = time.monotonic() + timeout if timeout else None
        stopped = False
        last: tuple[str, int] | None = None
        guard_deadline = time.monotonic() + 300.0
        while True:
            if not stopped and ((wall is not None and time.monotonic() >= wall)
                                or (abort is not None and abort())):
                try:
                    self.send("stop")
                except EngineError:
                    pass
                stopped = True
            if time.monotonic() >= guard_deadline:
                raise EngineError("eval search timed out")
            line = self._try_line(0.2)
            if line is None:
                continue
            if line.startswith("bestmove"):
                return last
            m = SCORE_RE.match(line)
            if m:
                last = (m.group(1), int(m.group(2)))


class SfPool:
    """A small pool of Stockfish processes for parallel candidate evals."""

    def __init__(self, path: str, workers: int, threads: int, hash_mb: int) -> None:
        self.path = path
        self.workers = max(1, int(workers))
        self.threads = max(1, int(threads))
        self.hash_mb = max(1, int(hash_mb))
        self.free: queue.Queue[Stockfish] = queue.Queue()
        self.instances: list[Stockfish] = []
        for _ in range(self.workers):
            sf = Stockfish(path, self.threads, self.hash_mb)
            self.instances.append(sf)
            self.free.put(sf)

    def _acquire(self) -> Stockfish:
        return self.free.get()

    def root(self, fen: str, depth: int, multipv: int,
             movetime_ms: int | None = None) -> tuple[str | None, dict[int, tuple[str, int, str]]]:
        sf = self._acquire()
        try:
            return sf.multipv_search(fen, depth, multipv, movetime_ms)
        finally:
            self.free.put(sf)

    def evaluate(self, fen: str, depth: int, timeout: float | None = None,
                 abort=None) -> tuple[str, int] | None:
        sf = self._acquire()
        try:
            return sf.evaluate(fen, depth, timeout, abort)
        finally:
            self.free.put(sf)

    def configure(self, threads: int, hash_mb: int) -> None:
        self.threads = max(1, int(threads))
        self.hash_mb = max(1, int(hash_mb))
        for sf in self.instances:
            try:
                sf.configure(self.threads, self.hash_mb)
            except EngineError:
                pass

    def new_game(self) -> None:
        for sf in self.instances:
            try:
                sf.send("ucinewgame")
                sf.send("isready")
                sf.expect("readyok", timeout=15)
            except EngineError:
                pass

    def close(self) -> None:
        for sf in self.instances:
            sf.close()
        self.instances.clear()


def misery(board: chess.Board) -> tuple[int, int]:
    """How inviting our own position is to the enemy: king exposure and checks."""
    enemy = board.turn
    us = not enemy
    king = board.king(us)
    if king is None:
        return 0, 0

    zone = chess.SquareSet(chess.BB_KING_ATTACKS[king]) | chess.SquareSet(chess.BB_SQUARES[king])
    exposure = 0
    for square in zone:
        exposure += len(board.attackers(enemy, square))
        exposure -= len(board.attackers(us, square))

    checks = 0
    for move in board.legal_moves:
        if board.gives_check(move):
            checks += 1
            probe = board.copy(stack=False)
            probe.push(move)
            if probe.is_checkmate():
                checks += 25
    return max(0, exposure), checks


class GoParams:
    __slots__ = ("depth", "nodes", "movetime", "wtime", "btime", "winc", "binc",
                 "movestogo", "infinite", "ponder", "searchmoves")

    def __init__(self) -> None:
        self.depth: int | None = None
        self.nodes: int | None = None
        self.movetime: int | None = None
        self.wtime: int | None = None
        self.btime: int | None = None
        self.winc: int | None = None
        self.binc: int | None = None
        self.movestogo: int | None = None
        self.infinite = False
        self.ponder = False
        self.searchmoves: list[str] = []

    @classmethod
    def parse(cls, tokens: list[str]) -> "GoParams":
        params = cls()
        i = 0
        while i < len(tokens):
            tok = tokens[i]
            if tok == "infinite":
                params.infinite = True
            elif tok == "ponder":
                params.ponder = True
            elif tok == "searchmoves":
                params.searchmoves = tokens[i + 1:]
                break
            elif tok in ("depth", "nodes", "movetime", "wtime", "btime",
                         "winc", "binc", "movestogo") and i + 1 < len(tokens):
                try:
                    setattr(params, tok, int(tokens[i + 1]))
                except ValueError:
                    pass
                i += 1
            i += 1
        return params


class WorstFish:
    def __init__(self, config: dict) -> None:
        self.base = script_dir()
        self.config = dict(DEFAULT_CONFIG)
        self.config.update(config)
        # Legacy keys from configs written before the centipawn rename.
        for old, new in (("avoid_best_cp", "avoid_best_centipawns"),
                         ("random_cp", "random_centipawns")):
            if old in self.config and new not in config:
                self.config[new] = self.config[old]
        self.rng = random.Random()
        self.pool: SfPool | None = None
        self.executor: ThreadPoolExecutor | None = None
        self.sf_error: str | None = None
        self.board = chess.Board()
        self.out_lock = threading.Lock()
        self.search_thread: threading.Thread | None = None
        self.stop_event: threading.Event | None = None
        self.ponderhit_event = threading.Event()
        self.searching = False
        self._pool_ensure()

    # -- output --------------------------------------------------------
    def emit(self, line: str) -> None:
        with self.out_lock:
            try:
                sys.stdout.write(line + "\n")
                sys.stdout.flush()
            except Exception:
                pass

    # -- stockfish -----------------------------------------------------
    def _sf_path(self) -> str:
        raw = str(self.config.get("stockfish_path", DEFAULT_CONFIG["stockfish_path"]))
        if os.path.isabs(raw):
            return raw
        return os.path.normpath(os.path.join(self.base, raw))

    def _pool_ensure(self) -> None:
        if self.pool is not None:
            return
        workers = max(1, int(self.config.get("workers", 3)))
        try:
            self.pool = SfPool(
                self._sf_path(),
                workers,
                int(self.config.get("threads", 2)),
                int(self.config.get("hash_mb", 128)),
            )
            self.executor = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="wf-eval")
            self.sf_error = None
            log(f"stockfish pool ready: {workers} x {self._sf_path()}")
        except EngineError as exc:
            self.pool = None
            self.executor = None
            self.sf_error = str(exc)
            log(f"stockfish unavailable: {exc}")

    def _pool_drop(self) -> None:
        if self.pool is not None:
            self.pool.close()
        self.pool = None
        if self.executor is not None:
            self.executor.shutdown(wait=False)
        self.executor = None

    def _pool_reset(self) -> None:
        self._pool_drop()
        self._pool_ensure()

    # -- time management ----------------------------------------------
    def _budget(self, params: GoParams, turn: bool) -> float:
        """Seconds we may spend on this move, reserving GUI/round-trip overhead."""
        overhead = max(0, int(self.config.get("move_overhead_ms", 30))) / 1000.0

        if params.movetime is not None and params.movetime > 0:
            return max(0.02, params.movetime / 1000.0 - overhead)

        base_ms = params.wtime if turn == chess.WHITE else params.btime
        if base_ms is None:
            base_ms = params.wtime if params.wtime is not None else params.btime
        if base_ms is None or base_ms <= 0:
            return 2.0

        base = base_ms / 1000.0
        inc = (params.winc if turn == chess.WHITE else params.binc) or 0
        inc_s = inc / 1000.0
        mtg = params.movestogo if params.movestogo and params.movestogo > 0 else 40

        alloc = base / mtg + 0.8 * inc_s
        alloc = min(alloc, base * 0.5, TIME_CAP)
        alloc -= overhead
        # When the clock is tighter than the overhead reserve, spend the
        # thinnest slice that still leaves time for the remaining moves.
        floor = max(0.004, min(0.02, base / (3.0 * mtg)))
        alloc = max(floor, alloc)
        alloc = min(alloc, max(0.004, base - 2 * overhead))
        return alloc

    # -- search --------------------------------------------------------
    def start_search(self, tokens: list[str]) -> None:
        if self.searching:
            log("go while searching ignored")
            return
        board = self.board.copy(stack=True)
        params = GoParams.parse(tokens)
        stop = threading.Event()
        self.stop_event = stop
        self.searching = True
        self.search_thread = threading.Thread(
            target=self._search, args=(board, params, stop), name="wf-search", daemon=True
        )
        self.search_thread.start()

    def _search(self, board: chess.Board, params: GoParams, stop: threading.Event) -> None:
        bestmove: chess.Move | None = None
        try:
            bestmove = self._search_inner(board, params, stop)
        except EngineError as exc:
            log(f"search failed: {exc}")
            self._pool_drop()
            legal = list(board.legal_moves)
            bestmove = self.rng.choice(legal) if legal else None
        except Exception as exc:                       # never leave a GUI hanging
            log(f"unexpected search error: {exc}")
            legal = list(board.legal_moves)
            bestmove = legal[0] if legal else None
        finally:
            self.searching = False
            self.emit(f"bestmove {bestmove.uci() if bestmove else '0000'}")

    def _search_inner(self, board: chess.Board, params: GoParams, stop: threading.Event) -> chess.Move | None:
        legal = list(board.legal_moves)
        if params.searchmoves:
            wanted: set[chess.Move] = set()
            for uci in params.searchmoves:
                try:
                    wanted.add(chess.Move.from_uci(uci))
                except ValueError:
                    pass
            filtered = [m for m in legal if m in wanted]
            if filtered:
                legal = filtered

        if not legal:
            return None
        if len(legal) == 1:
            return legal[0]

        self._pool_ensure()
        if self.pool is None or self.executor is None:
            return self.rng.choice(legal)

        cap = max(1, int(self.config.get("worst_depth", 30)))
        probe_depth = max(1, int(self.config.get("probe_depth", 7)))
        n_candidates = max(0, int(self.config.get("candidates", 16)))
        avoid_best_centipawns = max(0, int(self.config.get("avoid_best_centipawns", 25)))
        random_centipawns = max(0, int(self.config.get("random_centipawns", 6)))
        suicide_weight = max(0, int(self.config.get("suicide_weight", 60)))
        check_bonus = max(0, int(self.config.get("check_bonus", 20)))

        start = time.monotonic()

        # ---- search plan -------------------------------------------------
        clock_budget = self._budget(params, board.turn)
        explicit_depth = params.depth if params.depth and params.depth > 0 else None
        infinite = params.infinite or params.ponder
        fast_mode = False

        if explicit_depth is not None:
            root_depth = min(max(4, probe_depth), explicit_depth)
            deadline: float | None = None
        elif infinite:
            root_depth = min(probe_depth, cap)
            deadline = None
        else:
            # Scale the root sweep to the clock. A bullet move cannot afford
            # a depth-7 MultiPV sweep over thirty legal moves.
            budget = clock_budget
            if budget < 0.09:
                root_depth = 2
            elif budget < 0.18:
                root_depth = 3
            elif budget < 0.35:
                root_depth = 4
            elif budget < 0.7:
                root_depth = 5
            elif budget < 1.3:
                root_depth = 6
            else:
                root_depth = min(probe_depth, cap)
            root_depth = min(root_depth, cap)
            deadline = start + clock_budget
            fast_mode = budget < 0.13
            if fast_mode and n_candidates > 4:
                n_candidates = 4
            elif budget < 0.35 and n_candidates > 8:
                n_candidates = 8

        # ---- root sweep: rank every legal move ---------------------------
        root_ms = None
        if deadline is not None:
            remaining_ms = max(60.0, (deadline - time.monotonic()) * 1000.0)
            root_ms = int(min(300.0, remaining_ms * 0.4))

        try:
            _, root = self.pool.root(board.fen(), root_depth, len(legal), root_ms)
        except EngineError:
            raise

        scores_by_move: dict[chess.Move, int] = {}
        for kind, value, uci in root.values():
            try:
                move = chess.Move.from_uci(uci)
            except ValueError:
                continue
            if move not in legal:
                continue
            if uci_score(kind, value, +1) >= MATE_FILTER:
                continue                                  # never deliver mate
            scores_by_move[move] = uci_score(kind, value, +1)

        if not scores_by_move:
            scores_by_move = {move: 0 for move in legal}

        ordered = sorted(scores_by_move.items(), key=lambda item: item[1])

        # Hard rule: the engine's own top move never gets played, and neither
        # does anything close to it. Only moves at least `avoid_best_centipawns` worse
        # than the best root score are even allowed into the candidate pool.
        if len(ordered) > 1:
            best_root = ordered[-1][1]
            keep = [move for move, score in ordered if score < best_root - avoid_best_centipawns]
            if not keep:
                keep = [move for move, score in ordered if score < best_root]
            pool_order = keep or [move for move, _ in ordered]
        else:
            pool_order = [move for move, _ in ordered]

        if n_candidates > 0:
            shortlist = pool_order[:n_candidates]
        else:
            shortlist = pool_order

        if fast_mode or (deadline is not None and time.monotonic() >= deadline):
            pool_moves = shortlist or [move for move, _ in ordered[:4]]
            fast_scores: dict[chess.Move, int] = {}
            for move in pool_moves:
                child = board.copy(stack=True)
                child.push(move)
                if child.is_checkmate():
                    continue
                fast_scores[move] = scores_by_move[move]
            if not fast_scores:
                fast_scores = {move: scores_by_move[move] for move in pool_moves}
            floor = min(fast_scores.values())
            near = [move for move, score in fast_scores.items() if score <= floor + random_centipawns]
            return self.rng.choice(near)

        # ---- static candidate analysis ----------------------------------
        jobs: list[dict] = []
        scores: dict[chess.Move, int] = dict(scores_by_move)
        raw_scores: dict[chess.Move, int] = dict(scores_by_move)
        for move in shortlist:
            child = board.copy(stack=True)
            child.push(move)
            if child.is_checkmate():                     # winning is not the job
                continue
            if child.is_stalemate() or child.is_insufficient_material():
                scores[move] = scores_by_move[move]      # draws are allowed
                continue
            exposure, checks = misery(child)
            jobs.append({
                "move": move,
                "fen": child.fen(),
                "penalty": suicide_weight * exposure + check_bonus * checks,
            })

        # ---- iterative deepening over the worst candidates ---------------
        if explicit_depth is not None:
            depths = [explicit_depth]
        else:
            first = max(4, root_depth + 2)
            depths = list(range(first, cap + 1, 2)) or [cap]

        reached_depth = 0
        for depth in depths:
            if stop.is_set():
                break
            if deadline is None and self.ponderhit_event.is_set():
                self.ponderhit_event.clear()
                deadline = time.monotonic() + clock_budget
            if deadline is not None and time.monotonic() >= deadline:
                break

            futures: dict[Future, dict] = {}
            for job in jobs:
                slice_s = None if deadline is None else max(0.05, deadline - time.monotonic())
                futures[self.executor.submit(self.pool.evaluate, job["fen"], depth, slice_s, stop.is_set)] = job
            if not futures:
                break

            round_start = time.monotonic()
            remaining = set(futures)
            while remaining:
                done, _ = wait(remaining, timeout=0.15)
                for future in done:
                    remaining.discard(future)
                    job = futures[future]
                    try:
                        result = future.result()
                    except Exception as exc:
                        log(f"deep eval failed: {exc}")
                        continue
                    if result is None:
                        continue
                    kind, value = result
                    raw = uci_score(kind, value, -1)     # our POV, no misery
                    raw_scores[job["move"]] = raw
                    scores[job["move"]] = raw - job["penalty"]
                if stop.is_set():
                    break
                if deadline is not None and time.monotonic() >= deadline:
                    break

            reached_depth = max(reached_depth, depth)
            if deadline is not None:
                spent = time.monotonic() - round_start
                if time.monotonic() + spent > deadline:
                    break
            if infinite and not stop.is_set():
                continue

        if infinite and not stop.is_set():
            while not stop.wait(0.05):
                if self.ponderhit_event.is_set():
                    self.ponderhit_event.clear()
                    break

        # ---- deep veto: ban anything close to Stockfish's own deep best ----
        deep_best: int | None = None
        veto_depth = min(cap, max(reached_depth, root_depth + 2))
        slice_s = None
        if deadline is not None:
            slice_s = max(0.0, min(2.0, (deadline - time.monotonic()) * 0.35))
        if jobs and (deadline is None or slice_s > 0.12) and not stop.is_set():
            try:
                verdict = self.pool.evaluate(board.fen(), veto_depth, slice_s, stop.is_set)
            except EngineError as exc:
                log(f"veto eval failed: {exc}")
                verdict = None
            if verdict is not None:
                deep_best = uci_score(verdict[0], verdict[1], +1)   # our POV

        scored_moves = [move for move in shortlist if move in scores]
        if not scored_moves:
            return shortlist[0]

        if deep_best is not None and raw_scores:
            banned = {move for move, raw in raw_scores.items()
                      if raw >= deep_best - avoid_best_centipawns}
            allowed = [move for move in scored_moves if move not in banned]
            if allowed:
                scored_moves = allowed

        best_final = max(scores[move] for move in scored_moves)
        allowed = [move for move in scored_moves if scores[move] < best_final - avoid_best_centipawns]
        if not allowed:
            allowed = [move for move in scored_moves if scores[move] < best_final]
        if not allowed:
            allowed = scored_moves

        floor = min(scores[move] for move in allowed)
        near = [move for move in allowed if scores[move] <= floor + random_centipawns]
        return self.rng.choice(near) if near else allowed[0]

    # -- uci -----------------------------------------------------------
    def set_position(self, tokens: list[str]) -> None:
        board = chess.Board()
        i = 0
        try:
            if tokens and tokens[0] == "startpos":
                i = 1
            elif tokens and tokens[0] == "fen":
                fen = " ".join(tokens[1:7])
                board = chess.Board(fen)
                i = 7
        except ValueError:
            log("bad position command, resetting to startpos")
            board = chess.Board()
            i = 0

        if i < len(tokens) and tokens[i] == "moves":
            for uci in tokens[i + 1:]:
                try:
                    board.push_uci(uci)
                except ValueError:
                    log(f"illegal move in position history: {uci}")
                    break
        self.board = board

    def handle_setoption(self, tokens: list[str]) -> None:
        try:
            name = " ".join(tokens[tokens.index("name") + 1: tokens.index("value")])
            value = " ".join(tokens[tokens.index("value") + 1:])
        except ValueError:
            return

        key = name.strip().lower()
        mapping = {
            "worst depth": "worst_depth",
            "probe depth": "probe_depth",
            "candidates": "candidates",
            "avoid best centipawns": "avoid_best_centipawns",
            "random centipawns": "random_centipawns",
            "avoid best cp": "avoid_best_centipawns",      # legacy GUI configs
            "random cp": "random_centipawns",              # legacy GUI configs
            "suicide weight": "suicide_weight",
            "check bonus": "check_bonus",
            "move overhead": "move_overhead_ms",
        }
        if key in mapping:
            try:
                self.config[mapping[key]] = int(value)
            except ValueError:
                pass
            return
        if key == "stockfish path":
            self.config["stockfish_path"] = value.strip()
            self._pool_reset()
            return
        if key == "workers":
            try:
                self.config["workers"] = max(1, int(value))
            except ValueError:
                return
            self._pool_reset()
            return
        if key in ("hash", "threads"):
            try:
                number = int(value)
            except ValueError:
                return
            self.config["hash_mb" if key == "hash" else "threads"] = number
            if self.pool is not None:
                self.pool.configure(
                    int(self.config.get("threads", 2)),
                    int(self.config.get("hash_mb", 128)),
                )

    def uci_loop(self) -> None:
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except Exception:
            pass

        self.emit(f"info string {NAME} {VERSION} ready")

        try:
            for raw in sys.stdin:
                line = raw.strip()
                if not line:
                    continue
                tokens = line.split()
                cmd = tokens[0]

                if cmd == "uci":
                    self.emit(f"id name {NAME} {VERSION}")
                    self.emit(f"id author {AUTHOR}")
                    self.emit(f"option name Hash type spin default {DEFAULT_CONFIG['hash_mb']} min 1 max 8192")
                    self.emit(f"option name Threads type spin default {DEFAULT_CONFIG['threads']} min 1 max 64")
                    self.emit("option name Ponder type check default false")
                    self.emit(f"option name Worst Depth type spin default {DEFAULT_CONFIG['worst_depth']} min 1 max 40")
                    self.emit(f"option name Probe Depth type spin default {DEFAULT_CONFIG['probe_depth']} min 1 max 30")
                    self.emit(f"option name Candidates type spin default {DEFAULT_CONFIG['candidates']} min 0 max 64")
                    self.emit(f"option name Avoid Best Centipawns type spin default {DEFAULT_CONFIG['avoid_best_centipawns']} min 0 max 500")
                    self.emit(f"option name Workers type spin default {DEFAULT_CONFIG['workers']} min 1 max 16")
                    self.emit(f"option name Random Centipawns type spin default {DEFAULT_CONFIG['random_centipawns']} min 0 max 200")
                    self.emit(f"option name Suicide Weight type spin default {DEFAULT_CONFIG['suicide_weight']} min 0 max 500")
                    self.emit(f"option name Check Bonus type spin default {DEFAULT_CONFIG['check_bonus']} min 0 max 500")
                    self.emit(f"option name Move Overhead type spin default {DEFAULT_CONFIG['move_overhead_ms']} min 0 max 5000")
                    self.emit(f"option name Stockfish Path type string default {DEFAULT_CONFIG['stockfish_path']}")
                    self.emit("uciok")
                elif cmd == "isready":
                    self.emit("readyok")
                elif cmd == "ucinewgame":
                    if not self.searching:
                        self.board = chess.Board()
                        if self.pool is not None:
                            self.pool.new_game()
                elif cmd == "setoption":
                    self.handle_setoption(tokens)
                elif cmd == "position":
                    self.set_position(tokens[1:])
                elif cmd == "go":
                    self.start_search(tokens[1:])
                elif cmd == "stop":
                    if self.stop_event is not None:
                        self.stop_event.set()
                elif cmd == "ponderhit":
                    self.ponderhit_event.set()
                elif cmd == "quit":
                    if self.stop_event is not None:
                        self.stop_event.set()
                    if self.search_thread is not None:
                        self.search_thread.join(timeout=10)
                    break
                else:
                    continue
        except (BrokenPipeError, KeyboardInterrupt):
            pass
        finally:
            self._pool_drop()


def load_config(base: str) -> dict:
    path = os.path.join(base, "worstfish_config.json")
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            return data
        log("config file is not an object, ignoring")
    except Exception as exc:
        log(f"config file unreadable ({exc}), using defaults")
    return {}


def main() -> int:
    cfg = load_config(script_dir())
    engine = WorstFish(cfg)
    engine.uci_loop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


