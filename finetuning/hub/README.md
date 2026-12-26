---
base_model: Qwen/Qwen2.5-VL-3B-Instruct
library_name: peft
pipeline_tag: image-text-to-text
language:
- fr
- en
tags:
- qlora
- maintenance
- synthetic-data
---

# MaintiDoc-Qwen2.5-VL-3B-LoRA

**Status: Proposed. Training, held-out evaluation, GGUF export and publishing are pending.** This directory is a Hugging Face repository template. It contains no adapter weights.

The proposed adapter trains language attention projections using QLoRA on the Qwen2.5-VL-3B-Instruct base. It targets grounded maintenance questions, evidence citations, short clarifications and human approval boundaries. The vision encoder stays frozen.

The pilot uses synthetic maintenance assets and rendered indicators. Asset groups are assigned before training to separate training, validation and held-out test data. The pilot does not include the SAN acceptance questions, private manuals, actual maintenance records or credentials.

Intended use is evidence-assisted maintenance Q&A under the application's existing authorization and approval rules. An adapter cannot authorize maintenance operations. Synthetic evaluation does not establish suitability for real equipment or safety-critical decisions.

Before publishing, place the completed PEFT adapter files and processor configuration at this repository root. Include the evaluation report, training manifest and the applicable upstream license and notices. Check the terms for the exact upstream snapshot before distributing weights. Keep the original base weights outside this adapter repository.

Start with the [pipeline instructions](finetuning/README.md). The [comparison template](finetuning/COMPARISON.md) records the historical application baseline and the separate pending paired evaluation. No improvement is claimed before measurement.
