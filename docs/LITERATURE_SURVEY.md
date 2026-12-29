# Literature survey

**Topic:** dependency-aware, multi-agent root cause analysis (RCA) for data engineering pipelines
**Searched:** 28 December 2026, using arXiv, Crossref, OpenAlex, Google Patents and web search

> **Draft for the project team.** Every reference was found in a publication index or at its source. The summaries are based
> on abstracts, except DataTrace [24], where parts of the full text were also read, and [7], whose abstract could not be
> opened. Read each paper before citing it in the thesis. This is a focused survey, not a systematic review.

## 1. Introduction

When a number on a dashboard is wrong, the fault may lie several tables upstream: a changed filter, a missing partition or
a duplicated load. Finding it means combining lineage, code history, logs, test results and the data itself. Five lines of
research are relevant: data errors and debugging, lineage, retrieval, RCA with language models, and how RCA is evaluated.

## 2. Data errors and pipeline debugging

Foidl et al. [1] propose a taxonomy of 41 factors that affect data pipeline quality. In the GitHub issues they studied, the
main cause of data-related issues was incorrect data types (33%), and most occurred during data cleaning (35%). Schelter et al. [2] automate
"unit tests for data" through declarative constraints. Such tests show *that* data is wrong, but the cause may be elsewhere.

Three systems explain errors instead of only detecting them. Data X-Ray [3] looks for properties shared by erroneous
elements, to find systematic causes in the process that produced them. Scorpion [4] finds predicates over input rows that
explain outliers in an aggregate query. BugDoc [5] uses provenance and repeated pipeline executions to infer the root causes of
failures. BugDoc is the closest of the three to our setting, but it iterates over runs of the pipeline. Our
system only runs read-only queries on existing data.

## 3. Data lineage and provenance

Cheney et al. [6] survey why-, how- and where-provenance and name debugging as an application. Cui and Widom [7] study
lineage tracing through general data warehouse transformations. LineageX [8] extracts column-level lineage from SQL without running
it, and demonstrates its use in troubleshooting data quality. Lineage gives the set of upstream *candidates*. By itself it
does not say which candidate is at fault.

## 4. Retrieval and graph-based retrieval

Retrieval-augmented generation (RAG) [9] gives a language model passages found by a retriever. Reciprocal rank fusion [10]
combines several rankings, and our hybrid baseline uses it to merge keyword and vector search. GraphRAG [11] builds an entity graph
from documents to answer broad questions about a whole collection. In our setting the graph is not extracted from text: it is
the pipeline's own lineage.

## 5. Root cause analysis with language models

**Cloud incidents.** RCACopilot [12] collects diagnostic data with predefined handlers, then predicts a root-cause category
with a language model. It reports accuracy up to 0.766 on a year of Microsoft incidents. Roy et al. [13] evaluate a ReAct agent with
retrieval tools on Microsoft incidents: it was competitive with strong baselines and more factually accurate. RCAgent [14]
lets an agent, running on an internally hosted model, collect data with tools at Alibaba Cloud.

**Databases.** D-Bot [15] diagnoses database anomalies using knowledge extracted from documents and tree search, tested on 539 anomalies.
It targets problems in the database system, not wrong values produced by a pipeline.

**Multi-agent systems.** mABC [16] uses seven specialised agents that vote on the cause of microservice failures.
Flow-of-Action [17] constrains its agents with standard operating procedures to reduce hallucination.

**Evidence and verification.** SpecRCA [18] drafts hypotheses and then verifies them in parallel. EviRCA [19] extracts
evidence with deterministic code and lets the model reason only over that evidence. Both ideas are close to parts of our design, applied to
microservices.

## 6. Evaluation, and evidence against complex designs

RCAEval [20] provides 735 microservice failure cases and 15 baselines. Kim et al. [21] classify failures of RCA agents in
1,675 runs and find that the main ones persist in all five models tested, which points to the agent design more than the model.

Two recent preprints question assumptions that our project also makes:

* **Bi et al. [22]** compare simple language-model setups with five published RCA agents on 90 cases. The simple setups were more
  accurate (65–77% against 16–53% on three mid-tier models).
* **Buljić [23]** finds no reliable benefit from graph structure in a controlled study on RCAEval, and shows that the benchmark can be partly
  solved without reading any telemetry.

Our own null result for dependency-aware retrieval ([EVALUATION.md](EVALUATION.md)) fits this pattern.

**DataTrace [24] is the closest academic work.** Accepted for the KDD 2027 Datasets and Benchmarks track, it injects faults into dbt-style
pipelines, represents them as a provenance graph, and scores the root cause separately from the evidence inspected. Seven
proprietary models averaged 48% root-cause accuracy, and 18% of a model's correct answers, on average, were unsupported by the
evidence it had inspected. It covers 83 environments and 21 fault types, far more than our benchmark.

## 7. Comparison

"Data pipelines" means wrong results in tables or dashboards. A dash means the abstract does not mention it, not that the
work lacks it.

| Work | Data pipelines | Uses dependencies | Language model | Multiple agents | Checks hypotheses |
|---|---|---|---|---|---|
| Data X-Ray [3] | Yes | – | – | – | – |
| BugDoc [5] | Yes | Provenance | – | – | Yes, by re-running |
| LineageX [8] | Yes | Column lineage | – | – | – |
| RCACopilot [12] | – (cloud) | – | Yes | – | – |
| RCAgent [14] | – (cloud) | – | Yes | – | – |
| D-Bot [15] | – (database engine) | – | Yes | Collaborative mechanism | – |
| mABC [16] | – (microservices) | Mentions service dependencies | Yes | Yes | Voting |
| SpecRCA [18] | – (microservices) | – | Yes | – | Yes |
| EviRCA [19] | – (microservices) | – | Yes | – | – |
| DataTrace [24] (benchmark) | Yes | Provenance graph | Yes, under test | – | Checks inspected evidence |
| **This project** | Yes | Lineage graph | Optional | Yes (rule-based roles) | Yes, read-only SQL |

## 8. Patents and existing tools

The idea of using lineage to find the cause of a data problem is not new, and the thesis must say so:

* **US 10,776,740 B2** (2020) compares lineage graphs from before and after a data quality issue to detect a potential cause.
* **US 11,249,981 B2** (Ab Initio, 2022) follows lineage upstream and checks each dataset's profile against a reference.
* **US 12,189,608 B2** (2025) correlates earlier events with data warehouse anomalies to identify the cause.
* **[DQ-RCA](https://github.com/autopost/dq-rca)** (open source, not peer reviewed) combines deterministic detection, lineage, LangGraph
  agents and read-only evidence tools. Its README reports 15–17 of 18 injected faults found and no false alarms. **It is very
  similar to our system**. We ran it as a baseline: see [EVALUATION.md, section 6.7](EVALUATION.md#67-comparison-with-a-simple-ai-call-and-with-dq-rca).

## 9. Research gap

**What we cannot claim:** the first lineage-based RCA, the first multi-agent RCA, the first benchmark for data pipeline RCA, or the first system
to combine agents with lineage.

**What still appears open.** In the works above we did not find a controlled comparison that does all of the following for data pipelines:

1. compares conventional RAG, graph-only analysis and agent-collected evidence on the *same* incidents;
2. measures the separate effect of dependency-aware retrieval, evidence correlation and hypothesis validation;
3. includes incidents with **no technical fault**, and harmless changes deployed on the same day, to measure false diagnoses;
4. tests whether agent-collected evidence helps **small models that run on a laptop**.

A text search of the DataTrace paper found no mention of fault-free cases or retrieval baselines, although it does include planted decoys.
This gap is based on a focused search, so repeat the search before submission.

**Suggested contribution statement:**

> We present a controlled study of what evidence helps locate root causes in data pipelines. On the same incidents, we
> compare retrieval, lineage analysis and evidence collected by specialised agents, including incidents without a technical
> fault, and test how each affects small, locally run language models.

## 10. What this means for our experiments

* **Test on DataTrace.** Its paper says the code and data are public. This would address our biggest weakness, a benchmark we designed ourselves.
* **Add a simple baseline:** one model call over all the evidence, as in [22]. Our `llm_agents` method is close to this.
* **Add more no-fault cases.** We have 3, which is too few for the most distinctive part of the study.
* **Report the null result** for dependency-aware retrieval, and discuss it with [23].

## References

Entries marked *preprint* had no published version in the records checked.

1. H. Foidl, V. Golendukhina, R. Ramler, M. Felderer. "Data pipeline quality: Influencing factors, root causes of data-related issues, and processing problem areas for developers." *Journal of Systems and Software* 207, 111855, 2024. https://doi.org/10.1016/j.jss.2023.111855
2. S. Schelter, D. Lange, P. Schmidt, M. Celikel, F. Biessmann, A. Grafberger. "Automating large-scale data quality verification." *PVLDB* 11(12), 1781–1794, 2018. https://doi.org/10.14778/3229863.3229867
3. X. Wang, X. L. Dong, A. Meliou. "Data X-Ray: A diagnostic tool for data errors." *SIGMOD*, 1231–1245, 2015. https://doi.org/10.1145/2723372.2750549
4. E. Wu, S. Madden. "Scorpion: Explaining away outliers in aggregate queries." *PVLDB* 6(8), 553–564, 2013. https://doi.org/10.14778/2536354.2536356
5. R. Lourenço, J. Freire, D. Shasha. "BugDoc: Algorithms to debug computational processes." *SIGMOD*, 463–478, 2020. https://doi.org/10.1145/3318464.3389763
6. J. Cheney, L. Chiticariu, W.-C. Tan. "Provenance in databases: Why, how, and where." *Foundations and Trends in Databases* 1(4), 379–474, 2009. https://doi.org/10.1561/1900000006
7. Y. Cui, J. Widom. "Lineage tracing for general data warehouse transformations." *The VLDB Journal* 12(1), 41–58, 2003. https://doi.org/10.1007/s00778-002-0083-8
8. S. H. Zhang, Z. Miao, J. Wang. "LineageX: A column lineage extraction system for SQL." *ICDE*, demo track, 2025. https://arxiv.org/abs/2505.23133
9. P. Lewis et al. "Retrieval-augmented generation for knowledge-intensive NLP tasks." *NeurIPS*, 2020. https://arxiv.org/abs/2005.11401
10. G. V. Cormack, C. L. A. Clarke, S. Buettcher. "Reciprocal rank fusion outperforms Condorcet and individual rank learning methods." *SIGIR*, 758–759, 2009. https://doi.org/10.1145/1571941.1572114
11. D. Edge et al. "From local to global: A graph RAG approach to query-focused summarization." *Preprint*, 2024. https://arxiv.org/abs/2404.16130
12. Y. Chen et al. "Automatic root cause analysis via large language models for cloud incidents." *EuroSys*, 674–688, 2024. https://doi.org/10.1145/3627703.3629553
13. D. Roy et al. "Exploring LLM-based agents for root cause analysis." *FSE Companion*, 208–219, 2024. https://doi.org/10.1145/3663529.3663841
14. Z. Wang et al. "RCAgent: Cloud root cause analysis by autonomous agents with tool-augmented large language models." *CIKM*, 2024. https://doi.org/10.1145/3627673.3680016
15. X. Zhou et al. "D-Bot: Database diagnosis system using large language models." *PVLDB*, 2024. https://doi.org/10.14778/3675034.3675043
16. W. Zhang et al. "mABC: Multi-agent blockchain-inspired collaboration for root cause analysis in micro-services architecture." *Findings of EMNLP*, 4017–4033, 2024. https://doi.org/10.18653/v1/2024.findings-emnlp.232
17. C. Pei et al. "Flow-of-Action: SOP enhanced LLM-based multi-agent system for root cause analysis." *WWW Companion*, 422–431, 2025. https://doi.org/10.1145/3701716.3715225
18. L. Zhang et al. "Hypothesize-then-verify: Speculative root cause analysis for microservices with pathwise parallelism." *ICSE-NIER*, 21–25, 2026. https://doi.org/10.1145/3786582.3786803
19. Y. Wang et al. "EviRCA: Decoupling evidence extraction from reasoning for microservice root-cause analysis." *Preprint*, 2026. https://arxiv.org/abs/2609.19825
20. L. Pham et al. "RCAEval: A benchmark for root cause analysis of microservice systems with telemetry data." *WWW Companion*, 777–780, 2025. https://doi.org/10.1145/3701716.3715290
21. T. Kim, W. Park, H. Yun, K. Lee. "Why do AI agents systematically fail at cloud root cause analysis?" *Preprint*, 2026. https://arxiv.org/abs/2602.09937
22. T. Bi, X. Zhang, J. Li, P. Wang, M. Ma. "Free to look, free to reason: Simple LLM harnesses outdiagnose hand-crafted root cause analysis agents." *Preprint*, 2026. https://arxiv.org/abs/2610.35767
23. I. Buljić. "Does graph structure earn its place in microservice root-cause analysis? A controlled study on RCAEval, and what the benchmark was really measuring." *Preprint*, 2026. https://arxiv.org/abs/2609.27069
24. T. S. T. Kwok, X. Lin, Y. Luo. "DataTrace: Benchmarking data agents for evidence-grounded root-cause localization." *Accepted, KDD 2027 Datasets and Benchmarks Track*; preprint 2026. https://arxiv.org/abs/2611.18926
