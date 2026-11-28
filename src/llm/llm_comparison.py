"""
Task 3: Crime levels from LLMs, checked against the real data.

Runs four experiments (Groq/Ollama x without/with data), compares each against
the Task 1 monthly averages, and writes:
    t3_llm_answers.json, t3_comparison.csv, t3_metrics.txt

Usage:
    python task3_llm_comparison.py          # run from the repo root
    (defaults: --parquet outputs/neighbourhood_month.parquet --out-dir outputs;
     the parquet path may be a Spark output directory)

Options:
    --only exp1 exp3     run a subset (cached answers make reruns free)
    --second-provider    "ollama" (default) or "gemini"
"""
import argparse
import json
import math
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from llm_clients import LLMError, call_llm_json_meta

SYSTEM_PROMPT = (
    "You are an assistant that answers ONLY with a single JSON object and no other text. "
    "Use exactly the neighborhood names you are given. Talk about reported incidents, "
    "not danger."
)

EXPERIMENTS = {
    "exp1": ("groq", False),
    "exp2": ("second", False),
    "exp3": ("groq", True),
    "exp4": ("second", True),
}

OUTPUT_FORMAT = (
    'Respond with JSON of this exact shape:\n'
    '{"neighborhoods": [{"neighborhood": "<name exactly as given>", '
    '"rating": <integer 1-5, 1 = fewest reported incidents, 5 = most>, '
    '"estimated_incidents_per_month": <number>}]}\n'
    "Include each requested neighborhood exactly once."
)


# ----------------------------------------------------------------- real data
def load_real_averages(parquet_path: str) -> pd.DataFrame:
    """Average reported incidents per month for each neighborhood, 2022-2024."""
    df = pd.read_parquet(parquet_path)
    n_months = df[["year", "month"]].drop_duplicates().shape[0]  # expected: 36
    avg = (
        df.groupby("neighborhood")["total_incidents"].sum() / n_months
    ).rename("actual_monthly_avg")
    return avg.reset_index().sort_values("neighborhood").reset_index(drop=True)


def norm(name: str) -> str:
    """Case/punctuation/whitespace-insensitive key for matching names."""
    cleaned = re.sub(r"[^a-z0-9 ]", "", str(name).lower().replace("&", " and "))
    return " ".join(cleaned.split())


# ------------------------------------------------------------------- prompts
def build_user_prompt(real: pd.DataFrame, with_data: bool, only: list | None = None) -> str:
    base = _build_base_prompt(real, with_data)
    if not only:
        return base
    subset = "\n".join(f"- {n}" for n in only)
    return (
        base
        + "\n\nIMPORTANT: answer ONLY for the neighborhoods below (the full list above is "
        "context for judging relative levels):\n" + subset
    )


def _build_base_prompt(real: pd.DataFrame, with_data: bool) -> str:
    if not with_data:
        names = "\n".join(f"- {n}" for n in real["neighborhood"])
        return (
            "Here are the neighborhoods of Seattle used in police incident reports:\n"
            f"{names}\n\n"
            "Using only your own knowledge (no data is provided), rate each neighborhood "
            "and estimate its reported police incidents per month.\n" + OUTPUT_FORMAT
        )
    csv = "neighborhood,actual_monthly_avg\n" + "\n".join(
        f"{r.neighborhood},{r.actual_monthly_avg:.2f}" for r in real.itertuples()
    )
    return (
        "Here are the real average reported incidents per month (Seattle, 2022-2024):\n"
        f"{csv}\n\n"
        "Using this data, rate each neighborhood and give its estimated incidents per month.\n"
        + OUTPUT_FORMAT
    )


# ---------------------------------------------------------------- validation
def validate_answer(parsed, valid_names: dict):
    """Return (clean: {canonical_name: (rating, est)}, issues, invented: [str])."""
    issues, invented, clean = [], [], {}
    items = parsed.get("neighborhoods") if isinstance(parsed, dict) else parsed
    if not isinstance(items, list):
        return clean, ["top-level 'neighborhoods' list missing"], invented
    for item in items:
        if not isinstance(item, dict) or "neighborhood" not in item:
            issues.append(f"malformed entry: {str(item)[:80]}")
            continue
        raw = str(item["neighborhood"])
        canon = valid_names.get(norm(raw))
        if canon is None:
            invented.append(raw)
            continue
        if canon in clean:
            issues.append(f"duplicate entry for {canon} ignored")
            continue
        rating, est = item.get("rating"), item.get("estimated_incidents_per_month")
        try:
            rating_f, est_f = float(rating), float(est)
            if not (rating_f == int(rating_f) and 1 <= rating_f <= 5):
                raise ValueError("rating not an integer 1-5")
            if not math.isfinite(est_f) or est_f < 0:
                raise ValueError("estimate not a non-negative number")
        except (TypeError, ValueError) as exc:
            issues.append(f"{canon}: invalid values ({exc})")
            continue
        clean[canon] = (int(rating_f), est_f)
    return clean, issues, invented


# ------------------------------------------------------------------- metrics
def compute_metrics(real: pd.DataFrame, clean: dict, invented: list) -> dict:
    """
    Conventions (documented in t3_metrics.txt):
      * Spearman: rank correlation between LLM rating and real average over
        neighborhoods the LLM answered validly; ties get average ranks.
      * Top-5 overlap: real top 5 by average (ties by name) vs LLM top 5 by
        rating desc, then estimate desc, then name.
      * Median % error: |est - actual| / actual * 100, over answered
        neighborhoods with actual > 0. Actual == 0 is excluded and counted.
    """
    all_names = list(real["neighborhood"])
    missing = [n for n in all_names if n not in clean]
    answered = real[real["neighborhood"].isin(clean)].copy()
    answered["rating"] = answered["neighborhood"].map(lambda n: clean[n][0])
    answered["estimate"] = answered["neighborhood"].map(lambda n: clean[n][1])

    spearman = float("nan")
    if len(answered) >= 3 and answered["rating"].nunique() > 1:
        spearman = answered["rating"].rank().corr(answered["actual_monthly_avg"].rank())

    real_top5 = set(
        real.sort_values(["actual_monthly_avg", "neighborhood"], ascending=[False, True])
        .head(5)["neighborhood"]
    )
    llm_top5 = set(
        answered.sort_values(["rating", "estimate", "neighborhood"], ascending=[False, False, True])
        .head(5)["neighborhood"]
    )

    nonzero = answered[answered["actual_monthly_avg"] > 0]
    pct = (nonzero["estimate"] - nonzero["actual_monthly_avg"]).abs() / nonzero[
        "actual_monthly_avg"
    ] * 100

    return {
        "n_neighborhoods": len(all_names),
        "n_answered": len(answered),
        "spearman": None if math.isnan(spearman) else round(float(spearman), 4),
        "top5_overlap": len(real_top5 & llm_top5),
        "median_pct_error": None if pct.empty else round(float(pct.median()), 2),
        "n_zero_actual_excluded": int((answered["actual_monthly_avg"] == 0).sum()),
        "missing_neighborhoods": missing,
        "invented_neighborhoods": invented,
        "_real_top5": sorted(real_top5),
        "_llm_top5": sorted(llm_top5),
    }


# ---------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--parquet", default="../../outputs/neighbourhood_month.parquet")
    ap.add_argument("--out-dir", default="../../outputs")
    ap.add_argument("--only", nargs="*", choices=list(EXPERIMENTS), default=list(EXPERIMENTS))
    ap.add_argument("--second-provider", default="ollama", choices=["ollama", "gemini"])
    ap.add_argument("--ollama-batch-size", type=int, default=10,
                    help="neighborhoods per request for Ollama (0 = all at once); small "
                         "local models are slow/unreliable on long JSON answers")
    ap.add_argument("--no-cache", action="store_true", help="ignore cached LLM answers")
    args = ap.parse_args()

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    real = load_real_averages(args.parquet)
    valid_names = {norm(n): n for n in real["neighborhood"]}
    print(f"Loaded {len(real)} neighborhoods from {args.parquet}")

    answers, comparison_rows, metrics_by_exp = [], [], {}

    for exp_id in args.only:
        provider_key, with_data = EXPERIMENTS[exp_id]
        provider = args.second_provider if provider_key == "second" else provider_key
        user_prompt = build_user_prompt(real, with_data)
        print(f"[{exp_id}] {provider} {'with' if with_data else 'without'} data ...", flush=True)

        record = {
            "experiment": exp_id,
            "provider": provider,
            "with_data": with_data,
            "system_prompt": SYSTEM_PROMPT,
            "user_prompt": user_prompt,
        }
        names = list(real["neighborhood"])
        batch = args.ollama_batch_size if provider == "ollama" else 0
        chunks = [names[i:i + batch] for i in range(0, len(names), batch)] if batch else [None]
        record["batch_size"] = batch or None
        record["user_prompt"] = [build_user_prompt(real, with_data, c) for c in chunks]
        try:
            merged, texts, attempts, cached = [], [], 0, True
            for i, chunk in enumerate(chunks, 1):
                t0 = time.time()
                m = call_llm_json_meta(
                    SYSTEM_PROMPT, build_user_prompt(real, with_data, chunk), provider,
                    temperature=0.0, use_cache=not args.no_cache,
                )
                items = m["parsed"].get("neighborhoods") if isinstance(m["parsed"], dict) else m["parsed"]
                merged.extend(items if isinstance(items, list) else [])
                texts.append(m["text"])
                attempts += m["attempts"]
                cached = cached and m["from_cache"]
                print(f"   batch {i}/{len(chunks)} done in {time.time() - t0:.0f}s", flush=True)
            meta = {**m, "parsed": {"neighborhoods": merged}, "text": "\n---\n".join(texts),
                    "attempts": attempts, "from_cache": cached}
        except LLMError as exc:
            print(f"   FAILED: {exc}")
            record["error"] = str(exc)
            answers.append(record)
            continue

        clean, issues, invented = validate_answer(meta["parsed"], valid_names)
        metrics = compute_metrics(real, clean, invented)
        record.update(
            model=meta["model"],
            retrieved_at=meta["retrieved_at"],
            from_cache=meta["from_cache"],
            attempts=meta["attempts"],
            raw_response=meta["text"],
            validation_issues=issues,
        )
        answers.append(record)
        metrics_by_exp[exp_id] = (provider, meta["model"], with_data, metrics)

        real_top5, llm_top5 = set(metrics["_real_top5"]), set(metrics["_llm_top5"])
        for r in real.itertuples():
            rating, est = clean.get(r.neighborhood, (None, None))
            pct = None
            if est is not None and r.actual_monthly_avg > 0:
                pct = round(abs(est - r.actual_monthly_avg) / r.actual_monthly_avg * 100, 2)
            comparison_rows.append({
                "experiment": exp_id, "provider": provider, "model": meta["model"],
                "with_data": with_data, "neighborhood": r.neighborhood,
                "actual_monthly_avg": round(r.actual_monthly_avg, 2),
                "llm_rating": rating, "llm_estimate": est, "pct_error": pct,
                "in_real_top5": r.neighborhood in real_top5,
                "in_llm_top5": r.neighborhood in llm_top5,
                "status": "ok" if rating is not None else "missing",
            })
        for name in invented:
            comparison_rows.append({
                "experiment": exp_id, "provider": provider, "model": meta["model"],
                "with_data": with_data, "neighborhood": name, "status": "invented",
            })

    # ---- write outputs
    (out / "t3_llm_answers.json").write_text(json.dumps(answers, indent=2))
    pd.DataFrame(comparison_rows).to_csv(out / "t3_comparison.csv", index=False)

    lines = [
        "Task 3: LLM estimates vs. real Seattle incident data (2022-2024)",
        f"Generated: {datetime.now(timezone.utc).isoformat()}",
        f"Ground truth: Task 1 monthly average per neighborhood (total incidents / months).",
        "",
        "Conventions",
        "  - Spearman: LLM rating vs real average, tied values get average ranks.",
        "  - Top-5 overlap: real top 5 by average (ties by name); LLM top 5 by rating, "
        "then estimate, then name.",
        "  - Percentage error = |estimate - actual| / actual * 100. Neighborhoods whose "
        "actual average is 0 are excluded from the median and counted below.",
        "  - Missing = neighborhood not answered validly; invented = name not in the real list.",
        "  - Answers are generated at temperature 0 and cached; reruns reuse the cache.",
        "  - Ollama requests are split into small batches of neighborhoods (see 'batch_size' in "
        "t3_llm_answers.json) because the small local model is unreliable on long JSON answers; "
        "each batch prompt still includes the full neighborhood list (and data, if given).",
        "",
    ]
    for exp_id, (prov, model, with_data, m) in metrics_by_exp.items():
        lines += [
            f"{exp_id}: {prov} ({model}), {'WITH' if with_data else 'WITHOUT'} data",
            f"  neighborhoods answered : {m['n_answered']}/{m['n_neighborhoods']}",
            f"  Spearman correlation   : {m['spearman']}",
            f"  top-5 overlap          : {m['top5_overlap']}/5",
            f"  median % error         : {m['median_pct_error']}",
            f"  zero-actual excluded   : {m['n_zero_actual_excluded']}",
            f"  missing ({len(m['missing_neighborhoods'])})          : {m['missing_neighborhoods']}",
            f"  invented ({len(m['invented_neighborhoods'])})         : {m['invented_neighborhoods']}",
            "",
        ]
    (out / "t3_metrics.txt").write_text("\n".join(lines))
    print("\n".join(lines))
    print(f"Wrote t3_llm_answers.json, t3_comparison.csv, t3_metrics.txt to {out.resolve()}")


if __name__ == "__main__":
    main()