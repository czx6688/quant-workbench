"""Explicit local generation: python -m quant_workbench.data.cli."""
import argparse
import json
import sys

from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from quant_workbench.config import REQUIRED_SCHEMA, Settings
from quant_workbench.infrastructure.database import build_engine
from quant_workbench.infrastructure.datasets import DatasetRepository, SnapshotCorruptError
from .contracts import SyntheticSpec
from .synthetic import generate


def main() -> int:
    parser = argparse.ArgumentParser(description="生成明确标记的模拟行情快照；不下载市场数据。")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--start", default="2024-01-02")
    parser.add_argument("--sessions", type=int, default=60)
    parser.add_argument("--instruments", type=int, default=5)
    args = parser.parse_args()
    engine = build_engine(Settings().database_url)
    try:
        spec = SyntheticSpec(**vars(args))
        with engine.connect() as conn:
            if conn.execute(text("SELECT version_num FROM alembic_version")).scalars().all() != [REQUIRED_SCHEMA]:
                print("数据库版本不匹配，请先运行 alembic upgrade head。", file=sys.stderr)
                return 1
        repository = DatasetRepository(engine)
        identity = repository.save(generate(spec))
        print(json.dumps(repository.describe(identity), ensure_ascii=False, indent=2))
        return 0
    except ValidationError as error:
        print(str(error), file=sys.stderr)
        return 2
    except (SQLAlchemyError, SnapshotCorruptError):
        print("数据保存失败：检查数据库迁移及快照完整性；没有覆盖已有版本。", file=sys.stderr)
        return 1
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
