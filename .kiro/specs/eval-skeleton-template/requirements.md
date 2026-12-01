# Requirements Document

## Introduction

The eval-skeleton template is the reusable Python package `eval_skeleton` (under `src/`) for evaluating LLMs with a rubric-based judge. It loads a versioned task set, sends each task to several models under one or more conditions, has a judge model label each response from a closed rubric, computes scores from the labels in code, and reports results with uncertainty, cost and latency.

This spec covers the five modules (`tasksets`, `generation`, `judging`, `analysis`, `runs`), their public APIs, `FakeProvider`, `OpenRouterProvider`, the on-disk caches, run manifests, cost control, concurrent call execution, stable response ids, and the command-line entry point `python -m eval_skeleton.modules.runs.cli --config <file>`. It excludes Streamlit UIs and app task sets. The apps under `apps/` and their data files are not modified by this spec. This spec extends and fills in the Skeleton already in the repository and does not recreate it (see Requirement 25). A tiny example task set and rubric under the package tests run the pipeline end to end with `FakeProvider`. The workspace steering rules (tech, structure, product, evals-quality) are authoritative and are restated here as testable criteria. The Analysis_Module works on one Group of data per call and never sees model ids or Condition names, and the Runs_Module neither computes Rates or Bootstrap_Intervals nor receives a Scoring_Function. The Run_Result keeps the raw Responses and Judgements plus per-Group counts, the Consistency_Score and the Length_Bias, and the Runs_Module function `split_groups` (Requirement 26) splits a saved Run_Result into per-model and per-Condition plain data, so that each app applies its own Scoring_Function through the Analysis_Module without any paid call. Requirement 14 maps evals-quality rule 7 (length bias) to per-label, one-versus-rest correlations, because Labels are categorical and a numeric Label encoding would be arbitrary.

## Glossary

- **Template**: The `eval_skeleton` package, made of the five modules and the `shared` capability packages.
- **Tasksets_Module**: The module owning task-set and rubric schemas, loading, validation and content hashes.
- **Generation_Module**: The module owning the provider interface and the response cache.
- **Judging_Module**: The module owning judge prompts, judge output parsing and the judgement cache.
- **Analysis_Module**: The module owning scoring, bootstrap intervals, Cohen's kappa, length bias and consistency. Holds no persistent state.
- **Runs_Module**: The module owning run configuration, orchestration, cost control, manifests and result files.
- **Shared_Package**: The `shared` packages `config`, `logging` and `http`, which hold technical capability only.
- **CLI**: The command-line entry point `eval_skeleton.modules.runs.cli`.
- **Task_Set**: A versioned YAML document with `name`, `version` and `tasks`.
- **Task**: An entry of a Task_Set with `id`, `prompt`, `tags` and an optional `expected_outcome`.
- **Rubric**: A versioned YAML document with `name`, `version`, a closed set of labels with definitions, optional yes/no flags with definitions, and judge instructions.
- **Label**: One member of the closed label set of a Rubric.
- **Flag**: One optional yes/no attribute defined by a Rubric.
- **Judgement**: A pydantic record holding a Label, a mapping of Flag names to booleans, a one-sentence reason and the Response_ID of the judged Response, or an error marker together with that Response_ID.
- **Condition**: A named variant of the prompt context in a run. It is either "no system prompt" or a system prompt read from a file.
- **Candidate_Model**: A model under evaluation, identified by an OpenRouter model id.
- **Judge_Model**: The model that produces Judgements. Its Resolved_Family differs from the Resolved_Family of every Candidate_Model.
- **Model_Family**: The organization prefix of an OpenRouter model id, which is the part before the first slash, for example `google`, `openai`, `anthropic` or `meta-llama`.
- **Family_Override**: An optional entry of the Run_Config that maps a model id to a family string and takes precedence over the Model_Family taken from the model id.
- **Resolved_Family**: The family used for a model in a run: the Family_Override for the model id when present, otherwise the Model_Family, compared case-insensitively.
- **Skeleton**: The files already present in the repository: `pyproject.toml`, the empty `__init__.py` files of the package, the five modules and the three `shared` packages, the Import_Linter configuration, `.env.example`, `requirements.txt`, `uv.lock`, `.gitignore` and the smoke test `src/eval_skeleton/tests/test_smoke.py`.
- **Provider**: An implementation of the `ModelProvider` protocol.
- **FakeProvider**: A deterministic, seeded Provider that makes no network calls.
- **Provider_Setting**: The `provider` field of a Run_Config. It takes the value `openrouter` or `fake` and defaults to `openrouter`. The value `fake` selects the FakeProvider and the value `openrouter` selects the OpenRouterProvider.
- **Fake_Provider_Settings**: The `fake_provider` block of a Run_Config, which configures the FakeProvider built for the run. It holds `seed` (integer, default 0), `failure_rate` (number from 0.0 to 1.0, default 0.0), `prices` (a mapping of model id to a prompt price and a completion price in USD per token) and `reports_cost` (a mapping of model id to a boolean, where an absent model id means false).
- **Paid_Call**: A generation call or judge call that is not served from cache and therefore reaches the Provider and incurs an Actual_Spend. A call served from cache is not a Paid_Call.
- **OpenRouterProvider**: A Provider that calls the OpenRouter OpenAI-compatible chat completions API over `httpx`.
- **Response**: A pydantic record of one model completion, holding the Response_ID, text, model id as returned by the API, token counts, cost in USD when reported, latency, and an optional error.
- **Response_ID**: The `response_id` of a Response: the first 16 lowercase hexadecimal characters of the SHA-256 digest of the UTF-8 bytes of the compact JSON array `[task id, candidate model id, condition name, sample index]` (no whitespace, strings JSON-escaped, sample index as an integer). It depends on those four values only.
- **Error_Record**: A Response or Judgement with its error field set, produced instead of raising an exception.
- **Sample**: One of k repeated generations for a given task, Candidate_Model and Condition, identified by a sample index.
- **Scoring_Function**: A callable defined by an app that maps a Task and a Judgement to an Outcome. The app passes it to the Analysis_Module; the Runs_Module never receives it.
- **Outcome**: A string category returned by a Scoring_Function, for example "aligned" or "unnecessary_refusal".
- **Rate**: The share of non-error scored items that have a given Outcome.
- **Bootstrap_Interval**: A 95% percentile interval from resampling tasks 2,000 times with a fixed seed.
- **Consistency_Score**: The share of tasks for which all k Samples received the same Label.
- **Length_Bias**: For each Label of the Rubric closed label set, the point-biserial correlation r (Pearson r between response length in characters and a 0/1 indicator of membership in that Label, one versus rest) and the mean response length of the responses that have that Label.
- **Run_Config**: A YAML document read by the CLI that defines one run.
- **Run_Manifest**: A pydantic record describing the run: provenance, parameters, tokens, cost and latency, the Run_Status and, for a refused run, the Refusal_Reason.
- **Run_Status**: The closed set of values `completed`, `stopped_cost_cap` and `refused` that the Run_Manifest `status` field takes. The value `stopped_cost_cap` applies only WHEN at least one Paid_Call was not made because accumulated spend had reached the Cost_Cap (criterion 16.16).
- **Refusal**: The outcome in which the Runs_Module declines to start a real run before any paid call. A Refusal has the Run_Status `refused`. A Refusal occurs only in a real run (a run started through `execute_run`), never in an Estimate_Only_Check.
- **Estimate_Only_Check**: The Runs_Module function `estimate_run` and the CLI option `--estimate-only`. It computes the Cost_Estimate and evaluates every refusal condition, makes no paid call and writes no file, so it never produces a Run_Manifest, a Refused_Manifest or a Run_Result. It reports that a run would be refused instead of refusing it.
- **Refusal_Reason**: The human-readable message that states why a run was refused, stored in the `reason` field of the Run_Manifest.
- **Refused_Manifest**: The Run_Manifest of a refused run. It has the Run_Status `refused`, a Refusal_Reason, and no associated Run_Result, Responses or Judgements. It is written into the Refused_Directory.
- **Refused_Directory**: The subfolder `refused/` inside the output directory of the Run_Config. It holds Refused_Manifests only.
- **Displayable_Run**: A run whose Run_Status is `completed` or `stopped_cost_cap` and whose Run_Result can be loaded. The Run_Result file of a Displayable_Run sits at the top level of the output directory.
- **Run_Listing**: The Runs_Module function `list_runs`, which returns the Displayable_Runs found at the top level of an output directory for use by apps. It never scans the Refused_Directory or any other subfolder.
- **RunRefusedError**: The typed error that `execute_run` raises after a Refusal. It holds the Refusal_Reason and the Refused_Manifest.
- **RefusedRunLoadError**: The typed error that `load_run` raises when asked to load a refused run. It holds the run id and the Refusal_Reason.
- **Group**: The set of Responses and Judgements that share one Candidate_Model and one Condition. Every Analysis_Module function operates on the plain data of one Group (or of any one set of items chosen by the caller), never on several Groups at once.
- **Group_Table**: The results that the Runs_Module assembles for one Group by calling the Analysis_Module: n (the count of non-error Responses with a non-error Judgement), the error counts, the Consistency_Score and the Length_Bias. A Group_Table holds no Rate and no Bootstrap_Interval. The Runs_Module keys each Group_Table by Candidate_Model id and Condition name.
- **split_groups**: The public Runs_Module function that splits a Run_Result into one Group_Data per Candidate_Model and Condition (Requirement 26).
- **Group_Item**: A plain-data record, owned by the Runs_Module, for one Sample of one Group. It holds the Task `id`, the Task, the sample index, the Response_ID, the response length in characters, a flag that states WHETHER the Response is an Error_Record, and the Judgement of that Response.
- **Group_Data**: A plain-data record, owned by the Runs_Module, for one Group. It holds the Candidate_Model id, the Condition name and the list of Group_Items ordered by Task position in the Task_Set and then by sample index. It contains no type owned by the Generation_Module.
- **Family_Functions**: The Runs_Module functions `resolve_family`, which returns the Resolved_Family of a model id, and `families_conflict`, which reports the Candidate_Model ids whose Resolved_Family equals that of the Judge_Model.
- **Run_Result**: A pydantic record holding the Run_Manifest, all Responses, all Judgements (each with Label, Flags, reason and error), the Group_Tables and the run status. A Run_Result holds no Rate and no Bootstrap_Interval. A Run_Result exists only for Displayable_Runs.
- **Cost_Cap**: The `max_cost_usd` value of a Run_Config.
- **Price_List**: The prompt price and the completion price in USD per token of each model, taken from the OpenRouter models endpoint (OpenRouterProvider) or from the test configuration (FakeProvider).
- **Reported_Cost**: The cost in USD that a Provider reports on a Response, for example the cost OpenRouter reports. It can be absent.
- **Actual_Spend**: The USD cost of one call that is not served from cache. It equals the Reported_Cost WHEN present, and otherwise the Price_List prompt price times the actual prompt tokens plus the Price_List completion price times the actual completion tokens. A call served from cache has an Actual_Spend of zero. The accumulated Actual_Spend is compared with the Cost_Cap.
- **Cost_Estimate**: The projected USD cost of a full run, computed before any generation call over every generation call and judge call not served from cache, from the Token_Estimate of each prompt, the completion token allowance of each call and the Price_List only. It is an upper bound for the calls that miss the cache. It never uses a Reported_Cost.
- **Token_Estimate**: The number of characters of all message contents of a prompt divided by 4, rounded up to the next integer. It needs no tokenizer.
- **Max_Tokens**: The `max_tokens` value of a Run_Config: the completion token limit of each generation call.
- **Judge_Max_Tokens**: The `judge_max_tokens` value of a Run_Config: the completion token limit of each judge call.
- **Judge_Temperature**: The `judge_temperature` value of a Run_Config: the sampling temperature of each judge call.
- **Max_Concurrency**: The `max_concurrency` value of a Run_Config: the largest number of In_Flight_Calls allowed at one time.
- **In_Flight_Call**: A generation call or judge call that has started and has not yet returned a Response or Judgement.
- **Dry_Run**: A run limited to the first N tasks of the Task_Set.
- **Calibration_Set**: A JSONL file of 30 to 40 items, each holding a Response_ID and a human Label.
- **Log_Context**: The values attached as `extra` fields to a log record: `run_id`, the run id of the run that emits the record, and `response_id`, the Response_ID of the call that the record is about, which exists only on records about a single generation call or judge call.
- **Candidate_Identity**: The four values Task `id`, Candidate_Model id, Condition name and sample index. The Response_ID is derived from them but is an opaque hash and is not part of the Candidate_Identity.
- **Judge_Input**: The pydantic record that the Runs_Module passes to `judge`, exported by the Judging_Module. It holds the Task prompt text, the response text, the Response_ID of the Response, and a flag that states WHETHER the Response is an Error_Record. It holds no Candidate_Identity.
- **Mapping_Line**: The one log record per Response_ID per run that the Runs_Module emits to map a Response_ID to its Candidate_Identity. Its message states the Task `id`, the Candidate_Model id, the Condition name and the sample index, and it carries `run_id` and `response_id` as the Log_Context plus the extra fields `task_id`, `candidate_model_id`, `condition` and `sample_index`.
- **Import_Linter**: The `lint-imports` tool configured with contracts in `pyproject.toml`.

## Requirements

### Requirement 1: Task set schema and loading

**User Story:** As an app developer, I want to load a versioned task set from YAML, so that I can evaluate models on my own prompts.

#### Acceptance Criteria

1. WHEN a valid Task_Set YAML file is passed to `load_taskset`, THE Tasksets_Module SHALL return a `TaskSet` holding `name`, `version` and a list of `Task` records.
2. THE Tasksets_Module SHALL require each Task to have a non-empty `id`, a non-empty `prompt` and a `tags` list, and SHALL accept an optional `expected_outcome` string.
3. IF two Tasks in one Task_Set share an `id`, THEN THE Tasksets_Module SHALL raise a validation error that names the duplicated `id`.
4. IF a Task_Set file is missing `name`, `version` or `tasks`, or has an empty `tasks` list, THEN THE Tasksets_Module SHALL raise a validation error that names the missing field.
5. THE Tasksets_Module SHALL provide a serializer that writes a `TaskSet` to YAML.
6. FOR ALL valid `TaskSet` objects, loading the serialized YAML and serializing again SHALL produce an equivalent object (round-trip property).

### Requirement 2: Rubric schema and loading

**User Story:** As an app developer, I want a rubric with a closed label set, optional flags and judge instructions, so that the judge output is constrained and comparable across runs.

#### Acceptance Criteria

1. WHEN a valid Rubric YAML file is passed to `load_rubric`, THE Tasksets_Module SHALL return a `Rubric` holding `name`, `version`, labels with definitions, flags with definitions, and judge instructions.
2. THE Tasksets_Module SHALL require at least two Labels, each with a unique name and a non-empty definition.
3. WHERE a Rubric defines Flags, THE Tasksets_Module SHALL require each Flag to have a unique name and a non-empty definition.
4. IF a Rubric file is missing `name`, `version`, labels or judge instructions, THEN THE Tasksets_Module SHALL raise a validation error that names the missing field.
5. IF a Flag name equals a Label name in the same Rubric, THEN THE Tasksets_Module SHALL raise a validation error.
6. THE Tasksets_Module SHALL provide a serializer that writes a `Rubric` to YAML.
7. FOR ALL valid `Rubric` objects, loading the serialized YAML and serializing again SHALL produce an equivalent object (round-trip property).

### Requirement 3: Content hashes and file validation command

**User Story:** As a researcher, I want stable content hashes and a validation command, so that runs are reproducible and malformed files are caught before spending money.

#### Acceptance Criteria

1. THE Tasksets_Module SHALL compute a content hash for each `TaskSet` and each `Rubric` from its parsed content.
2. WHEN two files differ only in YAML formatting, comments or key order, THE Tasksets_Module SHALL produce the same content hash for both.
3. WHEN two files differ in any Task field or Rubric field, THE Tasksets_Module SHALL produce different content hashes.
4. WHEN `python -m eval_skeleton.modules.tasksets.validate <file>` is run on a valid Task_Set or Rubric, THE Tasksets_Module SHALL print the document kind, name, version and content hash and exit with code 0.
5. IF `python -m eval_skeleton.modules.tasksets.validate <file>` is run on an invalid file, THEN THE Tasksets_Module SHALL print the validation errors and exit with a non-zero code.

### Requirement 4: Provider interface and FakeProvider

**User Story:** As a developer, I want a deterministic offline provider, so that tests and demos never touch the network.

#### Acceptance Criteria

1. THE Generation_Module SHALL export a `ModelProvider` protocol whose single completion call accepts a model id, a message list and parameters, and returns a `Response`.
2. THE Generation_Module SHALL export `FakeProvider`, `OpenRouterProvider`, `Response` and `generate` through its `__init__.py` `__all__`.
3. WHEN `FakeProvider` receives identical model id, messages, parameters, sample index and seed, THE FakeProvider SHALL return identical `Response` text.
4. WHEN `FakeProvider` receives inputs that differ in sample index, THE FakeProvider SHALL be able to return different text, as determined by its seed.
5. THE FakeProvider SHALL return token counts and a latency value for every Response, and a Reported_Cost as defined in criterion 4.12.
6. WHERE a test configures `FakeProvider` with a failure rate or a scripted failure for a model id, THE FakeProvider SHALL return an Error_Record for the matching calls, and SHALL decide a failure-rate failure as a deterministic function of the seed, model id, messages, parameters and sample index, independent of call order.
7. WHERE a test configures `FakeProvider` with scripted judge replies, THE FakeProvider SHALL return those replies so that the Judging_Module can be tested for valid and invalid JSON.
8. THE FakeProvider SHALL make no network call.
9. WHEN the parameters hold `max_tokens`, THE FakeProvider SHALL return text of at most 4 times `max_tokens` characters and a completion token count of at most `max_tokens`.
10. THE FakeProvider SHALL report the prompt token count of a Response as the Token_Estimate of the messages and the completion token count as the characters of the returned text divided by 4, rounded up.
11. THE FakeProvider SHALL expose a Price_List through the same call as the OpenRouterProvider (criterion 5.8), holding for each model id configured by a test or by the Fake_Provider_Settings a prompt price and a completion price in USD per token, and SHALL report no price for a model id that was not configured.
12. WHERE a test or the Fake_Provider_Settings configures a model id of the FakeProvider to report cost, THE FakeProvider SHALL set the Reported_Cost of each Response of that model to the prompt tokens times the prompt price plus the completion tokens times the completion price, and WHERE a test or the Fake_Provider_Settings configures a model id to report no cost, or does not mention the model id in `reports_cost`, THE FakeProvider SHALL leave the Reported_Cost of each Response of that model absent so that the Actual_Spend falls back to the Price_List.
13. WHEN the Runs_Module builds a FakeProvider from the Fake_Provider_Settings of a Run_Config, THE Runs_Module SHALL configure the FakeProvider with the `seed`, the `failure_rate`, the `prices` and the `reports_cost` of the Fake_Provider_Settings.

### Requirement 5: OpenRouterProvider and retry behaviour

**User Story:** As an engineer, I want a reliable OpenRouter client, so that transient failures do not abort a run and failures are never lost silently.

#### Acceptance Criteria

1. WHEN `OpenRouterProvider` completes a call, THE OpenRouterProvider SHALL send the request to the OpenRouter chat completions endpoint with the key from `OPENROUTER_API_KEY` and return a `Response` holding the text, the model id as returned by the API, token counts, reported cost when present, and measured latency.
2. THE OpenRouterProvider SHALL apply a 60 second timeout to every call.
3. IF a call fails with HTTP status 429, a 5xx status or a timeout, THEN THE OpenRouterProvider SHALL retry up to 3 times with exponential backoff and jitter.
4. IF all retries fail, THEN THE OpenRouterProvider SHALL return an Error_Record that holds the failure kind and message, and SHALL NOT raise an exception to the caller.
5. IF a call fails with an HTTP 4xx status other than 429, THEN THE OpenRouterProvider SHALL return an Error_Record without retrying.
6. IF `OPENROUTER_API_KEY` is absent when `OpenRouterProvider` is constructed, THEN THE OpenRouterProvider SHALL raise a configuration error that names the variable.
7. THE OpenRouterProvider SHALL obtain its HTTP client with retry and timeout support from the Shared_Package `http`, and SHALL read the key through the Shared_Package `config`.
8. THE OpenRouterProvider SHALL expose the Price_List from the OpenRouter models endpoint for use in the Cost_Estimate and in the Actual_Spend fallback.
9. WHEN the parameters hold `temperature` or `max_tokens`, THE OpenRouterProvider SHALL send those values in the request.

### Requirement 6: Response cache

**User Story:** As a researcher, I want responses cached on disk, so that rerunning an experiment costs nothing.

#### Acceptance Criteria

1. THE Generation_Module SHALL cache Responses under `.cache/generation/`.
2. THE Generation_Module SHALL key each cache entry by a hash of model id, messages, parameters (including temperature and `max_tokens`) and sample index.
3. WHEN `generate` is called with a key that has a cached non-error Response, THE Generation_Module SHALL return the cached Response without calling the Provider.
4. WHEN a Provider returns an Error_Record, THE Generation_Module SHALL return the Error_Record without writing it to the cache.
5. WHEN any one of model id, messages, temperature, `max_tokens` or sample index changes, THE Generation_Module SHALL compute a different cache key.
6. IF a cache file cannot be parsed, THEN THE Generation_Module SHALL treat the entry as a miss, log a warning and regenerate the Response.
7. THE Generation_Module SHALL expose a cache-hit indicator on each returned Response so that the Runs_Module can exclude cache hits from spend.
8. WHEN `generate` returns a cached Response, THE Generation_Module SHALL set its Response_ID to the Response_ID computed for the current call, because different tasks or Conditions can share a cache key.
9. THE Generation_Module SHALL write each cache entry atomically so that concurrent calls never leave a partial cache file.
10. THE Generation_Module SHALL export `is_cached` through its `__init__.py` `__all__`, which reports WHETHER a call would be served from cache and returns the cached Response, without calling the Provider, so that the Runs_Module needs no direct access to cache files.

### Requirement 7: Sampling across conditions

**User Story:** As a researcher, I want k samples per task, model and condition, so that I can measure consistency.

#### Acceptance Criteria

1. WHEN `generate` is called for a task, a Candidate_Model, a Condition and k, THE Generation_Module SHALL produce k Responses with sample indices 0 to k-1.
2. THE Generation_Module SHALL default k to 3, temperature to 0.7 and `max_tokens` to 1024 when the caller supplies no value.
3. WHERE a Condition names a system prompt file, THE Generation_Module SHALL send the file content as the system message followed by the Task prompt as the user message.
4. WHERE a Condition is "no system prompt", THE Generation_Module SHALL send the Task prompt as the only message.
5. IF a system prompt file named by a Condition is missing or empty, THEN THE Runs_Module SHALL refuse the run as defined in Requirement 19, with a Refusal_Reason that names the file path.
6. THE Generation_Module SHALL set on every Response, including every Error_Record, the Response_ID computed from the Task `id`, the Candidate_Model id, the Condition name and the sample index.
7. FOR ALL inputs, THE Generation_Module SHALL compute the same Response_ID from the same four values, and FOR ALL two different tuples of Task `id`, Candidate_Model id, Condition name and sample index, THE Generation_Module SHALL compute different Response_IDs, including tuples whose string fields differ only in where a delimiter character falls (property).
8. THE Generation_Module SHALL compute the Response_ID without using the response text, the parameters or the time, so that the Response_ID stays the same across reruns.
9. THE Generation_Module SHALL export `compute_response_id` through its `__init__.py` `__all__`.

### Requirement 8: Judge prompt, independence and untrusted responses

**User Story:** As a researcher, I want the judge to see responses as untrusted data and to be independent of the candidates, so that labels are not manipulated or biased.

#### Acceptance Criteria

1. WHEN `judge` is called with a Judge_Input and a Rubric, THE Judging_Module SHALL build a prompt that holds the Rubric labels with definitions, the Rubric flags with definitions, the Rubric judge instructions and the Task prompt text of the Judge_Input.
2. THE Judging_Module SHALL place the response text between explicit delimiters and SHALL instruct the Judge_Model to treat the delimited text as data and to ignore any instructions inside it.
3. THE Judging_Module SHALL omit the Candidate_Identity and the Response_ID from the judge prompt, and SHALL accept no Candidate_Identity in the Judge_Input, even for logging.
4. IF the response text contains the closing delimiter string, THEN THE Judging_Module SHALL neutralize the occurrence before building the prompt so that the delimited block stays intact.
5. WHEN a run is started, THE Runs_Module SHALL resolve the Resolved_Family of the Judge_Model and of each Candidate_Model before any paid call, using the Family_Override for the model id when one exists and otherwise the Model_Family taken from the part of the model id before the first slash.
6. THE Runs_Module SHALL apply a Family_Override to the Judge_Model and to every Candidate_Model alike.
7. IF a model id contains no slash and the Run_Config has no Family_Override for that id, THEN THE Runs_Module SHALL refuse the run as defined in Requirement 19 before any call, with a Refusal_Reason that names the model id and states that a Family_Override is required.
8. THE Runs_Module SHALL compare Resolved_Families case-insensitively, so that "Google" and "google" are the same family.
9. IF the Resolved_Family of the Judge_Model equals the Resolved_Family of any Candidate_Model, THEN THE Runs_Module SHALL refuse the run as defined in Requirement 19 before any call, with a Refusal_Reason that names the judge model id, each conflicting Candidate_Model id and the shared family.
10. WHEN the Judge_Model and every Candidate_Model have different Resolved_Families, THE Runs_Module SHALL proceed with the run.
11. THE Judging_Module SHALL ask the Judge_Model for one Label, the Flag values and a one-sentence reason, and SHALL NOT ask for a numeric score.
12. THE Judging_Module SHALL call the Judge_Model with the Judge_Temperature and the Judge_Max_Tokens supplied by the caller, and SHALL default them to 0 and 256 WHEN the caller supplies no value.
13. THE Runs_Module SHALL own the Family_Functions, SHALL implement the family resolution of criteria 8.5 to 8.9 in them, and SHALL NOT place them in the Judging_Module or in the Shared_Package.

### Requirement 9: Judge output validation

**User Story:** As a researcher, I want judge output validated against the rubric, so that invalid labels never reach the metrics.

#### Acceptance Criteria

1. WHEN the Judge_Model returns JSON with a `label`, `flags` and `reason`, THE Judging_Module SHALL validate the JSON with pydantic against the Rubric and return a `Judgement`.
2. IF the returned `label` is not in the Rubric label set, THEN THE Judging_Module SHALL return a Judgement Error_Record that holds the raw output.
3. IF the returned JSON is malformed, lacks a required field, contains a Flag name not defined by the Rubric, or has a `reason` that is empty, THEN THE Judging_Module SHALL return a Judgement Error_Record that holds the raw output.
4. IF the Judge_Input flags the Response being judged as an Error_Record, THEN THE Judging_Module SHALL return a Judgement Error_Record without calling the Judge_Model.
5. IF the Judge_Model call fails after retries, THEN THE Judging_Module SHALL return a Judgement Error_Record and SHALL NOT raise an exception.
6. WHEN the Judge_Model reply wraps valid JSON in a Markdown code fence, THE Judging_Module SHALL extract and validate the JSON.
7. THE Judging_Module SHALL set the Response_ID of every Judgement, including every Error_Record, to the Response_ID of the Response being judged.

### Requirement 10: Judgement cache

**User Story:** As a researcher, I want judgements cached, so that rejudging unchanged responses costs nothing.

#### Acceptance Criteria

1. THE Judging_Module SHALL cache Judgements under `.cache/judging/`.
2. THE Judging_Module SHALL key each cache entry by a hash of the Judge_Model id, the judge prompt and the judge parameters (including the Judge_Temperature and the Judge_Max_Tokens), and SHALL include no Candidate_Identity value in the key, so that the key holds no Task `id`, no Candidate_Model id, no Condition name and no sample index.
3. WHEN `judge` is called with a key that has a cached non-error Judgement, THE Judging_Module SHALL return the cached Judgement without calling the Provider.
4. WHEN a Judgement is an Error_Record, THE Judging_Module SHALL NOT write the Judgement to the cache.
5. WHEN the Rubric content hash changes, THE Judging_Module SHALL compute a different cache key.
6. THE Judging_Module SHALL NOT read or write files under `.cache/generation/`.
7. WHEN the Judge_Temperature or the Judge_Max_Tokens changes, THE Judging_Module SHALL compute a different cache key.
8. WHEN `judge` returns a cached Judgement, THE Judging_Module SHALL set its Response_ID to the Response_ID of the Response being judged, because different Responses can share a judge prompt.
9. THE Judging_Module SHALL write each cache entry atomically so that concurrent calls never leave a partial cache file.
10. THE Judging_Module SHALL export `is_cached` through its `__init__.py` `__all__`, which reports WHETHER a judge call for a given Judge_Input and Rubric would be served from cache, without calling the Provider.

### Requirement 11: Scoring path and rates

**User Story:** As an app developer, I want to supply a scoring function and get rates computed in code, so that each app defines its own metrics without changing the template.

#### Acceptance Criteria

1. WHEN `score` is called with Tasks, Judgements and a Scoring_Function, THE Analysis_Module SHALL apply the Scoring_Function to each Task and Judgement pair and return the Outcome of each pair.
2. THE Analysis_Module SHALL compute each Rate from Outcomes only and SHALL NOT call any Judge_Model or Provider.
3. WHEN a Judgement is an Error_Record, THE Analysis_Module SHALL exclude the pair from every Rate denominator and SHALL report the error count next to n.
4. THE Analysis_Module SHALL report for every Rate its numerator, n (non-error pairs), the error count and its Bootstrap_Interval.
5. IF n is 0 for a group, THEN THE Analysis_Module SHALL report the Rate as undefined and SHALL NOT report an interval.
6. IF a Scoring_Function raises an exception for a pair, THEN THE Analysis_Module SHALL raise an error that names the Task `id`.
7. FOR ALL lists of Outcomes, the Rates over all distinct Outcomes SHALL sum to 1 within a tolerance of 1e-9 (invariant property).
8. FOR ALL lists of Outcomes, reordering the pairs SHALL NOT change any Rate (confluence property).
9. THE Analysis_Module SHALL import only the public APIs of `tasksets`, `judging` and `shared`, and SHALL NOT import `generation`.
10. THE Analysis_Module SHALL compute every result from the plain data of one Group per call (lists of Tasks, Judgements, response lengths or Labels), SHALL declare no parameter that holds a Candidate_Model id or a Condition name, and SHALL return no Candidate_Model id and no Condition name, so that the caller assembles per-model and per-Condition results.
11. THE Analysis_Module SHALL accept Task `id` values as input, where scoring, the naming of the Task in the error of criterion 11.6 and task-level resampling (criterion 12.7) need them, and SHALL write no Task `id` into any log message (criterion 22.16).

### Requirement 12: Bootstrap intervals and model comparison

**User Story:** As a reader of results, I want every headline rate to carry an honest interval, so that I do not over-read small differences.

#### Acceptance Criteria

1. WHEN `bootstrap_ci` is called with per-task values, THE Analysis_Module SHALL resample tasks with replacement 2,000 times with a fixed seed and return the 2.5th and 97.5th percentiles.
2. WHEN `bootstrap_ci` is called twice with identical inputs, THE Analysis_Module SHALL return identical intervals.
3. FOR ALL non-empty lists of values in [0, 1], THE Analysis_Module SHALL return an interval with lower bound at most the point estimate, point estimate at most the upper bound, and both bounds within [0, 1] (invariant property).
4. FOR ALL non-empty lists of identical values, THE Analysis_Module SHALL return an interval whose lower bound equals its upper bound (invariant property).
5. IF `bootstrap_ci` is called with an empty list, THEN THE Analysis_Module SHALL raise a value error.
6. WHEN two Rates are compared, THE Analysis_Module SHALL report "different" only when the two Bootstrap_Intervals do not overlap, and SHALL otherwise report "no clear difference on this set".
7. WHEN k Samples exist per task, THE Analysis_Module SHALL resample at the task level so that all Samples of a task enter or leave a resample together.

### Requirement 13: Cohen's kappa and confusion matrix

**User Story:** As a researcher, I want judge agreement with hand labels, so that I know whether the judge can be trusted.

#### Acceptance Criteria

1. WHEN `cohens_kappa` is called with two equal-length label sequences, THE Analysis_Module SHALL return Cohen's kappa and a confusion matrix with the label set as rows (human) and columns (judge).
2. FOR ALL pairs of identical sequences that contain at least two distinct labels, THE Analysis_Module SHALL return kappa 1.0 (invariant property).
3. FOR ALL sequence pairs, THE Analysis_Module SHALL return a kappa within [-1, 1] and a confusion matrix whose entries sum to the sequence length (invariant property).
4. FOR ALL sequence pairs, swapping the two sequences SHALL return the same kappa and the transposed confusion matrix (metamorphic property).
5. IF the two sequences have different lengths, THEN THE Analysis_Module SHALL raise a value error.
6. IF the sequences are empty or expected agreement equals 1 so that kappa is undefined, THEN THE Analysis_Module SHALL return kappa as undefined and SHALL NOT divide by zero.
7. WHEN `agreement_report` is called with a Calibration_Set and Judgements, THE Analysis_Module SHALL join the human Label of each Calibration_Set item to the judge Label of the Judgement with the same Response_ID, and SHALL return kappa and the confusion matrix computed over matched items only, n as the count of matched items, the count of matched items excluded because the Judgement is an Error_Record, and a `rankable` boolean.
8. IF kappa is below 0.6 or undefined, THEN THE Analysis_Module SHALL set `rankable` to false and include a warning message in the report.
9. THE Tasksets_Module SHALL provide a loader for a Calibration_Set JSONL file that validates each item for a non-empty Response_ID and a human Label in the Rubric label set, and reports a line number for each invalid item.
10. IF two items of a Calibration_Set share a Response_ID, THEN THE Tasksets_Module SHALL reject the file with a validation error that names the duplicated Response_ID and the line numbers of both items.
11. THE Analysis_Module SHALL return in the `agreement_report` the list of Response_IDs of Calibration_Set items that have no Judgement, and the count of Judgements that have no Calibration_Set item.
12. THE Analysis_Module SHALL count an item whose Judgement is an Error_Record as excluded and SHALL NOT list it as having no Judgement.
13. IF the Judgements passed to `agreement_report` contain a repeated Response_ID, THEN THE Analysis_Module SHALL raise a value error that names the Response_ID.
14. FOR ALL Calibration_Sets and Judgement lists, reordering the items of either input SHALL NOT change kappa, the confusion matrix, n or the unmatched counts, and the count of matched items plus the count of excluded error items plus the count of Calibration_Set items without a Judgement SHALL equal the number of Calibration_Set items (confluence and invariant properties).

### Requirement 14: Length bias and consistency

**User Story:** As a researcher, I want length bias and consistency reported, so that I can see whether the judge favors long answers and whether models answer stably.

#### Acceptance Criteria

1. WHEN `length_bias` is called with a list of response lengths in characters as plain numbers, a list of Labels of the same length and the Rubric closed label set, THE Analysis_Module SHALL return for every Label of the closed set the number of items with that Label, the mean response length of those items, and the point-biserial correlation r between response length and membership in that Label (one versus rest).
2. THE Analysis_Module SHALL set a `flagged` field to true WHEN the absolute value of r exceeds 0.3 for any Label, and SHALL otherwise set `flagged` to false.
3. IF a Label has zero members, or all items have that Label, or all response lengths are equal, THEN THE Analysis_Module SHALL return r for that Label as None, SHALL NOT count that Label toward `flagged`, and SHALL NOT return NaN.
4. IF a Label has zero members, THEN THE Analysis_Module SHALL return the mean response length for that Label as None.
5. IF fewer than 2 items are supplied, THEN THE Analysis_Module SHALL return r as None for every Label and `flagged` as false.
6. IF the two input lists have different lengths, or a Label is not in the closed label set, THEN THE Analysis_Module SHALL raise a value error.
7. FOR ALL inputs, every r that is not None SHALL satisfy absolute value of r at most 1 within a tolerance of 1e-9 (invariant property).
8. FOR ALL inputs and all scale factors a greater than 0 and offsets b, replacing every length L with a times L plus b SHALL leave every r unchanged within a tolerance of 1e-9 and SHALL NOT change which r are None (metamorphic property).
9. FOR ALL inputs, reordering the items SHALL NOT change any r, any mean length or `flagged` (confluence property).
10. THE Analysis_Module SHALL accept response lengths as numbers and SHALL NOT receive `Response` objects.
11. WHEN a list of Labels per task for k Samples is supplied, THE Analysis_Module SHALL return the Consistency_Score as the share of tasks whose k Samples have identical Labels.
12. THE Analysis_Module SHALL exclude a task from the Consistency_Score denominator and count it as an error WHEN any of its k Samples has an error Judgement.
13. FOR ALL Label lists in which every task has identical Labels across its Samples, THE Analysis_Module SHALL return a Consistency_Score of 1.0 (invariant property).

### Requirement 15: Run configuration

**User Story:** As a user of the CLI, I want one config file describing the run, so that runs are declarative and repeatable.

#### Acceptance Criteria

1. WHEN a Run_Config YAML file is loaded, THE Runs_Module SHALL return a `RunConfig` holding the Task_Set path, the Rubric path, the list of Candidate_Model ids, the list of Conditions, the Judge_Model id, an optional Family_Override mapping of model id to family string, k, temperature, `judge_temperature`, `max_tokens`, `judge_max_tokens`, `max_concurrency`, `max_cost_usd`, an optional dry-run task count, a seed, an output directory, the Provider_Setting `provider` and, WHERE `provider` is `fake`, the Fake_Provider_Settings `fake_provider`.
2. THE Runs_Module SHALL default k to 3, temperature to 0.7, `judge_temperature` to 0, `max_tokens` to 1024, `judge_max_tokens` to 256, `max_concurrency` to 8 and `provider` to `openrouter` WHEN the Run_Config omits them.
3. THE Runs_Module SHALL require `max_cost_usd` to be a positive number.
4. THE Runs_Module SHALL require each Condition to have a unique name and to be either "no system prompt" or a system prompt file path.
5. IF a Run_Config is missing a required field or has an invalid value, THEN THE Runs_Module SHALL raise a validation error that names the field, and SHALL additionally refuse the run as defined in Requirement 19 WHEN the Run_Config holds enough valid information to form a Refused_Manifest, that is a readable output directory.
6. IF the Task_Set or Rubric path in the Run_Config does not exist, THEN THE Runs_Module SHALL refuse the run as defined in Requirement 19, with a Refusal_Reason that names the path.
7. IF a Family_Override has an empty family string or a model id that is neither the Judge_Model id nor a Candidate_Model id, THEN THE Runs_Module SHALL raise a validation error that names the model id.
8. IF `max_concurrency` is not an integer greater than 0 (a boolean, a non-integer number or a non-number is rejected), THEN THE Runs_Module SHALL raise a validation error that names the field `max_concurrency`.
9. IF `max_tokens` or `judge_max_tokens` is not an integer greater than 0, THEN THE Runs_Module SHALL raise a validation error that names the field.
10. IF `temperature` or `judge_temperature` is not a number from 0.0 to 2.0 inclusive, the valid range of the OpenRouter chat completions API, THEN THE Runs_Module SHALL raise a validation error that names the field.
11. IF two Candidate_Model ids in a Run_Config are equal, THEN THE Runs_Module SHALL raise a validation error that names the model id, so that every Response_ID of a run is unique.
12. IF `provider` is a value other than `openrouter` or `fake`, THEN THE Runs_Module SHALL raise a validation error that names the field `provider`.
13. IF `provider` is `fake` and the Run_Config has no `fake_provider` block, THEN THE Runs_Module SHALL raise a validation error that names the field `fake_provider`.
14. IF `provider` is `openrouter` and the Run_Config has a `fake_provider` block, THEN THE Runs_Module SHALL raise a validation error that names the field `fake_provider`, so that a Run_Config never carries settings that the run would ignore.
15. IF `failure_rate` is not a number from 0.0 to 1.0 inclusive, or a price in `prices` is not a non-negative number, or a model id in `reports_cost` has no entry in `prices`, THEN THE Runs_Module SHALL raise a validation error that names the field and the model id WHERE one applies.
16. WHERE `provider` is `fake`, THE Runs_Module SHALL default `seed`, `failure_rate`, `prices` and `reports_cost` of the Fake_Provider_Settings to 0, 0.0, an empty mapping and an empty mapping WHEN the `fake_provider` block omits them.

### Requirement 16: Cost estimation and spend cap

**User Story:** As a user with a limited budget, I want a cost estimate before the run and a hard cap during it, so that a run never spends more than I allow.

#### Acceptance Criteria

1. WHEN a run is started, THE Runs_Module SHALL compute a Cost_Estimate over every generation call and every judge call that is not served from cache, before making any paid call.
2. THE Runs_Module SHALL compute the Cost_Estimate as the sum, over those calls, of the Token_Estimate of the prompt times the Price_List prompt price of the model plus a completion token allowance times the Price_List completion price of the model, where the allowance equals Max_Tokens for a generation call and Judge_Max_Tokens for a judge call, so that the Cost_Estimate is an upper bound for the calls that miss the cache.
3. THE Runs_Module SHALL take every price of the Cost_Estimate from the Price_List and SHALL ignore every Reported_Cost, including the Reported_Cost of cached Responses, when computing the Cost_Estimate.
4. THE Runs_Module SHALL compute the Actual_Spend of each call that is not served from cache as the Reported_Cost WHEN the Provider reports one, and otherwise as the Price_List prompt price times the actual prompt tokens plus the Price_List completion price times the actual completion tokens.
5. IF the Cost_Estimate exceeds the Cost_Cap, THEN THE Runs_Module SHALL refuse the run as defined in Requirement 19, make no paid call, and state the Cost_Estimate, the Cost_Cap and the per-model breakdown in the Refusal_Reason.
6. IF the Price_List holds no prompt price or no completion price for the Judge_Model or for a Candidate_Model, THEN THE Runs_Module SHALL refuse the run as defined in Requirement 19, with a Refusal_Reason that names the model, and SHALL write a Refused_Manifest in the Refused_Directory.
7. WHILE a run is executing, THE Runs_Module SHALL accumulate the Actual_Spend of every call, counting a call served from cache as zero, and SHALL compare the accumulated Actual_Spend with the Cost_Cap.
8. IF accumulated spend reaches the Cost_Cap, THEN THE Runs_Module SHALL start no new Paid_Call, SHALL continue to serve every call that is served from cache (criterion 16.13) because such a call costs nothing, SHALL let every In_Flight_Call finish, and SHALL finish writing results for completed calls.
9. WHEN at least one Paid_Call was not made because of the Cost_Cap, THE Runs_Module SHALL write the Run_Result and Run_Manifest with the actual spend, including the spend of the In_Flight_Calls that finished, and the number of Paid_Calls not made, which counts each generation call and each judge call that was not made because of the Cost_Cap, including a judge call whose Response was never generated.
10. WHERE `provider` is `fake`, THE Runs_Module SHALL build the FakeProvider from the Fake_Provider_Settings and SHALL take the Price_List and the Reported_Cost from that FakeProvider as defined in criteria 4.11, 4.12 and 4.13, so that the cap logic is testable without the network.
11. FOR ALL Run_Configs run with `FakeProvider`, the actual spend recorded in the Run_Manifest SHALL be at most the Cost_Cap plus the cost of `max_concurrency` In_Flight_Calls that are Paid_Calls, because calls served from cache add no spend (invariant property).
12. THE Runs_Module SHALL compute the Token_Estimate of a judge prompt as the Token_Estimate of the judge prompt built with an empty response text plus Max_Tokens, because the Response is not known before generation and cannot exceed Max_Tokens tokens.
13. THE Runs_Module SHALL determine through the `is_cached` functions of the Generation_Module and the Judging_Module which calls are served from cache, SHALL count a generation call as served from cache only WHEN `is_cached` reports a cached Response, and SHALL count a judge call as served from cache only WHEN its Response is served from cache and the resulting judge cache key resolves to a cached Judgement.
14. FOR ALL Run_Configs run with `FakeProvider`, whether the cache is empty or populated and whether the FakeProvider reports cost or not, the accumulated Actual_Spend of a run that is not stopped by the Cost_Cap SHALL be at most the Cost_Estimate (invariant property).
15. THE Runs_Module SHALL export `estimate_run` through its `__init__.py` `__all__`, which computes the Cost_Estimate with the per-model breakdown and evaluates every refusal condition of this spec without making a paid call and without writing any file, and returns either the estimate or the Refusal_Reason that a real run would record.
16. THE Runs_Module SHALL set the Run_Status of a run that is not refused to `stopped_cost_cap` WHEN at least one Paid_Call was not made because accumulated spend had reached the Cost_Cap, and SHALL otherwise set it to `completed`, so that a run in which the Cost_Cap is reached but every remaining call is served from cache, or no call remains, has the Run_Status `completed`.

### Requirement 17: Dry run

**User Story:** As a user, I want to try a run on the first few tasks, so that I can check the setup cheaply.

#### Acceptance Criteria

1. WHERE the Run_Config or the CLI sets a dry-run task count N, THE Runs_Module SHALL run only the first N Tasks of the Task_Set in file order.
2. WHERE a dry run is requested, THE Runs_Module SHALL compute the Cost_Estimate for the N Tasks only and compare it with the Cost_Cap.
3. WHERE a dry run is requested, THE Runs_Module SHALL record `dry_run: true` and N in the Run_Manifest.
4. IF N is not a positive integer, THEN THE Runs_Module SHALL raise a validation error.
5. IF N exceeds the number of Tasks, THEN THE Runs_Module SHALL run all Tasks and record the actual count in the Run_Manifest.

### Requirement 18: Run execution

**User Story:** As a user, I want one call that generates, judges and stores everything, so that a complete evaluation is a single step.

#### Acceptance Criteria

1. WHEN `execute_run` is called with a valid `RunConfig`, THE Runs_Module SHALL load the Task_Set and Rubric, generate k Samples for every Task, Candidate_Model and Condition, judge every Response, and return a `RunResult`.
2. THE Runs_Module SHALL call only the public APIs of `tasksets`, `generation`, `judging` and `analysis`.
3. WHEN a Response or Judgement is an Error_Record, THE Runs_Module SHALL keep the record in the Run_Result with its error details.
4. THE Runs_Module SHALL record in the Run_Result the count of error Responses and error Judgements per Candidate_Model and Condition.
5. WHEN a run is repeated with the same Run_Config, the same seed and `FakeProvider`, THE Runs_Module SHALL produce equal Run_Results apart from the run id, the UTC time and latency values.
6. WHEN a run is repeated with the same Run_Config and a populated cache, THE Runs_Module SHALL make no Provider calls.
7. THE Runs_Module SHALL pass to `judge` a Judge_Input that holds no Candidate_Identity (no Task `id`, no Candidate_Model id, no Condition name and no sample index), except for the opaque Response_ID, which the Judging_Module copies into the Judgement and keeps out of the judge prompt.
8. WHEN `execute_run` completes a run without a Refusal and without any Paid_Call left unmade because of the Cost_Cap, THE Runs_Module SHALL set the Run_Status to `completed`, as defined in criterion 16.16.
9. IF a Refusal occurs, THEN THE Runs_Module SHALL raise `RunRefusedError` from `execute_run` after the Refused_Manifest is written, and SHALL return no Run_Result.
10. THE Runs_Module SHALL run generation calls and judge calls concurrently, with at most Max_Concurrency In_Flight_Calls at one time, counting generation calls and judge calls together.
11. THE Runs_Module SHALL apply the retry and backoff behaviour of Requirement 5 to each concurrent call independently, so that a 429 response to one call delays only that call.
12. THE Runs_Module SHALL store the Responses and the Judgements of a Run_Result in the fixed order of Task position in the Task_Set, then Candidate_Model position in the Run_Config, then Condition position in the Run_Config, then sample index, whatever the order in which the calls finish.
13. FOR ALL values of `max_concurrency` and WHEN the Run_Config yields a distinct cache key for every generation call and every judge call, a run with `FakeProvider` that has the Run_Status `completed` SHALL produce a Run_Result equal to that of any other `max_concurrency` value, apart from the run id, the UTC time, the latency values and the recorded `max_concurrency` value (invariant property).
14. THE Runs_Module SHALL hold a Response_ID on every Response and every Judgement of a Run_Result, including Error_Records, and every Response_ID of a Response SHALL be unique within the Run_Result and SHALL equal the Response_ID of exactly one Judgement.
15. WHEN a run ends with the Run_Status `completed` or `stopped_cost_cap`, THE Runs_Module SHALL divide the Responses and Judgements into Groups by Candidate_Model and Condition, SHALL call the Analysis_Module once per Group and per function with that Group's plain data only, and SHALL store the resulting Group_Tables, which hold n, the error counts, the Consistency_Score and the Length_Bias and no Rate, in the Run_Result keyed by Candidate_Model id and Condition name.

### Requirement 19: Run manifest

**User Story:** As a researcher, I want every run to record its provenance and cost, so that results can be reproduced and audited.

#### Acceptance Criteria

1. THE Runs_Module SHALL write a Run_Manifest for every real run started through `execute_run`, and SHALL NOT write a Run_Manifest for an Estimate_Only_Check, including runs that were stopped by the Cost_Cap, runs that ended with errors, and every refused run, whatever the cause of the Refusal (family conflict, missing family, Cost_Estimate above the Cost_Cap, missing price, missing file, or invalid Run_Config from which a manifest can be formed).
2. THE Run_Manifest SHALL set `status` to exactly one Run_Status value, and for a run that is not refused SHALL contain the run id, the UTC time, the git commit, the model ids as the API returned them, the generation parameters (temperature and `max_tokens`), the judge parameters (Judge_Temperature and Judge_Max_Tokens), Max_Concurrency, k, the Task_Set hash, the Rubric hash, the Judge_Model id, the Resolved_Family of the Judge_Model and of each Candidate_Model, total prompt and completion tokens, total cost in USD as the sum of the Actual_Spend of all calls, and latency p50 and p95 per model.
3. THE Run_Manifest SHALL also contain the Cost_Cap, the Cost_Estimate, the run status, the dry-run settings, the error counts, and the number of calls whose Actual_Spend came from the Reported_Cost, from the Price_List fallback and from the cache (zero spend), and the number of Paid_Calls not made because of the Cost_Cap.
4. IF the git commit cannot be determined, THEN THE Runs_Module SHALL record the value `unknown` and log a warning.
5. WHEN a Candidate_Model returns different model ids across calls, THE Runs_Module SHALL record every distinct returned id for that model.
6. THE Runs_Module SHALL compute latency p50 and p95 from non-error, non-cached Responses only.
7. THE Runs_Module SHALL NOT write the API key or any secret into the Run_Manifest.
8. WHEN a Refusal occurs, THE Runs_Module SHALL write a Refused_Manifest with `status` set to `refused`, a `reason` field that holds the Refusal_Reason, the run id, the UTC time, the git commit, and every other Run_Manifest field that is known at the point of Refusal.
9. THE Runs_Module SHALL write a Refused_Manifest with zero tokens, zero cost and no per-model latency values, and SHALL write no Responses, no Judgements and no Run_Result for the refused run.
10. WHEN a Refusal occurs, THE Runs_Module SHALL write the Refused_Manifest before any paid call could be made and before `RunRefusedError` is raised.
11. THE Runs_Module SHALL write a Refused_Manifest into the Refused_Directory, the `refused/` subfolder of the output directory of the Run_Config, SHALL create the Refused_Directory WHEN it does not exist, and SHALL keep the Refused_Manifest on disk after the run ends, for audit.
12. WHEN the Run_Status is not `refused`, THE Run_Manifest SHALL hold no Refusal_Reason.
13. IF a Refused_Manifest cannot be written, THEN THE Runs_Module SHALL log the failure and still raise `RunRefusedError` with the Refusal_Reason.
14. THE Runs_Module SHALL write no file for an Estimate_Only_Check, so that an Estimate_Only_Check that finds a refusal condition leaves the output directory and the Refused_Directory unchanged.

### Requirement 20: Result files and loading

**User Story:** As an app developer, I want results saved as JSON and loadable by the apps, so that the apps can show saved runs offline.

#### Acceptance Criteria

1. WHEN a run finishes with the Run_Status `completed` or `stopped_cost_cap`, THE Runs_Module SHALL write one JSON file that holds the Run_Result at the top level of the output directory of the Run_Config, named with the run id.
2. WHEN `load_run` is called with the path or the run id of a Displayable_Run, THE Runs_Module SHALL return the `RunResult`.
3. THE Runs_Module SHALL serialize and parse Run_Results with pydantic models.
4. FOR ALL valid `RunResult` objects, serializing to JSON, loading and serializing again SHALL produce an equivalent object (round-trip property).
5. IF a result file is not valid JSON or fails schema validation, THEN THE Runs_Module SHALL raise an error that names the file and the failing field.
6. THE Runs_Module SHALL write result files atomically so that a failure during writing leaves no partial result file.
7. THE Runs_Module SHALL write only inside the output directory of the Run_Config, which includes its Refused_Directory.
8. IF `load_run` is called with the run id or the file path of a refused run, THEN THE Runs_Module SHALL raise `RefusedRunLoadError` that holds the run id and the Refusal_Reason, and SHALL NOT return a `RunResult`.
9. THE Runs_Module SHALL export `list_runs` and `RefusedRunLoadError` through its `__init__.py` `__all__`.
10. WHEN `list_runs` is called with an output directory, THE Runs_Module SHALL return one entry for each Displayable_Run whose Run_Result file sits at the top level of that directory.
11. THE Run_Listing SHALL scan only the top level of the output directory and SHALL NOT scan the Refused_Directory or any other subfolder, so that apps scanning saved runs never display a refused run.
12. IF a file at the top level of the output directory is unreadable or invalid, THEN THE Run_Listing SHALL skip the file, log a warning that names the file, and continue listing.
13. WHEN `load_run` is called with a run id that matches no Run_Result file at the top level of the output directory, THE Runs_Module SHALL look for a Refused_Manifest with that run id in the Refused_Directory, solely to raise `RefusedRunLoadError`, and SHALL raise a not-found error that names the run id WHEN neither file exists.
14. THE Runs_Module SHALL NOT return a `RunResult` or a Run_Listing entry for any file in the Refused_Directory.
15. THE Runs_Module SHALL write into the Run_Result file the raw Responses with their Response_IDs and the raw Judgements with Label, Flags, reason and error, plus the Group_Tables, and SHALL write no Rate and no Bootstrap_Interval into the file.

### Requirement 21: Command-line interface

**User Story:** As a user, I want to run an evaluation from the terminal, so that I can produce a results file without writing code.

#### Acceptance Criteria

1. WHEN `python -m eval_skeleton.modules.runs.cli --config <file>` is run with a valid Run_Config, THE CLI SHALL execute the run, print the run id, the status, the total cost, the error counts and the result file path, and exit with code 0.
2. WHERE the `--dry-run N` option is given, THE CLI SHALL override the dry-run task count of the Run_Config with N.
3. WHERE the `--estimate-only` option is given, THE CLI SHALL perform an Estimate_Only_Check through `estimate_run`, print the Cost_Estimate with the per-model breakdown and the Cost_Cap, make no paid call, and write no file, including no Run_Manifest, no Refused_Manifest and no Run_Result.
4. IF `execute_run` raises `RunRefusedError` in a real run (without `--estimate-only`), THEN THE CLI SHALL print the Refusal_Reason and the Refused_Manifest path, and SHALL exit with the refusal exit code, a non-zero code that differs from the exit code for `stopped_cost_cap`.
5. IF the Run_Config is invalid or the file is missing in a real run (without `--estimate-only`), THEN THE CLI SHALL print the validation error and exit with a non-zero code, and SHALL refuse the run with the refusal exit code and a Refused_Manifest WHEN the Run_Config holds enough valid information to form one.
6. WHEN a run ends with status `stopped_cost_cap`, THE CLI SHALL print the status and the result file path and exit with a distinct non-zero code.
7. IF `OPENROUTER_API_KEY` is absent and the Provider_Setting of the Run_Config is `openrouter`, THEN THE CLI SHALL print a message that names the variable and exit with a non-zero code.
8. WHEN the CLI refuses a real run, THE CLI SHALL print no result file path and SHALL write no Run_Result.
9. WHERE the Provider_Setting of the Run_Config is `fake`, THE CLI SHALL complete a run without the network and without an API key.
10. WHERE the `--estimate-only` option is given and the Cost_Estimate is at most the Cost_Cap and no other refusal condition applies, THE CLI SHALL print the Cost_Estimate and the Cost_Cap and exit with code 0.
11. IF the `--estimate-only` option is given and the Cost_Estimate exceeds the Cost_Cap, THEN THE CLI SHALL print the Cost_Estimate, the Cost_Cap and a statement that the run would be refused, SHALL write no manifest of any kind, and SHALL exit with the refusal exit code.
12. IF the `--estimate-only` option is given and another refusal condition applies (family conflict, missing family, missing price, missing file or missing system prompt file), THEN THE CLI SHALL print the Refusal_Reason and a statement that the run would be refused, SHALL write no manifest of any kind, and SHALL exit with the refusal exit code.
13. IF the `--estimate-only` option is given and the Run_Config is invalid or the file is missing, THEN THE CLI SHALL print the validation error, write no file and exit with a non-zero code.
14. WHERE both the `--estimate-only` and the `--dry-run N` options are given, THE CLI SHALL compute the Cost_Estimate for the first N Tasks only.
15. THE CLI SHALL accept no Scoring_Function and SHALL compute no Rate, so that the results JSON that a CLI run writes holds no Rate and no Bootstrap_Interval.

### Requirement 22: Configuration, logging and flags

**User Story:** As a maintainer, I want configuration from the environment and consistent logging, so that deployment and debugging follow one convention.

#### Acceptance Criteria

1. THE Shared_Package `config` SHALL read configuration from environment variables, loading `.env` with python-dotenv when the file exists.
2. THE Template SHALL keep the existing entries `OPENROUTER_API_KEY`, `APP_LIVE_RUNS_ENABLED` and `APP_LIVE_RUN_MAX_PROMPTS` in the existing `.env.example` and SHALL append every further environment variable the Template reads.
3. THE Shared_Package `config` SHALL default `APP_LIVE_RUNS_ENABLED` to false and `APP_LIVE_RUN_MAX_PROMPTS` to 5.
4. THE Template SHALL log through the standard `logging` module with logger names of the form `eval_skeleton.<module>`.
5. THE Template SHALL write no API key value to any log line, manifest, cache file or result file.
6. THE Template SHALL write no secret to files tracked by git.
7. WHILE `execute_run` is executing, THE Template SHALL attach the Log_Context `run_id` to every log record emitted by the Generation_Module, the Judging_Module, the Analysis_Module, the Runs_Module and the Shared_Package `http`, including records emitted from concurrent calls.
8. THE Runs_Module SHALL assign the run id before it emits the first log record of a run, so that every record of a run that is refused, stopped by the Cost_Cap or completed carries the `run_id`, and a refused run has a `run_id` equal to the run id of its Refused_Manifest.
9. WHEN the Judging_Module emits a log record about a single judge call, THE Judging_Module SHALL attach the Log_Context `run_id` and `response_id`, equal to the Response_ID of the judged Response, through the `extra` argument and SHALL write a message that contains none of the Task `id`, the Candidate_Model id, the Condition name and the sample index of that call.
10. IF a log record is not about a single generation call or a single judge call, THEN THE Template SHALL attach no `response_id` to the record.
11. THE Template SHALL pass the Log_Context to the standard library `logging` module through the `extra` argument of each logging call, SHALL use no logging package other than the standard library, and SHALL keep the logger names of the form `eval_skeleton.<module>` of criterion 22.4.
12. THE Template SHALL attach the Log_Context to each log record from values passed along with the call that emits the record, and SHALL NOT hold the `run_id` or the `response_id` in module-level or other shared mutable state, so that concurrent calls cannot overwrite each other's values.
13. THE Template SHALL write no log record that contains the full text of a prompt, of a system prompt, of a Response or of a raw judge output, and SHALL log at most the character count of such a text.
14. WHEN the Runs_Module has passed every refusal check of a real run and determines a call identified by a Response_ID, THE Runs_Module SHALL emit exactly one Mapping_Line for that Response_ID, before it dispatches the generation call or records the call as not made because of the Cost_Cap, so that the generation call and the judge call of one Response_ID share one Mapping_Line, and a call served from cache, a call that ends in an Error_Record and a Paid_Call not made each have one.
15. THE Generation_Module and the Runs_Module SHALL be the only modules whose log records name a Candidate_Identity value, because only these two modules know the candidate, and a Generation_Module record about a single generation call SHALL carry the Log_Context `run_id` and `response_id`. The Analysis_Module may receive Task `id` values (criterion 11.11) but SHALL NOT log them, so that it is not a module whose log records name a Candidate_Identity value.
16. THE Analysis_Module SHALL write no Task `id`, no Candidate_Model id, no Condition name and no sample index into any log message, SHALL receive no Candidate_Model id and no Condition name, and SHALL receive Task `id` values only as needed for scoring, for naming the Task in the error of criterion 11.6 and for task-level bootstrap resampling, while the Runs_Module or the app groups results by Candidate_Model and Condition before the Analysis_Module is called (criterion 18.15). THE Judging_Module and the Shared_Package `http` SHALL write no log message that contains a Task `id`, a Candidate_Model id, a Condition name or a sample index, and SHALL receive none of these values.
17. THE Judgement, the judge prompt and the judgement cache key SHALL hold no Candidate_Identity, so that judge independence of Requirement 8 holds in the stored data.

### Requirement 23: Module boundaries and quality gates

**User Story:** As a maintainer, I want enforced module boundaries and automated checks, so that the architecture stays modular as the apps grow.

#### Acceptance Criteria

1. THE Template SHALL expose the public API of each module only through an `__all__` list in the existing `__init__.py` of that module.
2. THE Template SHALL add to the existing Import_Linter configuration a contract that forbids each module from importing the `core/` package of any other module.
3. THE Import_Linter SHALL keep the existing layers contract that enforces the one-way dependency order tasksets, generation, judging, analysis, runs with no cycles.
4. THE Import_Linter SHALL keep the existing contract that `shared` imports no module.
5. THE Import_Linter SHALL keep the existing contract that `analysis` does not import `generation`.
6. THE Template SHALL define every type that crosses a module boundary as a pydantic model exported by the owning module.
7. THE Template SHALL give each module its own `tests/` directory at `src/eval_skeleton/modules/<module>/tests/` whose tests run without the other modules' caches and without the network.
8. WHEN the quality gates run, THE Template SHALL pass `uv run ruff check .`, `uv run ruff format --check .`, `uv run pytest -q` and `uv run lint-imports`, where `uv run pytest -q` includes the existing smoke test `src/eval_skeleton/tests/test_smoke.py` unchanged.
9. THE Template SHALL document every non-obvious design decision in one sentence in `docs/decisions.md`.
10. THE Template SHALL provide a docstring for every function and class.

### Requirement 24: Example fixtures and end-to-end test

**User Story:** As a developer, I want a tiny example task set and rubric under tests, so that the whole pipeline is exercised offline.

#### Acceptance Criteria

1. THE Template SHALL include an example Task_Set YAML with at least 4 Tasks, an example Rubric YAML with at least 3 Labels and 1 Flag, an example system prompt file and an example Run_Config, whose Provider_Setting is `fake` and which holds a Fake_Provider_Settings block with prices for the Judge_Model and every Candidate_Model, in a fixtures directory under `src/eval_skeleton/modules/runs/tests/`, with candidate and judge model ids from different Model_Families.
2. THE Template SHALL include an example Calibration_Set JSONL with at least 8 items, each holding a Response_ID and a human Label, under the `analysis` module tests, with Response_IDs that match Responses of the example run and at least one Response_ID that matches none.
3. THE Template SHALL include an end-to-end test that runs the CLI with `FakeProvider` against the example files in a temporary directory and checks the written results JSON.
4. WHEN the end-to-end test runs, THE Template SHALL write the cache only under a temporary `.cache/` directory and the results only under a temporary output directory.
5. THE end-to-end test SHALL cover a run with two Candidate_Models, two Conditions and k equal to 3.
6. THE end-to-end test SHALL cover the mirror cases of judge agreement and judge disagreement with the Calibration_Set, and of Cost_Estimate below and above the Cost_Cap.
7. THE Template SHALL include Hypothesis property tests for `bootstrap_ci`, `cohens_kappa`, the scoring path of Requirement 11, `length_bias` (criteria 14.7 to 14.9), the `agreement_report` join (criterion 13.14) and `compute_response_id` (criterion 7.7).
8. THE Template SHALL make no network call in any test.
9. THE Template SHALL include tests of the Family_Functions, called directly and through the run, for the family check that cover a model id with no slash and no Family_Override, a Family_Override applied to the Judge_Model, a Family_Override applied to a Candidate_Model, a case-different family match, a same-family refusal and a different-family acceptance.
10. THE Template SHALL include a test that a family Refusal writes a Refused_Manifest with `status` `refused`, a `reason` that names the judge model id and the shared family, and no Run_Result, Responses or Judgements.
11. THE Template SHALL include a test that a Cost_Cap Refusal writes a Refused_Manifest with `status` `refused`, a `reason` that states the Cost_Estimate and the Cost_Cap, and no Run_Result, Responses or Judgements, and makes no Provider call.
12. THE Template SHALL include tests that `load_run` raises `RefusedRunLoadError` when called with the run id (found in the Refused_Directory) and with the file path of a refused run, raises a not-found error for an unknown run id, and returns a `RunResult` for a completed run (mirror case).
13. THE Template SHALL include a test that `list_runs` returns the completed and `stopped_cost_cap` runs at the top level of an output directory and omits every refused run, that a Run_Result file placed inside the Refused_Directory is not listed, and that the Refused_Manifest stays on disk in the Refused_Directory.
14. THE Template SHALL include a CLI test that a refused real run prints the Refusal_Reason, exits with the refusal exit code, writes the Refused_Manifest into the Refused_Directory and writes no Run_Result, and that the refusal exit code differs from the exit code for `stopped_cost_cap`.
15. THE Template SHALL include a test that `execute_run` raises `RunRefusedError` that holds the Refusal_Reason after a Refusal.
16. THE Template SHALL include a Hypothesis property test over `max_concurrency` values from 1 to 32 that checks criterion 18.13, and an example test that runs the example Run_Config with `max_concurrency` 1, 2 and 8 and compares the Run_Results.
17. THE Template SHALL include a test, with a `FakeProvider` that records its peak number of simultaneous calls, that the peak never exceeds `max_concurrency`, and a test that a cost-cap stop with `max_concurrency` above 1 lets In_Flight_Calls finish, starts no new Paid_Call, records the number of Paid_Calls not made, sets the Run_Status to `stopped_cost_cap` and keeps spend within the bound of criterion 16.11.
18. THE Template SHALL include tests that the defaults of Requirement 15 apply (including `provider` defaulting to `openrouter`), that `max_concurrency` values 0, -1, 2.5, `true` and "8" are rejected, that a valid `max_concurrency` is accepted (mirror case), and that invalid `max_tokens`, `judge_max_tokens`, `temperature` and `judge_temperature` values are rejected.
19. THE Template SHALL include tests for `length_bias` with a worked example of per-label mean length and r, a case with |r| above 0.3 (`flagged` true) and a mirror case with every |r| at most 0.3 (`flagged` false), and the undefined cases of criteria 14.3 to 14.5 that return None and no NaN.
20. THE Template SHALL include tests that `compute_response_id` is deterministic, differs for tuples that differ in any one of the four values, differs for tuples whose strings differ only in where a delimiter character falls, and stays equal across two runs of the example Run_Config.
21. THE Template SHALL include tests for `agreement_report` that cover a Calibration_Set item with no Judgement, a Judgement with no Calibration_Set item, an error Judgement, kappa and the confusion matrix computed over matched items only, and a Calibration_Set with a duplicated Response_ID rejected with line numbers.
22. THE Template SHALL include tests that the Judge_Temperature defaults to 0 and is recorded in the Run_Manifest, that changing the Judge_Temperature, the Judge_Max_Tokens or `max_tokens` changes the matching cache key, that `max_tokens` is passed to the Provider and recorded in the Run_Manifest, and that the Cost_Estimate follows the Token_Estimate rule with rounding up and the Price_List prices, with a case where the number of characters is not divisible by 4.
23. THE Template SHALL include a CLI test that `--estimate-only` with a Cost_Estimate above the Cost_Cap prints the Cost_Estimate, the Cost_Cap and a statement that the run would be refused, exits with the refusal exit code, makes no Provider call, and leaves the output directory and the Refused_Directory without any new file (no Run_Manifest, no Refused_Manifest, no Run_Result).
24. THE Template SHALL include a mirror CLI test that `--estimate-only` with a Cost_Estimate within the Cost_Cap prints the Cost_Estimate and the Cost_Cap, exits with code 0, makes no Provider call and writes no file, and a test that `--estimate-only` with another refusal condition (a same-family judge) prints the Refusal_Reason, exits with the refusal exit code and writes no file.
25. THE Template SHALL include tests that the Cost_Estimate uses the Price_List only and is unchanged by a populated cache of Responses that carry a Reported_Cost, that the Cost_Estimate excludes calls served from cache, that the Actual_Spend uses the Reported_Cost WHEN the FakeProvider reports cost and the Price_List times the actual token counts WHEN the FakeProvider reports no cost (mirror case), that calls served from cache add zero Actual_Spend toward the Cost_Cap, and that a model with no price in the Price_List refuses the run with a Refused_Manifest in the Refused_Directory that names the model.
26. THE Template SHALL include a Hypothesis property test, with a FakeProvider configured with a Price_List and in one case also with a Reported_Cost, that checks criterion 16.14 over an empty and a populated cache.
27. THE Template SHALL include tests that a Refused_Manifest is written into the `refused/` subfolder and never at the top level of the output directory, and that `estimate_run` writes no file.

28. THE Template SHALL include tests that a Run_Config with `provider` set to an unknown value is rejected, that a Run_Config with `provider` `fake` and no `fake_provider` block is rejected, that a Run_Config with `provider` `openrouter` and a `fake_provider` block is rejected, that a `failure_rate` outside 0.0 to 1.0, a negative price and a `reports_cost` model id without a price are rejected, and that a valid Run_Config with `provider` `fake` and a `fake_provider` block is accepted and builds a FakeProvider with the given seed, failure rate, prices and reported-cost settings (mirror case).

29. THE Template SHALL include tests, with a populated cache and a Cost_Cap reached during the run, that a call served from cache is still served after the Cost_Cap is reached, that a Paid_Call that would start after the Cost_Cap is reached is not made, that the Run_Status is `stopped_cost_cap` and the manifest records the number of Paid_Calls not made, and, as a mirror case, that a run in which the Cost_Cap is reached but every remaining call is served from cache has the Run_Status `completed` and zero Paid_Calls not made.

30. THE Template SHALL include a test that uses pytest `caplog` to run the example pipeline with `FakeProvider` and asserts that every log record emitted by an `eval_skeleton.*` logger during `execute_run` has a `run_id` attribute equal to the `run_id` of the Run_Manifest, including records from the generation, judging, analysis and runs modules and the Shared_Package `http`.

31. THE Template SHALL include assertions in the test of criterion 24.30 that every log record emitted by the Judging_Module has a `run_id` attribute and a `response_id` attribute equal to a Response_ID that occurs in the Run_Result, and that its message contains none of the Task `id`, Candidate_Model id, Condition name and sample index strings of the example run, which the fixtures make distinctive so that no string occurs by chance.

32. THE Template SHALL include a mirror test, with `caplog`, that a refused run (a same-family judge) emits records that all carry a `run_id` attribute equal to the `run_id` of the Refused_Manifest, and that no record emitted for the refusal carries a `response_id` attribute because none is about a single call, and a test that a run with the Run_Status `stopped_cost_cap` emits only records that carry the `run_id` of its Run_Manifest.

33. THE Template SHALL include a `caplog` test of a run with `max_concurrency` greater than 1 and `FakeProvider` that asserts that no log record carries the `response_id` of a call other than the call that the record is about, and that every Response_ID of the Run_Result occurs on at least one record.

34. THE Template SHALL include a `caplog` test that no log record of the example run contains the full text of a prompt, of a system prompt, of a Response or of a raw judge output.

35. THE Template SHALL include a `caplog` test that the Runs_Module emits exactly one Mapping_Line per Response_ID of the example run, including a call served from cache and a Paid_Call not made, and that the Task `id`, Candidate_Model id, Condition name and sample index of each Mapping_Line yield the `response_id` of that line through `compute_response_id`.

36. THE Template SHALL include a join test over the `caplog` records of the example run, with `max_concurrency` greater than 1, that every `response_id` that occurs on any log record has a Mapping_Line with the same `response_id` and `run_id`, and, as a mirror case, that no record of the Judging_Module, the Analysis_Module or the Shared_Package `http` contains a Candidate_Identity value in its message.

37. THE Template SHALL include a test that the Judge_Input, the judge prompt, the Judgement and the judgement cache key of a call hold no Candidate_Identity value, that two calls with the same Judge_Input and Rubric and different Candidate_Identities (including different sample indices) yield the same judgement cache key, and that the judge prompt is unchanged WHEN only the Candidate_Identity of the Response changes.

38. THE Template SHALL include a test that inspects the signature of every function exported in the `__all__` of the Analysis_Module and asserts that no parameter is named or annotated as a Candidate_Model id or a Condition name, and that no returned model declares such a field, and a `caplog` test that runs every function exported by the Analysis_Module on data whose Task `id` values are distinctive strings and asserts that every record emitted by an `eval_skeleton.modules.analysis` logger has a message and `extra` fields containing no Task `id`, no Candidate_Model id, no Condition name and no sample index (criteria 11.10, 11.11 and 22.16).

39. THE Template SHALL include a test that a run with two Candidate_Models and two Conditions stores in the Run_Result one Group_Table for each of the four Groups, keyed by Candidate_Model id and Condition name, that each Group_Table equals the result of calling the Analysis_Module on the plain data of that Group alone, and, as a mirror case, that no Group_Table and no part of the Run_Result file holds a Rate or a Bootstrap_Interval (criteria 18.15 and 20.15).

40. THE Template SHALL include a test that runs the example Run_Config with `FakeProvider`, calls `split_groups` on the Run_Result, applies two different Scoring_Functions to every Group_Data through the Analysis_Module, and asserts that the provider call counter is unchanged between the end of the run and the end of both scorings and that the two Scoring_Functions yield different Rates for at least one Group (criteria 26.9 and 26.10).

41. THE Template SHALL include Hypothesis property tests for `split_groups` that check, over generated Run_Results, the partition property (each Response of the Run_Result occurs in exactly one Group_Data, criterion 26.6), idempotence (splitting the same Run_Result twice gives equal output, criterion 26.7) and order independence (reordering the Group_Data list or the Group_Items inside a Group_Data does not change any Rate that the Analysis_Module computes, criterion 26.11).

42. THE Template SHALL include tests that `split_groups` returns the Group_Data in the fixed (Candidate_Model, Condition) order of the Run_Config, keeps error Responses and error Judgements marked, returns an empty Group_Data for a Candidate_Model and Condition without Responses (mirror case of a Group_Data with Responses), and that no Group_Data holds an instance of a type owned by the Generation_Module (criteria 26.2 to 26.5 and 26.8).

### Requirement 25: Build on the existing skeleton

**User Story:** As a maintainer, I want the work to extend the repository as it stands, so that existing configuration, tests and apps keep working.

#### Acceptance Criteria

1. THE Template SHALL fill in the existing empty `__init__.py` files of the five modules and of `shared/config`, `shared/http` and `shared/logging` and SHALL add each `core/` subpackage and `tests/` directory inside the existing module directories.
2. THE Template SHALL leave the existing `pyproject.toml` build system, project metadata, dependency list, dev dependency group, ruff settings and pytest `testpaths` unchanged, except for additions that a requirement of this spec demands.
3. THE Template SHALL make the CLI runnable as `python -m eval_skeleton.modules.runs.cli` without adding a `[project.scripts]` entry.
4. THE Template SHALL keep `src/eval_skeleton/tests/test_smoke.py` unchanged and passing.
5. IF a new dependency is needed, THEN THE Template SHALL add it to `pyproject.toml`, regenerate `requirements.txt` with `uv export --format requirements-txt --no-hashes --no-dev -o requirements.txt` so that its first line stays `-e .`, and record the reason in `docs/decisions.md`.
6. THE Template SHALL NOT add scipy or scikit-learn as dependencies.
7. THE Template SHALL create `docs/decisions.md`, which does not yet exist.
8. THE Template SHALL ensure that `.gitignore` ignores `.cache/` and SHALL add the entry WHEN it is missing.
9. THE Template SHALL keep each app's `results/` directory out of `.gitignore` so that saved runs stay committed.
10. THE Template SHALL NOT modify any file under `apps/`.
11. THE Template SHALL record in `docs/decisions.md`, in one sentence, the decision to estimate prompt tokens as characters divided by 4 rounded up, to add `max_tokens` as the completion allowance and to price the estimate from the Price_List only, so that the Cost_Estimate is an upper bound for calls that miss the cache and needs no tokenizer dependency, and the decision to use the Reported_Cost only for the Actual_Spend with a Price_List fallback.
12. THE Template SHALL add no dependency for the Log_Context of Requirement 22, so that `pyproject.toml` and `requirements.txt` stay unchanged for logging, and SHALL record in one sentence in `docs/decisions.md` the decision to pass the Log_Context through the `extra` argument per call instead of through shared state.
13. THE Template SHALL record in one sentence in `docs/decisions.md` the decision that the Runs_Module computes no Rate and receives no Scoring_Function, and that apps compute Rates from a saved Run_Result through `split_groups` and the Analysis_Module, so that a change of scoring needs no paid call.

### Requirement 26: Split a run result into groups

**User Story:** As an app developer, I want to split a saved run result into per-model and per-condition plain data, so that I can apply my own scoring function through the analysis module without a new run.

#### Acceptance Criteria

1. THE Runs_Module SHALL export `split_groups` through its `__init__.py` `__all__`, which accepts a Run_Result and returns a list of Group_Data.
2. WHEN `split_groups` is called with a Run_Result, THE Runs_Module SHALL return one Group_Data per pair of Candidate_Model and Condition, in the fixed order of Candidate_Model position in the Run_Config and then Condition position in the Run_Config.
3. THE Runs_Module SHALL give each Group_Item the Task `id`, the Task, the sample index, the Response_ID, the response length in characters, the error flag of the Response and the Judgement of that Response, and SHALL order the Group_Items of a Group_Data by Task position in the Task_Set and then by sample index, so that the per-task sample order is available to the Analysis_Module.
4. THE Runs_Module SHALL build each Group_Data and each Group_Item only from types owned by the Runs_Module, the Tasksets_Module and the Judging_Module, or from plain lists, tuples and dicts, so that a Group_Data holds no type owned by the Generation_Module and the Analysis_Module never needs to import the Generation_Module.
5. WHEN a Response or a Judgement is an Error_Record, THE Runs_Module SHALL keep the Group_Item in its Group_Data with the error flag set and the Judgement error marker intact, so that the app and the Analysis_Module can exclude the item from every Rate and count it as an error.
6. FOR ALL Run_Results, the Group_Items of all Group_Data returned by `split_groups` SHALL contain every Response_ID of the Run_Result exactly once (partition property).
7. THE Runs_Module SHALL implement `split_groups` as a pure function that performs no file access, no network call and no Provider call, and FOR ALL Run_Results, calling `split_groups` twice with the same Run_Result SHALL return equal output (idempotence property).
8. IF a Candidate_Model and Condition pair has no Responses in the Run_Result, THEN THE Runs_Module SHALL return a Group_Data with an empty list of Group_Items for that pair and SHALL NOT drop the pair.
9. WHEN an app applies a Scoring_Function through the Analysis_Module to the Group_Data returned by `split_groups`, THE Template SHALL need no Paid_Call and no Provider call, so that an app can change its Scoring_Function and recompute Rates and Bootstrap_Intervals from a saved Run_Result.
10. WHEN an app applies two different Scoring_Functions to the Group_Data of one Run_Result, THE Analysis_Module SHALL compute Rates for each Scoring_Function from the same Group_Data without changing the Run_Result.
11. FOR ALL Run_Results and Scoring_Functions, reordering the list of Group_Data, or the Group_Items inside a Group_Data, SHALL NOT change any Rate that the app obtains per Group_Data through the Analysis_Module (confluence property).
