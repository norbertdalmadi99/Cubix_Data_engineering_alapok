# Chicago Taxi Data Pipeline

Serverless batch pipeline on AWS that ingests daily Chicago taxi trips and hourly weather data, validates them, and loads them into a star schema queryable with Athena.

Built as part of the Cubix Institute Data Engineering course.

## Architecture

```mermaid
flowchart LR
    A[Chicago Data Portal API] --> E[Extract Lambda]
    B[Open-Meteo API] --> E
    E -->|raw JSON| R[(S3 raw_data/to_processed)]
    R -->|S3 trigger| T[Transform-Load Lambda]
    T -->|CSV| S[(S3 transformed_data)]
    T -->|archive| P[(S3 raw_data/processed)]
    S --> G[Glue Crawler] --> Q[Athena]
    E -. on failure .-> N[SNS email]
```

1. **Extract Lambda** runs daily and fetches taxi trips and hourly weather for the day two months back (the taxi dataset is published with a delay). It retries on incomplete responses and fails loudly on errors, with SNS email alerts.
2. **Transform-Load Lambda** is triggered by the weather file upload. It cleans and validates taxi data, maintains the dimension tables, writes the results to S3 and archives the raw files.
3. **Glue Crawler + Athena** expose the data as SQL tables.

## Data model

Star schema with one fact table and five dimensions:

| Table | Description |
|---|---|
| `fact_taxi_trips` | One row per trip: duration, distance, fares, pickup/dropoff area, weather hour |
| `dim_date` | Calendar attributes (year, month, day of week, weekend flag) |
| `dim_weather` | Hourly temperature, wind speed, rain, precipitation |
| `dim_company` | Taxi companies (incremental surrogate IDs) |
| `dim_payment_type` | Payment methods (incremental surrogate IDs) |
| `dim_community_areas` | Chicago community areas (scraped from Wikipedia) |

## Data quality

Each trip is checked against the following rules. Failing rows are written to `rejected_data/` together with the first rule they broke (`reject_reason`), so no row is dropped silently.

| Rule | Condition |
|---|---|
| `non_positive_time_or_distance` | trip seconds or miles ≤ 0 |
| `end_before_start` | trip end earlier than trip start |
| `duplicate_trip_id` | trip ID already seen that day |
| `total_mismatch` | total ≠ fare + tips + tolls + extras (±0.50 surcharge allowed) |
| `unrealistic_speed` | average speed > 80 mph |

## S3 layout

```
raw_data/
  to_processed/{taxi,weather}/    # waiting for transformation
  processed/{taxi,weather}/       # archived raw JSON
transformed_data/
  fact_taxi_trips/cleaned_data/   # Athena fact table
  fact_taxi_trips/rejected_data/  # rows that failed validation
  dim_*/                          # dimension tables
  dim_table_previous_versions/    # previous dim snapshot
```

## Repository structure

```
src/
  lambda/
    chicago-taxi-extract.py
    chicago-taxi-transform-load/   # lambda_function.py, functions.py, configs.py
  notebooks/                       # step-by-step development (scraping, mapping, data model)
  exercise_for_fun/                # data quality prototype
```

## Tech stack

Python, pandas, AWS Lambda, S3, Glue, Athena, SNS

## Versions

- **v1.0**: working end-to-end pipeline
- **v1.1**: data quality layer (type conversion, validation rules, rejected records), Lambda versioning with a `prod` alias

## Roadmap

- Parquet storage with partitioning (`year=/month=`)
- `trip_date` column for direct joins with `dim_date`
- Dashboard (QuickSight / Grafana)
- Infrastructure as Code
