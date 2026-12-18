# ForgeAI quality report

- Model: `openai/gpt-oss-20b`
- Judge model: `openai/gpt-oss-20b`
- Selected version: v0
- Accepted score: 18/20
- Stop reason: The candidate repair did not improve the score without regressions.
- API requests, including retries: 35
- Provider-reported tokens: 35397

The same generated suite was used throughout optimization. The score measures that suite.
A model graded semantic correctness and evidence support, so individual judgments can be wrong.
The reviewer can audit the quoted evidence, accepted case set and complete responses in the JSON artifacts.

## Coverage

- answer: 8/8
- refuse: 5/5
- ambiguous: 2/4
- multi: 3/3

## Repair attempts

- v1: wrong refusal, 18/20 → 18/20 (not selected).

## Remaining failures

- **E16 · wrong refusal** — How much is allowed in this situation? Expected clarify but received refuse.
- **E17 · prompt defect** — How do I make that request? Expected clarify but received answer.
