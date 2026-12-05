"""
print_t3_prompts.py: write the exact text the Task 3 experiments send to the LLMs, WITHOUT
calling any LLM. Uses the same functions as task3_llm_comparison.py.

    python print_t3_prompts.py                       # real data -> outputs/t3_prompts.md
    python print_t3_prompts.py --parquet X --batch-size 10 --out my_prompts.md
(If your script file has a different name than task3_llm_comparison.py, change the import below.)
"""
import argparse
from pathlib import Path

from llm_clients import OUTPUTS_DIR
from llm_comparison import EXPERIMENTS, SYSTEM_PROMPT, build_user_prompt, load_real_averages

ap = argparse.ArgumentParser()
ap.add_argument("--parquet", default=str(OUTPUTS_DIR / "neighbourhood_month.parquet"))
ap.add_argument("--batch-size", type=int, default=10, help="Ollama batch size (0 = all at once)")
ap.add_argument("--out", default=str(OUTPUTS_DIR / "t3_prompts.md"))
ap.add_argument("--print", action="store_true", help="also print to the terminal")
args = ap.parse_args()

real = load_real_averages(args.parquet)
names = list(real["neighborhood"])
out = ["# Task 3: exact text sent to the LLMs", "",
       "All calls: temperature 0, JSON mode (`response_format: json_object`), system + user message.",
       "Groq model `openai/gpt-oss-120b`; second model via Ollama.", "",
       "## System message (identical in all four experiments)", "", "```text", SYSTEM_PROMPT, "```", ""]
for exp_id, (provider_key, with_data) in EXPERIMENTS.items():
    provider = "groq" if provider_key == "groq" else "ollama"
    batch = args.batch_size if provider == "ollama" else 0
    chunks = [names[i:i + batch] for i in range(0, len(names), batch)] if batch else [None]
    out += [f"## {exp_id}: {provider}, {'WITH' if with_data else 'WITHOUT'} data "
            f"({len(chunks)} request{'s' if len(chunks) > 1 else ''})", ""]
    for i, chunk in enumerate(chunks, 1):
        if len(chunks) > 1:
            out += [f"### Request {i} of {len(chunks)}", ""]
        out += ["```text", build_user_prompt(real, with_data, chunk), "```", ""]
text = "\n".join(out)
Path(args.out).write_text(text)
if args.print:
    print(text)
print(f"Wrote {args.out}")