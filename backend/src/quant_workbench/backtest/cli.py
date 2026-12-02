import argparse
import json
import sys

from quant_workbench.config import Settings
from quant_workbench.infrastructure.database import build_engine
from quant_workbench.infrastructure.datasets import DatasetRepository, SnapshotCorruptError
from quant_workbench.strategies.builtin import EqualWeight, Momentum
from sqlalchemy.exc import SQLAlchemyError
from .engine import run
from .models import BacktestConfig


def main() -> int:
    parser = argparse.ArgumentParser(description='仅对本地模拟快照运行内置日频策略，不执行用户代码。')
    parser.add_argument('--snapshot', required=True)
    parser.add_argument('--strategy', choices=['equal_weight', 'momentum'], default='equal_weight')
    parser.add_argument('--cash-cents', type=int, default=10000000)
    parser.add_argument('--frequency', choices=['daily', 'weekly'], default='daily')
    parser.add_argument('--lookback', type=int, default=5)
    parser.add_argument('--top', type=int, default=2)
    args = parser.parse_args()
    engine = build_engine(Settings().database_url)
    try:
        dataset, _ = DatasetRepository(engine).get(args.snapshot)
        strategy = EqualWeight() if args.strategy == 'equal_weight' else Momentum(args.lookback, args.top)
        config = BacktestConfig(initial_cash_cents=args.cash_cents, frequency=args.frequency)
        result = run(dataset, strategy, config)
        reasons = {}
        for order in result.orders:
            if order.reason:
                reasons[order.reason] = reasons.get(order.reason, 0) + 1
        print(json.dumps({
            'is_synthetic': True, 'snapshot': args.snapshot,
            'engine_version': result.engine_version, 'strategy': result.strategy,
            'strategy_version': result.strategy_version,
            'strategy_parameters': {'lookback': args.lookback, 'top': args.top} if args.strategy == 'momentum' else {},
            'config': config.model_dump(mode='json'),
            'sessions': len(result.curve), 'orders': len(result.orders),
            'filled': sum(order.status == 'filled' for order in result.orders),
            'rejections': reasons, 'final_equity_cents': result.curve[-1].equity_cents,
            'fees_cents': sum(order.fees.total for order in result.orders),
            'limitations': ['模拟日历与价格限制', '无部分成交/盘口流动性/公司行动/ST',
                            '结果仅在内存中，尚未持久化任务或运行清单', '不是投资建议或真实市场回测'],
        }, ensure_ascii=False, indent=2))
        return 0
    except (ValueError, KeyError, SQLAlchemyError, SnapshotCorruptError) as error:
        print(f'模拟回测失败（{type(error).__name__}）：检查快照完整性、参数及数据库迁移。', file=sys.stderr)
        return 1
    finally:
        engine.dispose()


if __name__ == '__main__':
    raise SystemExit(main())
