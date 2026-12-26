"""Convert a finished PEFT adapter to a separate llama.cpp GGUF adapter."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from common import MODEL, base_fingerprint, read_json, sha, write_json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True, help="Local Transformers snapshot used for training")
    parser.add_argument("--adapter", type=Path, required=True)
    parser.add_argument("--llama-cpp", type=Path, required=True, help="Local llama.cpp source checkout")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--dry-run", action="store_true", help="Ask the upstream converter to verify tensor mapping only")
    args = parser.parse_args()
    base, adapter, checkout, output = (p.resolve() for p in
                                      (args.base, args.adapter, args.llama_cpp, args.output))
    converter = checkout / "convert_lora_to_gguf.py"
    manifest = read_json(adapter / "maintidoc_training.json")
    if manifest["base_model"] != MODEL or manifest["base_files"] != base_fingerprint(base):
        raise SystemExit("The local base snapshot does not match the adapter training manifest.")
    if not converter.is_file() or not (adapter / "adapter_model.safetensors").is_file():
        raise SystemExit("A local llama.cpp converter and a completed PEFT adapter are required.")
    if output.suffix.lower() != ".gguf" or output.exists() or output.with_suffix(".json").exists():
        raise SystemExit("Choose a new GGUF output filename.")
    output.parent.mkdir(parents=True, exist_ok=True)
    environment = dict(os.environ, HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
    with tempfile.TemporaryDirectory(dir=output.parent) as temporary:
        staged = Path(temporary) / output.name
        command = [sys.executable, str(converter), "--base", str(base), "--outtype", "f16",
                   "--outfile", str(staged)]
        if args.dry_run:
            command.append("--dry-run")
        subprocess.run([*command, str(adapter)], env=environment, check=True)
        if args.dry_run:
            return
        with staged.open("rb") as handle:
            if handle.read(4) != b"GGUF":
                raise RuntimeError("Converter output is not a GGUF file.")
        # The staging directory is on the destination volume. This publishes
        # the completed file without overwriting an existing adapter.
        os.link(staged, output)
        write_json(output.with_suffix(".json"), {
            "base_model": MODEL, "base_files": manifest["base_files"],
            "adapter_sha256": sha(adapter / "adapter_model.safetensors"),
            "converter_sha256": sha(converter), "gguf_sha256": sha(output),
        })
    print(f"Exported separate adapter: {output}")


if __name__ == "__main__":
    main()
