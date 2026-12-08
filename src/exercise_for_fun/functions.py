import requests
import json
import pandas as pd
pd.set_option("display.max_columns", 30)
#from datetime import datetime
#from dateutil.relativedelta import relativedelta



###########Getting taxi datas for specified day then save it to JSON file###########
def getting_specified_day_taxidata(date):
    url= (
    f"https://data.cityofchicago.org/resource/ajtu-isnz.json"
    f"?$where=trip_start_timestamp >= '{date}T00:00:00' "
    f"AND trip_start_timestamp <= '{date}T23:59:59'"
    f"&$limit=30000"
    )
    data = requests.get(url=url, verify = False)

    with open(f"taxi_raw_{date}.json", "w", encoding="utf-8") as f:
        json.dump(data.json(), f, ensure_ascii=False, indent=2)
####################################################################################

##########################Quality report creation###################################
def quality_report(df):
    missing_key_fields = df["trip_start_timestamp"].isnull() | df["fare"].isnull() | df["trip_seconds"].isnull()
    non_positive_time_or_distance = (df["trip_seconds"] <= 0) | (df["trip_miles"] <= 0)
    end_before_start = df["trip_end_timestamp"] < df["trip_start_timestamp"]
    duplicate_trip_id = df["trip_id"].duplicated(keep="first")
    total_mismatch = (
    ((df["trip_total"] - (df["fare"] + df["tips"].fillna(0) + df["tolls"].fillna(0) + df["extras"].fillna(0))).abs() > 0.01)
    & ((df["trip_total"] - (df["fare"] + df["tips"].fillna(0) + df["tolls"].fillna(0) + df["extras"].fillna(0)) - 0.5).abs() > 0.01)
    ),    
    unrealistic_speed = (df["trip_seconds"] > 0) & ((df["trip_miles"] / (df["trip_seconds"] / 3600)) > 80)

    quality_report_dict = {
    "missing_key_fields": missing_key_fields.sum(),
    "non_positive_time_or_distance": non_positive_time_or_distance.sum(),
    "end_before_start": end_before_start.sum(),
    "duplicate_trip_id": duplicate_trip_id.sum(),
    "total_mismatch": total_mismatch.sum(),
    "unrealistic_speed": unrealistic_speed.sum()
    }

    quality_report_df = pd.DataFrame(quality_report_dict.items(), columns=['rule', 'failed_rows'])
    return quality_report_df
####################################################################################

#################Making mask rules and finding inconsistent data####################

# 1) Defining the mask rules what we would like to filter out
def get_rule_masks(df):
    masks = {
        "missing_key_fields": df["trip_start_timestamp"].isnull() | df["fare"].isnull() | df["trip_seconds"].isnull(),
        "non_positive_time_or_distance": (df["trip_seconds"] <= 0) | (df["trip_miles"] <= 0),
        "end_before_start": df["trip_end_timestamp"] < df["trip_start_timestamp"],
        "duplicate_trip_id": df["trip_id"].duplicated(keep="first"),
        "total_mismatch": (
        ((df["trip_total"] - (df["fare"] + df["tips"].fillna(0) + df["tolls"].fillna(0) + df["extras"].fillna(0))).abs() > 0.01)
        & ((df["trip_total"] - (df["fare"] + df["tips"].fillna(0) + df["tolls"].fillna(0) + df["extras"].fillna(0)) - 0.5).abs() > 0.01)
        ),
        "unrealistic_speed": (df["trip_seconds"] > 0) & ((df["trip_miles"] / (df["trip_seconds"] / 3600)) > 80),
    }
    return masks

# 2) Creating a quality report DF with 3 rows (rule, failed row number, and failed %)
def quality_report(df):
    masks = get_rule_masks(df)
    failed_rows = {}
    for rule, mask in masks.items():
        failed_rows[rule] = mask.sum()
    report = pd.DataFrame(failed_rows.items(), columns=['rule', 'failed_rows'])
    report["failed_pct"] = ((report["failed_rows"] / len(df)) * 100).round(2)
    return report

# 3) Splitting the DF into clean and rejected. Rejected with first reject reason
def clean_trips(df):
    masks = get_rule_masks(df)

    reason = pd.Series(pd.NA, index=df.index, dtype="object")

    for rule, mask in masks.items():
        to_fill = mask & reason.isna()    
        reason[to_fill] = rule          

    bad = reason.notna()                      
    clean_df = df[~bad].copy()                
    rejected_df = df[bad].copy()                  
    rejected_df["reject_reason"] = reason[bad]   
    return clean_df, rejected_df