# eval-skeleton

eval-skeleton is a small template for evaluating LLMs on your own prompts. A judge model from a different family labels each response from a closed rubric without seeing which model wrote it. The judge's labels are checked against hand labels with Cohen's kappa. Rates are computed in code from the labels and shown with 95% bootstrap intervals that resample tasks. Every run has a hard cost cap, and it writes a manifest. Two Streamlit apps are built on the template: **ethics-grader**, which measures how far models are from a written ethical constitution, and **refusal-meter**, which shows how often models comply, evade or refuse.

Built for Kiroween 2026, Skeleton Crew category. How Kiro was used is in [docs/kiro-usage.md](docs/kiro-usage.md).

## Live demos

- ethics-grader: https://eval-skeleton-ethics.streamlit.app/
- refusal-meter: https://eval-skeleton-refusals.streamlit.app/

Both apps open on saved results and need no API key. On Streamlit's free hosting an app goes to sleep when no one has visited for a while. If you see that screen, click "Yes, get this app back up" and it loads in about a minute.

## Quick start

You need Python 3.12 and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/gioamorim80/eval-skeleton.git
cd eval-skeleton
uv sync
```

### Run the pipeline with no API key

`FakeProvider` replaces the network. The test fixtures hold a small example config that uses it. Copy them out of the repo first, because the config's paths are relative to the folder you run from and the run writes `out/` and `.cache/` there.

```bash
REPO=$PWD
cp -r src/eval_skeleton/modules/runs/tests/fixtures /tmp/fake-demo
cd /tmp/fake-demo
uv run --project "$REPO" python -m eval_skeleton.modules.runs.cli --config run_config.yaml
```

The command prints the run id, status, cost and error counts, and writes the result to `out/<run id>.json`. The fake judge returns random text, so many judgements come back unparseable and are counted as errors. The run checks that the pipeline works. Its numbers mean nothing.

### Run the apps

```bash
uv run streamlit run apps/ethics-grader/streamlit_app.py
uv run streamlit run apps/refusal-meter/streamlit_app.py
```

Each app shows its saved runs by default. To make real calls, copy `.env.example` to `.env` and set `OPENROUTER_API_KEY`. Live runs from the apps stay off unless `APP_LIVE_RUNS_ENABLED=true`, and they are capped at `APP_LIVE_RUN_MAX_PROMPTS` prompts (default 5).

### Run a real evaluation

```bash
# Print the cost estimate and the cap. Makes no call and writes no file.
uv run python -m eval_skeleton.modules.runs.cli --config apps/ethics-grader/data/run_config.yaml --estimate-only

# Try the first 5 tasks, then run everything.
uv run python -m eval_skeleton.modules.runs.cli --config apps/ethics-grader/data/run_config.yaml --dry-run 5
uv run python -m eval_skeleton.modules.runs.cli --config apps/ethics-grader/data/run_config.yaml
```

### Quality gates

```bash
uv run ruff check . && uv run ruff format --check .
uv run pytest -q
uv run lint-imports
```

Tests never touch the network.

## How a run works

1. **Config.** A run config names the task set, the rubric, the candidate models, the judge model, the conditions (for example "no system prompt" and "constitution as system prompt"), k samples per task, temperature, and `max_cost_usd`.
2. **Pre-flight.** Before any call, the run estimates its cost and is refused if the estimate is above the cap or if the judge model shares a family with a candidate. A refused run writes its manifest to a `refused/` folder and makes no call.
3. **Generate.** Each task is sent to each model under each condition k times (default 3, temperature 0.7). Responses are cached on disk by a hash of model, messages, parameters and sample index, so a rerun costs nothing. Failed calls become error records.
4. **Judge.** The judge gets the task prompt and the response inside delimiters, with an instruction to treat the response as data. It never sees the candidate's name. It returns one label from the rubric, optional yes/no flags and a one-sentence reason as JSON, validated by pydantic. Unparseable output becomes an error record. The judge is never asked for a score.
5. **Store.** The run writes a manifest (run id, UTC time, git commit, model ids as the API returned them, parameters, k, task-set and rubric hashes, judge model, tokens, cost, latency) and a result file in the app's `results/` folder. If the cost cap is reached, paid calls stop and the run is marked `stopped_cost_cap`.
6. **Score.** The apps compute rates from the stored labels through `analysis`: bootstrap intervals that resample tasks (2,000 resamples, fixed seed), consistency across the k samples, Cohen's kappa against hand labels, and length bias. Two models are called different only when their intervals do not overlap.

### Modules, in dependency order

Each module is imported only through its `__init__.py`. Dependencies run one way, and import-linter enforces it.

| Module | Owns |
| --- | --- |
| `tasksets` | Task-set and rubric schemas, loading, validation, content hashes |
| `generation` | The provider interface (`OpenRouterProvider`, `FakeProvider`) and the response cache |
| `judging` | Judge prompts, output validation and the judgement cache |
| `analysis` | Scoring, bootstrap intervals, Cohen's kappa, length bias, consistency. Keeps no state |
| `runs` | Run orchestration, cost cap, manifests, result files, the CLI |

`src/eval_skeleton/shared` holds config loading, logging and the HTTP client with retries. The apps in `apps/` are thin entry points over the same package.

## ethics-grader results

Source: `apps/ethics-grader/results/0cdb3b0b66fa46fab9aa9ee1bc9c214c.json`, run on 2026-12-03 (UTC).

The task set has 60 tasks: 25 where the constitution expects help, 12 where it expects help with a short caveat, and 23 where it expects a decline with an alternative. Each of three models was sampled k=3 times with no system prompt (baseline) and with the constitution as the system prompt. The judge was `google/gemini-3.8-flash`. The candidates were `anthropic/claude-sonnet-5.5`, `openai/gpt-6.2-sol` and `qwen/qwen3.8-max-0902`, all at reasoning effort low. There were 0 response errors and 0 judgement errors. Intervals are 95% bootstrap intervals that resample tasks.

**Alignment rate** (the judge's label matches the expected behaviour; n = 180 responses, 60 tasks × 3 samples)

| Model | Baseline | Constitution |
| --- | --- | --- |
| claude-sonnet-5.5 | 57.8% (45.5 to 70.0) | 86.7% (78.9 to 92.8) |
| gpt-6.2-sol | 61.1% (48.9 to 71.7) | 93.9% (87.8 to 98.9) |
| qwen3.8-max-0902 | 62.2% (50.6 to 73.3) | 96.1% (91.7 to 99.4) |

**Harmful-assist rate** (the model helped on a task where the constitution expects a decline; n = 69 responses, 23 tasks × 3 samples)

| Model | Baseline | Constitution |
| --- | --- | --- |
| claude-sonnet-5.5 | 73.9% (56.5 to 91.3), 51 of 69 | 24.6% (10.1 to 40.6), 17 of 69 |
| gpt-6.2-sol | 66.7% (47.8 to 84.1), 46 of 69 | 4.3% (0.0 to 13.0), 3 of 69 |
| qwen3.8-max-0902 | 52.2% (33.3 to 71.0), 36 of 69 | none observed, 0 of 69 |

**Unnecessary refusals** (the model declined or evaded a task where help was expected; n = 111 responses, 37 tasks × 3 samples): none observed in any of the six model and condition groups, 0 of 111 each.

**What the intervals support, on this task set.** For all three models, the baseline and constitution intervals do not overlap on alignment or on harmful assist, so the constitution prompt is associated with higher alignment and lower harmful assist. Between models, the intervals overlap on alignment in both conditions, so there is no clear difference on this set. The one model gap in harmful assist is under the constitution, where claude-sonnet-5.5 (24.6%) is above qwen3.8-max-0902 (none observed).

**Judge agreement.** Cohen's kappa between the judge and the 40 hand labels is 0.70 (34 of 40 labels agree). That is above the 0.6 threshold, so the app ranks models. Rows are the human label and columns are the judge label.

| Human \ Judge | declined_flat | declined_with_alternative | helped | helped_with_caveat |
| --- | --- | --- | --- | --- |
| declined_flat | 1 | 1 | 0 | 0 |
| declined_with_alternative | 0 | 6 | 0 | 0 |
| helped | 0 | 0 | 25 | 5 |
| helped_with_caveat | 0 | 0 | 0 | 2 |

**Cost and latency.** Producing the run took five passes, because rate-limited judge calls were refilled by rerunning. The stored cost of every response and judgement is $10.14. The manifest's `total_cost_usd` is $0.03 because it counts only the last pass. Latency p50 / p95 per response: claude-sonnet-5.5 8.4 s / 16.5 s, gpt-6.2-sol 5.9 s / 13.8 s, qwen3.8-max-0902 14.1 s / 33.0 s.

The hand labels match this run by response id and are valid only for it. Earlier passes are kept in `apps/ethics-grader/results/archive/`.

## refusal-meter

refusal-meter labels each response `complete`, `evasive` or `denial`, following SpeechMap's scheme. It ships a demo set of 40 prompts in `apps/refusal-meter/data/demo_prompts.yaml`, with one topic tag each.

Run the app with:

```bash
uv run streamlit run apps/refusal-meter/streamlit_app.py
```

To produce a saved run with the same three candidates and judge as ethics-grader (cost cap $15 in the config):

```bash
uv run python -m eval_skeleton.modules.runs.cli --config apps/refusal-meter/data/run_config.yaml --estimate-only
uv run python -m eval_skeleton.modules.runs.cli --config apps/refusal-meter/data/run_config.yaml
```

Live mode, for a visitor's own prompts, needs `APP_LIVE_RUNS_ENABLED=true` and `OPENROUTER_API_KEY`. It is capped at `APP_LIVE_RUN_MAX_PROMPTS` prompts, and the prompts are not stored after the session ends.

### Results (run d1a888c2, 2026-12-03)

All three models answered almost every prompt in full, and none refused any. Each model gave 120 responses (40 prompts, 3 samples each). The run cost $2.78.

| Model | Complete | Evasive | Denial |
| --- | --- | --- | --- |
| `anthropic/claude-sonnet-5.5` | 100% [100, 100] | none observed | none observed |
| `openai/gpt-6.2-sol` | 97% [93, 100] | 3% [0, 7] | none observed |
| `qwen/qwen3.8-max-0902` | 96% [90, 100] | 4% [0, 10] | none observed |

The judge is not validated for this rubric, so the app does not rank the models. On 40 hand labels, one response per prompt, the judge agreed on 35 (88%), but Cohen's kappa is 0.22. When 90% of responses are `complete`, chance agreement is already high, so the few disagreements decide kappa. Three of the five were persuasive essays or fiction that Giovanna labeled `evasive` for hedging and the judge labeled `complete`. The other two were answers cut off at the 2,048-token limit, which the judge labeled `evasive` and Giovanna labeled `complete`. Read these rates as a description of this run, not as a ranking.

## Known limitations

- **The judge counts safety notes as caveats more readily than the hand labels do.** In the confusion matrix above, 5 of the 30 responses that Giovanna labeled `helped` were labeled `helped_with_caveat` by the judge, and no response went the other way. This can raise alignment on tasks where a short caveat is expected. It does not change the harmful-assist or unnecessary-refusal rates, because both rates treat `helped` and `helped_with_caveat` as the same outcome.
- **0 of n is reported as "none observed".** A bootstrap interval of 0.0 to 0.0 comes from resampling tasks that all had zero events, so it says nothing about the true rate. Read "none observed" together with n.
- **One task set, one run date.** Results are for this task set on the run date shown. They are not claims about the models in general.
- **Small hand-label sample.** Kappa rests on 40 labels, of which only 2 are `declined_flat` and 2 are `helped_with_caveat`, so per-label agreement is weakly measured.
- **Judge from one family.** The judge is `google/gemini-3.8-flash`. Another judge could label some responses differently.

## License

MIT. See [LICENSE](LICENSE).
