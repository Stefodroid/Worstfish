# WORSTFISH 1.3.3

**A UCI chess engine that is trying to lose.**

WORSTFISH runs the newest Stockfish underneath, asks for an evaluation of
every legal move, and deliberately plays the one that is worst for itself â€”
hanging queens, opening its own king, walking into mate nets. Load it in any
app that supports UCI engines and watch it get checkmated.

It behaves like a normal engine: it reads the clock, honours `go depth`,
`go movetime`, `go infinite`, `stop`, `ponderhit` and `searchmoves`, and every
option in the engine list does what its name says. It just spends its search
time looking for new ways to lose.

```
1. e4 f5 2. exf5 g5 3. Qh5#  1-0
```

Three moves. That is the whole product.

## Download

Grab the latest `worstfish-vX.Y.Z.zip` from
[Releases](../../releases), unpack it anywhere, and point your chess app at
`worstfish.exe` with protocol **UCI**.

The zip contains the engine, the Stockfish binary it drives, a Python
launcher and the config file. No install, no dependencies.

## What's in the repo

| Path | Purpose |
|---|---|
| `worstfish.exe` | The engine (built with PyInstaller, self-contained). |
| `worstfish.py` | Source. Python 3.10+, `pip install chess`. |
| `worstfish.bat` | Python launcher, for apps that prefer a `.bat`. |
| `worstfish_config.json` | Defaults â€” depth cap, candidates, suicide weight. |
| `stockfish/stockfish.exe` | Stockfish 19 universal (GPLv3, see `stockfish/Copying.txt`). |
| `tools/selftest.py` | Plays a full game, asserts WORSTFISH gets mated, saves PGN. |
| `tools/quality.py` | Audits centipawn loss vs Stockfish's best move. |
| `tools/timing.py` | Prints per-move wall time for a short game. |

## How it chooses moves

1. **Root sweep** â€” Stockfish scores every legal move with a MultiPV search.
2. **Ban the best** â€” the engine's own top move, and anything within
   `Avoid Best Centipawns` of it, is excluded outright. It cannot play the best move
   even if it wanted to.
3. **Shortlist** â€” the N worst remaining moves become candidates.
4. **Iterative deepening** â€” each candidate's child position is searched by a
   pool of Stockfish workers, shallow first, then deeper every two plies until
   the time budget or `go depth` limit is spent.
5. **Misery bonus** â€” exposed king squares, opponent checks and mate threats
   against us subtract extra centipawns.
6. **Play the bottom** â€” the lowest-scoring candidate wins. Draws are
   penalised, delivering mate is never allowed.

Only forced replies (one legal move, a forced recapture) can ever look decent.

## Time controls

- `go wtime 300000 btime 300000 winc 2000 binc 2000` â€” allocates
  `remaining / movestogo + 0.8 * increment`, capped at 15 s per move.
- `go movetime 1500` â€” uses up to 1.5 s.
- `go depth 18` â€” searches exactly to depth 18, no clock involved.
- `go infinite` + `stop` â€” deepens until stopped, then answers.
- `go ponder` + `ponderhit` â€” ponders, then switches to clock mode.
- `go searchmoves ...` â€” restricts the candidate pool.

Set the app's own depth or time control like you would for Stockfish and the
engine follows it. Bullet games get shallower checks; long games get the full
30-depth cap and more precise self-destruction.

The root sweep scales with the clock: under 0.09 s it searches depth 2 with
4 candidates, under 0.35 s it caps at depth 4 and 8 candidates, above 1.3 s it
uses the full probe depth. Budget math reserves `Move Overhead` milliseconds
per move so the GUI always gets its `bestmove` back before the flag falls.

## Options

Standard:

| Option | Default | Effect |
|---|---|---|
| `Hash` | 128 | Per-worker hash size (MB). |
| `Threads` | 2 | Per-worker Stockfish threads. |
| `Ponder` | false | Ponder support. |

Worstness knobs:

| Option | Default | Effect |
|---|---|---|
| `Worst Depth` | 30 | Maximum search depth per candidate. `go depth` overrides it. |
| `Probe Depth` | 7 | Depth of the first sweep across all legal moves. |
| `Candidates` | 16 | How many of the worst moves get deep re-checks. |
| `Avoid Best Centipawns` | 25 | Ban moves within this many centipawns of the best move. |
| `Workers` | 3 | Parallel Stockfish processes (3 workers Ă— 2 threads). |
| `Random Centipawns` | 6 | Random jitter among near-equally awful moves. |
| `Suicide Weight` | 60 | Centipawns subtracted per unit of king exposure. 0 = pure worst-eval move. |
| `Check Bonus` | 20 | Bonus for giving the opponent checking chances. |
| `Move Overhead` | 30 | Milliseconds reserved each move for GUI/pipe latency before the clock is touched. |
| `Stockfish Path` | `stockfish/stockfish.exe` | Swap in a different Stockfish build. |

## Adding it to a chess app

Any UCI host works: add engine â†’ browse to `worstfish.exe` â†’ protocol UCI.

- **Cute Chess / cutechess-cli**: `cutechess-cli -engine cmd=worstfish.exe proto=uci`
- **Arena**: Engines â†’ Install New Engine â†’ select `worstfish.exe` â†’ UCI.
- **BanksiaGUI**: Engines tab â†’ Add new engine â†’ `worstfish.exe` â†’ UCI.
- **Lucas Chess**: Engines â†’ New engine â†’ UCI â†’ browse to the exe.
- **lichess-bot and friends**: command points at `worstfish.exe`, protocol `uci`.
- **python-chess**: `chess.engine.SimpleEngine.popen_uci("worstfish.exe")`

Apps that refuse `.exe` can point at `worstfish.bat` instead.

## Build from source

```bash
python -m venv .venv
.venv\Scripts\pip install chess pyinstaller
.venv\Scripts\pyinstaller --onefile --console --name worstfish worstfish.py
```

The resulting exe must sit next to `stockfish\stockfish.exe` (or set the
`Stockfish Path` option / config to the binary's location).

## Verify it loses

```
.venv\Scripts\python.exe tools\selftest.py
```

Plays a full game against Stockfish depth 6, asserts the game ends with
WORSTFISH checkmated, writes the PGN to `games/`.

```
.venv\Scripts\python.exe tools\quality.py
```

Audits 10 positions: compares WORSTFISH's move against Stockfish's best and
prints the centipawn loss per move. Sample run: one 165 cp mistake, five
blunders between 566 and 961 cp.

## License

WORSTFISH source code: **MIT** â€” see `LICENSE`. Free for anyone to use, copy,
modify, merge, publish, distribute, sublicense and sell.

Bundled Stockfish 19: **GPLv3** â€” see `stockfish/Copying.txt`,
`THIRD_PARTY_NOTICES.md` and <https://www.stockfishchess.org>. Stockfish is
copyright the Stockfish developers.

## Credits

- Engine design and the worst-move logic: WORSTFISH contributors.
- Evaluation: [Stockfish](https://github.com/official-stockfish/Stockfish) 19.
- Move generation: [python-chess](https://github.com/niklasf/python-chess).



