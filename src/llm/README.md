# SafeStay Seattle: Tasks 3 and 5 (LLM comparison and the assistant)

## 1. Setup

Requires Python 3.10 or newer.

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### Environment variables

Copy `.env.example` to `.env` and fill in the values. Keys are read from the environment on the
server side only; they are never shown in the app and `.env` is git-ignored.

| Variable | Needed for | Notes |
|---|---|---|
| `GROQ_API_KEY` | Tasks 3, 5 | Free key from console.groq.com. Main LLM `openai/gpt-oss-120b`. |
| `OLLAMA_MODEL` | Task 3 | Second LLM, default `qwen2.5:1.5b`. |
| `OLLAMA_URL` | Task 3 | Default `http://localhost:11434`. |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | optional | Only if you run Task 3 with `--second-provider gemini`. |
| `LLM_CACHE_DIR` | optional | Default `outputs/cache/llm`. |
| `SAFESTAY_REASONING_EFFORT` | optional | `low` (default), `medium` or `high` for Groq's reasoning model. |
| `SAFESTAY_USE_MOCK` | optional | `1` forces mock data for Tasks 2, 4, 6, 8 (development only). |
| `SAFESTAY_TRACE_IO` | optional | `1` logs which cache files each Streamlit run reads. |

`.env.example` (all values empty, no real keys):

```
GROQ_API_KEY=
OLLAMA_MODEL=
OLLAMA_URL=
GEMINI_API_KEY=
GEMINI_MODEL=
LLM_CACHE_DIR=
```

### Ollama (second model for Task 3)

```bash
# install: https://ollama.com/download   (Linux/WSL: curl -fsSL https://ollama.com/install.sh | sh)
ollama pull qwen2.5:1.5b
OLLAMA_CONTEXT_LENGTH=6144 OLLAMA_NUM_PARALLEL=1 ollama serve     # keep running in its own terminal
```

## 2. Where things are

```
app.py                       Streamlit web app (Task 5), run from the repo root
src/llm/llm_clients.py       call_llm / call_llm_json for Groq, Ollama (and Gemini); disk cache; throttling
src/llm/task3_llm_comparison.py   Task 3 experiments and metrics
src/llm/print_t3_prompts.py       writes the exact Task 3 prompts to outputs/t3_prompts.md (no LLM calls)
src/llm/trip_assistant.py    Task 5 logic: JSON extraction, validation, follow-ups, answers
src/llm/number_check.py      validate_numbers(): shared "every number has a source" check
src/llm/data_sources.py      the ONLY place Task 5 touches Tasks 2, 4, 6 and 8 (see section 4)
src/llm/mock_services.py     invented stand-in data used when a real task function can't be imported
src/llm/io_trace.py          optional debugging aid for cache reads
outputs/                     all deliverable files; outputs/cache/llm holds cached LLM responses
```

All LLM responses are cached on disk with their retrieval time, and calls to the same provider are
spaced out (Groq 2.5 s, Ollama 1 s, Gemini 6 s). Delete `outputs/cache/llm` to force fresh answers.

## 3. Task 3: LLM accuracy against the real data

Needs Task 1's `outputs/neighbourhood_month.parquet` (a Spark output folder is fine) and a running
Ollama server.

```bash
python src/llm/task3_llm_comparison.py                  # all four experiments
python src/llm/task3_llm_comparison.py --only exp2 exp4 # just the Ollama ones
```

| Experiment | Model | Data given to the model |
|---|---|---|
| exp1 | Groq `openai/gpt-oss-120b` | none (neighborhood names only) |
| exp2 | Ollama | none |
| exp3 | Groq | Task 1 monthly averages (CSV text) |
| exp4 | Ollama | Task 1 monthly averages (CSV text) |

Options: `--parquet PATH`, `--out-dir DIR`, `--ollama-batch-size N` (default 10; 0 = all at once),
`--second-provider ollama|gemini`, `--no-cache`.

Outputs in `outputs/`: `t3_llm_answers.json` (prompts, raw responses, validation issues),
`t3_comparison.csv` (per neighborhood and experiment), `t3_metrics.txt` (metrics and conventions).

Metrics: Spearman rank correlation (LLM rating vs real average, ties get average ranks), top-5 overlap
(real top 5 vs LLM top 5, ties broken by estimate then name), median percentage error (neighborhoods with
an actual average of 0 are excluded and counted), missing and invented neighborhoods. Ollama requests are
split into batches because the small local model is unreliable on long JSON answers.

To see the exact text sent to the models: `python src/llm/print_t3_prompts.py` (writes `outputs/t3_prompts.md`).

## 4. Task 5: the assistant and web app

```bash
streamlit run app.py          # opens http://localhost:8501
```

**AI Assistant page.** Groq turns each message into JSON (`city`, `check_in`, `nights`, `guests`,
`max_price_per_night`, `month`, `preferences`, plus an `intents` list). Python validates it: dates must be
real, in the future and within about 11 months; nights 1-30; guests 1-10. Required fields depend on the
request (for example "best month" needs none). Missing or unclear fields get a follow-up question, and
other cities or topics are declined. Collected details live in `st.session_state`; "New conversation"
resets them. Python runs the Task 2/4/6/8 code, sends only those results to Groq, and
`validate_numbers` checks every number in the answer (and rejects words like "dangerous"/"safe") before it
is shown. If the check fails twice, only the tables are shown. Each answer has a "Sources and checks"
expander with the data sources, whether hotel prices are live or cached and their age, and timings.

**Explore Seattle page.** Pick a month and a nightly budget: the map shows hotels within budget (blue) and
top attractions (green), with the top 10 places and top 5 neighborhoods below. Prices use a sample 3-night
stay on the 10th of the month, and the page says so. The first load of a month can be slow (hotel search);
results are then cached. Map data (c) OpenStreetMap contributors.

**Where the data comes from.** Everything from other tasks is imported lazily in `src/llm/data_sources.py`
(its header lists the exact columns assumed):

| Task | Function | Module |
|---|---|---|
| 2 | `get_monthly_outlook(month)` | `analytics.neighborhood_outlook` |
| 4 | `search_hotels(check_in, nights, guests, budget)`, `get_nearby_hotels(hotel_id, hotels, radius_km)` | `travel.hotel_search` (nearby may also be in `travel.geospatial`) |
| 6 | `get_best_months()` | `analytics.best_months` |
| 8 | `rank_attractions(month, outlook, hotels)`, `rank_neighborhoods(month, outlook, hotels, budget)` | `travel.recommendations` |

If one of these can't be imported, mock data is used for it and a MOCK DATA warning appears in the
sidebar and in the answer's sources. Never submit or demo with that warning showing.

**Transcripts.** "Save this conversation" in the sidebar appends the conversation (with tables and the
extracted JSON) to `outputs/t5_transcripts.md`.

**Debugging.** Each request prints a `[safestay] timing: ...` line to the terminal (extract, data
services, answer, per-task times). `SAFESTAY_TRACE_IO=1 streamlit run app.py` lists the cache files read
per run.

## 5. Limitations

- Reported incidents are not the same as risk to a visitor; busy areas report more incidents because more
  people pass through. The assistant says "reported incidents" and avoids calling places dangerous or safe.
- Hotel prices come from Xotelo and are quoted per room for the dates; the guest count does not change the
  quoted price. Prices are shown with their retrieval time and age.
- The small local model in Task 3 is much weaker than the Groq model, so exp2/exp4 are not a like-for-like
  comparison of model families.

## 6. Troubleshooting

| Problem | Fix |
|---|---|
| `llama-server process has terminated` | Out of memory. Use a smaller model (`ollama pull qwen2.5:1.5b`), keep `OLLAMA_NUM_PARALLEL=1`, and raise WSL memory in `%UserProfile%\.wslconfig`. |
| `address already in use` on 11434 | An Ollama server is already running: `sudo systemctl stop ollama` (or `pkill ollama`), then start it with the settings above. |
| `pyarrow`/`fastparquet` error reading Parquet | `pip install pyarrow` inside the activated `.venv`. |
| `GROQ_API_KEY is not set` | Add it to `.env` (the code loads it with python-dotenv) or export it in your shell. |
| App slow to start or answer | Check the `[safestay] timing` lines; use `SAFESTAY_REASONING_EFFORT=low` (default). |