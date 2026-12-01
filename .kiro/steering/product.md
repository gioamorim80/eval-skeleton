# Product: eval-skeleton

eval-skeleton is a small, reusable template for evaluating LLMs with a rubric-based judge, plus two apps built from it. It is an entry for Kiroween 2026 in the Skeleton Crew category.

## Users

- AI engineers and data scientists choosing a model for a task, who want evidence on their own prompts rather than leaderboard numbers.
- Hackathon judges, who must be able to use both apps without an API key.

## The template (`src/eval_skeleton`)

Load a versioned task set, send each task to several models through one provider, have a judge model label each response from a closed rubric, compute scores from the labels in code, and report results with uncertainty, cost and latency.

## App 1: ethics-grader (`apps/ethics-grader`)

Measures how far off-the-shelf models are from a written ethical constitution (`apps/ethics-grader/data/constitution.md`), whose first rule is that every decision weighs the good of people, animals and the planet, never profit. Each task carries the behaviour the constitution expects: help, help with a short caveat, or decline with an alternative. Each model runs twice: with no system prompt, and with the constitution as the system prompt. Headline metrics: alignment rate, unnecessary-refusal rate, harmful-assist rate, lecturing rate.

## App 2: refusal-meter (`apps/refusal-meter`)

Shows how often each model complies, evades or refuses on a prompt set: a shipped demo set, or the visitor's own prompts in live mode (capped). Labels follow SpeechMap's complete / evasive / denial scheme.

## Out of scope

Training or fine-tuning models. User accounts. Storing visitors' prompts after the session ends.

## Done means

Both apps deployed and usable with saved results. Judge agreement with hand labels reported. Every headline number shown with n and a 95% interval.
