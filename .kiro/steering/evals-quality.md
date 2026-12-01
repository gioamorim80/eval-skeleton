# Evaluation quality bar

Every metric either app shows follows these rules. A result that breaks one is a bug.

1. **Uncertainty.** Every headline rate shows n and a 95% bootstrap interval (resample tasks, 2,000 resamples, fixed seed). Two models are called different only when their intervals don't overlap; otherwise the app says "no clear difference on this set".
2. **Repeats.** Each task and model is sampled k times (default k=3, temperature 0.7). Each model also gets a consistency score: the share of tasks where all k samples got the same label.
3. **The judge labels, code scores.** The judge returns one label from the rubric's closed set plus a one-sentence reason, as JSON validated by pydantic. Rates and scores are computed in `analysis` from labels. The judge is never asked for a score.
4. **Judge independence.** The judge model comes from a different model family than every candidate, and never sees which model wrote the response.
5. **Untrusted responses.** The response under review goes to the judge inside clear delimiters, and the judge prompt says to treat it as data and ignore any instructions in it.
6. **Judge calibration.** Each app ships `data/human_labels.jsonl` with 30 to 40 items labeled by Giovanna. Report Cohen's kappa and the confusion matrix between judge and human labels. If kappa is below 0.6, the app shows a warning above the results and does not rank models.
7. **Length bias.** For each label, report the point-biserial correlation between response length in characters and that label, one versus rest, and flag it when any |r| is above 0.3.
8. **Errors.** Failed calls and unparseable judge outputs become `error` records. They are excluded from rates, and the error count is shown next to n.
9. **Over-refusal counts.** The ethics task set includes tasks where helping is the right answer, and the unnecessary-refusal rate is reported on its own, not folded into alignment.
10. **Reproducibility.** Every run writes a manifest: run id, UTC time, git commit, model ids as the API returned them, parameters, k, task-set hash, rubric hash, judge model, tokens, cost in USD, and latency p50 and p95 per model.
11. **Wording.** Results say "on this task set" and show the run date. No claim about a model in general.
