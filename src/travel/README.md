# Travel: Tasks 4 and 8

Shared code, cached responses, Seattle boundaries, outputs and tests live here.
Default paths are resolved relative to this package, independent of the working
directory. Custom relative CLI paths resolve from the current working directory.

## Run from the repository root

```powershell
python -m pip install -r src/travel/requirements.txt
python -m src.travel.hotel_search --check-in 2027-03-12 --nights 3 --guests 2 --budget 180 --offline
python -m src.travel.task8 --month 3 --budget 180 --offline
python -m unittest discover -s src/travel/tests -v
```

The sample stay matches the included hotel cache. Other dates require an online
Task 4 run without `--offline`. Check-in must be in the future and checkout within 335 days of today.
The sample date will eventually expire.
Direct commands such as `python src/travel/task8.py --month 3 --offline` also work.

## Task 4: hotel search and nearby alternatives

Use `hotel_search.py` as the main entry point. It queries Xotelo for Seattle hotels
and compares returned booking-site quotes for a requested stay.

- Inputs: future check-in, nights, guests, nightly USD budget and hotel count.
  The search uses one room, treating all guests as adults.
- Handwritten ray casting assigns hotels to Seattle MCPP neighborhoods, supporting
  polygon holes and multipolygons. Hotels outside the boundaries are excluded.
  Shared edges use a deterministic alphabetical tie-break.
- Results include each site's nightly quote, cheapest site, base stay total,
  retrieval time, source, cache age and service errors. Base prices exclude
  taxes/fees. Unavailable prices remain missing, not zero.
- Selects the cheapest available hotel within budget. The optional second
  recommendation excludes five actual Task 2 neighborhoods for the check-in month.
- Handwritten haversine finds other catalog hotels within 2 km, cheapest first.
  Distances are straight-line, not walking or driving routes.
- Matching cached responses are reused; API failures fall back to saved data.
  Repeated rate failures switch remaining rate requests to cache-only mode.

| Option | Behavior |
| --- | --- |
| `--count 50` | Target mapped-hotel count; default 50. |
| `--select HOTEL_KEY` | Repeat for at least two distinct hotels for nearby export. If omitted, two are chosen automatically. |
| `--offline` | Use matching saved listings, quotes and boundaries. |
| `--refresh` | Refresh rates; listing and boundary caches are still reused. Cannot combine with `--offline`. |
| `--task2 PATH` | Read the explicit top-five JSON contract below. |
| `--output-dir PATH` | Change the CSV destination. |

The optional Task 2 JSON has this structure; replace placeholders with the actual
five ranked MCPP names for the check-in month:

```json
{"month": 3, "top_five": ["NAME_1", "NAME_2", "NAME_3", "NAME_4", "NAME_5"]}
```

Names must be distinct and match the boundaries. This is not a direct reader for
Task 2's outlook CSV. Without it, the second recommendation remains `pending_task2`.

Task 4 exports `t4_hotels.csv` and `t4_nearby.csv`. The CLI adds `_preliminary`
before `.csv` if the requested count, mapped count or priced count is below 50.
Nearby export requires two distinct hotels even for a preliminary run.

The included cached example has 50 mapped hotels, 48 available quotes, 634 mapped
OSM attractions and 58 neighborhood summaries. Counts describe that saved run,
not guaranteed results of future queries.

## Task 8: attractions and neighborhoods

Task 8 queries the public Overpass API by POST with a project User-Agent. No API
key is needed. It reuses Task 4 geometry functions and keeps a separate OSM cache.
The default endpoint is `https://overpass-api.de/api/interpreter`.

`--hotels PATH` selects a Task 4 hotel CSV. The default prefers
`src/travel/outputs/t4_hotels.csv`, falling back to its preliminary counterpart.
`--refresh` fetches updated OSM data (not hotel quotes or boundaries); `--offline` requires matching saved data and
boundaries. `--output-dir PATH` changes the destination. `--endpoint URL` selects an
Overpass interpreter; each server has a separate cache. Cache files contain original
responses, query parameters and retrieval timestamps. Failed refreshes use valid saved
responses and expose the service error and cache age. No repeated polling is used.

### Processing

- Query named museums, galleries, viewpoints, zoos, aquariums, theme parks,
  attractions, and parks, including OSM nodes, ways and relations.
- Derive a query bounding box from Seattle MCPP boundaries, then retain only points
  inside those polygons. Require at least 30 named mapped OSM objects for export.
- Record Wikipedia and Wikidata tags separately, plus a combined `has_wiki_tag`
  signal. A Wikidata tag alone does not prove that a Wikipedia article exists.
- Count all supplied hotels within 1 km, including hotels without quotes; choose the
  cheapest available quote among them. These are straight-line distances.
- Calculate neighborhood attraction counts, hotel counts, affordable hotel counts,
  median available hotel price, and median affordable hotel price.
- Export all ranked rows and show the top 10 places and top 5 neighborhoods in a
  deterministic summary. Blank incident columns explicitly mean pending Task 2.

Outputs in `src/travel/outputs/`:

- `t8_attractions_<month>.csv`
- `t8_neighbourhoods_<month>.csv`
- `t8_summary_<month>.md`
- `t8_metadata_<month>.json` (source/query, timestamps, hotel input hash and status)

### Provisional scoring

Scores measure documentation, hotel access and affordability, **not safety**.
Let B be the nightly USD budget. Ties use name, then OSM ID for attractions.

- Attraction score = 0.4 × has_wiki_tag + 0.4 × min(hotels_within_1km / 10, 1)
  + 0.2 × (cheapest nearby nightly price <= B). Missing prices receive no affordability
  credit, while unpriced nearby hotels still count as hotel access.
- Neighborhood score = 0.5 × min(attraction_count / 10, 1)
  + 0.3 × min(affordable_hotel_count / 5, 1)
  + 0.2 × max(0, 1 − median_affordable_price / B). The last term is zero when
  no affordable hotel is available. Ties use neighborhood name.

These fixed caps reduce domination by dense downtown clusters. The weights are an
explicit initial project choice, not an empirically validated measure of quality.
Final scoring must be revisited with Task 2 and documented in the team report.

### Integration status and limitations

Task 2 is available on `develop`, but monthly incident averages and incident-aware
rankings are not yet connected here. The main-LLM summary with numerical validation
and full Task 5 chat/map integration remain pending. Compatibility functions are
available as described below.
Current summaries are calculated table fallbacks, not LLM-generated text.
Changing `--month` alone does not change rankings while incident data is absent.
Hotel prices always refer to the CSV's particular stay, guests and rooms, not the
requested month generally; the output records those stay dates. To compare prices for
another stay, regenerate Task 4 and supply that CSV. Rates may exclude taxes/fees.

Only hotels present in the supplied catalog are counted. Missing prices are not zero.
Age is recomputed from original hotel retrieval timestamps. All neighborhoods are
listed, including those with zero attractions or no hotels in the catalog.
OSM features are deduplicated by type/ID. Separately mapped objects for the same venue
can remain; this is an OSM-object inventory, not a verified unique business directory.
Ways/relations use bounding-box centers, not entrances; very large or concave features
can be mapped imperfectly. Access, opening hours, ticket prices and current operation
are not verified. The default Task 4 catalog is currently preliminary.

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
Check individual `SOURCE_STATUS` entries: Task 4/8 use real functions, while
other tasks may use mocks depending on the app import setup.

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

Task 2 is available on `develop`, but its connection to Task 8 is pending: incident values are blank and `ranking_status` is
`provisional_pending_task2`. A supplied outlook is marked `provided_not_integrated`
until its contract is implemented. Do not describe these rankings as safety scores.

The previously supplied Task 5 adapter has additional issues for its owner to review: its guest-pricing note, its representative-date
helper occasionally selecting an unbookable month, and `price_info()` reporting
empty tables as live or failing when its timestamp column is absent. Real travel
outputs always include timestamps (missing for unavailable quotes), but the UI
should still guard empty results. These remain work for the Task 5 owner.

## Tests

Run all travel tests from the repository root:

```powershell
python -m unittest discover -s src/travel/tests -v
```

The external-adapter test is skipped unless its path is supplied. To test that
adapter without editing it:

```powershell
$env:SAFESTAY_ADAPTER_PATH = 'C:\path\to\data_sources.py'
python -m unittest discover -s src/travel/tests -v
```

The optional integration test disables network requests and loads the real hotel
and attraction caches. The included March 2027 stay must remain within the booking horizon. A test-only `mock_services` placeholder supplies the names
for other tasks and raises if called; no mock hotel/attraction data is used.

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

## Sources

- Xotelo hotel data: `https://data.xotelo.com/api`.
- Seattle MCPP boundaries: `BOUNDARY_URL` in `geospatial.py` (Seattle ArcGIS).

- [Overpass query examples](https://wiki.openstreetmap.org/wiki/Overpass_API/Overpass_API_by_Example)
- [Overpass public server usage](https://dev.overpass-api.de/overpass-doc/en/preface/commons.html)
- [OpenStreetMap attribution and ODbL](https://www.openstreetmap.org/copyright)

Credit OpenStreetMap contributors when displaying or sharing this data.
