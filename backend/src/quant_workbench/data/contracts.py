from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Contract(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class SyntheticSpec(Contract):
    seed: int = Field(default=42, ge=0, le=2**32 - 1)
    start: date = Field(default=date(2024, 1, 2), ge=date(1990, 1, 1), le=date(2099, 12, 31))
    sessions: int = Field(default=60, ge=2, le=504)
    instruments: int = Field(default=5, ge=1, le=20)


class Instrument(Contract):
    symbol: str = Field(pattern=r"^SYN\d{4}$")
    name: str
    exchange: Literal["SYNTHETIC"] = "SYNTHETIC"
    currency: Literal["CNY"] = "CNY"
    is_synthetic: Literal[True] = True


class DailyBar(Contract):
    symbol: str
    trade_date: date
    available_at: datetime
    open_cents: int = Field(gt=0)
    high_cents: int = Field(gt=0)
    low_cents: int = Field(gt=0)
    close_cents: int = Field(gt=0)
    volume_shares: int = Field(ge=0)
    suspended: bool = False

    @model_validator(mode="after")
    def validate_bar(self):
        if self.available_at.utcoffset() is None:
            raise ValueError("available_at must include a timezone")
        if not self.low_cents <= min(self.open_cents, self.close_cents) <= max(self.open_cents, self.close_cents) <= self.high_cents:
            raise ValueError("OHLC price ordering is invalid")
        if self.suspended and self.volume_shares != 0:
            raise ValueError("Suspended bars must have zero volume")
        return self


class Dataset(Contract):
    schema_version: Literal["synthetic-daily-v1"] = "synthetic-daily-v1"
    generator_version: Literal["sha256-integer-v1"] = "sha256-integer-v1"
    is_synthetic: Literal[True] = True
    price_basis: Literal["raw-no-corporate-actions"] = "raw-no-corporate-actions"
    calendar_kind: Literal["weekdays-only-not-exchange-calendar"] = "weekdays-only-not-exchange-calendar"
    spec: SyntheticSpec
    instruments: tuple[Instrument, ...]
    calendar: tuple[date, ...]
    bars: tuple[DailyBar, ...]

    @model_validator(mode="after")
    def validate_dataset(self):
        from datetime import timedelta
        symbols = {item.symbol for item in self.instruments}
        if len(symbols) != self.spec.instruments or len(symbols) != len(self.instruments):
            raise ValueError("Instrument count or uniqueness mismatch")
        if len(self.calendar) != self.spec.sessions or tuple(sorted(set(self.calendar))) != self.calendar:
            raise ValueError("Calendar must be unique, sorted and complete")
        if any(day.weekday() >= 5 or day < self.spec.start for day in self.calendar):
            raise ValueError("Invalid synthetic trading day")
        expected_calendar = []
        day = self.spec.start
        while len(expected_calendar) < self.spec.sessions:
            if day.weekday() < 5:
                expected_calendar.append(day)
            day += timedelta(days=1)
        if self.is_synthetic and tuple(expected_calendar) != self.calendar:
            raise ValueError("Synthetic calendar must contain consecutive weekdays")
        calendar_set = set(self.calendar)
        actual = {(bar.symbol, bar.trade_date) for bar in self.bars}
        if (self.schema_version != 'local-csv-v2' and len(actual) != len(symbols)*len(self.calendar)) or len(actual) != len(self.bars) or any(s not in symbols or d not in calendar_set for s,d in actual):
            raise ValueError("Bars must form a complete unique instrument/calendar grid")
        if tuple(sorted(self.bars, key=lambda bar: (bar.trade_date, bar.symbol))) != self.bars:
            raise ValueError("Bars must be sorted by date then symbol")
        for bar in self.bars:
            if (bar.available_at.utcoffset() != timedelta(hours=8)
                    or bar.available_at.date() != bar.trade_date
                    or (bar.available_at.hour, bar.available_at.minute, bar.available_at.second, bar.available_at.microsecond) != (16, 0, 0, 0)):
                raise ValueError("Synthetic daily bars become available at 16:00 +08:00")
        return self


def quality_report(dataset: Dataset) -> dict:
    # Constructing Dataset already validates the full grid and all rows.
    return {
        "status": "passed", "rows": len(dataset.bars),
        "instruments": len(dataset.instruments), "sessions": len(dataset.calendar),
        "suspended_rows": sum(bar.suspended for bar in dataset.bars),
        "checks": ["unique_keys", "complete_grid", "ordered_calendar", "ohlc", "volume", "availability"],
        "limitations": (["仅模拟数据", "日历只排除周末，不代表交易所节假日", "无公司行动、财务数据或真实市场规则"] if dataset.is_synthetic else ["用户本地导入，未核验来源真实性", "仅支持未复权价格，不处理公司行动", "导入股票集合不代表历史全市场，存在幸存者偏差"]),
    }


class LocalSpec(Contract):
    start: date
    sessions: int = Field(ge=1, le=10000)
    instruments: int = Field(ge=1, le=6000)


class LocalInstrument(Contract):
    symbol: str = Field(pattern=r'^(SH|SZ|BJ)\.[0-9]{6}$')
    name: str
    exchange: Literal['SH', 'SZ', 'BJ']
    currency: Literal['CNY'] = 'CNY'
    is_synthetic: Literal[False] = False


class LocalBar(DailyBar):
    limit_up_cents: int | None = Field(default=None, ge=0)
    limit_down_cents: int | None = Field(default=None, ge=0)


class LocalDataset(Dataset):
    schema_version: Literal['local-csv-v1'] = 'local-csv-v1'
    generator_version: Literal['csv-import-v1'] = 'csv-import-v1'
    is_synthetic: Literal[False] = False
    calendar_kind: Literal['user-provided'] = 'user-provided'
    spec: LocalSpec
    instruments: tuple[LocalInstrument, ...]
    bars: tuple[LocalBar, ...]


class ResearchBar(LocalBar):
    pre_close_cents: int | None = Field(default=None, gt=0)
    is_st: bool | None = None
    listing_session: int | None = Field(default=None, ge=1)
    no_limit: bool = False
    amount_cents: int | None = Field(default=None, ge=0, exclude_if=lambda value: value is None)
    turnover_rate: Decimal | None = Field(default=None, ge=0, max_digits=16, decimal_places=8,
                                          exclude_if=lambda value: value is None)


class ResearchDataset(LocalDataset):
    schema_version: Literal['local-csv-v2'] = 'local-csv-v2'
    generator_version: Literal['csv-import-v2'] = 'csv-import-v2'
    bars: tuple[ResearchBar, ...]
    source: str | None = Field(default=None, min_length=1, max_length=100, exclude_if=lambda value: value is None)


def parse_dataset(value):
    import json
    if isinstance(value, str):
        value = json.loads(value)
    model = ResearchDataset if value.get('schema_version') == 'local-csv-v2' else LocalDataset if value.get('schema_version') == 'local-csv-v1' else Dataset
    return model.model_validate(value)
