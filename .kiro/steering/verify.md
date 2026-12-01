---
inclusion: manual
---

# Verify a finished spec

Use the verify-agent-work skill on the spec named in the request.

1. List every acceptance criterion in that spec's `requirements.md`.
2. For each one, give the evidence that shows it is met: the command you ran and its output, a file path, or a test name that fails when the behaviour breaks. Prose alone is not evidence.
3. Run the quality gates in tech.md from a clean shell and paste the summary lines.
4. Pick one criterion and break it on purpose: change the code or data so the check should fail, confirm it fails, then restore it.
5. End with a table: criterion, status (met, partly met, not met), evidence. Do not mark anything met without evidence.
