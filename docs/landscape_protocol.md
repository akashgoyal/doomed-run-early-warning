# Landscape analysis protocol (2026-12-16)

The method follows the Honorable-Mention ICML 2026 position paper (fixed query, stated filters, a
coding scheme and a table of all included papers).

## Steps

1. **Pool.** Run 26 fixed arXiv queries (`results/landscape/queries.txt`, 50 results each, relevance
   order; `scripts/landscape_search.py`). Add the 492 candidates of the related-work search, with
   abstracts fetched by `scripts/landscape_fetch_abstracts.py`. That gives 849 unique papers in
   `results/landscape/seen.json`.
2. **Rule-based prefilter** on title + abstract (`scripts/landscape_screen.py`). A paper passes if
   it mentions LLM agents, a run-level prediction or decision, an outcome and LLMs/GPT/SWE-. That
   leaves 192 papers (`prefiltered.csv`).
3. **Manual screen by title and abstract.** Include a paper if it reports a quantitative evaluation
   (AUROC/F1/accuracy, or compute saved against success lost) of a signal computed from an LLM
   agent's run (trajectory, internal states, confidence, behaviour) that predicts or detects the
   run's task failure, or that stops, aborts or restarts runs. Exclusions:
   - safety and attack monitors (the outcome is a violation, not task failure);
   - failure attribution without run-level prediction;
   - best-of-n selection verifiers that judge the final patch;
   - step-level tool-selection uncertainty;
   - injected-anomaly benchmarks without natural failures;
   - non-agent QA.

   **31 papers included** (`included.txt`). Full texts are in `data/raw_landscape/`, which is not
   committed.
4. **Coding** from full text (keyword search for within-task, difficulty, repeated-attempt and
   held-out-task language, then reading the passages; `coding.csv`):
   - **unit** of the main evaluation: pooled; pooled with held-out tasks; difficulty-stratified
     (including task-level signals); within task (any agent); within agent and task;
   - **signal type**, and whether it uses a *task-specific reference* (other runs of the same task);
   - the **within-agent-and-task result**: positive, null or mostly null;
   - whether the data has **repeated attempts**;
   - whether the paper **reports waste or efficiency per agent**.
5. **Recall check.** Seven papers known to be relevant before the search were checked (2610.05572,
   2610.35971, 2608.03222, 2605.06455, 2602.11619, 2607.06503, 2610.25525).
   - The first prefilter missed 2610.35971, whose abstract names only a Qwen model, not "LLM".
   - Adding coding-agent and model-family terms fixed it (192 → 203 prefiltered).
   - Screening the 11 new papers added one more inclusion (2609.09448). All seven recall papers are
     now included.

## Limitations

- One coder (Claude). The coding is mechanical for the unit of evaluation but not double-coded.
- arXiv only, 2024–2026; relevance ranking can change over time.
