"""Pick a chart for a result table, or none when a chart would not help."""
import pandas as pd
import plotly.express as px


def to_dataframe(columns: list, rows: list) -> pd.DataFrame:
    df = pd.DataFrame(rows, columns=columns)
    for col in df.columns:
        # Postgres returns exact decimals. Charts need plain numbers.
        if df[col].map(lambda v: hasattr(v, "as_tuple")).any():
            df[col] = df[col].astype(float)
    return df


def make_chart(df: pd.DataFrame):
    """Return a plotly figure for simple 'label + number' results, else None."""
        # An id next to a name (product_id, product_name, revenue) adds nothing to a chart.
    id_columns = [c for c in df.columns if c.lower() == "id" or c.lower().endswith("_id")]
    if id_columns and len(df.columns) - len(id_columns) == 2:
        df = df.drop(columns=id_columns)
    if len(df.columns) != 2 or not 2 <= len(df) <= 40:
        return None
    label, value = df.columns
    if not pd.api.types.is_numeric_dtype(df[value]) or pd.api.types.is_numeric_dtype(df[label]):
        return None

    looks_like_time = (
        pd.api.types.is_datetime64_any_dtype(df[label])
        or any(word in label.lower() for word in ("date", "month", "week", "year", "day"))
    )
    if looks_like_time:
        fig = px.line(df, x=label, y=value, markers=True)
    else:
        fig = px.bar(df, x=value, y=label, orientation="h")
        fig.update_yaxes(autorange="reversed")   # biggest bar on top
    fig.update_layout(margin=dict(l=10, r=10, t=10, b=10), height=380)
    return fig