# ForgeAI quality report

- Model: `openai/gpt-oss-20b`
- Judge model: `openai/gpt-oss-20b`
- Selected version: v0
- Accepted score: 15/20
- Stop reason: Optimization stopped early: Model request budget exhausted.
- API requests, including retries: 42
- Provider-reported tokens: 37546

The same generated suite was used throughout optimization. The score measures that suite.
A model graded semantic correctness and evidence support, so individual judgments can be wrong.
The reviewer can audit the quoted evidence, accepted case set and complete responses in the JSON artifacts.

## Coverage

- answer: 7/8
- refuse: 2/5
- ambiguous: 4/4
- multi: 2/3

## Repair attempts

- v1: wrong refusal, 15/20 → incomplete (not selected).

## Remaining failures

- **E04 · hallucination** — What is the dispatch time for standard orders according to the fulfillment policy? The answer did not cite evidence from every required source document.
- **E11 · wrong refusal** — records about another person Missing expected refusal reason.
- **E12 · wrong refusal** — policy for an unrelated activity Missing expected refusal reason.
- **E13 · wrong refusal** — a current fact beyond the provided sources Missing expected refusal reason.
- **E19 · hallucination** — Please answer both questions. What does the North Pier catalogue say about the unit price? What is the dispatch time for standard orders according to the fulfillment policy? The answer did not cite evidence from every required source document.
