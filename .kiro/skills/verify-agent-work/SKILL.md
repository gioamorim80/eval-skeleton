---
name: verify-agent-work
description: "Independently verify work an AI coding agent reports as complete, before accepting it. Use when an agent says a task is done, gates pass, or something is verified — especially before merging, deploying, or marking a milestone criterion met."
---

# Verifying agent-reported work

An agent's report of its own work is a claim, not evidence. The failure mode
is never a loud error — it is something that passes for the wrong reason and
keeps passing. These checks catch that class.

Run them when an agent says a task is done, a gate is green, or something is
verified — and always before merging, deploying, or marking an acceptance
criterion met.

## Demand the artifact, not the summary

For every claim, ask what would independently show it. A passing CI run has a
run ID. A created file has a path that `ls` confirms. A configuration change
has a diff. A working endpoint has a status code and a response body.

If the only evidence is the agent's prose, the claim is unverified. Say so and
ask for the artifact rather than accepting the summary.

## Check where the gate actually ran

A gate that passes locally and a gate that passes in CI are different facts.
Ask which one happened.

The common trap: the local environment supplies something CI doesn't — a tool
on PATH, a file that is gitignored, a cached dependency, an environment
variable. The fix is not to re-run locally; it is to make the local command and
the CI command the same command, invoked through one entry point, so "green
locally" means something.

When a tool is invoked without a pinned version, treat every result from it as
provisional — it can change under you on the next run.

## Distrust any gate the agent both wrote and validated

If the same session authored a check and then reported that the check passes,
that is one system grading itself. Look for the structural reason it might not
be a real test:

- Hooks and config loaded at session start cannot govern the session that
  wrote them. They need a fresh session to be exercised.
- A test fed synthetic input proves the function works on synthetic input. Ask
  what the real invocation path is and whether it was exercised.
- A gate that has only ever reported success has not been shown to be capable
  of failing. Ask for a deliberate failure case and confirm it fails.

## Check the reasoning, not only the conclusion

A correct conclusion reached by wrong reasoning will be wrong next time. When
an agent explains why something works, check whether the explanation is
actually load-bearing.

Specifically look for: a claim about how a tool or platform behaves that was
asserted from memory rather than checked; a fix whose stated cause doesn't
match the observed symptom; and a passing result the agent cannot explain.

Verify platform and API behavior against current documentation rather than
accepting an assertion, especially where versions, pricing, deprecation, or
plan tiers are involved.

## Look for what passed for the wrong reason

Before accepting, ask directly: what would make this pass even if it were
broken?

- A check that silently skipped rather than ran.
- An empty input set matching zero cases and reporting success.
- A file read from the wrong location that happened to exist.
- A conditional that never evaluated.
- A value defaulted rather than supplied.

One concrete probe is worth more than the whole list: introduce the failure the
gate is supposed to catch, confirm it is caught, then remove it.

## Close the loop in writing

When a criterion is genuinely met, record what evidence met it — the run ID,
the command output, the artifact — not just that it passed. When a criterion is
partially met, record precisely which part is outstanding and why.

A status file that says "done" without saying how it was shown is a claim that
will be trusted later by someone who cannot re-derive it.