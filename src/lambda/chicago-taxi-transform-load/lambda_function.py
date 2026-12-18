import json
import boto3

from configs import (
    BUCKET,
    RAW_TAXI_FOLDER,
    RAW_WEATHER_FOLDER,
    DIM_PAYMENT_TYPE_FILE_PATH,
    DIM_COMPANY_FILE_PATH
)

from functions import (
    read_file_from_s3,
    transform_weather,
    transform_taxi,
    update_dim_company_payment_type,
    update_fact_taxi_trips_with_dim_data,
    upload_dim_to_s3,
    upload_and_archive_on_s3
)

def lambda_handler(event, context):
    # 1. Using boto3 to making connection with our S3 bucket.
    s3 = boto3.client("s3")

    # 2. Taxi transformation
        # 2.1 Iterating through the file names in the given folder. 
        # Splitting the not needed file path.
    for files in s3.list_objects(Bucket=BUCKET, Prefix=RAW_TAXI_FOLDER)["Contents"]:
        taxi_key = files["Key"]
        taxi_raw_file_name = files["Key"].split("/")[-1]

        # 2.2 Checking the file type, because it's needed to be json only.
        # Then reading the actual content of the file.
        if taxi_raw_file_name.split(".")[-1] == "json":
            taxi_raw_content = read_file_from_s3(s3, BUCKET, taxi_key, "json")
            # 2.3 Reading the "dim_payment_type" and "dim_company to csv."
            dim_payment_type = read_file_from_s3(s3, BUCKET, DIM_PAYMENT_TYPE_FILE_PATH, "csv")
            dim_company = read_file_from_s3(s3, BUCKET, DIM_COMPANY_FILE_PATH, "csv")

            # 2.4 Doing the transformation on the fact_taxi_trips. Separating the result into 2 different dataframes.
            # For any further info check the function itself.
            fact_taxi_trips_clean, fact_taxi_trips_rejected = transform_taxi(taxi_raw_content)

            # 2.5 Updating the existing dim_payment_types and dim_company 
            # if on the checked day there is new data record for these dim tables.
            dim_payment_type_updated = update_dim_company_payment_type(fact_taxi_trips_clean, dim_payment_type, "payment_type_id", "payment_type")
            dim_company_updated = update_dim_company_payment_type(fact_taxi_trips_clean, dim_company, "company_id", "company")
            
            # 2.6 Updating the transformed and cleaned fact_taxi_trips_updated data with the new data from the dim tables.
            fact_taxi_trips_updated = update_fact_taxi_trips_with_dim_data(fact_taxi_trips_clean, dim_payment_type_updated, dim_company_updated)

            # 2.7 Uploading the new dim tables to the specified folder and moving the previous ones to archive.
            upload_dim_to_s3(s3, BUCKET, "payment_type", dim_payment_type_updated)
            upload_dim_to_s3(s3, BUCKET, "company", dim_company_updated)

            # 2.8 Uploading the fact_taxi_trips_updated, fact_taxi_trips_rejected to the specified folder.
            # Moving the old data from to_processed to processed folder.
            upload_and_archive_on_s3(s3, fact_taxi_trips_updated, BUCKET, "taxi_clean")
            upload_and_archive_on_s3(s3, fact_taxi_trips_rejected, BUCKET, "taxi_reject")


    #Weather transformation
    for files in s3.list_objects(Bucket=BUCKET, Prefix=RAW_WEATHER_FOLDER)["Contents"]:
        weather_key = files["Key"]

        weather_raw_file_name = files["Key"].split("/")[-1]
        if weather_raw_file_name.split(".")[-1] == "json":
            weather_raw_content = read_file_from_s3(s3, BUCKET, weather_key, "json")

            dim_weather = transform_weather(weather_raw_content)

            upload_and_archive_on_s3(s3, dim_weather, BUCKET, "weather")
    
    print("All files have been processed.")