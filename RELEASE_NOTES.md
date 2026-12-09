# WORSTFISH 1.3.2

Stockfish, but it plays the worst moves.

## Features added

- Draws are now treated as a loss: threefold repetition, fifty-move claims, stalemate and insufficient material are penalised by 3000 cp in both the fast and deep search paths.

## Bugfixes

- Bullet/fast path now applies the same repetition/50-move guard as the deep path, so shuffling into a draw is no longer free.
- Rebuilt from the latest source.
