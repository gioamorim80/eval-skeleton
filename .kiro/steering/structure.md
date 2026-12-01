# Structure

Tier: modular monolith (see the modular-architecture skill). One package with five modules; two Streamlit apps compose them. The apps are thin entry points over the same package, so this repo uses one `src/` package rather than a uv workspace. Splitting anything into its own service needs evidence and Giovanna's OK.

```
eval-skeleton/
  apps/
    ethics-grader/
      streamlit_app.py     # wiring and UI only, no business logic
      data/                # constitution.md, tasks.yaml, rubric.yaml, human_labels.jsonl
      results/             # saved runs, committed, shown by default
    refusal-meter/
      streamlit_app.py
      data/                # demo_prompts.yaml, rubric.yaml, human_labels.jsonl
      results/
  src/eval_skeleton/
    modules/
      tasksets/            # __init__.py (public API), core/, tests/
      generation/
      judging/
      analysis/
      runs/
    shared/
      config/  logging/  http/   # technical capability only
  docs/decisions.md
  pyproject.toml  requirements.txt  .env.example
```

## Modules

Names in the public API column are a starting point; a spec's design may rename them but not move the boundaries.

| Module | Owns | Public API (`__init__.py`, `__all__`) | May import |
| --- | --- | --- | --- |
| tasksets | task-set and rubric schemas, loading, validation, content hashes | `TaskSet`, `Task`, `Rubric`, `load_taskset`, `load_rubric`, `python -m eval_skeleton.modules.tasksets.validate <file>` | shared |
| generation | the provider interface, response cache under `.cache/generation/` | `ModelProvider` (Protocol), `OpenRouterProvider`, `FakeProvider`, `Response`, `generate` | tasksets, shared |
| judging | judge prompts, judgement cache under `.cache/judging/` | `Judge` (Protocol), `RubricJudge`, `Judgement`, `judge` | tasksets, generation, shared |
| analysis | nothing persistent | `score`, `bootstrap_ci`, `cohens_kappa`, `agreement_report`, `length_bias` | tasksets, judging, shared |
| runs | run orchestration, manifests, result files in each app's `results/` | `RunConfig`, `RunManifest`, `RunResult`, `execute_run`, `load_run` | all modules above, shared |

## Rules

- Import another module only through its `__init__.py`. Never import another module's `core/`. import-linter enforces both.
- Dependency order is one way: tasksets → generation → judging → analysis → runs. No cycles.
- `shared` holds technical capability only (config loading, logging setup, HTTP client with retries). No business rules.
- Apps import public APIs only and hold no business logic.
- Each module's tests run on their own, with `FakeProvider` instead of the network.
- Types that cross modules are pydantic models exported by the module that owns them.
- No module reads another module's cache or files directly.
