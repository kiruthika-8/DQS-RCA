import polars as pl
import io


def load_data(uploaded_file):

    data = uploaded_file.getvalue()

    df = pl.read_csv(
        io.BytesIO(data),
        infer_schema_length=10000
    )

    if df.is_empty():
        raise ValueError("Dataset is empty")

    return df


def profile_data(df):

    return {
        "rows": df.height,
        "columns": df.width,
        "column_names": df.columns,
        "missing_values": {
            col: df[col].null_count()
            for col in df.columns
        },
        "duplicate_rows": (
            df.height - df.unique().height
        )
    }