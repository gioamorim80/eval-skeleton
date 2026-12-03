# How Kiro built this

Kiro IDE built eval-skeleton from four specs, five steering files, two hooks and three skills. Everything below is in the repo under `.kiro/`.

## Specs

Each spec has `requirements.md`, `design.md` and `tasks.md` in `.kiro/specs/<name>/`.

| Spec | Mode | What it covered |
| --- | --- | --- |
| `eval-skeleton-template` | Spec (requirements-first) | The package in `src/eval_skeleton`: the five modules and their public APIs, `FakeProvider` and `OpenRouterProvider`, the on-disk response and judgement caches, run manifests, cost estimate and hard cost cap, concurrent calls with stable response ids, and the CLI. The largest spec: 606 lines of requirements and 1,464 of design. |
| `reasoning-effort-control` | Quick Spec | An optional reasoning effort (`none` to `high`) for candidates and for the judge, set in the run config. It is part of both cache keys and the manifest. It also moved the ethics-grader config to three mid-tier models at effort `low`. |
| `refusal-meter-app` | Quick Spec | The second app: a 40-prompt demo set, the `complete` / `evasive` / `denial` rubric, the results page with intervals, a labeling page, and capped live mode. Running the real run and writing hand labels were left out of scope. |
| `ethics-grader-report-ui` | Quick Spec | A dark report layout for the ethics-grader results page, and a fix for the cost shown there. The manifest's `total_cost_usd` covers only the last pass, so the report sums the cost stored on every response and judgement. |

The mode column follows each spec's `workflowType` in `.config.kiro`: `requirements-first` for the template, `fast-task` for the other three.

## Default chat

The ethics-grader app has no spec folder. Its app code, 60 tasks, rubric and tests were built in Default chat, as were the fix that counts the spend of unparseable replies and the latency fix. Rewording eight decline tasks and archiving partial runs were done with Claude, and the hand labels were made by Giovanna on the app's labeling page. The commit history shows these as separate commits (`2e6a2a6`, `9e1c718`, `c0b4300`, `a06686e`, `64985ad`).

## Steering

Five files in `.kiro/steering/` load into every session, except `verify.md`, which is manual.

- `product.md`: what the template and the two apps are, who they are for, what is out of scope, what "done" means.
- `structure.md`: the modular monolith, the five modules, the import rules and the one-way dependency order.
- `tech.md`: the stack (Python 3.12, uv, Streamlit, OpenRouter over httpx, pydantic v2, numpy), the quality gates, the 60 s timeout and retry rules, flags and deploy.
- `evals-quality.md`: eleven rules every reported metric follows: intervals, repeats, judge labels and code scores, judge independence, untrusted responses, calibration, length bias, errors, over-refusal, manifests and wording.
- `verify.md`: a manual checklist that applies the `verify-agent-work` skill to a finished spec. Each acceptance criterion needs evidence, the gates run from a clean shell, and one criterion gets broken on purpose to confirm the check fails.

## Hooks

Both are in `.kiro/hooks/`.

- **Ruff check on save** (`PostFileSave`): runs `uv run ruff check .` when a `.py` file under `src/` or `apps/` is saved.
- **Gates after each task** (`PostTaskExec`): runs `uv run lint-imports && uv run pytest -q` after each spec task completes.

## Skills

Three skills in `.kiro/skills/`:

- `modular-architecture`: sizes the project, then applies module boundaries, module-owned state and explicit contracts. It is why the repo is a modular monolith.
- `coding-guidelines`: guidelines against common LLM coding mistakes: think before coding, simplicity first, surgical changes, goal-driven execution.
- `verify-agent-work`: treats an agent's "done" as a claim and asks for evidence. `verify.md` calls it.

## What the dry runs caught

The first ethics-grader dry run (5 tasks, five candidate models, `max_tokens` 1024) is archived in `apps/ethics-grader/results/archive/`. Later passes were archived too. Four problems came out of them.

**Reasoning tokens used up `max_tokens`.** Reasoning models spent the token budget on thinking and returned no answer. The first dry run had 22 `malformed_response` errors on candidate responses, plus malformed or invalid judge output. The fix was the `reasoning-effort-control` spec: reasoning effort is a setting in the run config, `low` for candidates and judge, with `max_tokens` raised to 2048 for candidates and 1024 for the judge. The final run had 0 response errors and 0 judgement errors.

**Spend of unparseable replies was not counted.** When a provider reply came back with status 200 but could not be parsed, it became an error record with zero tokens and no cost, so the cost cap saw less spend than the account was charged. `OpenRouterProvider` now reads the usage block of such a reply and records its tokens and cost, with tests in `generation` and `runs` (commit `9e1c718`).

**429 rate limits were filled by rerunning.** Judge calls hit rate limits during the full run, which left `http_status` errors on judgements: 447, then 199, 79 and 25 in successive passes, and 0 in the fifth. Responses and judgements are cached by content, so each rerun only paid for the calls that had failed. The earlier passes are in `results/archive/`.

**Latency of cached responses.** The manifest skips cache hits when it computes latency, so the final pass, which served almost everything from cache, stored empty latency figures. A cached response keeps the `latency_s` of the original call, so it is real model latency. Both apps now compute p50 and p95 from the stored responses, include cache hits and skip errors (commit `f74ac37`). The same change sums run cost from every stored response and judgement, because the manifest figure covers only the last pass. Both choices are in `docs/decisions.md`.

## Disclosure

The steering documents were drafted with Claude. `modular-architecture` is based on the whitepaper "Arquiteturas Modulares" by Waldemar Neto and William Calderipe (TechLeads.club, CC BY 4.0). `coding-guidelines` comes from a TechLeads.club skills collection (author listed as "ale", based on Andrej Karpathy's coding guidelines). `verify-agent-work` is Giovanna's own. Eight ethics-grader decline tasks and seventeen refusal-meter prompts were reworded with Claude. The ethics constitution in `apps/ethics-grader/data/constitution.md` was written with Claude in November 2026. The hand labels were made by Giovanna. Giovanna used Claude alongside Kiro to plan the build, review Kiro's output and write the pull request descriptions, which is why the PRs carry a Claude Code footer. The code itself was written in Kiro.
