"""Create local Qlib daily bins from bounded, explicitly classified inputs."""
import re
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

FIELDS = ["close", "volume", "amount"]
COLUMNS = ["date", "symbol", *FIELDS]
MAX_ROWS = 200_000


def synthetic():
    rng = np.random.default_rng(20261123)
    rows = []
    for i in range(12):
        dates = pd.bdate_range("2020-01-02", periods=72)
        close = 20 * np.exp(np.cumsum(rng.normal(0, .015, len(dates))))
        volume = rng.integers(500, 50000, len(dates))
        rows.append(pd.DataFrame(dict(date=dates, symbol=f"SYN{i:02}", close=close, volume=volume, amount=volume*close)))
    return pd.concat(rows, ignore_index=True)


def read_input(path):
    if path is None:
        return synthetic()
    path = Path(path)
    if path.suffix.lower() == ".csv":
        return pd.read_csv(path, usecols=lambda col:col in COLUMNS, dtype={"symbol": str}, nrows=MAX_ROWS+1)
    if path.suffix.lower() == ".parquet":
        pf = pq.ParquetFile(path)
        if pf.metadata.num_rows > MAX_ROWS or sum(pf.metadata.row_group(i).total_byte_size for i in range(pf.num_row_groups)) > 64_000_000:
            raise ValueError("Parquet 数据超出限制")
        columns = [name for name in COLUMNS if name in pf.schema_arrow.names]
        for name in columns:
            typ = pf.schema_arrow.field(name).type
            supported = (pa.types.is_integer(typ) or pa.types.is_floating(typ)) if name in FIELDS else (
                pa.types.is_string(typ) or pa.types.is_large_string(typ) or
                (name=="date" and (pa.types.is_date(typ) or pa.types.is_timestamp(typ))))
            if not supported:
                raise ValueError("Parquet 列类型无效")
        return pf.read(columns=columns).replace_schema_metadata(None).to_pandas(ignore_metadata=True)
    raise ValueError("仅支持 CSV 或 Parquet")


def write_provider(frame, root):
    if not 1 <= len(frame) <= MAX_ROWS:
        raise ValueError("数据行数超出范围")
    frame = frame.copy()
    if not set(COLUMNS[:-1]).issubset(frame):
        raise ValueError("行情缺少 date、symbol、close 或 volume")
    if "amount" not in frame:
        frame["amount"] = np.nan
    frame["date"] = pd.to_datetime(frame.date, errors="raise", format="mixed")
    if not frame.date.eq(frame.date.dt.normalize()).all():
        raise ValueError("日线日期不能包含盘中时间")
    if frame.symbol.isna().any():
        raise ValueError("证券代码缺失")
    frame["symbol"] = frame.symbol.astype(str).str.upper()
    if not frame.symbol.map(lambda s: bool(re.fullmatch(r"[A-Z0-9][A-Z0-9._-]{0,30}", s))).all():
        raise ValueError("证券代码无效")
    if frame.duplicated(["date", "symbol"]).any() or frame.date.isna().any():
        raise ValueError("日期缺失或证券日期重复")
    values = frame[FIELDS].apply(pd.to_numeric, errors="raise")
    if not np.isfinite(values.fillna({'amount':0}).astype('float32')).all().all() or (values.close <= 0).any() or (values[["amount","volume"]] < 0).any().any():
        raise ValueError("行情值必须有限，价格须为正")
    frame[FIELDS] = values
    days = pd.DatetimeIndex(sorted(frame.date.unique()))
    if len(days)*frame.symbol.nunique() > MAX_ROWS:
        raise ValueError("对齐交易日后的面板超出限制")
    (root/"calendars").mkdir(parents=True)
    (root/"calendars/day.txt").write_text("\n".join(days.strftime("%Y-%m-%d"))+"\n")
    # Private instrument identifiers avoid OS-reserved names and case collisions.
    symbols = {}
    for i, (symbol, series) in enumerate(frame.groupby("symbol")):
        code = f"QW{i:06d}"
        symbols[code] = symbol
        folder = root/"features"/code.lower()
        folder.mkdir(parents=True)
        aligned = series.set_index("date").reindex(days)
        for col in FIELDS:
            np.r_[0, aligned[col]].astype("<f4").tofile(folder/f"{col}.day.bin")
    return symbols
