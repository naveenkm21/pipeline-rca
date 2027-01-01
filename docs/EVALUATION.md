# Evaluation methodology

This document defines *how* the framework is evaluated. Measured results are produced by running
experiments (Evaluation page, or `python -m app.evaluation.cli`) and are never hard-coded.

## 1. Research question

> To what extent can dependency-aware retrieval, multi-agent evidence correlation and read-only hypothesis
> validation improve root-cause localization in data engineering pipelines compared with conventional RAG
> and graph-based approaches?

## 2. Benchmark: controlled synthetic incidents

`backend/app/evaluation/scenarios.py` generates each scenario deterministically from a seed. Every scenario
is a *real* DuckDB warehouse (≈11–12k transactions over 28 days, 3 sources, 6 dbt models, 2 dashboards)
plus the artifacts an engineer would have: dbt `manifest.json` and `run_results.json`, OpenLineage events,
git history (full before/after file contents), ingestion and dbt logs, source schema snapshots, a runbook.

A single fault is injected on the incident date (2026-12-10). Earlier partitions are built with the previous
code, emulating an incremental pipeline.

| Fault type | Injected fault | Root asset | Observable effect |
|---|---|---|---|
| `filter_change` | new `WHERE` predicate in `fct_revenue` excludes valid orders | `fct_revenue` | revenue ≈ −32…−36% |
| `join_change` | `LEFT JOIN` → `INNER JOIN` to a dimension missing guest customers | `fct_revenue` | revenue ≈ −22…−37% |
| `aggregation_change` | `SUM(revenue)` → `AVG(revenue)` in `agg_daily_revenue` | `agg_daily_revenue` | revenue ≈ −99.7% |
| `duplicate_records` | de-dup removed from `stg_transactions` while upstream re-delivers a partition | `stg_transactions` | revenue ≈ +24…+34% |
| `missing_data` | 1–2 of 5 ingestion partitions skipped | `raw_transactions` | revenue ≈ −39…−41% |
| `schema_change` | source switches amounts to minor units (cents) | `raw_transactions` | revenue ≈ ×100 |
| `pipeline_failure` | `agg_daily_revenue` run fails (OOM); partition never written | `agg_daily_revenue` | metric missing (stale) |
| `no_technical_fault` (control) | genuine volume decline in the source; a cosmetic commit ships the same day | — | revenue ≈ −35% |

**Distractors in every scenario:** an old commit on the faulty model (20 days earlier), a same-week commit on a
downstream model (`agg_marketing_roi`), a docs-only commit, a benign warning in the ingestion log, a failing
test on an unrelated model, an additive schema change on an unrelated source, an OpenLineage instrumentation
gap (one declared edge never observed) and an extra runtime-only landing node. Scenario `filter_change_a`
also contains an untrusted vendor note with a prompt-injection attempt.

**Suites.**
* **Suite A** (16 scenarios): 8 fault types × 2 seeds/variants.
* **Suite B** (8 scenarios): the same fault types, plus a *semantically neutral* change (e.g.
  `lower(trim(status))` → `trim(lower(status))`) deployed the same day on another upstream model. This tests
  whether a method can discriminate between concurrent changes, which are common in practice.

**Ground truth** (`ground_truth.json` per scenario): root asset, fault category, propagation path
(root → … → dashboard) and the set of relevant evidence ids (e.g. `commit:<sha>`, `log:ingestion.log`,
`dq:<test>`, `schema:<asset>`, `run:<asset>`).

### 2.1 Suite C: 104 problems on six pipelines

`backend/app/evaluation/suite_c.py`, built for step 3 of the project. Suites A and B use one pipeline; suite C uses six of different shape
(telecom, loans, shipments, energy, library, invoicing) with 82 faults and 22 cases where nothing is broken.

* **How a problem is made.** A healthy pipeline is really built in DuckDB. One fault is applied to a source table or to the SQL of one model,
  everything downstream is rebuilt, and the data tests are really executed.
* **Fault types.** The seven of suite A, plus wrong calculations (units, signs, swapped prices) and bad source values (empty references, changed codes, test
  records).
* **Conditions.** 50 faults start on the incident day; 32 affect all data, so there is no healthy period to compare with. Of the faults, 38 come with code history and 44 without.
* **Validity gate.** A fault must move the reported figure by at least 8%, fail a data test or stop a build. A healthy case must do none of these. All 104 pass.
* **No answer in the files.** Tests check on a sample of problems that neither the title nor the id of the fault occurs in what the methods receive.
* **Open and hidden half.** Telecom, shipments and library (50 problems) may be studied. Loans, energy and invoicing (54, `suite:C-hidden`) are for judging
  improvements: read only their totals.

### Threats to validity (state these in the thesis)
* The scenarios and the detectors were designed by the same team. Results on this benchmark are
  **in-distribution** and do not demonstrate generalisation to real pipelines.
* Fault magnitudes are large relative to day-to-day noise (CV ≈ 3–5%); subtle faults are not covered.
* Suites A and B have one pipeline topology (9–10 nodes); suite C has six, all still small. Larger graphs would stress the dependency prior more.
* Suite C was also written by us, with knowledge of what the agents check. The hidden half hides answers, not the design of the faults.
* Baselines are deterministic implementations (no LLM) unless an LLM provider is configured; an LLM-based
  RAG baseline may perform differently. Run with an LLM and report both.
* The architecture is open to a larger benchmark: add a `ScenarioSpec` or load external bundles through
  `bundle_from_directory` with the same `ground_truth.json` schema.

**Check of the problems.** An internal, tool-assisted consistency check on 2026-12-29 read all 104 descriptions and led to five corrections. It is **not** an independent human
review. The authors' own check of 20 randomly drawn problems (`docs/Problem_Review_Short.xlsx`) is still open.

* One invoicing problem was wrong: its SQL did more than its description said, and its effect was hidden by chance. It has a new fault (the exchange rate is added on top of the amount).
* Four reports said "100% lower" or "103% lower". They now say that the figure is almost zero or negative.

The other 99 problems are unchanged (compared file by file and table by table). **The results in sections 6.6 to 6.8 were measured before these corrections; section 6.9 was measured after them.**

## 3. Compared methods

| Mode | Description |
|---|---|
| `vector_rag` | Conventional RAG: FAISS top-5 over all chunks for the incident text; asset = rank-weighted vote of assets mentioned in retrieved chunks; category = lexical vote. Optional LLM picks asset/category from the retrieved context. |
| `hybrid_rag` | As above with BM25 + vector Reciprocal Rank Fusion. No dependency prior. |
| `graph_only` | Lineage graph + metadata signals only (failed runs, commits within 2 days, failing tests, schema type changes) on the metric's upstream; rank by signal weight, then proximity. No retrieval, no data queries. |
| `multi_agent_no_dependency` | The five agents with the dependency graph disabled: all assets are candidates, no lineage-based retrieval prior, no propagation analysis. |
| `full` | Proposed framework. |
| `ablation_no_dependency_retrieval` | Full, but retrieval without the dependency prior (graph still scopes the investigation). |
| `ablation_no_correlation` | Full, but each finding forms its own hypothesis; no cross-source / cross-asset evidence attachment. |
| `ablation_no_validation` | Full, but no hypothesis validation queries; ranking by evidence score only. |

### 3.1 Comparing language models

In the methods above the rules decide and a model only assists, so they say little about the model itself. Three further
methods let **the model alone decide**, with one identical prompt for every model:

| Mode | Evidence the model sees |
|---|---|
| `llm_direct` | one simple call: test results, logs, code changes, the SQL of every model and plain statistics of every table; no finding of our agents |
| `llm_rag` | the top-5 hybrid RAG chunks |
| `llm_agents` | the findings our agents collected: code changes, test results, logs, volume and value profiles, where the anomaly first appears |

Two methods let the model also **choose what to look at** (`app/agents/autonomous/`, results in 6.10):

| Mode | What it does |
|---|---|
| `autonomous` | the model picks one check from a fixed list of nine, reads the result and continues or answers. It sees no finding, hint or score of our agents |
| `autonomous_checked` | the same run, but the answer is dropped ("no conclusion") unless a check that does not involve the model supports it |

Limits: 10 model calls, 300 seconds, at least 4 checks before an answer, only tables upstream of the reported figure, the same kind of check at most twice in a row.
The model chooses a check and its table and columns from lists. It writes no SQL; every query is a template that passes the read-only validator. The fixed workflow is not changed.

Comparing the rows for one model shows what the agents' evidence adds. Comparing models within a row shows what the model adds.

* The agents' category hints, hypotheses, scores and validation results are withheld. Their findings are still processed
  observations, and "where the anomaly first appears" is a strong clue, so `llm_agents` measures framework and model together.
* There is no rule-based fallback. A reply that is not usable JSON, or names an unknown asset or category, counts as wrong and
  is reported as *unusable*. Connection errors are reported separately and left out of the averages.
* The model may answer "no technical fault". Naming a cause counts as a confident diagnosis.
* `vector_rag` and `hybrid_rag` with a model on keep the lexical guess when the model fails, so do not use them to rank models.
* Settings: temperature 0, seed 0, 4,096-token context (Ollama). Each model gets one untimed warm-up call before its runs.

```
python -m app.evaluation.cli --modes graph_only,full,llm_rag,llm_agents --models qwen2.5:3b-instruct,codellama:7b-instruct --out compare.json
```
In the app: Evaluation → turn on *Use AI models* → tick the models.

### 3.2 DQ-RCA

[DQ-RCA](https://github.com/autopost/dq-rca) (MIT, commit `758c1a7`, not peer reviewed) is the published system most similar to ours. We run its own code, not
a rebuilt version. `backend/app/evaluation/dqrca_adapter.py` only connects it to suite C, and its header lists every choice we made. The main ones:

* One day is one batch. Our tests become its data contracts and our commits its deploy events, including the changed lines. All thresholds are its defaults.
* It finds the place of the fault with statistics alone and uses a language model only for the cause. So "right table" does not depend on the model.
* It has 6 causes and we have 9 kinds of fault, so several of its causes are accepted for some kinds. This favours DQ-RCA.
* The rules for scoring and matching causes were written before the full run. After a trial on a few open problems we changed how identifiers are presented, which days count,
  and how the local models are made to return its answer format.

## 4. Metrics and denominators

Let *S* be the evaluated scenarios, *F ⊆ S* the fault scenarios and *C = S \ F* the controls.

| Metric | Definition | Denominator |
|---|---|---|
| **Localization accuracy** | fault scenario: predicted root asset = true asset **and** predicted category = true category; control: system reports no technical root cause | \|S\| |
| Fault localization accuracy | as above, faults only | \|F\| |
| Asset accuracy (top-1) | predicted root asset = true asset | \|F\| |
| Top-3 asset accuracy | true asset among the first 3 distinct non-rejected candidate assets | \|F\| |
| Control correct rate | control reported as "no technical root cause" | \|C\| |
| **Dependency-path precision** | \|P ∩ T\| / \|P\|, P = predicted propagation path (root → metric), T = true path; P = ∅ counts as 0 | \|F\| |
| Dependency-path recall | \|P ∩ T\| / \|T\| | \|F\| |
| **Evidence precision** | \|E ∩ R\| / \|E\|, E = artifact evidence ids cited for the top diagnosis (RAG: ids of the top-5 chunks), R = relevant ids | scenarios with \|E\| > 0 |
| **Evidence recall** | \|E ∩ R\| / \|R\| | scenarios with \|R\| > 0 |
| **False diagnosis rate** | system states a root cause with conclusion *confirmed* or *strongly supported* and it is wrong (on controls: any confident diagnosis) | \|S\| |
| Assets investigated | assets the method examined (agents: assets with any evidence collected or profiled) | mean over \|S\| |
| Diagnostic steps | accepted read-only queries + retrieval calls | mean over \|S\| |
| Latency | wall-clock time per scenario and mode, excluding one-off scenario build and chunk embedding | mean / median over \|S\| |

An *inconclusive* answer on a fault scenario is counted as incorrect but **not** as a false diagnosis.

### 4.1 Rules for the final comparison

Written on 2026-12-29, **before** the final run.

* **Main result:** the 54 problems of the hidden half (42 faults, 12 healthy). All 104 problems are reported as well, but the agents were improved on the open half.
* **Main measure:** right table and right kind of fault, over the faults. Second measure: right table only, because it needs no mapping of DQ-RCA's causes. Third: naming a
  fault on a healthy pipeline.
* **Repeats:** four local models (Qwen2.5 3B, Llama 3.2 3B, Gemma 2 2B, Phi-3.5), each with seeds 1, 2 and 3 at temperature 0.2 and an 8,192-token context. Methods without a model always give the same answer and run once.
* **Left out before the start:** CodeLlama 7B. It does not fit into the 6 GB graphics card at this context size and would have needed a different memory setting from the others.
  A trial on five open problems was used only to measure time and to check that the programs work; no setting was changed because of its answers.
* **Unit:** the problem. A repeated method scores the share of its repeats that were right, so three repeats do not count as three problems.
* **Intervals (95%):** Wilson for single runs; otherwise a bootstrap over problems (20,000 rounds).
* **Tests:** each method against the full framework, paired by problem, exact two-sided sign-flip test (for single runs this is the exact McNemar test), Holm correction over all
  methods in one table, 0.05 as the limit.
* **Errors and unusable answers** count as wrong. Problems, code and settings are not changed after the start; `--resume` refuses to continue if they are.
* **Known weakness:** the problems come from six pipelines that we wrote. Problems of one pipeline are alike, so the intervals are somewhat too narrow, and they say nothing about
  pipelines of other people.

Code: `backend/app/evaluation/stats.py`.

## 5. Running experiments

* UI: Evaluation → *New experiment*, choose modes and scenarios, optionally enable the LLM.
* CLI (writes JSON to `backend/data/experiments/`):
  ```
  cd backend
  python -m app.evaluation.cli --modes all --scenarios all --out results.json
  ```
* Suite C (section 2.1), in parts that can run at the same time:
  ```
  python -m app.evaluation.cli --modes all --scenarios suite:C --part 1/2 --out c1.json
  python -m app.evaluation.cli --modes all --scenarios suite:C-hidden --part 1/2 --out h1.json
  ```
* DQ-RCA (section 3.2), from its own Python environment with `duckdb` installed. Build the suite C problems first by running any method on them:
  ```
  PYTHONPATH=<dq-rca>/src python app/evaluation/dqrca_adapter.py --scenarios data/scenarios --suite C --models qwen2.5:3b-instruct --out dq.json
  ```
* Repeats, and continuing after an interruption (add `--resume` to the same command):
  ```
  python -m app.evaluation.cli --modes llm_direct,llm_rag,llm_agents --models qwen2.5:3b-instruct --seeds 1,2,3 --temperature 0.2 --scenarios suite:C-hidden --out final/h.json
  python -m app.evaluation.stats "data/experiments/final/*.json"
  ```
* DataTrace (section 6.4). Clone it outside this repository and install `pandas`, which it needs:
  ```
  python -m app.evaluation.datatrace --repo <path> --out data/experiments/datatrace.json
  python -m app.evaluation.datatrace --repo <path> --modes llm_rag,llm_agents,llm_direct --models qwen2.5:3b-instruct
  python -m app.evaluation.datatrace --repo <path> --healthy          # nothing is broken; every named asset is a false alarm
  python -m app.evaluation.datatrace --repo <path> --bird-schemas flash_schema.jsonl,open_schema.jsonl   # the 11 lifted environments
  ```
Record the environment the run reports (embedder, LLM, Python, platform) with every result table.

## 6. Measured results

**The final comparison is section 6.9.** Sections 6.1 to 6.8 are earlier, smaller or intermediate runs, kept for transparency.

Run on **2026-12-14** from the Evaluation page, with embeddings **bge-small-en-v1.5** (CPU), **no LLM**, Python 3.13.1, Windows 11, on a laptop CPU. Suite A has 16 scenarios: 14 with a fault and 2 controls. Percentages are over the denominators defined in section 4, and latency is the mean per scenario.

| Method | Loc. acc. (n=16) | Fault scen. (n=14) | Controls (n=2) | Top-3 asset | Path recall | Evid. P | Evid. R | False diag. | Steps | Latency ms |
|---|---|---|---|---|---|---|---|---|---|---|
| Conventional vector RAG | 0.0% | 0.0% | 0.0% | 57.1% | 25.9% | 5.6% | 28.6% | 100.0% | 1 | 64 |
| Hybrid RAG (BM25 + vector) | 0.0% | 0.0% | 0.0% | 57.1% | 25.9% | 3.1% | 14.3% | 100.0% | 1 | 59 |
| Graph-only dependency analysis | 87.5% | 100.0% | 0.0% | 100.0% | 100.0% | 87.5% | 71.4% | 12.5% | 0 | 4 |
| Multi-agent without dependency-aware retrieval | 87.5% | 100.0% | 0.0% | 100.0% | 33.1% | 76.2% | 90.5% | 12.5% | 23 | 2,478 |
| **Proposed framework (full)** | **100.0%** | **100.0%** | **100.0%** | 100.0% | 100.0% | 70.5% | 100.0% | **0.0%** | 11 | 1,216 |
| Ablation: no dependency-aware retrieval | 100.0% | 100.0% | 100.0% | 100.0% | 100.0% | 77.6% | 100.0% | 0.0% | 11 | 1,237 |
| Ablation: no evidence correlation | 87.5% | 100.0% | 0.0% | 100.0% | 100.0% | 87.5% | 66.7% | 12.5% | 11 | 1,228 |
| Ablation: no hypothesis validation | 87.5% | 85.7% | 100.0% | 100.0% | 100.0% | 70.5% | 95.2% | 12.5% | 8 | 888 |

How to read these numbers:

* **Small n.** There are 16 scenarios and only 2 controls, so one scenario moves an accuracy by 6.25 points and one control by 50 points. Confidence intervals would be wide. Do not report these as general accuracy figures.
* **The single-fault suite is easy for lineage.** Graph-only analysis localises every fault scenario. In Suite A the full framework's advantage comes entirely from the controls, where it correctly reports "no technical fault", and from the absence of false diagnoses. Suite B, which adds concurrent harmless changes, is the harder test and should be run and reported separately.
* **Dependency-aware retrieval showed no measurable effect** on localisation in this benchmark: the full framework and its ablation score the same. This is a null result and should be reported as one.
* **Evidence precision of the full framework (70.5%) is lower than graph-only (87.5%)**, because it cites more supporting items (for example retrieved documents and profiles). Evidence recall is higher.
* **Latency** is measured on one machine and includes the validation queries. It is useful only for comparing methods within this run.
* The RAG baselines name a plausible asset among their top 3 in 57% of fault scenarios, but they mis-categorise the fault. Their "confident" answers therefore all count as false diagnoses under the definition in section 4.

### 6.2 Suite B (concurrent harmless change)

Run on **2026-12-14** with the CLI (`--modes all --scenarios all`), embeddings **bge-small-en-v1.5** (CPU), **no LLM**, Python 3.13.1, Windows 11; 192 runs in 407 s. The same run reproduced the Suite A table above exactly. Suite B has 8 scenarios: 7 with a fault and 1 control. Each one also deploys a semantically neutral commit (for example `lower(trim(status))` → `trim(lower(status))`) on another upstream model on the incident date. Steps are shown to one decimal place here.

| Method | Loc. acc. (n=8) | Fault scen. (n=7) | Control (n=1) | Top-3 asset | Path recall | Evid. P | Evid. R | False diag. | Steps | Latency ms |
|---|---|---|---|---|---|---|---|---|---|---|
| Conventional vector RAG | 0.0% | 0.0% | 0.0% | 57.1% | 25.9% | 5.0% | 28.6% | 100.0% | 1 | 44 |
| Hybrid RAG (BM25 + vector) | 0.0% | 0.0% | 0.0% | 57.1% | 25.9% | 3.1% | 14.3% | 100.0% | 1 | 46 |
| Graph-only dependency analysis | 62.5% | 71.4% | 0.0% | 100.0% | 94.3% | 68.8% | 64.3% | 37.5% | 0 | 7 |
| Multi-agent without dependency-aware retrieval | 87.5% | 100.0% | 0.0% | 100.0% | 33.1% | 78.6% | 90.5% | 12.5% | 23.6 | 1,947 |
| **Proposed framework (full)** | **100.0%** | **100.0%** | **100.0%** | 100.0% | 100.0% | 70.5% | 100.0% | **0.0%** | 11.5 | 1,019 |
| Ablation: no dependency-aware retrieval | 100.0% | 100.0% | 100.0% | 100.0% | 100.0% | 77.6% | 100.0% | 0.0% | 11.5 | 933 |
| Ablation: no evidence correlation | 87.5% | 100.0% | 0.0% | 100.0% | 100.0% | 87.5% | 66.7% | 12.5% | 12.4 | 1,069 |
| Ablation: no hypothesis validation | 75.0% | 85.7% | 0.0% | 100.0% | 100.0% | 61.7% | 95.2% | 25.0% | 8 | 748 |

How to read these numbers:

* **The concurrent change breaks graph-only analysis.** On fault scenarios it falls from 100% (Suite A) to 71.4% (5 of 7). In `missing_data_c` and `schema_change_c` it blames `stg_transactions`, the model that received the harmless commit, instead of the true root `raw_transactions`. Its false-diagnosis rate rises from 12.5% to 37.5%. This is the first result in which the agentic methods beat the lineage heuristic on fault localisation.
* **Evidence-based methods are robust to the distractor.** The full framework, both multi-agent variants and the no-correlation ablation keep 100% on fault scenarios, because they inspect what each change does rather than only where it sits in the graph.
* **Hypothesis validation matters under concurrency.** Without it, the framework misattributes `duplicate_records_c` to `raw_transactions` and also fails the control (75.0% overall versus 100%).
* **Dependency-aware retrieval still shows no effect** on localisation: the full framework and its ablation score the same on Suite B as on Suite A. The null result holds on both suites.
* **The control result rests on one scenario.** Only the full framework and the no-retrieval ablation call `no_technical_fault_c` correctly. With n=1, this column shows behaviour, not a rate.
* **Small n again.** With 7 fault scenarios, one scenario moves fault accuracy by 14.3 points. Suite B is a stress test with a specific distractor design, not a representative sample.

### 6.3 Five language models (Suites A and B together)

Run on **2026-12-28** with the CLI, embeddings **bge-small-en-v1.5**, Ollama 0.18.2 on an RTX 4050 Laptop GPU (6 GB), with
the settings in section 3.1. There are 24 scenarios: 21 with a fault and 3 controls. Each model answered each scenario once
per method. Cells are counts of scenarios, because n is small. "Asset" counts faults where the asset was right, whatever the category.

| Model | RAG: correct (n=24) | Agents' evidence: correct (n=24) | Asset, RAG (n=21) | Asset, agents (n=21) | False diag., RAG | False diag., agents | Unusable, RAG | Unusable, agents |
|---|---|---|---|---|---|---|---|---|
| qwen2.5:3b-instruct | 6 | 12 | 5 | 13 | 17 | 10 | 0 | 2 |
| codellama:7b-instruct | 3 | 12 | 3 | 17 | 7 | 9 | 10 | 3 |
| gemma2:2b | 4 | 10 | 6 | 18 | 18 | 14 | 2 | 0 |
| llama3.2:3b | 1 | 13 | 3 | 16 | 11 | 11 | 12 | 0 |
| phi3.5 (3.8B) | 2 | 7 | 4 | 9 | 9 | 9 | 13 | 8 |

For reference on the same 24 scenarios: graph-only gets 19 and the full framework gets 24. The full framework also gets 24
without any model (sections 6 and 6.2), so its score comes from the rules and validation queries, not from a model.

How to read these numbers:

* **The agents' evidence helped every model.** All five diagnosed more scenarios correctly with it than with RAG results.
* **No model matched the full framework or graph-only analysis** when it decided alone, even with the agents' evidence.
* **Models found the place more often than the cause.** With the agents' evidence, gemma2:2b named the right asset in 18 of 21
  faults but was fully correct in 10. The findings state where the anomaly first appears, which partly explains this.
* **Models rarely accept "no technical fault".** With the agents' evidence, no model got any of the 3 controls right.
* **False diagnoses did not always fall.** They rose for codellama:7b-instruct (7 to 9), which gave fewer unusable answers and
  so more confident wrong ones, and stayed the same for llama3.2:3b and phi3.5.
* **Do not rank the models from this.** Four of the five are within three scenarios of each other (10 to 13).
* **Strict marking barely matters.** Accepting a prefixed name such as `dbt.agg_daily_revenue` changes only llama3.2:3b with
  RAG, from 1 to 4.
* **Latency is not reported.** Model downloads ran on the same machine during the first two models' runs.
* These are small quantised models on one synthetic benchmark. Larger or hosted models may behave differently and were not tested.

### 6.4 External benchmark: first trial on DataTrace

Run on **2026-12-28** on [DataTrace](https://github.com/HKUSTDial/datatrace) (MIT licence, commit `48a89e5`), which we did not
design. We used all 21 faults of its three built-in projects (ecom, retails, warehouse). No agent, rule or prompt was changed for this
trial. The connector is `backend/app/evaluation/datatrace.py`; its docstring lists what our methods were given.

"Located" means that the answer named the table or model holding the injected fault. "Located + category" also needs the right fault category.

| Method | Located (n=21) | Located + category | No answer |
|---|---|---|---|
| Always blame the table where the problem was noticed | 3 | 0 | 0 |
| Hybrid RAG | 3 | 0 | 0 |
| Graph-only | 3 | 0 | 12 |
| **Full framework, no model** | **2** | **0** | **16** |

| Model | RAG: located | Agents' evidence: located | All evidence in one prompt: located |
|---|---|---|---|
| qwen2.5:3b-instruct | 3 | 3 | 3 |
| llama3.2:3b | 3 | 3 | 2 |
| gemma2:2b | 3 | 4 | 4 |

**Nothing we tested did meaningfully better than always blaming the table where the problem was noticed.** The 24 of 24 on our
own scenarios does not carry over to this benchmark. Why, from reading the findings of every task:

* **No commit history.** DataTrace has none, and our strongest hypotheses start from a code change.
* **No sudden day.** Our profiling compares the incident day with the days before. These faults affect the whole table.
* **A failing test is blamed on the table it tests.** Our agents do not trace it to the table that introduced the bad rows.
* **Stale-data false alarms (a defect).** A customer table with no new rows on the incident day is reported as stale. This produced a
  confident answer in 4 build failures: 3 were wrong, and 1 named the right table for the wrong reason.
* **The small models mostly name the table in the symptom,** even with all the evidence in one prompt.

Limits of this trial:

* These numbers are **not DataTrace's RC@1** and must not be compared with its leaderboard. We score a fault category through our own mapping, and
  our methods answer once instead of exploring step by step.
* DataTrace incidents have no date, so the connector uses the latest date in the data. The stale-data false alarms depend on this choice.
* In 3 tasks the reference object is a constraint and in 1 a column. We credit the table that holds it.
* 21 tasks on three small projects, one run each. Differences of one task mean nothing. Two of the 189 model calls timed out while a
  model was loading and were repeated.
* **These 21 tasks have now been inspected.** Later improvements must be judged on tasks that were not used to design them.

### 6.5 After improving the agents: a test on unseen problems

Run on **2026-12-29**, no language model. The trial in 6.4 led to three changes: tables that do not receive rows every day are no longer
called stale, failed tests and builds are traced to their origin, and general checks find some faults without code history
(`backend/app/agents/structural_checks.py`).

**The unseen set.** DataTrace generates 11 more environments from BIRD-CRITIC database schemas (MIT licence). We had not opened their
problems while designing the changes. The agent code was finished and hashed (`23358718c9ee...`) before the schemas were downloaded. The set has 47 faults.
DataTrace's own rules reject 12 of them because the planted fault has no visible effect, which leaves 35. We added the 11 pipelines
with nothing broken.

| Method, first and only run before any inspection | Located (n=35) | Wrong answer | No answer | Located, all 47 | False alarms, healthy (n=11) |
|---|---|---|---|---|---|
| Always blame the table where the problem was noticed | 0 | 35 | 0 | 0 | 11 |
| Hybrid RAG | 0 | 35 | 0 | 0 | 11 |
| Graph-only | 0 | 28 | 7 | 0 | 0 |
| Full framework before the changes | 0 | 0 | 35 | 0 | 0 |
| **Full framework after the changes** | **21** | **11** | **3** | **21** | **0** |

The fault category was also right in all 21. On the 12 rejected faults the framework gave no answer.

| Fault type | Located (n=35) |
|---|---|
| Repeated keys in a source table | 11 of 11 |
| Wrong join key | 9 of 9 |
| Renamed column | 1 of 1 |
| Empty values in a source table | 0 of 11 |
| Date filter that drops valid rows | 0 of 3 |

**All 11 wrong answers were one mistake, made with confidence.** An empty join key further upstream left rows without a partner, and the framework
blamed the join. We corrected this and made claims about joins stricter: a join is blamed only if a better key is measured. Six of the nine
join answers above did not meet that standard, so part of the 21 rests on weak evidence.

**After that correction** the framework locates 27 of the 35, with 1 wrong answer, 7 without an answer and 0 false alarms on 11 healthy pipelines.
**This is a development result, not an unseen one**, because we had read these problems before the correction. Quote 21 of 35 as the unseen result.

Checks on sets used during development, with the final code:

| Set | Before | After |
|---|---|---|
| DataTrace, 21 faults of section 6.4 | 2 | 18 |
| DataTrace, 6 healthy pipelines of the same projects | not run | 0 false alarms |
| Our own 24 scenarios, full framework | 24 | 24 |
| Our own 24, without correlation / without validation | 21 / 20 | 21 / 20 |

Limits:

* **The unseen environments are new, the fault types are not.** They come from the same fault generator as the 21 problems we studied, and one template
  builds all 11 environments. The 35 problems are closer to 5 different situations than to 35 independent ones, so do not compute a
  significance test over them as if they were independent.
* 3 of the 21 development faults are still counted as wrong. DataTrace names the uniqueness rule that was switched off; we name the source table with the repeated rows.
* Date filters are found only if the model's description states the period. Otherwise the framework gives no answer.
* These numbers are not DataTrace's RC@1 (see 6.4). Language models were not rerun with the new evidence.
* **All 35 problems have now been inspected.** The next change needs new problems again.

### 6.6 Suite C: 104 new problems

Run on **2026-12-29**, no language model. The agent code was frozen before the problems were written (`4a62b0708721...`) and is the same in
every row. "Correct" means the right table and the right kind of fault.

| Method | Faults correct (n=82) | Open half (n=40) | Hidden half (n=42) | Named a wrong table or kind | No answer | False alarms, healthy (n=22) |
|---|---|---|---|---|---|---|
| Vector RAG | 2 | 1 | 1 | 80 | 0 | 22 |
| Hybrid RAG | 7 | 3 | 4 | 75 | 0 | 22 |
| Graph-only | 24 | 12 | 12 | 25 | 33 | 6 |
| Agents without the dependency graph | 38 | 23 | 15 | 5 | 38 + 1 crash | 4 |
| **Full framework** | **50 (61%)** | **27** | **23** | **3** | **28 + 1 crash** | **3** |
| Full, without dependency-aware retrieval | 50 | 27 | 23 | 3 | 28 + 1 crash | 3 |
| Full, without evidence correlation | 44 | 23 | 21 | 9 | 28 + 1 crash | 3 |
| Full, without hypothesis validation | 27 | 12 | 15 | 18 | 36 + 1 crash | 12 |

What this shows:

* The framework is usually right when it names a cause (50 of 53), and says nothing when it is unsure. Its main weakness is the 28 faults without an answer.
* Checking each hypothesis with queries matters most: without it 23 fewer faults are correct and there are 4 times as many false alarms.
* **Dependency-aware retrieval made no difference here.** Every count is the same without it. The dependency graph itself does help (38 to 50), through
  the order of investigation and not through document retrieval. The thesis should not claim a benefit for the retrieval part from this suite.
* By kind of fault, correct answers were: wrong join 6 of 7 (the seventh is the crash), duplicates 9 of 10, failed run 4 of 5, filter 5 of 7, source or column change 8 of 12, bad values 6 of 11,
  calculation 6 of 12, sum or average 3 of 6, **missing rows 3 of 12**.
* Faults that start on one day with code history: 24 of 33. Faults that affect all data without code history: 13 of 27 (one of these is the crash).

**Two corrections to the problems after a first run.** The first run gave 47 of 82 and 5 false alarms (hidden half: 23 of 42 and 2, the same as above).
Reading the answers for the open half showed two flaws in the problems, not in the agents: the library reports had no date, so November data was
compared with the day of the run; and a partly loaded table left the same evidence as a genuinely quiet day. Reports now always have a date and the
loader log states how many rows the source had. All methods were run again; the agents were not changed.

**One crash.** The full framework and its variants stopped with an error on `c_shipments_wrong_carrier_key`, where a column has no values at all. It is counted
as wrong above. It was fixed after the run, and the table was not updated. The CLI summary leaves crashed runs out of its averages, so it shows 50 of 81.

Limits: we wrote the problems ourselves and knew what the agents check; the 82 faults share six pipelines and are not independent; the hidden half was
only read as totals (per suite, per kind of fault and per condition); whether the problems are realistic is still to be judged by two people
(`docs/Problem_Review_Sheet.xlsx`); no significance test and no language model yet.

### 6.7 Comparison with a simple AI call and with DQ-RCA

Run on **2026-12-29** on the 104 problems of suite C (82 faults, 22 healthy), with two local models, one run each, temperature 0, 8,192-token context.
"Right table and kind" is the main score. The rows without a model are those of section 6.6.

| Method | Model | Right table (n=82) | Right table and kind | Named a wrong table | No answer | Names a fault on healthy (n=22) |
|---|---|---|---|---|---|---|
| **Our framework** | none | **52** | **50** | **1** | 28 + 1 crash | **3** |
| DQ-RCA | Qwen2.5 3B | 41 | 23 | 26 | 15 | 10 |
| DQ-RCA | Llama 3.2 3B | 41 | 11 | 26 | 15 | 10 |
| One simple AI call | Qwen2.5 3B | 34 | 17 | 43 | 5 | 21 |
| One simple AI call | Llama 3.2 3B | 12 | 4 | 70 | 0 | 22 |
| AI with RAG results | Qwen2.5 3B | 21 | 13 | 58 | 3 | 19 |
| AI with RAG results | Llama 3.2 3B | 23 | 11 | 59 | 0 | 22 |
| AI with our agents' evidence | Qwen2.5 3B | 47 | 28 | 33 | 2 | 18 |
| AI with our agents' evidence | Llama 3.2 3B | 41 | 12 | 40 | 1 | 21 |

Unusable replies count as a wrong table on faults and as a named fault on healthy pipelines. For DQ-RCA the last column counts every incident it opens.

**Where the difference with DQ-RCA comes from** (right table):

| Faults | Our framework | DQ-RCA |
|---|---|---|
| Start on one day (n=50) | 35 | **36** |
| Affect all data, no healthy period (n=32) | **17** | 5 |

* **On faults that start suddenly the two are equal.** Our lead comes from faults that were always there. DQ-RCA compares each day with earlier days, so it is not built for those.
* DQ-RCA is better at **missing rows** (8 of 12, ours 3) and failed runs (5 of 5, ours 4). We are ahead on duplicates (9 of 10 against 4), bad values (8 of 11 against 5) and
  filters (5 of 7 against 2).
* They find different faults: both 28, only ours 24, only DQ-RCA 13, neither 17. Combining day-by-day statistics with our checks could reach more.
* All 10 of its alarms on healthy pipelines are real changes in business volume (5 drops, 5 rises). Reporting those is what a monitoring system is for, and it raised
  none on the 12 healthy cases without such a change.

**What the AI rows show:** for both models, the evidence of our agents gives more right tables than the raw files (47 against 34, 41 against 12). Small models rarely
say that nothing is wrong. Our rules without a model score higher than any of the AI rows.

Limits:

* **DQ-RCA's cause scores are not its real strength.** Its authors evaluated it with Claude Haiku; we used 3B local models. Compare the "right table" column, which does not depend on the model.
* DQ-RCA had no history for tables without a date. In real use it would have collected that itself.
* It never receives the user's report, and it was built to watch a pipeline continuously, not to answer one question.
* "One simple AI call" with a large commercial model may score much higher. **This comparison does not show that our framework beats AI in general**, only these two small models.
* We wrote suite C ourselves and knew what our own agents check. This favours our framework.
* The crash fix of section 6.6 is active in the row "AI with our agents' evidence" but not in the row of our framework. Response times were not measured, because parts ran side by side.

### 6.8 After fixing the weak spots found in 6.6 and 6.7

Run on **2026-12-29**, no LLM. The agents were changed while looking at the **open** half only, then frozen (hash of all agent files `e2637e1c…`), then run **once** on
the hidden half, of which we read totals only.

| Full framework | Right table and kind, before | after | False alarms, before | after |
|---|---|---|---|---|
| **Hidden half** (42 faults, 12 healthy) | 23 (55%) | **24 (57%)** | 2 | **0** |
| Open half (40 faults, 10 healthy) | 27 (68%) | 39 (98%) | 1 | 0 |

**Only the hidden row says how good the system is.** The open row shows that the inspected problems are solved, nothing more.

* **The fixes hardly generalise for finding faults:** one more hidden fault is right and none became wrong. The gap between 98% and 57% is overfitting to the open problems.
* **They do generalise for healthy pipelines:** no false alarm is left in either half (3 of 22 before). With so few healthy cases this is encouraging, not proof.
* The answers stay careful: 1 wrong table among the 42 hidden faults, 15 without an answer.
* No regression: suites A and B 24 of 24 as before; DataTrace (section 6.5) gives the same answers as before, 27 of 47 located and 0 false alarms on 11 healthy pipelines.
* On the hidden half the framework names the right table in 26 of 42 faults, DQ-RCA in 21, with 0 against 6 alarms on the 12 healthy pipelines. The limits of section 6.7 apply.

What was changed: the main path follows the fact table instead of a lookup table; sources beside the main path are profiled too; gaps in running row numbers separate lost
rows from a quiet day; new checks for days without rows, missing entries in a joined table, condition values that no longer arrive, a sort order or an average that contradicts
the model's description, and reports that are wrong by a round factor. Still not found in the open half: two prices that are swapped, which needs the meaning of the columns.

Limits:

* While reading the code during the fixes we displayed the definitions of 4 hidden faults by mistake. They were not used. Without them: 22 of 38 before, **23 of 38** after.
* The hidden half has now been used twice. It must not guide further changes; another round of improvement needs new problems.
* The row-number check works well here because our generator numbers rows without gaps. Real systems skip numbers for other reasons; then the check does not apply.
* Only the full framework and graph-only (unchanged: 24 of 82) were rerun. Sections 6.6 and 6.7 show the earlier version of the agents.

### 6.9 Final comparison

Run from **2026-12-29 to 2026-12-31** on the corrected 104 problems, following the rules of section 4.1, which were written before the start. 24 methods, 5,824 runs, no run
ended in an error. Four local models (Qwen2.5 3B, Llama 3.2 3B, Gemma 2 2B, Phi-3.5), three repeats each at temperature 0.2. The agents are the frozen version of section 6.8.
These numbers replace those of sections 6.6 to 6.8. All tables with every interval: [FINAL_STATISTICS.md](FINAL_STATISTICS.md).

Counts of repeated methods are means of three repeats. p compares with the full framework (paired, exact, Holm-corrected for 23 comparisons).

| Method | Hidden: right table and kind, of 42 | 95% interval | p | Hidden: right table, of 42 | p | Hidden: false alarms, of 12 | All: table and kind, of 82 | All: false alarms, of 22 |
|---|---|---|---|---|---|---|---|---|
| **Full framework** | 24 (57%) | 42% to 71% | – | 26 (62%) | – | 0 | 63 | 0 |
| without dependency-aware document search | 24 (57%) | 42% to 71% | 1.000 | 26 (62%) | 1.000 | 0 | 63 | 0 |
| without combining evidence | 22 (52%) | 38% to 67% | 1.000 | 24 (57%) | 1.000 | 0 | 58 | 0 |
| without the dependency graph | 16 (38%) | 25% to 53% | 0.039 | 16 (38%) | 0.027 | 0 | 45 | 0 |
| without checking hypotheses in the data | 15 (36%) | 23% to 51% | 0.047 | 17 (40%) | 0.125 | 6 | 32 | 12 |
| AI decides from our agents' evidence, Qwen | 14.7 (35%) | 22% to 48% | 0.054 | 24.7 (59%) | 1.000 | 11.3 | 29.3 | 20.3 |
| Graph only | 12 (29%) | 17% to 44% | 0.011 | 12 (29%) | 0.009 | 3 | 24 | 6 |
| AI decides from our agents' evidence, Phi | 11.7 (28%) | 17% to 40% | 0.003 | 16.7 (40%) | 0.114 | 11 | 20.7 | 20.7 |
| AI decides from our agents' evidence, Gemma | 10 (24%) | 13% to 37% | 0.002 | 21.7 (52%) | 1.000 | 11 | 18.7 | 20.7 |
| AI with RAG, Qwen | 9.3 (22%) | 12% to 34% | 0.003 | 14 (33%) | 0.060 | 10.7 | 13.3 | 19.7 |
| DQ-RCA, Qwen | 9 (21%) | 12% to 33% | 0.008 | 22 (52%) | 1.000 | 6 | 18.3 | 10 |
| One simple AI call, Qwen | 8.7 (21%) | 10% to 32% | <0.001 | 16.7 (40%) | 0.125 | 11.7 | 14.3 | 21.3 |
| DQ-RCA, Llama | 7.7 (18%) | 10% to 27% | 0.003 | 22 (52%) | 1.000 | 6 | 12 | 10 |
| AI decides from our agents' evidence, Llama | 7 (17%) | 8% to 26% | <0.001 | 22.7 (54%) | 1.000 | 11.3 | 16 | 21 |
| AI with RAG, Llama | 6.3 (15%) | 6% to 25% | <0.001 | 13 (31%) | 0.017 | 10.7 | 9.3 | 20 |
| AI with RAG, Gemma | 5.7 (13%) | 4% to 24% | <0.001 | 10.7 (25%) | 0.009 | 12 | 9.3 | 22 |
| One simple AI call, Llama | 4.7 (11%) | 4% to 20% | <0.001 | 9 (21%) | <0.001 | 11.7 | 7 | 21.7 |
| DQ-RCA, Phi | 4.3 (10%) | 4% to 18% | <0.001 | 22 (52%) | 1.000 | 6 | 6 | 10 |
| Hybrid RAG | 4 (10%) | 4% to 22% | <0.001 | 9 (21%) | 0.015 | 12 | 7 | 22 |
| One simple AI call, Gemma | 3.3 (8%) | 2% to 16% | <0.001 | 7 (17%) | <0.001 | 12 | 6 | 22 |
| AI with RAG, Phi | 2.7 (6%) | 2% to 11% | <0.001 | 5.7 (13%) | <0.001 | 12 | 4.3 | 22 |
| One simple AI call, Phi | 2 (5%) | 0% to 11% | <0.001 | 5.3 (13%) | <0.001 | 12 | 2.7 | 22 |
| Vector RAG | 1 (2%) | 0% to 12% | <0.001 | 5 (12%) | <0.001 | 12 | 3 | 22 |
| DQ-RCA, Gemma | 0 (0%) | 0% to 0% | <0.001 | 22 (52%) | 1.000 | 6 | 0 | 10 |

**What the results support (hidden half):**

* The framework names the right table and kind in 24 of 42 faults (57%, interval 42% to 71%) and raised no alarm on 12 healthy pipelines (interval 0% to 24%).
* It is better on this measure than DQ-RCA, a simple AI call and AI with RAG, with each of the four models.
* Using the dependency graph helps (24 against 16, p = 0.039), and so does checking hypotheses in the data (24 against 15, p = 0.047). Both are close to the limit of 0.05.

**What they do not support:**

* **No proven advantage in finding the table alone.** The framework finds 26 of 42, DQ-RCA 22, a model reading our agents' evidence up to 24.7 (Qwen); p = 1.0 in each case.
  The advantage over DQ-RCA lies in naming the kind of fault.
* **Best model with our agents' evidence:** Qwen reaches 14.7 against 24, but p = 0.054 misses the limit.
* **Dependency-aware document search has no effect at all** (same count), and combining evidence has no proven effect (24 against 22, p = 1.0).
* **False alarms against DQ-RCA** (0 against 6 of 12): not significant after correction (p = 0.28) with so few healthy pipelines. On all 22 it is (p = 0.016), but the open half was
  used for improving the agents.

Limits:

* The hidden half was run before with the same agents (section 6.8), so this is a repetition with corrected problems and new methods, not a first look.
* **DQ-RCA's kind of fault depends on the model.** It was built for a much larger model. In 229 of 234 located incidents Gemma cited no evidence, and DQ-RCA's own check rejected its
  answer; this is why Gemma scores 0 (its interval of 0% to 0% is an artefact of the bootstrap). Without a cause: Phi 124, Qwen 32, Llama 13 of 234. Its causes also had to be mapped to our kinds. The "right table" columns are free of both.
* **Unusable answers:** Phi gave 285 in 936 runs of the three AI methods, for example kinds of fault that are not on the list; Qwen 82, Gemma 45, Llama 14. They count as wrong.
* Only small local models (2 to 4 billion parameters) were tested. For a large commercial model see section 6.11.
* The models name a fault on nearly every healthy pipeline, although the prompt allows the answer that nothing is wrong.
* Repeats differ: depending on the method, 29 to 42 of the 42 hidden faults got the same verdict in all three.
* Times (median per problem, two jobs sharing one laptop GPU, so only a rough guide): framework 1.7 s, AI methods 6 to 19 s, DQ-RCA 17 to 75 s.

### 6.10 Autonomous mode: first development result

Question: does a small model that chooses its own checks do better than the fixed workflow? Qwen 2.5 3B, temperature 0, one run, the **open half** of Suite C (40 faults, 10 healthy).
The open half was used for improving the fixed workflow and for repairing this mode, so these are development numbers, not a fair comparison.

| Method | table + kind (40) | right table (40) | names a fault on healthy (10) |
|---|---|---|---|
| Fixed workflow (`full`), tuned on these problems | 39 | 39 | 0 |
| Qwen with our agents' evidence, 3 repeats | 14 to 15 | 19 to 25 | 8 to 10 |
| Qwen, one simple call, 3 repeats | 5 to 6 | 11 | 9 to 10 |
| **Autonomous, Qwen** | **2** | **6** | **10** |
| **Autonomous, answer checked, Qwen** | **1** | **3** | **0** |

The rows with repeats come from the final run (6.9), at temperature 0.2.

* **Choosing its own checks made this model worse** than giving it the same kind of facts in one call.
* **It does not follow its own evidence.** Of 43 answers that name a table, only 18 name one the model had looked at. None of the 6 right tables was looked at, so those are closer to guesses.
  198 of 232 table checks went to source tables, which come first in the list.
* **"Nothing is broken" was used 7 times, each time on a broken pipeline**, never on a healthy one.
* **The final check stops wrong answers but finds nothing itself.** It removed all 10 false alarms and cut wrong diagnoses on faults from 31 to 9, but it also dropped 3 of the 6 right tables.
* Median time 34 s per problem, against 1.9 s for the fixed workflow.

Changes made after two trials on 5 of these problems: finished checks are no longer offered, checks that cannot return anything are left out, the most informative checks come first, and the
final check no longer accepts a failed test in a later table as support. Nothing was changed after the 50-problem run.

Limits: one small model, one run, problems that were already known. This says nothing about larger models. A fair test needs new problems.

**Large hosted model.** The same methods can be run with a large paid model: copy `backend/large.env.example` to
`large.env`, fill it in, and add `--env-file large.env --llm` to the command. The spending limit covers all runs together: a request that could
pass it is not sent. Two differences from the local models must be reported with any result: such models think before they answer and accept
no temperature setting, so runs are not exactly repeatable; and the reply format is described in the prompt instead of being enforced.

One run with Claude Sonnet 5.6 on the open half (40 faults, 10 healthy). These are development numbers, not a final test: the autonomous mode was
built while looking at some of these problems. 200 runs, no errors, no unusable answers, about $3.09.

| Method | Table and kind | Table | False alarms | Median time |
|---|---|---|---|---|
| Large model, one simple call | 35/40 | 36/40 | 0/10 | 9 s |
| Large model, our agents' evidence | 34/40 | 36/40 | 5/10 | 7 s |
| Large model, autonomous | 34/40 | 35/40 | 0/10 | 31 s |
| Large model, autonomous, answer checked | 25/40 | 25/40 | 0/10 | 32 s |
| Qwen 2.5 3B, autonomous | 2/40 | 6/40 | 10/10 | 34 s |
| Qwen 2.5 3B, autonomous, answer checked | 1/40 | 3/40 | 0/10 | 34 s |

* The model, not the loop, was the weak part of the first autonomous result.
* With this model the autonomous steps show no advantage over one simple call, and take more than three times as long.
* The check of the answer against the data hurts here: it dropped 9 right answers and 3 wrong ones. "Nothing measurable shows this fault" is
  a limit of the check, not proof that the answer is wrong.
* Our agents' evidence led the large model to 5 false alarms on 10 healthy pipelines; from the raw files it had none.
* The fixed workflow's 39/40 on these problems cannot be compared with this table, because it was improved on them.

### 6.11 A large paid model on the hidden half

Added after the final comparison and not part of its plan. Claude Sonnet 5.6, one run on 2026-12-31, same prompts, scoring and statistics as section 6.9. The method was fixed
before the run and only totals were read. Four of 108 runs lost the internet connection and were repeated; no other run was repeated. Cost about $1.
p is corrected for the two comparisons in this table only. The framework's row is the one of section 6.9.

| Method | Right table and kind, of 42 | 95% interval | p | Right table, of 42 | p | False alarms, of 12 | p |
|---|---|---|---|---|---|---|---|
| Large model, one simple call | 38 (90%) | 78% to 96% | 0.005 | 42 (100%) | <0.001 | 1 | 1.000 |
| Full framework, no model | 24 (57%) | 42% to 71% | – | 26 (62%) | – | 0 | – |
| Large model, our agents' evidence | 23 (55%) | 40% to 69% | 1.000 | 27 (64%) | 1.000 | 6 | 0.062 |

**What this shows**

* **One simple call to a large model beats the framework on these problems**, for the right table and for table and kind together. The framework is better only than the small
  local models of section 6.9.
* **Our agents' evidence holds the large model back**: 23 against 38 with the raw files. The agents leave out facts that the model needs, and what they pass on led to 6 false
  alarms on 12 healthy pipelines.
* The framework needs no paid service, sends no data outside, takes about 2 s against 8 s, gives the same answer every time, and raised no false alarm (1 against 0 is no proven difference).

**Limits**

* **The pipelines are small.** In a sample of six open problems, the tests, logs, changes, SQL and statistics of 9 to 11 nodes came to 4,000 to 7,000 characters, so everything fits into
  one prompt. Real warehouses have hundreds of tables. For a first trial with larger ones see section 6.12.
* We checked the prompts of those six open problems for the answer: no root cause, fault label or problem name appears in them.
* The problems were drafted with an AI assistant from the maker of this model, which may favour it. Problems written by other people are needed.
* One model, one run, no temperature setting, so a repeat may differ slightly.

### 6.12 Large warehouses: first trial

Suite L puts the problems of suite C into a warehouse of about 330 assets: two more layers behind every source, three more reports, and 28 other departments with their own data,
failing tests, model changes, a failed model and an incomplete load. The other departments are not connected to the reported figure. Generator: `app/evaluation/suite_l.py`.

Five problems from the open half (4 faults, 1 healthy), chosen before any run, 2026-12-31. Same large model as in section 6.11, one run.

| Method | Right | Cost for 5 | Input tokens for 5 | Answer time per problem |
|---|---|---|---|---|
| Full framework, no model | 5/5 | free | – | 3 to 9 s |
| Framework without the dependency graph | 2/5 | free | – | 36 to 89 s |
| Graph only | 2/5 | free | – | under 1 s |
| Large model, one call, only what the figure depends on (17 to 19 assets) | 5/5 | $0.08 | 29,000 | 7 to 21 s |
| Large model, one call, the whole warehouse uncut | 5/5 | $0.89 | 436,000 | 162 to 233 s |

* The framework needs the dependency graph here. Without it, it blamed a failed model of another department in all three problems it got wrong.
* For the large model the graph changed the cost, not the accuracy: about 12 times cheaper and 15 times fewer tokens, with the same answers.
* Most of the time of the whole-warehouse call is spent on reading statistics of 300 tables, one connection per query, not on the model.

**Limits.** Five problems prove nothing about accuracy: with 5 of 5 the 95% interval still starts at 57%. The framework was improved on the small versions of these problems.
Because the other departments are unconnected, the graph removes them perfectly; shared tables would make this harder. The affected part has only 17 to 19 assets.

### 6.13 Large warehouses: all hidden problems

All 54 hidden problems (42 faults, 12 healthy) in the warehouse of section 6.12, one run on 2027-01-01, no errors. The four methods, the statistics of section 6.9 and the reference (`full`)
were fixed before the run, and only totals were read. Before the run one generator bug was fixed: two departments used the same table name. This run is not part of the plan of section 4.1.
p is corrected for the three comparisons in this table.

| Method | Right table and kind, of 42 | 95% interval | p | Right table, of 42 | p | False alarms, of 12 | p |
|---|---|---|---|---|---|---|---|
| Large model, one call, only what the figure depends on | 38 (90%) | 78% to 96% | <0.001 | 40 (95%) | <0.001 | 1 | 1.000 |
| Full framework, no model | 22 (52%) | 38% to 67% | – | 24 (57%) | – | 0 | – |
| Graph only | 12 (29%) | 17% to 44% | 0.006 | 12 (29%) | 0.002 | 3 | 0.500 |
| Framework without the dependency graph | 7 (17%) | 8% to 31% | <0.001 | 7 (17%) | <0.001 | 12 | 0.001 |

The same problems, small (sections 6.9 and 6.11) against large. These paired comparisons were added after the run, and p is not corrected:

| Method | Table and kind, small → large | p | False alarms, small → large | p |
|---|---|---|---|---|
| Large model, one call (small: everything; large: only what the figure depends on) | 38 → 38 | 1.000 | 1 → 1 | 1.000 |
| Full framework | 24 → 22 | 0.500 | 0 → 0 | 1.000 |
| Graph only | 12 → 12 | 1.000 | 3 → 3 | 1.000 |
| Framework without the dependency graph | 16 → 7 | 0.004 | 0 → 12 | <0.001 |

**What this shows**

* **The dependency graph matters more when the warehouse is large.** Without it the framework fell from 16 to 7 right answers and named a fault on all 12 healthy pipelines. With it, no clear loss was seen.
* **The best method is one call to a large model that receives only the part the graph selects.** It cost $0.72 for 54 problems, about 1.3 cents each (237,000 input tokens), with a median time of 13 s.
* **The fixed agents are not the best method at this size either**: 22 against 38. They still need no paid service, send no data outside, take about 5 s and raised no false alarm
  (0 against 1 is no proven difference).

**Limits**

* The whole-warehouse call was not run on these problems. That the graph makes the call cheaper without losing accuracy rests on the five problems of section 6.12 only.
* "No clear loss" is not proof of equality: 42 problems can miss a small difference.
* The other departments are unconnected to the figure, so the graph removes them perfectly. Real warehouses share tables between departments.
* These are the hidden problems of sections 6.9 and 6.11 in a larger setting, not 54 new ones. They were drafted with an AI assistant from the maker of the large model.
* One large model, one run.
