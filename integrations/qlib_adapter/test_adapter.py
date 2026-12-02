"""Run with the independent Qlib interpreter using unittest."""
import hashlib
import unittest
from types import SimpleNamespace
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd

from data import synthetic, read_input, write_provider
from evaluate import evaluate
from worker import compute, Expression, D
from quant_workbench.mining.native import raw_value


class AdapterTest(unittest.TestCase):
    def test_daily_correlations(self):
        index = pd.MultiIndex.from_product([["a","b","c"],pd.date_range("2020-01-01",periods=3)],names=["instrument","datetime"])
        scores = pd.Series(np.repeat([1.,2.,3.],3),index)
        r = evaluate(scores,scores,{"opposite":-scores})
        self.assertAlmostEqual(r["ic"],1)
        self.assertAlmostEqual(r["rank_ic"],1)
        self.assertEqual(r["samples"],9)
        self.assertEqual(r["long_short"],2)
        self.assertEqual(r["turnover"],0)
        self.assertIsNone(r["icir"])
        self.assertAlmostEqual(r["correlations"]["opposite"],-1)

    def test_file_formats_native_provider_and_operators(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp)
            frame=synthetic().round({'close':2,'amount':2})
            csv=path/"input.csv"
            parquet=path/"input.parquet"
            frame.to_csv(csv,index=False)
            frame.to_parquet(parquet,index=False)
            self.assertEqual(len(read_input(csv)),len(read_input(parquet)))
            with self.assertRaises(ValueError):
                read_input(path/"model.pkl")
            expressions = {op:{"op":op,"window":4} for op in ("return","mean","volatility","momentum","reversal","volume_change","amount_change","rolling_sum","rolling_min","rolling_max","alpha158_ma")}
            expressions.update(rank={"op":"mean","window":2,"transform":"rank"},std={"op":"mean","window":2,"transform":"zscore"})
            # Use a small panel for the pairwise test.
            frame = frame.groupby("symbol").head(12)
            frame.to_parquet(parquet,index=False)
            spec=dict(expressions=expressions,horizon=1,dataset="fixture",source="SYNTHETIC DATA",include_values=True,
                      file=str(parquet),sha256=hashlib.sha256(parquet.read_bytes()).hexdigest())
            reports=compute(spec,path)
            for row in reports.values():
                self.assertGreater(row["metrics"]["samples"],0)
                self.assertTrue(np.isfinite(row["metrics"]["ic"]))
            for key,definition in expressions.items():
                expr=Expression(**definition)
                expected={}
                for symbol,series in frame.groupby("symbol"):
                    bars=[SimpleNamespace(close_cents=round(row.close*100),volume_shares=row.volume,
                                          amount_cents=round(row.amount*100)) for row in series.itertuples()]
                    expected[symbol]=raw_value(expr,bars[-(expr.warmup()+1):])
                values=pd.Series(expected)
                if expr.transform=="rank":
                    values=values.rank(pct=True)
                elif expr.transform=="zscore":
                    values=(values-values.mean())/values.std()
                last=str(frame.date.max())
                actual={r["symbol"]:r["value"] for r in reports[key]["values"] if r["date"]==last}
                self.assertEqual(set(actual),set(expected))
                np.testing.assert_allclose([actual[s] for s in values.index],values.values,rtol=1e-5,atol=1e-6)
            self.assertAlmostEqual(reports["rank"]["metrics"]["correlations"]["std"],reports["std"]["metrics"]["correlations"]["rank"])
            root=path/"native"
            names=write_provider(frame,root)
            single=compute(dict(spec,provider_uri=str(root),symbols=[next(iter(names))],expressions={"m":{"op":"mean","window":2}}),path)
            self.assertIsNone(single["m"]["metrics"]["ic"])
            self.assertAlmostEqual(single["m"]["values"][1]["value"],float(frame.close.iloc[:2].mean()),places=4)
            mean=D.features([next(iter(names))],["Mean($close,2)"]).iloc[1,0]
            self.assertAlmostEqual(mean,float(frame.close.iloc[:2].mean()),places=4)

    def test_unsafe_expressions(self):
        for args in ({"op":"Ref($close,-1)","window":1},{"op":"__import__","window":1},{"op":"mean","window":-1},{"op":"mean","window":True}):
            with self.assertRaises(ValueError):
                Expression(**args)


if __name__=="__main__":
    unittest.main()
