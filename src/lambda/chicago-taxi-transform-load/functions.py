from io import StringIO
import json
from typing import Dict, List, Tuple

import pandas as pd

def read_file_from_s3(s3, bucket: str, key: str, file_format: str = "csv"):
    """
    Reads a csv or json file from the given S3 Bucket.

    :param s3:              S3 client.
    :param bucket:          Name of the S3 bucket where the file is stored.
    :param key:             Path within the S3 bucket.
    :param file_format:     json or csv
    """

    response = s3.get_object(Bucket=bucket, Key=key)
    content = response["Body"].read().decode("utf-8")

    if file_format == "csv":
        return pd.read_csv(StringIO(content))
    elif file_format == "json":
        return json.loads(content)
    else:
        raise ValueError("Unsupported file format, use csv or json.")


def transform_weather(weather_data: Dict) -> pd.DataFrame:
    """Select and transform weather data.

    :param weather_data:    The daily weather data from the Open Meteo API
    :return:                Transformed weather pandas DataFrame.
    """
    selected_weather_data = {
        "datetime":         weather_data["hourly"]["time"],
        "temperature":      weather_data["hourly"]["temperature_2m"],
        "wind_speed":       weather_data["hourly"]["wind_speed_10m"],
        "rain":             weather_data["hourly"]["rain"],
        "precipitation":    weather_data["hourly"]["precipitation"]
    }

    weather_df = pd.DataFrame(selected_weather_data)
    weather_df["datetime"] = pd.to_datetime(weather_df["datetime"])

    return weather_df


def transform_taxi(raw_taxi_data: List[Dict]) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """Perform transformations on the taxi data.

    1. Drop Selected columns.
    2. Drop NULL values accross all columns.
    3. Rename selected columns
    4. Create "datetime_for_weather" helper column (for dim_weather join)
    5. Defining the data types then making the conversion.
    6. Returning the clean and the rejected dataframe with reason.

    :param raw_taxi_data:  The json file holding the daily taxi trips.
    :return:               Transformed taxi trips DataFrame and rejected trips DataFrame.
    """

    taxi_trips = pd.DataFrame(raw_taxi_data)

    taxi_trips.drop(["pickup_census_tract", "dropoff_census_tract", "pickup_centroid_location", "dropoff_centroid_location"], axis=1, inplace=True)
    taxi_trips.dropna(inplace=True)

    taxi_trips.rename(columns={"pickup_community_area": "pickup_community_id",
                            "dropoff_community_area": "dropoff_community_id"}, inplace=True)

    taxi_trips["trip_start_timestamp"] = pd.to_datetime(taxi_trips["trip_start_timestamp"])
    taxi_trips["datetime_for_weather"] = taxi_trips["trip_start_timestamp"].dt.floor("h")

    data_types = {
    "trip_end_timestamp": "datetime64[ns]",
    "trip_seconds": "Int32",
    "trip_miles": "float",
    "pickup_community_id" : "Int8",
    "dropoff_community_id": "Int8",
    "fare": "float",
    "tips": "float",
    "tolls": "float",
    "extras": "float",
    "trip_total": "float",
    "pickup_centroid_latitude": "float",
    "pickup_centroid_longitude": "float",
    "dropoff_centroid_latitude": "float",
    "dropoff_centroid_longitude": "float",
    }

    taxi_trips = taxi_trips.astype(data_types)

    clean_taxi_trips, rejected_taxi_trips = _clean_trips(taxi_trips)

    return clean_taxi_trips, rejected_taxi_trips


def _clean_trips(trips_df: pd.DataFrame) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """Defining filters for the data and filtering out un-needed data.
       Saving the clean and the rejected data into 2 different dataframes.

    """

    masks = {
        "non_positive_time_or_distance": (trips_df["trip_seconds"] <= 0) | (trips_df["trip_miles"] <= 0),
        "end_before_start": trips_df["trip_end_timestamp"] < trips_df["trip_start_timestamp"],
        "duplicate_trip_id": trips_df["trip_id"].duplicated(keep="first"),
        "total_mismatch": (
        ((trips_df["trip_total"] - (trips_df["fare"] + trips_df["tips"].fillna(0) + trips_df["tolls"].fillna(0) + trips_df["extras"].fillna(0))).abs() > 0.01)
        & ((trips_df["trip_total"] - (trips_df["fare"] + trips_df["tips"].fillna(0) + trips_df["tolls"].fillna(0) + trips_df["extras"].fillna(0)) - 0.5).abs() > 0.01)
        ),
        "unrealistic_speed": (trips_df["trip_seconds"] > 0) & ((trips_df["trip_miles"] / (trips_df["trip_seconds"] / 3600)) > 80),
    }

    reason = pd.Series(pd.NA, index=trips_df.index, dtype="object")

    for rule, mask in masks.items():
        to_fill = mask & reason.isna()    
        reason[to_fill] = rule          

    bad = reason.notna()                      
    clean_df = trips_df[~bad].copy()                
    rejected_df = trips_df[bad].copy()                  
    rejected_df["reject_reason"] = reason[bad]   

    return clean_df, rejected_df


def update_dim_company_payment_type(taxi_trips: pd.DataFrame, dim_df: pd.DataFrame, id_col: str, value_col: str) -> pd.DataFrame:
    """Extend the master DataFrame with new values if there are any.

    :param taxi_trips:  DataFrame with the daily taxi trips.
    :param dim_dif:     DataFrame with the master data (company, payment_type).
    :param id_col:      The id column of the master DataFrame.
    :param value_col:   Name of the column in master_df containing the values.
    :return:            The updated master data, if new values are in the taxi data, they will be loaded to it.
    """
    
    todays_dim_data = pd.DataFrame(taxi_trips[value_col].unique(),columns=[value_col])

    new_dim_data = todays_dim_data[~todays_dim_data[value_col].isin(dim_df[value_col])]

    if not new_dim_data.empty:
        max_id = dim_df[id_col].max()
        new_dim_data[id_col] = range(max_id + 1, max_id + 1 + len(new_dim_data))
        dim_df = pd.concat([dim_df, new_dim_data], ignore_index=True)

    return dim_df


def update_fact_taxi_trips_with_dim_data(taxi_trips: pd.DataFrame, dim_payment_type: pd.DataFrame, dim_company: pd.DataFrame) -> pd.DataFrame:
    """Update the fact_taxi_trips DataFrame with the dim_company and dim_payment_type ids, and delete the string columns.

    :param taxi_trips:          The DataFrame with the daily taxi trips.
    :param dim_payment_type:    The payment type dim table.
    :param dim_company:         The company dim table.
    :return:                    The taxi trips data, with only payment_type_id and company_id, without company or
                                payment_type values.
    """

    fact_taxi_trips = taxi_trips.merge(dim_payment_type, on="payment_type")
    fact_taxi_trips = fact_taxi_trips.merge(dim_company, on="company")

    fact_taxi_trips.drop(["payment_type", "company"], axis=1, inplace=True)

    return fact_taxi_trips


def _upload_dataframe_to_s3(s3, bucket: str, dataframe: pd.DataFrame, path: str):

    """Uploads a dataframe to the specified S3 path.

    :param s3:          S3 client.
    :param bucket:      Name of the S3 bucket where the file will be stored.
    :param dataframe:   The DataFrame to be uploaded.
    :param path:        Path within the bucket to upload the file.
    """

    df_content = dataframe.to_csv(index=False)
    s3.put_object(Bucket=bucket, Key=path, Body=df_content)
    print("Uploaded dataframe to S3.")


def upload_dim_to_s3(s3, bucket: str, dim_type: str, dataframe: pd.DataFrame):
    """
    Uploads a dimension table (company or payment type) to S3.
    Copies the previous version before overwriting the current one.

    :param s3:          S3 client.
    :param bucket:      Name of the S3 bucket where the file will be stored.
    :param dim_type:   Name of the dimension (e.g., company or payment_type)
    :param dataframe:   The DataFrame to be uploaded.
    :raises ValueError: Raises a ValueError when file_type is not company or payment_type
    """
    if not dim_type in ["company", "payment_type"]:
        raise ValueError("dim_type must be either company or payment_type")

    current_file_path = f"transformed_data/dim_{dim_type}/dim_{dim_type}.csv"
    previous_version_file_path = f"transformed_data/dim_table_previous_versions/dim_{dim_type}.csv"

    s3.copy_object(
        CopySource={"Bucket": bucket, "Key": current_file_path}, # Honnan bucket/file path
        Bucket=bucket,                                           # Hova bucket
        Key=previous_version_file_path                           # Hova file path
    )
    print(f"Copied existing version of {dim_type} to previous version folder")

    _upload_dataframe_to_s3(s3, bucket, dataframe, path=current_file_path)


def _move_file_on_s3(s3, bucket: str, source_key: str, target_key: str):
    """Moves a file within S3 by copying it to a new location and deleting the original."""
    s3.copy_object(
        CopySource={"Bucket": bucket, "Key": source_key}, # Honnan bucket/file path
        Bucket=bucket,                                    # Hova bucket
        Key=target_key                                    # Hova file path
    )

    s3.delete_object(Bucket=bucket, Key=source_key)
    print("Archives raw data.")


def upload_and_archive_on_s3(s3, dataframe: pd.DataFrame, bucket: str, file_type: str):
    """
    Uploads a trnasformed dataset to S3 and archives the corresponding raw file.

    Workflow:
        1. Uploads the transformed DataFrame to it's transformed folder with a data-based filename.
        2. Moves the original raw file from to_processed to processed
            if the file type is taxi_rejected then we skip the moving, because the moving has already happened with the cleaned data.

    :param s3:          S3 client.
    :param dataframe:   Transformed DataFrame to upload.
    :param bucket:      S3 bucket name.
    :param file_type:   Type of data: "taxi_clean", "taxi_reject" or "weather"
    """
    match file_type:
        case "taxi_clean":
            formatted_date = dataframe["datetime_for_weather"].dt.strftime("%Y-%m-%d").iloc[0]
            transoformed_key = f"transformed_data/fact_taxi_trips/cleaned_data/taxi_{formatted_date}.csv"
        case "taxi_reject":
            formatted_date = dataframe["datetime_for_weather"].dt.strftime("%Y-%m-%d").iloc[0]
            transoformed_key = f"transformed_data/fact_taxi_trips/rejected_data/taxi_{formatted_date}.csv"
        case "weather":
            formatted_date = dataframe["datetime"].dt.strftime("%Y-%m-%d").iloc[0]
            transoformed_key = f"transformed_data/dim_weather/weather_{formatted_date}.csv"
        case _:
            raise ValueError("file_type must be either taxi_clean, taxi_reject or weather")

    # 1. Upload transofmred data
    _upload_dataframe_to_s3(s3, bucket, dataframe, transoformed_key)

    # 2. Move raw file to archive
    if file_type != "taxi_reject":
        
        folder_type = file_type.split('_')[0]
        source_key = f"raw_data/to_processed/{folder_type}/{folder_type}_{formatted_date}.json"
        target_key = f"raw_data/processed/{folder_type}/{folder_type}_{formatted_date}.json"

        _move_file_on_s3(s3, bucket, source_key, target_key)

