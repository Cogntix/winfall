# Contributing to WinFall

Thanks for helping. A few short rules keep things easy for everyone.

## Reporting a bug

Open an issue with:
- your Windows version,
- your model provider,
- what you said or typed, and what happened.

The step log in `%LOCALAPPDATA%\WinFall\runs\*.jsonl` helps a lot. Remove anything private before attaching it.

## Sending a change

1. Fork the repo and create a branch from `main`.
2. Set up: `python -m pip install -e ".[dev]"`
3. Make your change. Add or update a test in `tests/` when behaviour changes.
4. Run `python -m pytest -q` and `python -m pyflakes winfall`.
5. Open a pull request that explains what changed and why.

## Ground rules

- Never commit API keys, certificates or signing keys.
- Safety first: anything that sends, deletes, pays or types a password must go through the gate in `winfall/safety.py`.
- Keep the user's data on the user's PC. Add no telemetry.

By contributing you agree that your contribution is licensed under the MIT licence.
