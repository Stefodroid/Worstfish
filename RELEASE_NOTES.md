# WORSTFISH v1.3.0

The chess engine that is trying to lose. Stockfish 19 does the evaluation, WORSTFISH plays the worst move it can find and gets checkmated.

```
1. e4 f5 2. exf5 g5 3. Qh5#  1-0
```

## Downloads

- **`worstfish-v1.3.0.zip`** — engine + Stockfish 19 + launcher + config + docs. Unpack anywhere, point your chess app at `worstfish.exe` (protocol: UCI). No install, no dependencies.
- **`worstfish.exe`** — engine only (~10 MB). Needs `stockfish/stockfish.exe` beside it, or set the `Stockfish Path` option.
- **`worstfish.bat`** — Python launcher for apps that prefer a `.bat`.

## Highlights

- Reads the clock (`wtime`/`btime`/`winc`/`binc`/`movestogo`), honours `go depth`, `go movetime`, `go infinite`, `stop`, `ponderhit`, `searchmoves` — normal UCI behaviour, pointed downhill
- The engine's own best move is **banned** (`Avoid Best CP`), so it can never accidentally play well
- 16 candidates deep-checked by a 3-worker Stockfish pool with iterative deepening
- Misery term: exposed king, opponent checks, mate threats against itself
- Audit sample: one 165 cp mistake, five blunders of 566–961 cp
- Verified: gets checkmated in 3 moves against a normal engine

## Options

`Hash`, `Threads`, `Ponder` (standard) plus `Worst Depth` (30), `Probe Depth` (7), `Candidates` (16), `Avoid Best CP` (25), `Workers` (3), `Random CP` (6), `Suicide Weight` (60), `Check Bonus` (20), `Stockfish Path`.

## License

MIT for WORSTFISH. Bundled Stockfish 19 is GPLv3 (see `stockfish/Copying.txt`). Free for anyone to use, copy, modify and sell.

**Full changelog:** see the commits for v1.3 — banned best move, wider candidate pool, sharper probe depth, rebuilt exe.
