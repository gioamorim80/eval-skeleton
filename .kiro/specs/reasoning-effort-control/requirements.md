# Requirements Document

## Introduction

This feature adds optional reasoning control to the eval-skeleton template. A run can set a reasoning effort for candidate models and a separate reasoning effort for the judge model. Each setting is one of `none`, `minimal`, `low`, `medium` or `high`, or is unset, in which case the provider default applies. The setting travels in the generation parameters, so it is part of the generation and judgement cache keys, and it is recorded in the run manifest. The ethics-grader run configuration is updated to new candidate and judge models with reasoning effort `low`. The feature is optional and unset by default, so it ships without a separate flag.

## Glossary

- **Run_Config**: The `RunConfig` pydantic model in the `runs` module that holds the settings of a run. It forbids unknown fields.
- **Reasoning_Effort**: A value from the closed set `none`, `minimal`, `low`, `medium`, `high`.
- **Unset**: The state in which no Reasoning_Effort is given, represented as `None`. The provider default applies.
- **Generation_Params**: The `GenerationParams` pydantic model in the `generation` module that holds model call parameters.
- **OpenRouter_Provider**: The `OpenRouterProvider` class in the `generation` module that sends chat completion requests to OpenRouter.
- **Fake_Provider**: The `FakeProvider` class in the `generation` module used by tests instead of the network.
- **Generation_Cache**: The on-disk response cache owned by the `generation` module.
- **Judgement_Cache**: The on-disk judgement cache owned by the `judging` module.
- **Cache_Key**: The hash that identifies a cached response or judgement.
- **Judge**: The `RubricJudge` in the `judging` module, which calls the judge model with Generation_Params.
- **Run_Manifest**: The `RunManifest` pydantic model in the `runs` module that records the settings and results metadata of a run.
- **Manifest_Builder**: The code in `runs/core/manifest.py` that creates a Run_Manifest.
- **Cost_Estimator**: The code in `runs/core/cost.py` that estimates run cost before any call is made.
- **Ethics_Config**: The file `apps/ethics-grader/data/run_config.yaml`.
- **Ethics_App**: The Streamlit app in `apps/ethics-grader`.
- **Live_Mode**: The mode in which a visitor runs their own prompts, implemented in `apps/ethics-grader/live.py` and the refusal-meter app.
- **Saved_Run**: A run result file committed under an app's `results/` directory.
- **Quality_Gates**: `uv run ruff check .`, `uv run ruff format --check .`, `uv run pytest -q` and `uv run lint-imports`.

## Requirements

### Requirement 1: Reasoning fields in the run config

**User Story:** As an AI engineer, I want to set a reasoning effort for candidates and for the judge in the run config, so that I can control reasoning cost and latency per role.

#### Acceptance Criteria

1. THE Run_Config SHALL provide an optional field `reasoning_effort` that accepts a Reasoning_Effort or Unset.
2. THE Run_Config SHALL provide an optional field `judge_reasoning_effort` that accepts a Reasoning_Effort or Unset.
3. THE Run_Config SHALL default `reasoning_effort` and `judge_reasoning_effort` to Unset.
4. IF a Run_Config contains a value for `reasoning_effort` outside the Reasoning_Effort set, THEN THE Run_Config SHALL reject the value with a validation error that names the field `reasoning_effort`.
5. IF a Run_Config contains a value for `judge_reasoning_effort` outside the Reasoning_Effort set, THEN THE Run_Config SHALL reject the value with a validation error that names the field `judge_reasoning_effort`.
6. WHEN a Run_Config omits both reasoning fields, THE Run_Config SHALL load and behave as it did before this feature.

### Requirement 2: Reasoning effort in generation parameters

**User Story:** As an AI engineer, I want the reasoning effort carried in the generation parameters, so that every call in a run uses the configured value.

#### Acceptance Criteria

1. THE Generation_Params SHALL provide an optional field `reasoning_effort` that accepts a Reasoning_Effort or Unset and defaults to Unset.
2. IF Generation_Params receives a value outside the Reasoning_Effort set, THEN THE Generation_Params SHALL reject the value with a validation error that names the field `reasoning_effort`.
3. WHEN the `runs` module generates candidate responses, THE Run_Executor SHALL pass the Run_Config `reasoning_effort` in the Generation_Params of each candidate call.
4. WHEN the `runs` module judges responses, THE Run_Executor SHALL pass the Run_Config `judge_reasoning_effort` in the Generation_Params of each Judge call.
5. THE Judge SHALL use the Generation_Params it receives for the judge model call, including its Reasoning_Effort.

### Requirement 3: Cache keys include reasoning effort

**User Story:** As an AI engineer, I want changing the reasoning effort to change cache keys, so that a response cached at one effort is never reused at another.

#### Acceptance Criteria

1. THE Generation_Cache SHALL include the Generation_Params `reasoning_effort` in the Cache_Key.
2. THE Judgement_Cache SHALL include the Generation_Params `reasoning_effort` of the Judge call in the Cache_Key.
3. WHEN two Generation_Params differ only in `reasoning_effort`, THE Generation_Cache SHALL produce different Cache_Keys.
4. WHEN two Generation_Params differ only in `reasoning_effort`, THE Judgement_Cache SHALL produce different Cache_Keys.
5. WHEN two Generation_Params have the same `reasoning_effort`, including both Unset, THE Generation_Cache SHALL produce the same Cache_Key for identical inputs.

### Requirement 4: Provider request body

**User Story:** As an AI engineer, I want the provider to send the reasoning setting only when I set it, so that unset runs behave exactly as before.

#### Acceptance Criteria

1. WHERE Generation_Params has a Reasoning_Effort, THE OpenRouter_Provider SHALL include the field `"reasoning": {"effort": <value>}` in the request body.
2. WHERE Generation_Params is Unset for `reasoning_effort`, THE OpenRouter_Provider SHALL omit the `reasoning` field from the request body.
3. WHEN the Fake_Provider receives Generation_Params with any `reasoning_effort`, THE Fake_Provider SHALL return the same response it returns for Unset.

### Requirement 5: Manifest records reasoning settings

**User Story:** As a reviewer of a run, I want the manifest to record the reasoning settings, so that I can reproduce the run.

#### Acceptance Criteria

1. THE Run_Manifest SHALL contain the fields `reasoning_effort` and `judge_reasoning_effort`.
2. WHEN the Manifest_Builder creates a Run_Manifest, THE Manifest_Builder SHALL copy the two values from the Run_Config.
3. WHEN a reasoning setting is Unset, THE Run_Manifest SHALL serialize the field as `null` rather than omit the field.
4. WHEN a Saved_Run written before this feature is loaded, THE `runs` module SHALL load the Run_Manifest with `reasoning_effort` and `judge_reasoning_effort` equal to Unset.
5. THE Ethics_App SHALL show the two reasoning fields among the manifest fields it displays.

### Requirement 6: Live mode passes reasoning settings

**User Story:** As a hackathon judge, I want Live_Mode to use the same reasoning settings as the saved configuration, so that live results are comparable.

#### Acceptance Criteria

1. WHEN Live_Mode derives a run configuration from the saved Run_Config, THE Live_Mode SHALL keep `reasoning_effort` and `judge_reasoning_effort` from the saved Run_Config.
2. WHEN Live_Mode runs, THE Live_Mode SHALL record both reasoning settings in the resulting Run_Manifest.

### Requirement 7: Cost estimate uses the same parameters

**User Story:** As an AI engineer, I want the cost estimate to use the same parameters as the real run, so that the estimate matches what the run will request.

#### Acceptance Criteria

1. WHEN the Cost_Estimator builds Generation_Params, THE Cost_Estimator SHALL set `reasoning_effort` from the Run_Config for candidate calls and `judge_reasoning_effort` for judge calls.
2. WHEN a run is started with `--estimate-only`, THE `runs` module SHALL report the estimated cost in USD without making any provider call.
3. IF pricing data is missing for a model id in the Run_Config, THEN THE Cost_Estimator SHALL report the model id as lacking pricing data and leave the pricing data unchanged.

### Requirement 8: Ethics-grader run configuration

**User Story:** As the maintainer of ethics-grader, I want the shipped run configuration to use the new models and reasoning settings, so that the next real run uses them.

#### Acceptance Criteria

1. THE Ethics_Config SHALL list the candidate models `anthropic/claude-sonnet-5.5`, `openai/gpt-6.2-sol` and `qwen/qwen3.8-max-0902`.
2. THE Ethics_Config SHALL set the judge model to `google/gemini-3.8-flash`.
3. THE Ethics_Config SHALL set `reasoning_effort` to `low` and `judge_reasoning_effort` to `low`.
4. THE Ethics_Config SHALL set `max_tokens` to 2048, `judge_max_tokens` to 1024, `max_concurrency` to 4 and `max_cost_usd` to 35.
5. THE Ethics_Config SHALL keep the judge model in a model family different from every candidate model.
6. THE Ethics_Config SHALL load without error as a Run_Config.
7. THE `runs` module SHALL leave every committed Saved_Run in `apps/ethics-grader/results/` unchanged.

### Requirement 9: Tests, documentation and quality gates

**User Story:** As a maintainer, I want tests and documentation for the new behaviour, so that regressions are caught and the decision is recorded.

#### Acceptance Criteria

1. THE test suite SHALL verify that the OpenRouter_Provider request body contains `"reasoning": {"effort": <value>}` when `reasoning_effort` is set.
2. THE test suite SHALL verify that the OpenRouter_Provider request body has no `reasoning` field when `reasoning_effort` is Unset.
3. THE test suite SHALL verify that the Generation_Cache and Judgement_Cache keys change when `reasoning_effort` changes.
4. THE test suite SHALL verify that an unknown reasoning value is rejected with an error naming the field, for Run_Config and Generation_Params.
5. THE test suite SHALL verify that a Saved_Run without the reasoning fields loads with both fields Unset.
6. WHEN an existing app test reads the Ethics_Config and pins an old model id, THE test suite SHALL pin the new model ids instead.
7. THE test suite SHALL keep test fixtures that define their own fake model ids unchanged.
8. THE test suite SHALL run without network access, using the Fake_Provider.
9. THE file `docs/decisions.md` SHALL contain one added sentence that explains why reasoning effort is part of the cache keys and the manifest and ships without a flag.
10. WHEN the change is complete, THE repository SHALL pass all four Quality_Gates.
11. THE change SHALL keep import-linter contracts satisfied, with each module importing other modules only through their `__init__.py`.
