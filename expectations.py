import pandas as pd
from great_expectations.dataset import PandasDataset


def validate_data(polars_df):
    pdf = polars_df.to_pandas()
    df = PandasDataset(pdf)
    cols = set(df.columns)
    results = {}

    # Helper to find the first matching column name
    def pick_col(candidates):
        for c in candidates:
            if c in cols:
                return c
        return None

    tx_col = pick_col(["transaction_id", "tx_id", "id"])
    cust_col = pick_col(["customer_id", "customer", "user_id"])
    amount_col = pick_col(["amount", "transaction_amount", "value"])
    status_col = pick_col(["status", "fraud", "state"])
    date_col = pick_col(["date", "timestamp", "created_at", "step"])

    # 1. COMPLETENESS (Check key IDs if present, otherwise check all columns for nulls)
    id_cols = [c for c in [tx_col, cust_col] if c]
    if id_cols:
        results["completeness"] = all(
            df.expect_column_values_to_not_be_null(c).success for c in id_cols
        )
    else:
        results["completeness"] = all(
            df.expect_column_values_to_not_be_null(c).success for c in cols
        )

    # 2. UNIQUENESS (Check transaction ID if present, otherwise check full-row duplicates)
    if tx_col:
        results["uniqueness"] = df.expect_column_values_to_be_unique(tx_col).success
    else:
        results["uniqueness"] = not pdf.duplicated().any()

    # 3. ACCURACY PROXY (Check amount range if present, otherwise first numeric column)
    if amount_col:
        results["accuracy"] = df.expect_column_values_to_be_between(
            amount_col, min_value=0.0, max_value=10000000
        ).success
    else:
        num_cols = pdf.select_dtypes(include="number").columns
        results["accuracy"] = (
            df.expect_column_values_to_not_be_null(num_cols[0]).success
            if len(num_cols) > 0
            else True
        )

    # 4. CONSISTENCY (Validate status or binary fraud flag)
    if status_col == "fraud":
        results["consistency"] = df.expect_column_values_to_be_in_set(
            "fraud", [0, 1, "0", "1"]
        ).success
    elif status_col:
        results["consistency"] = df.expect_column_values_to_be_in_set(
            status_col, ["Success", "Failed", "Pending", "Reversed"]
        ).success
    else:
        results["consistency"] = True

    # 5. VALIDITY (Check numeric type for amount)
    if amount_col:
        results["validity"] = df.expect_column_values_to_be_in_type_list(
            amount_col, ["float64", "float32", "int64", "int32"]
        ).success
    else:
        results["validity"] = True

    # 6. TIMELINESS (Validate date column, or non-negative step sequence)
    if date_col == "step":
        results["timeliness"] = df.expect_column_values_to_be_between(
            "step", min_value=0
        ).success
    elif date_col:
        dates = pd.to_datetime(pdf[date_col], errors="coerce")
        results["timeliness"] = bool(
            dates.notna().all()
            and (dates <= pd.Timestamp.now().normalize()).all()
        )
    else:
        results["timeliness"] = True

    # 7. INTEGRITY (Ensure key entity columns are non-null)
    if id_cols:
        results["integrity"] = all(
            df.expect_column_values_to_not_be_null(c).success for c in id_cols
        )
    else:
        results["integrity"] = results["completeness"]

    return {key: bool(value) for key, value in results.items()}

