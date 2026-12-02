# Travel: Tasks 4 and 8

Shared code, cached responses, Seattle boundaries, outputs and tests live here.
Paths are resolved relative to this package, independent of the working directory.

## Run from the repository root

```powershell
python -m pip install -r src/travel/requirements.txt
python -m src.travel.hotel_search --check-in 2027-03-12 --nights 3 --guests 2 --budget 180 --offline
python -m src.travel.task8 --month 3 --budget 180 --offline
python -m unittest discover -s src/travel/tests -v
```

The sample stay matches the included hotel cache. Other dates require an online
Task 4 run without `--offline`. Dates must remain within the booking horizon.
Direct commands such as `python src/travel/task8.py --month 3 --offline` also work.

## Import from other tasks

When running from the repository root:

```python
from src.travel.hotel_search import search_hotels, find_nearby_hotels
from src.travel.task8 import analyze, load_hotels, fetch_attractions, map_attractions
from src.travel.geospatial import load_boundaries
```

When your application has `src` on its Python import path, use `travel` instead
of `src.travel`. For example, `from travel.hotel_search import search_hotels`.
Use one import convention consistently within an application.

Standalone interfaces remain available:

- `search_hotels(check_in, nights, guests=2, budget=180, ...)` returns the full
  hotel DataFrame, including hotels without quotes.
- `find_nearby_hotels(selected_hotel_key, hotels, radius_km=2.0)` expects that raw
  hotel table, including `hotel_key` and `cheapest_nightly_price`.
- `analyze(attractions, hotels, boundaries, month, budget)` returns a tuple of
  attraction and neighborhood DataFrames with provisional rankings.

## Task 5 compatibility

The team's `data_sources.py` can stay unchanged for the Task 4/8 calls. With `src`
on the import path it resolves these real functions:

```python
from travel.hotel_search import search_hotels, get_nearby_hotels
from travel.recommendations import rank_attractions, rank_neighborhoods
```

From the repository root, set `$env:PYTHONPATH = "$PWD/src"` before starting the
Task 5 application. Its existing `mock_services.py` must also remain importable.
Task 2/6 may still appear as mocks in its global source status; Task 4/8 are real.

Hotel searches now include the adapter's `hotel_id`, `name`, `nightly_price`,
`price_source` and numeric `prices_by_site` dictionary while preserving original
columns. Cached fallbacks are labeled `cached`, with the original `data_source`
and `service_error` retained. A `None` budget means no effective price ceiling.
All guests are passed to Xotelo as adults in one room; we do not claim guest count
has no effect on rates.

The adapter drops unpriced rows. `_travel_catalog_json` is a private transport
column that preserves the full catalog for nearby and attraction counts after
that operation. Pass the returned DataFrame directly to the next adapter call;
do not remove private columns beforehand. Hide private columns in UI tables and
LLM prompts. Standalone hotel CSV exports omit the transport column and contain
all hotels. If the adapter drops every row, Task 8 reports that a hotel catalog
is required instead of inventing a result.

`rank_attractions(month, outlook, hotels)` and
`rank_neighborhoods(month, outlook, hotels, budget)` return separate DataFrames
with Task 5's expected field names. Neighborhood `median_price` means the median
of affordable hotels; the explicit all-priced and affordable median columns are
also retained. OSM requests reuse the disk cache, and repeated geometry mapping
is cached in memory. Optional `offline` and `refresh` keyword arguments are
available to direct callers. Neither function writes CSVs.

Task 2 data remains pending: incident values are blank and `ranking_status` is
`provisional_pending_task2`. A supplied outlook is marked `provided_not_integrated`
until its contract is implemented. Do not describe these rankings as safety scores.

The following issues are inside the unchanged Task 5 file and cannot be repaired
by changing travel functions: its guest-pricing note, its representative-date
helper occasionally selecting an unbookable month, and `price_info()` reporting
empty tables as live or failing when its timestamp column is absent. Real travel
outputs always include timestamps (missing for unavailable quotes), but the UI
should still guard empty results. These remain work for the Task 5 owner.

To test the exact external adapter without editing it:

```powershell
$env:SAFESTAY_ADAPTER_PATH = 'C:\path\to\data_sources.py'
python -m unittest discover -s src/travel/tests -v
```

The optional integration test disables network requests and loads the real hotel
and attraction caches. A test-only `mock_services` placeholder supplies the names
for unfinished tasks and raises if called; no mock hotel/attraction data is used.

## Files and data

```text
travel/
  hotel_api.py
  hotel_search.py
  geospatial.py
  task8.py
  recommendations.py
  compatibility.py
  requirements.txt
  TASK8.md
  tests/
  data/boundaries/
  cache/hotels/
  cache/boundaries/
  cache/overpass/
  outputs/
    legacy/                 # Older hotel export without neighborhoods
```

Existing Task 4 and Task 8 output filenames are preserved. Both now write to
`src/travel/outputs/`. The older root-level hotel export is preserved in `legacy/`.
Saved metadata retains historical source paths from the original run; rerunning
Task 8 writes metadata referencing its current input path.

See [Task 8 details](TASK8.md) for scoring formulas, data sources and limitations.
