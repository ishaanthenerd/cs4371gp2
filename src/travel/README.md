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

Public interfaces remain unchanged:

- `search_hotels(check_in, nights, guests=2, budget=180, ...)` returns the full
  hotel DataFrame, including hotels without quotes.
- `find_nearby_hotels(selected_hotel_key, hotels, radius_km=2.0)` expects that raw
  hotel table, including `hotel_key` and `cheapest_nightly_price`.
- `analyze(attractions, hotels, boundaries, month, budget)` returns a tuple of
  attraction and neighborhood DataFrames with provisional rankings.

This relocation does not implement the proposed Task 5 adapter. Its expected
`get_nearby_hotels`, `rank_attractions` and `rank_neighborhoods` names and column
normalization still need adapters. Task 2 incident data remains pending.

## Files and data

```text
travel/
  hotel_api.py
  hotel_search.py
  geospatial.py
  task8.py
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
