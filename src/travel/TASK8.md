# Task 8: Seattle places and neighborhoods

Task 8 work in progress, sharing the travel package with Task 4. Reuses its handwritten ray casting,
haversine distance and Seattle MCPP boundaries. Task 8 keeps its own dated HTTP cache.
No API key is needed for the public Overpass endpoint. Python dependencies: pandas, requests.
The default is overpass-api.de, queried by POST with a project User-Agent.
Its GET interface rejected a request during testing; POST succeeded. The alternative
Private.coffee server timed out during testing; `--endpoint` remains available.

From the repository root:

```powershell
python -m pip install -r src/travel/requirements.txt
python -m src.travel.task8 --month 3 --budget 180
python -m src.travel.task8 --month 3 --budget 180 --offline
python -m unittest discover -s src/travel/tests -p test_task8.py -v
```

`--hotels PATH` selects a Task 4 hotel CSV. The default prefers
`src/travel/outputs/t4_hotels.csv`, falling back to its preliminary counterpart.
`--refresh` fetches updated OSM data; `--offline` requires matching saved data and
boundaries. `--output-dir PATH` changes the destination. `--endpoint URL` selects an
Overpass interpreter; each server has a separate cache. Cache files contain original
responses, query parameters and retrieval timestamps. Failed refreshes use valid saved
responses and expose the service error and cache age. No repeated polling is used.

## Implemented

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

## Provisional scoring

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

## Pending integration and limitations

Task 2 monthly average reported incidents, final incident-aware rankings, the main-LLM
summary with numerical validation, and Task 5 chat/map integration remain pending.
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

Sources:

- [Overpass query examples](https://wiki.openstreetmap.org/wiki/Overpass_API/Overpass_API_by_Example)
- [Overpass public server usage](https://dev.overpass-api.de/overpass-doc/en/preface/commons.html)
- [OpenStreetMap attribution and ODbL](https://www.openstreetmap.org/copyright)

Credit OpenStreetMap contributors when displaying or sharing this data.
