# Contributing

1. Pick an issue (see `docs/wave-issues.md`) and comment on it before starting.
2. Keep pull requests focused and use Conventional Commit messages (`feat:`, `fix:`, `test:`, `docs:`).
3. Add or update tests, then run `ruff format --check .`, `ruff check .` (ruff 0.17.6) and
   `python -m unittest discover -s tests -t .`.
4. If model behaviour changes, run `python -m sim.report` and commit the new report; CI checks it matches.
5. Use only the standard library unless an issue says otherwise.
6. Open the PR with `Closes #<issue>`.
