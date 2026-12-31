# Final comparison: all statistics

Output of `python -m app.evaluation.stats` on the final run (2026-12-29 to 2026-12-31). The rules are in [EVALUATION.md, section 4.1](EVALUATION.md), the reading of the
results and their limits in section 6.9. Counts of repeated methods are means of three repeats, with the single repeats in brackets. In the tables on healthy pipelines, less is better.

### right table and kind of fault, hidden half (main result)

| Method | Count (mean of repeats) | Rate, 95% interval | full minus method, 95% interval | p (Holm) |
|---|---|---|---|---|
| full | 24.0 of 42 | 57% [42%, 71%] | – | – |
| ablation_no_dependency_retrieval | 24.0 of 42 | 57% [42%, 71%] | +0 [+0, +0] | 1.000 |
| ablation_no_correlation | 22.0 of 42 | 52% [38%, 67%] | +5 [+0, +12] | 1.000 |
| multi_agent_no_dependency | 16.0 of 42 | 38% [25%, 53%] | +19 [+7, +31] | 0.039 |
| ablation_no_validation | 15.0 of 42 | 36% [23%, 51%] | +21 [+7, +36] | 0.047 |
| llm_agents@qwen2.5:3b-instruct | 14.7 of 42 (15, 16, 13) | 35% [22%, 48%] | +22 [+6, +39] | 0.054 |
| graph_only | 12.0 of 42 | 29% [17%, 44%] | +29 [+14, +43] | 0.011 |
| llm_agents@phi3.5:latest | 11.7 of 42 (12, 13, 10) | 28% [17%, 40%] | +29 [+15, +44] | 0.003 |
| llm_agents@gemma2:2b | 10.0 of 42 (10, 11, 9) | 24% [13%, 37%] | +33 [+18, +48] | 0.002 |
| llm_rag@qwen2.5:3b-instruct | 9.3 of 42 (10, 9, 9) | 22% [12%, 34%] | +35 [+18, +52] | 0.003 |
| dq_rca@qwen2.5:3b-instruct | 9.0 of 42 (8, 7, 12) | 21% [12%, 33%] | +36 [+17, +54] | 0.008 |
| llm_direct@qwen2.5:3b-instruct | 8.7 of 42 (6, 9, 11) | 21% [10%, 32%] | +37 [+21, +52] | <0.001 |
| dq_rca@llama3.2:3b | 7.7 of 42 (6, 9, 8) | 18% [10%, 27%] | +39 [+21, +56] | 0.003 |
| llm_agents@llama3.2:3b | 7.0 of 42 (7, 8, 6) | 17% [8%, 26%] | +40 [+24, +57] | <0.001 |
| llm_rag@llama3.2:3b | 6.3 of 42 (6, 7, 6) | 15% [6%, 25%] | +42 [+25, +59] | <0.001 |
| llm_rag@gemma2:2b | 5.7 of 42 (5, 6, 6) | 13% [4%, 24%] | +44 [+26, +61] | <0.001 |
| llm_direct@llama3.2:3b | 4.7 of 42 (5, 7, 2) | 11% [4%, 20%] | +46 [+31, +61] | <0.001 |
| dq_rca@phi3.5:latest | 4.3 of 42 (3, 5, 5) | 10% [4%, 18%] | +47 [+32, +62] | <0.001 |
| hybrid_rag | 4.0 of 42 | 10% [4%, 22%] | +48 [+29, +64] | <0.001 |
| llm_direct@gemma2:2b | 3.3 of 42 (3, 3, 4) | 8% [2%, 16%] | +49 [+33, +66] | <0.001 |
| llm_rag@phi3.5:latest | 2.7 of 42 (2, 3, 3) | 6% [2%, 11%] | +51 [+34, +67] | <0.001 |
| llm_direct@phi3.5:latest | 2.0 of 42 (2, 3, 1) | 5% [0%, 11%] | +52 [+37, +67] | <0.001 |
| vector_rag | 1.0 of 42 | 2% [0%, 12%] | +55 [+40, +69] | <0.001 |
| dq_rca@gemma2:2b | 0.0 of 42 (0, 0, 0) | 0% [0%, 0%] | +57 [+43, +71] | <0.001 |

### right table, hidden half (main result)

| Method | Count (mean of repeats) | Rate, 95% interval | full minus method, 95% interval | p (Holm) |
|---|---|---|---|---|
| full | 26.0 of 42 | 62% [47%, 75%] | – | – |
| ablation_no_dependency_retrieval | 26.0 of 42 | 62% [47%, 75%] | +0 [+0, +0] | 1.000 |
| llm_agents@qwen2.5:3b-instruct | 24.7 of 42 (25, 26, 23) | 59% [46%, 71%] | +3 [-10, +17] | 1.000 |
| ablation_no_correlation | 24.0 of 42 | 57% [42%, 71%] | +5 [+0, +12] | 1.000 |
| llm_agents@llama3.2:3b | 22.7 of 42 (24, 21, 23) | 54% [41%, 67%] | +8 [-4, +21] | 1.000 |
| dq_rca@gemma2:2b | 22.0 of 42 (22, 22, 22) | 52% [38%, 67%] | +10 [-7, +26] | 1.000 |
| dq_rca@llama3.2:3b | 22.0 of 42 (22, 22, 22) | 52% [38%, 67%] | +10 [-7, +26] | 1.000 |
| dq_rca@phi3.5:latest | 22.0 of 42 (22, 22, 22) | 52% [38%, 67%] | +10 [-7, +26] | 1.000 |
| dq_rca@qwen2.5:3b-instruct | 22.0 of 42 (22, 22, 22) | 52% [38%, 67%] | +10 [-7, +26] | 1.000 |
| llm_agents@gemma2:2b | 21.7 of 42 (22, 22, 21) | 52% [37%, 66%] | +10 [-4, +25] | 1.000 |
| ablation_no_validation | 17.0 of 42 | 40% [27%, 56%] | +21 [+7, +36] | 0.125 |
| llm_agents@phi3.5:latest | 16.7 of 42 (18, 16, 16) | 40% [27%, 53%] | +22 [+7, +37] | 0.114 |
| llm_direct@qwen2.5:3b-instruct | 16.7 of 42 (15, 17, 18) | 40% [29%, 51%] | +22 [+6, +37] | 0.125 |
| multi_agent_no_dependency | 16.0 of 42 | 38% [25%, 53%] | +24 [+12, +38] | 0.027 |
| llm_rag@qwen2.5:3b-instruct | 14.0 of 42 (16, 12, 14) | 33% [21%, 46%] | +29 [+10, +46] | 0.060 |
| llm_rag@llama3.2:3b | 13.0 of 42 (12, 14, 13) | 31% [18%, 44%] | +31 [+14, +48] | 0.017 |
| graph_only | 12.0 of 42 | 29% [17%, 44%] | +33 [+19, +50] | 0.009 |
| llm_rag@gemma2:2b | 10.7 of 42 (10, 11, 11) | 25% [13%, 38%] | +37 [+18, +54] | 0.009 |
| hybrid_rag | 9.0 of 42 | 21% [12%, 36%] | +40 [+19, +60] | 0.015 |
| llm_direct@llama3.2:3b | 9.0 of 42 (7, 13, 7) | 21% [12%, 32%] | +40 [+26, +55] | <0.001 |
| llm_direct@gemma2:2b | 7.0 of 42 (6, 8, 7) | 17% [7%, 28%] | +45 [+28, +62] | <0.001 |
| llm_rag@phi3.5:latest | 5.7 of 42 (5, 7, 5) | 13% [6%, 22%] | +48 [+31, +65] | <0.001 |
| llm_direct@phi3.5:latest | 5.3 of 42 (6, 6, 4) | 13% [4%, 23%] | +49 [+33, +65] | <0.001 |
| vector_rag | 5.0 of 42 | 12% [5%, 25%] | +50 [+31, +67] | <0.001 |

### names a fault on a healthy pipeline, hidden half (main result)

| Method | Count (mean of repeats) | Rate, 95% interval | full minus method, 95% interval | p (Holm) |
|---|---|---|---|---|
| full | 0.0 of 12 | 0% [0%, 24%] | – | – |
| ablation_no_correlation | 0.0 of 12 | 0% [0%, 24%] | +0 [+0, +0] | 1.000 |
| ablation_no_dependency_retrieval | 0.0 of 12 | 0% [0%, 24%] | +0 [+0, +0] | 1.000 |
| multi_agent_no_dependency | 0.0 of 12 | 0% [0%, 24%] | +0 [+0, +0] | 1.000 |
| graph_only | 3.0 of 12 | 25% [9%, 53%] | -25 [-50, +0] | 1.000 |
| ablation_no_validation | 6.0 of 12 | 50% [25%, 75%] | -50 [-75, -25] | 0.281 |
| dq_rca@gemma2:2b | 6.0 of 12 (6, 6, 6) | 50% [25%, 75%] | -50 [-75, -25] | 0.281 |
| dq_rca@llama3.2:3b | 6.0 of 12 (6, 6, 6) | 50% [25%, 75%] | -50 [-75, -25] | 0.281 |
| dq_rca@phi3.5:latest | 6.0 of 12 (6, 6, 6) | 50% [25%, 75%] | -50 [-75, -25] | 0.281 |
| dq_rca@qwen2.5:3b-instruct | 6.0 of 12 (6, 6, 6) | 50% [25%, 75%] | -50 [-75, -25] | 0.281 |
| llm_rag@llama3.2:3b | 10.7 of 12 (11, 10, 11) | 89% [72%, 100%] | -89 [-100, -72] | 0.011 |
| llm_rag@qwen2.5:3b-instruct | 10.7 of 12 (11, 10, 11) | 89% [75%, 100%] | -89 [-100, -75] | 0.011 |
| llm_agents@gemma2:2b | 11.0 of 12 (12, 11, 10) | 92% [78%, 100%] | -92 [-100, -78] | 0.011 |
| llm_agents@phi3.5:latest | 11.0 of 12 (12, 10, 11) | 92% [78%, 100%] | -92 [-100, -78] | 0.011 |
| llm_agents@llama3.2:3b | 11.3 of 12 (11, 12, 11) | 94% [83%, 100%] | -94 [-100, -83] | 0.011 |
| llm_agents@qwen2.5:3b-instruct | 11.3 of 12 (11, 12, 11) | 94% [86%, 100%] | -94 [-100, -86] | 0.011 |
| llm_direct@llama3.2:3b | 11.7 of 12 (11, 12, 12) | 97% [92%, 100%] | -97 [-100, -92] | 0.011 |
| llm_direct@qwen2.5:3b-instruct | 11.7 of 12 (11, 12, 12) | 97% [92%, 100%] | -97 [-100, -92] | 0.011 |
| hybrid_rag | 12.0 of 12 | 100% [76%, 100%] | -100 [-100, -100] | 0.011 |
| llm_direct@gemma2:2b | 12.0 of 12 (12, 12, 12) | 100% [100%, 100%] | -100 [-100, -100] | 0.011 |
| llm_direct@phi3.5:latest | 12.0 of 12 (12, 12, 12) | 100% [100%, 100%] | -100 [-100, -100] | 0.011 |
| llm_rag@gemma2:2b | 12.0 of 12 (12, 12, 12) | 100% [100%, 100%] | -100 [-100, -100] | 0.011 |
| llm_rag@phi3.5:latest | 12.0 of 12 (12, 12, 12) | 100% [100%, 100%] | -100 [-100, -100] | 0.011 |
| vector_rag | 12.0 of 12 | 100% [76%, 100%] | -100 [-100, -100] | 0.011 |

### right table and kind of fault, all problems (the open half was used for improving the agents)

| Method | Count (mean of repeats) | Rate, 95% interval | full minus method, 95% interval | p (Holm) |
|---|---|---|---|---|
| full | 63.0 of 82 | 77% [67%, 85%] | – | – |
| ablation_no_dependency_retrieval | 63.0 of 82 | 77% [67%, 85%] | +0 [+0, +0] | 1.000 |
| ablation_no_correlation | 58.0 of 82 | 71% [60%, 79%] | +6 [+1, +12] | 0.125 |
| multi_agent_no_dependency | 45.0 of 82 | 55% [44%, 65%] | +22 [+13, +30] | <0.001 |
| ablation_no_validation | 32.0 of 82 | 39% [29%, 50%] | +38 [+27, +49] | <0.001 |
| llm_agents@qwen2.5:3b-instruct | 29.3 of 82 (30, 31, 27) | 36% [27%, 44%] | +41 [+30, +52] | <0.001 |
| graph_only | 24.0 of 82 | 29% [21%, 40%] | +48 [+37, +59] | <0.001 |
| llm_agents@phi3.5:latest | 20.7 of 82 (24, 21, 17) | 25% [18%, 33%] | +52 [+41, +62] | <0.001 |
| llm_agents@gemma2:2b | 18.7 of 82 (21, 20, 15) | 23% [15%, 31%] | +54 [+43, +65] | <0.001 |
| dq_rca@qwen2.5:3b-instruct | 18.3 of 82 (18, 15, 22) | 22% [15%, 30%] | +54 [+42, +66] | <0.001 |
| llm_agents@llama3.2:3b | 16.0 of 82 (16, 18, 14) | 20% [13%, 27%] | +57 [+46, +68] | <0.001 |
| llm_direct@qwen2.5:3b-instruct | 14.3 of 82 (11, 15, 17) | 17% [11%, 25%] | +59 [+49, +70] | <0.001 |
| llm_rag@qwen2.5:3b-instruct | 13.3 of 82 (14, 14, 12) | 16% [10%, 24%] | +61 [+49, +72] | <0.001 |
| dq_rca@llama3.2:3b | 12.0 of 82 (9, 14, 13) | 15% [9%, 21%] | +62 [+51, +73] | <0.001 |
| llm_rag@gemma2:2b | 9.3 of 82 (9, 9, 10) | 11% [5%, 18%] | +65 [+54, +77] | <0.001 |
| llm_rag@llama3.2:3b | 9.3 of 82 (8, 10, 10) | 11% [6%, 18%] | +65 [+54, +76] | <0.001 |
| hybrid_rag | 7.0 of 82 | 9% [4%, 17%] | +68 [+57, +79] | <0.001 |
| llm_direct@llama3.2:3b | 7.0 of 82 (8, 9, 4) | 9% [4%, 14%] | +68 [+58, +78] | <0.001 |
| dq_rca@phi3.5:latest | 6.0 of 82 (4, 7, 7) | 7% [3%, 12%] | +70 [+60, +79] | <0.001 |
| llm_direct@gemma2:2b | 6.0 of 82 (6, 6, 6) | 7% [3%, 13%] | +70 [+59, +80] | <0.001 |
| llm_rag@phi3.5:latest | 4.3 of 82 (3, 5, 5) | 5% [2%, 9%] | +72 [+61, +81] | <0.001 |
| vector_rag | 3.0 of 82 | 4% [1%, 10%] | +73 [+63, +83] | <0.001 |
| llm_direct@phi3.5:latest | 2.7 of 82 (2, 4, 2) | 3% [0%, 7%] | +74 [+64, +83] | <0.001 |
| dq_rca@gemma2:2b | 0.0 of 82 (0, 0, 0) | 0% [0%, 0%] | +77 [+67, +85] | <0.001 |

### right table, all problems (the open half was used for improving the agents)

| Method | Count (mean of repeats) | Rate, 95% interval | full minus method, 95% interval | p (Holm) |
|---|---|---|---|---|
| full | 65.0 of 82 | 79% [69%, 87%] | – | – |
| ablation_no_dependency_retrieval | 65.0 of 82 | 79% [69%, 87%] | +0 [+0, +0] | 1.000 |
| ablation_no_correlation | 60.0 of 82 | 73% [63%, 82%] | +6 [+1, +12] | 0.125 |
| llm_agents@qwen2.5:3b-instruct | 46.7 of 82 (47, 45, 48) | 57% [48%, 65%] | +22 [+13, +32] | <0.001 |
| llm_agents@llama3.2:3b | 46.3 of 82 (47, 44, 48) | 57% [47%, 66%] | +23 [+13, +33] | <0.001 |
| multi_agent_no_dependency | 45.0 of 82 | 55% [44%, 65%] | +24 [+16, +34] | <0.001 |
| llm_agents@gemma2:2b | 44.0 of 82 (46, 44, 42) | 54% [44%, 63%] | +26 [+15, +37] | <0.001 |
| dq_rca@gemma2:2b | 42.0 of 82 (42, 42, 42) | 51% [40%, 62%] | +28 [+16, +40] | <0.001 |
| dq_rca@llama3.2:3b | 42.0 of 82 (42, 42, 42) | 51% [40%, 62%] | +28 [+16, +40] | <0.001 |
| dq_rca@phi3.5:latest | 42.0 of 82 (42, 42, 42) | 51% [40%, 62%] | +28 [+16, +40] | <0.001 |
| dq_rca@qwen2.5:3b-instruct | 42.0 of 82 (42, 42, 42) | 51% [40%, 62%] | +28 [+16, +40] | <0.001 |
| llm_agents@phi3.5:latest | 37.7 of 82 (42, 35, 36) | 46% [37%, 55%] | +33 [+23, +43] | <0.001 |
| ablation_no_validation | 34.0 of 82 | 41% [31%, 52%] | +38 [+27, +49] | <0.001 |
| llm_direct@qwen2.5:3b-instruct | 27.7 of 82 (26, 28, 29) | 34% [26%, 42%] | +46 [+34, +57] | <0.001 |
| graph_only | 27.0 of 82 | 33% [24%, 44%] | +46 [+35, +57] | <0.001 |
| llm_rag@llama3.2:3b | 20.7 of 82 (19, 21, 22) | 25% [17%, 34%] | +54 [+42, +66] | <0.001 |
| llm_rag@qwen2.5:3b-instruct | 20.0 of 82 (22, 20, 18) | 24% [17%, 33%] | +55 [+43, +66] | <0.001 |
| llm_direct@llama3.2:3b | 19.0 of 82 (17, 23, 17) | 23% [15%, 32%] | +56 [+45, +67] | <0.001 |
| llm_rag@gemma2:2b | 18.7 of 82 (19, 18, 19) | 23% [15%, 31%] | +57 [+44, +68] | <0.001 |
| hybrid_rag | 16.0 of 82 | 20% [12%, 29%] | +60 [+46, +72] | <0.001 |
| vector_rag | 12.0 of 82 | 15% [9%, 24%] | +65 [+52, +76] | <0.001 |
| llm_direct@gemma2:2b | 11.0 of 82 (10, 11, 12) | 13% [7%, 20%] | +66 [+54, +76] | <0.001 |
| llm_rag@phi3.5:latest | 9.3 of 82 (8, 11, 9) | 11% [6%, 17%] | +68 [+57, +78] | <0.001 |
| llm_direct@phi3.5:latest | 7.3 of 82 (8, 8, 6) | 9% [4%, 15%] | +70 [+60, +80] | <0.001 |

### names a fault on a healthy pipeline, all problems (the open half was used for improving the agents)

| Method | Count (mean of repeats) | Rate, 95% interval | full minus method, 95% interval | p (Holm) |
|---|---|---|---|---|
| full | 0.0 of 22 | 0% [0%, 15%] | – | – |
| ablation_no_correlation | 0.0 of 22 | 0% [0%, 15%] | +0 [+0, +0] | 1.000 |
| ablation_no_dependency_retrieval | 0.0 of 22 | 0% [0%, 15%] | +0 [+0, +0] | 1.000 |
| multi_agent_no_dependency | 0.0 of 22 | 0% [0%, 15%] | +0 [+0, +0] | 1.000 |
| graph_only | 6.0 of 22 | 27% [13%, 48%] | -27 [-45, -9] | 0.125 |
| dq_rca@gemma2:2b | 10.0 of 22 (10, 10, 10) | 45% [23%, 68%] | -45 [-68, -23] | 0.016 |
| dq_rca@llama3.2:3b | 10.0 of 22 (10, 10, 10) | 45% [23%, 68%] | -45 [-68, -23] | 0.016 |
| dq_rca@phi3.5:latest | 10.0 of 22 (10, 10, 10) | 45% [23%, 68%] | -45 [-68, -23] | 0.016 |
| dq_rca@qwen2.5:3b-instruct | 10.0 of 22 (10, 10, 10) | 45% [23%, 68%] | -45 [-68, -23] | 0.016 |
| ablation_no_validation | 12.0 of 22 | 55% [35%, 73%] | -55 [-73, -32] | 0.004 |
| llm_rag@qwen2.5:3b-instruct | 19.7 of 22 (20, 19, 20) | 89% [77%, 98%] | -89 [-98, -77] | <0.001 |
| llm_rag@llama3.2:3b | 20.0 of 22 (20, 19, 21) | 91% [82%, 98%] | -91 [-98, -82] | <0.001 |
| llm_agents@qwen2.5:3b-instruct | 20.3 of 22 (20, 22, 19) | 92% [86%, 98%] | -92 [-98, -86] | <0.001 |
| llm_agents@gemma2:2b | 20.7 of 22 (21, 21, 20) | 94% [86%, 100%] | -94 [-100, -86] | <0.001 |
| llm_agents@phi3.5:latest | 20.7 of 22 (21, 20, 21) | 94% [86%, 100%] | -94 [-100, -86] | <0.001 |
| llm_agents@llama3.2:3b | 21.0 of 22 (20, 22, 21) | 95% [88%, 100%] | -95 [-100, -88] | <0.001 |
| llm_direct@qwen2.5:3b-instruct | 21.3 of 22 (20, 22, 22) | 97% [92%, 100%] | -97 [-100, -92] | <0.001 |
| llm_direct@llama3.2:3b | 21.7 of 22 (21, 22, 22) | 98% [95%, 100%] | -98 [-100, -95] | <0.001 |
| hybrid_rag | 22.0 of 22 | 100% [85%, 100%] | -100 [-100, -100] | <0.001 |
| llm_direct@gemma2:2b | 22.0 of 22 (22, 22, 22) | 100% [100%, 100%] | -100 [-100, -100] | <0.001 |
| llm_direct@phi3.5:latest | 22.0 of 22 (22, 22, 22) | 100% [100%, 100%] | -100 [-100, -100] | <0.001 |
| llm_rag@gemma2:2b | 22.0 of 22 (22, 22, 22) | 100% [100%, 100%] | -100 [-100, -100] | <0.001 |
| llm_rag@phi3.5:latest | 22.0 of 22 (22, 22, 22) | 100% [100%, 100%] | -100 [-100, -100] | <0.001 |
| vector_rag | 22.0 of 22 | 100% [85%, 100%] | -100 [-100, -100] | <0.001 |
