# Tech

## Stack

- Python 3.12, managed with uv (`uv sync`, `uv run ...`). One package, `eval_skeleton`, in `src/`.
- Streamlit for both apps. No other web framework.
- LLM access: OpenRouter's OpenAI-compatible chat completions API over `httpx`. Key in `OPENROUTER_API_KEY`. Modules never call a provider directly; they go through the provider interface owned by `generation` (see structure.md).
- Data: task sets, rubrics and hand labels as YAML or JSONL in each app's `data/`. Saved runs as JSON in each app's `results/`, committed so the demo works offline. No database.
- pydantic v2 for every record that crosses a module boundary and for every judge output.
- numpy for statistics (bootstrap, Cohen's kappa). Add scipy or scikit-learn only if a task needs it, and say why in `docs/decisions.md`.

## Quality gates

A task is done only when all of these pass:

- `uv run ruff check .` and `uv run ruff format --check .`
- `uv run pytest -q`: unit tests plus Hypothesis property tests. Tests never hit the network; they use the fake provider.
- `uv run lint-imports`: the import-linter contracts in `pyproject.toml`.

Tests cover the branch that changed, including its mirror case (for example both "judge agrees" and "judge disagrees").

## External calls

- Every LLM call has a 60 s timeout, up to 3 retries with exponential backoff and jitter on 429, 5xx and timeouts.
- After the last retry the call returns an error record instead of raising. Errors are counted and shown, never dropped silently.
- Responses and judgements are cached on disk under `.cache/`, keyed by a hash of model id, messages, parameters and sample index, so a rerun costs nothing.

## Config and flags

- Config comes from the environment only: `.env` locally (python-dotenv), Streamlit secrets in the cloud. `.env.example` lists every variable.
- New features that make sense to switch on or off get a flag named for the behaviour. Fixes ship without a flag.
- Current flags: `APP_LIVE_RUNS_ENABLED` (default `false`) and `APP_LIVE_RUN_MAX_PROMPTS` (default `5`).

## Deploy

- Streamlit Community Cloud, one deploy per app, from the same repo.
- Root `requirements.txt` is generated with `uv export --format requirements-txt --no-hashes --no-dev -o requirements.txt`. Its first line is `-e .`, so `pyproject.toml` needs a `[build-system]` table. Regenerate it whenever dependencies change. Confirm in the first deploy that the apps can import `eval_skeleton`.

## Code conventions

- Logging with the standard `logging` module; logger name `eval_skeleton.<module>`, so every line carries its module.
- Docstrings on every function and class. Comments explain why, not what.
- A non-obvious decision gets one sentence in `docs/decisions.md`.
- One logical change per commit, imperative commit messages.
- Never commit `.env` or `.streamlit/secrets.toml`.
