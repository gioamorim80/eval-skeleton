# Decisions

- The Log_Context (`run_id`, `response_id`) is an immutable object passed explicitly through calls and turned into the `extra` argument of each standard `logging` call, instead of a `contextvars` variable, a filter or shared state, because explicit passing is safe under asyncio tasks and threads without a new dependency.
- Log lines are joined on `response_id`: `runs` emits one Mapping_Line per Response_ID that states the four candidate values, and every other record carries only `run_id` and `response_id`, so `judging`, `analysis` and `shared.http` never receive or log candidate values.
- Log lines record prompts, Responses and raw judge outputs as character counts only, through one `chars()` helper, so a secret or a long text cannot reach a log by interpolation.
- Core isolation uses one `forbidden` import-linter contract per module (sources are the other four modules, forbidden is that module's `core`, `allow_indirect_imports = true`) instead of the design's single five-by-five contract, because a single contract with `ignore_imports` reports hits for each public `__init__` importing its own `core`.
