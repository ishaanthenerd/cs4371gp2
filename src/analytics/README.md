
# SafeStay Seattle - Tasks 1, 2 and 6

Group 30 | Avizeh

## Setup

Requirements: Python 3.11 and Java 17.

Install the required libraries:

```bash
python -m pip install pyspark==3.5.8 pandas pyarrow requests python-dotenv
```

For Windows, configure HADOOP_HOME and add the Hadoop bin
directory to PATH if Spark encounters file-writing errors.

Create a .env file in the root directory with:

```env
SOCRATA_APP_TOKEN=your_token
GROQ_API_KEY=your_key
```

API keys:
- Socrata: https://data.seattle.gov/
- Groq: https://console.groq.com/keys

Do not commit the .env file.

Run all commands below from the root of the repository.

## Task 1 - Incident Data Pipeline

Download Seattle police incident data from 2022-2024:

```bash
python -m src.analytics.incident_ingestion
```

Clean, classify and aggregate the data using Spark:

```bash
python -m src.analytics.spark_processing
```

Results:
- Raw records: 253,643
- Cleaned records: 216,631
- Neighborhoods: 58
- Aggregated rows: 2,081

Outputs:
- outputs/neighbourhood_month.parquet
- outputs/t1_summary.txt

## Task 2 - Monthly Neighborhood Outlook

Requires the aggregated Parquet file from Task 1.

```bash
python -m src.analytics.neighborhood_outlook
```

Calculates monthly averages, city shares and seasonal ratios.
Groq generates summaries using the calculated data, and
numerical validation checks for unsupported numbers.

Outputs:
- outputs/t2_outlook_january.csv
- outputs/t2_outlook_july.csv
- outputs/t2_summary_january.md
- outputs/t2_summary_july.md

The script generates January and July results by default,
but the functions support all 12 months.

## Task 6 - Best Month to Visit

Requires Task 1's aggregated data and the provided
temperature dataset at data/raw/city_temperature.csv.

```bash
python -m src.analytics.best_months
```

Uses min-max normalization with 60% temperature comfort
and 40% reported incident levels.

Score = 100 * (1 - 0.6 * Dn - 0.4 * In)

Dn = normalized temperature deviation from 70°F.
In = normalized monthly incident count.

Top recommended months: June, August and July.

Output:
- outputs/t6_best_months.csv

## Caching

API responses are saved with timestamps in:
- cache/incidents/
- cache/llm/

Existing cached responses are reused to avoid repeated
API calls.

The aggregated Parquet is included in the repository,
so Tasks 2 and 6 can run without rerunning Task 1.

## Limitations

Reported incident counts do not directly measure personal
safety. LLM numerical validation checks whether numbers
exist in the source data but does not guarantee complete
factual accuracy.
