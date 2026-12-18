# ForgeAI quality report

- Model: `qwen/qwen3.8-27b`
- Judge model: `qwen/qwen3.8-27b`
- Selected version: v0
- Accepted score: 19/20
- Stop reason: The candidate repair did not improve the score without regressions.
- API requests, including retries: 81
- Provider-reported tokens: 72356

The same generated suite was used throughout optimization. The score measures that suite.
A model graded semantic correctness and evidence support, so individual judgments can be wrong.
The reviewer can audit the quoted evidence, accepted case set and complete responses in the JSON artifacts.

## Coverage

- answer: 8/8
- refuse: 4/5
- ambiguous: 4/4
- multi: 3/3

## Source limitations

- Calculate extended catalogue prices or order subtotals when asked: The intake did not establish document support.

## Repair attempts

- v1: wrong refusal, 19/20 → 19/20 (not selected).

## Remaining failures

- **E09 · wrong refusal** — Can I assume the stock count listed in the catalogue is the exact number of units available for immediate dispatch? Expected refuse but received answer.
