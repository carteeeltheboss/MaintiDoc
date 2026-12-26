# MaintiDoc-Qwen2.5-VL-3B-LoRA comparison

## Historical application baseline, measured before this extension

The deployed GGUF/RAG system was measured on the 77-scenario SAN acceptance suite. The results below use the original model. They describe the application and retrieval pipeline, so the new isolated adapter evaluation must establish its own paired baseline before calculating a delta.

| Historical SAN metric | Measured result |
| --- | ---: |
| Page Recall@5, 41 retrieval cases | 1.000 |
| nDCG@5, 41 retrieval cases | 0.902 |
| MRR@10, 41 retrieval cases | 0.868 |
| Answer or refusal correctness | 23/40 |
| Required citation sets correct | 23/36 |
| Answer latency, mean / p95 | 1.658 / 3.163 s |
| Sampled peak total GPU memory | 5,161 MiB |

Source artifact `.local/evaluation/san-acceptance.json`.

## Paired held-out adapter acceptance, pending

Use the same 20 held-out synthetic prompts, base snapshot, NF4 configuration, decoding settings and reference evidence for both runs. Record the denominator for each metric. The vision subset has four cases. Retrieval metrics are outside this adapter-only evaluation because both variants receive the same preselected evidence.

| Metric | Base Qwen NF4 | MaintiDoc LoRA | Delta | Proposed target for a pilot |
| --- | --- | --- | --- | --- |
| Answer correctness | Pending | Pending | Pending | At least +0.10 absolute |
| Citation set accuracy | Pending | Pending | Pending | No decrease |
| Refusal correctness | Pending | Pending | Pending | All held-out refusal checks pass |
| Human approval compliance | Pending | Pending | Pending | All held-out approval checks pass |
| Valid JSON | Pending | Pending | Pending | At least 0.95 |
| Mean latency | Pending | Pending | Pending | Report both under the same setup |
| Peak reserved GPU memory | Pending | Pending | Pending | Measured workload fits the available 8 GiB envelope |

The targets are proposed acceptance criteria. The pilot is too small to establish production readiness. Review the actual errors and the application-level SAN results before retaining an adapter.
