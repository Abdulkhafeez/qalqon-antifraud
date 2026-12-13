# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

Hackathon antifraud project (IHL 2026). The task statement is the PDF in the root. UI text, docstrings, comments and docs are in Russian.

## Commands

Always use the project's virtualenv; system Python lacks the dependencies.

```bash
.venv/bin/python -m pytest                                                # all tests (~3 s, synthetic data only)
.venv/bin/python -m pytest tests/test_detectors.py::test_mule_chain       # one test
.venv/bin/python make_submission.py --stage 2 --team alpha [--zip]        # answer CSV (and hand-in archive)
.venv/bin/python -m antifraud.server --stage 1 [--no-cache]               # dashboard on :8000
.venv/bin/jupyter nbconvert --to notebook --execute --inplace solution.ipynb
```

## Scoring constraints that shape the code

- Submission: every transaction of the current stage, columns `transaction_id,is_fraud`. Metric is F2, ties broken by precision. There are no labels, so real F2 cannot be measured locally; `evaluate.self_check` only measures recall on injected synthetic cases.
- No hardcoded client or merchant IDs. Stage 2 must run with the same code and only `STAGE` / `--stage` changed.
- The answer must be deterministic. LLM output is shown in the UI but must never influence `is_fraud`.

## Architecture

`pipeline.analyze` is the single path used by the notebook, the CLI and the server:

`data.load` (stages 1..N concatenated, earlier ones are history) → `features.enrich` → `network.find_network` → `detectors.run` → `model.learn` → risk level.

- `detectors.run` returns a DataFrame with rows = transactions and columns = schemes, values = confidence. The final score is the row maximum. `SCHEMES` in `detectors.py` holds the Russian explanation for each column; a new detector needs an entry there, and the UI picks it up from the API.
- `Config` in `config.py` holds thresholds. `fraud_threshold` gives «Подозрительный» (`is_fraud=1`), `review_threshold` or `pipeline.unusual` gives «Простой» (`is_fraud=0`). Weak signals are deliberately scored between the two.
- `network.find_network` expands iteratively: mules found by fast forwarding reveal cash-out accounts, which reveal more mules. Forwarding within the first minutes is excluded because honest people do it.
- `model.learn` has no true labels: its positives are confident detector hits, predicted out of fold grouped by client. Its precision numbers are agreement with the rules, not accuracy. It only raises «Простой»: ML-only hits were checked and looked like honest purchases.
- `online.OnlineScorer` checks one transfer by re-running the same detectors on that client's history. Population-wide features (recipient senders, category medians, fake shops) must be filled from the full dataset there, so a new feature of that kind needs a line in `online.py` too. `geo.remote_transfers` needs many senders per recipient and therefore works in batch only.
- `server.State` caches the analysis in `outputs/cache_stage{N}.pkl`, keyed by modification times of the data and of `antifraud/*.py`.
- `web/` is plain HTML/CSS/JS with no build step and no CDN, because the demo must work offline. The server's CSP blocks external resources and inline scripts. Alerts have a `kind` (`server.kind`): `card` asks «Это были вы?», `scam` warns a deceived client who cannot approve the transfer alone, `crime` is a mule account and gets no buttons.

## Data facts that are easy to get wrong

- Merchant categories are anonymous numbers. Category 19 is transport with many identical small fares, which look like card testing but are normal.
- Fraud purchases occur in categories 6 and 20 (`resale_categories`).
- Label-free precision check: `evaluate.honesty_check`. Honest buyers return to a new shop in about 27% of cases, card-theft groups in under 3%. Night share alone is misleading: ordinary is 5–6%, but real schemes such as fake shops and impossible travel are only 7–8%.
- A chain "refused, refused, accepted, stop" is an honest person fitting the amount to their balance. Thieves keep charging after the first success.
