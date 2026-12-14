"""ERP 純成本回歸：docs/ordopt1.txt（ERP orda60 實際報價明細）逐筆重放到本系統，逐列比對成本。

每張 ERP 報價的已選規格以明示路徑「規格[path]=code」送進引擎（不經語意解析），配件每桌數量以
ERP 的數量欄補填；比對每一筆有金額的明細列（規格代碼、stdqty、stdpar、單價）與整張成本。
0 元結構列（尺寸、外型、容器層）不影響金額，不比對用量。
主檔沒有 ordqty 規則的部件比照 ERP 以 1/1 計（dynamic_v1.ERP_DEFAULT_SOURCE）。

只納入現行主檔結構下的報價（CMTA、DTA、MTA，2026/11 起）；CMT1、DT1、MT 的 ERP 報價早於主檔改版
（如 S050、S011 代碼已不存在），無法重放，不列入。

已知差異逐筆列在 KNOWN；主檔或引擎修正後差異消失時，本測試會失敗，提醒同步更新 KNOWN。"""
from collections import OrderedDict
from decimal import Decimal
import unittest

from local_quote import dynamic
from local_quote.catalog import build_catalog
from test_local_chat import DOCS, load_tables

ORDOPT = DOCS / "ordopt1.txt"
PRODKINDS = ("CMTA", "DTA", "MTA")
LEG_PACKING = r"CMTA\B001\W001\W050"
AUDIT = dict(actor="regression", reason="ERP 回歸測試補填每桌數量", time="2026-12-11T00:00:00+00:00")

# 已知差異：(報價, path) → 說明。
KNOWN = {
    # ERP 木腳包裝費未選（空白、0 元）；本系統對唯一必選候選自動帶入 50 元（同 test_local_chat 已知差異 1）。
    **{(ref, LEG_PACKING): "ERP 未選腳包裝，本系統自動帶入 50"
       for ref in ("QU26A30001-01001", "QU26A30001-01002", "QU26A30001-01003", "QU26B17001-01001",
                   "QU26B17001-01002", "QU26B17001-01003", "QU26B29001-01001", "QU26B29001-01002",
                   "QU26C08001-01001")},
    # 主檔 ordqty 缺「隔板68高」在 1/4圓90*90（C009）的用量；ERP 以 1/1 計。
    ("QU26B17001-01002", r"CMTA\A001\S049\S005\S000\S051"): "主檔缺 S049 C009 用量",
    ("QU26B17001-01002", r"CMTA\A001\S049\S005\S000\S052"): "主檔缺 S049 C009 用量",
    # 主檔 ordqty 已建用量，ERP 報價仍以 1/1 計（ERP 單早於主檔用量建檔，或 ERP 未套規則）；以主檔為準。
    ("QU26B12002-01001", r"DTA\A001\S052"): "主檔 1.5/1，ERP 1/1",
    ("QU26B12002-01001", r"DTA\C001\S052"): "主檔 1/2，ERP 1/1",
    ("QU26C08002-01001", r"DTA\A001\S052"): "主檔 1.1/1，ERP 1/1",
    ("QU26C08002-01001", r"DTA\C001\S052"): "主檔 1/2，ERP 1/1",
    ("QU26B12001-01001", r"MTA\B003\S008"): "主檔 1.5/1，ERP 1/1",
}


def erp_quotes(prodkind):
    quotes = OrderedDict()
    for line in ORDOPT.read_text(encoding="utf-8").splitlines():
        f = line.split("\t")
        if len(f) < 9 or not f[2].startswith(prodkind + "\\"):
            continue
        quotes.setdefault(f[1], []).append(dict(path=f[2], qty=f[3], code=f[4], codsc=f[5], stdqty=Decimal(f[6]),
                                                stdpar=Decimal(f[7]), compri=Decimal(f[8])))
    return quotes


def erp_cost(row):
    """ERP 列成本；配件列的數量欄為每桌數量（品項層數量欄是成品數，不乘）。"""
    count = Decimal(row["qty"]) if row["path"].count("\\") > 1 else 1
    return count * row["stdqty"] / row["stdpar"] * row["compri"]


def replay(catalog, ref, rows):
    selected = [r for r in rows if r["code"]]
    source = dict(text="主檔配置-----1\n" + "\n".join(f"局部：規格[{r['path']}]={r['code']}" for r in selected),
                  document_id=ref)
    analysis = dynamic.analyze(source, catalog)
    child = analysis["children"][0]
    counts = {r["path"]: r["qty"] for r in selected}
    overrides = {i["id"][5:]: dict(AUDIT, values={"line_qty": counts.get(i["id"][5:], "1")})
                 for i in child["issues"] if i["kind"] == "quantity" and i["id"].startswith("cost:")}
    if overrides:
        child = dynamic.analyze(source, catalog, overrides={child["id"]: overrides})["children"][0]
    return child


def differences(ref, rows, child):
    """有金額的列中，規格、用量或單價與 ERP 不同者：{path: (ERP, 本系統)}。"""
    got = {i["path"]: i for i in child["items"]}
    found = {}
    for row in rows:
        mine = got.get(row["path"])
        if not row["code"] or row["compri"] == 0:
            continue
        theirs = (row["code"], row["stdqty"], row["stdpar"], row["compri"])
        ours = None if mine is None else (mine["code"], *(Decimal(mine[k]) if mine[k] is not None else None
                                                          for k in ("stdqty", "stdpar", "compri")))
        if ours != theirs:
            found[row["path"]] = (theirs, ours)
    priced = {r["path"] for r in rows if r["code"] and r["compri"]}
    for path, mine in got.items():
        if mine.get("raw_cost") and Decimal(mine["raw_cost"]) and path not in priced:
            found[path] = (None, (mine["code"], mine["codsc"], mine["raw_cost"]))
    return found


def known_amount(ref, rows, child):
    """KNOWN 列造成的成本差（本系統 − ERP）。"""
    erp = {r["path"]: erp_cost(r) for r in rows}
    ours = {i["path"]: Decimal(i["raw_cost"]) for i in child["items"] if i.get("raw_cost")}
    return sum((ours.get(p, 0) - erp.get(p, 0) for r, p in KNOWN if r == ref), Decimal(0))


@unittest.skipUnless(ORDOPT.exists() and (DOCS / "ordstr.txt").exists(), "ERP 報價明細或主檔匯出不存在")
class ErpRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tables = load_tables()
        cls.cases = []
        for kind in PRODKINDS:
            catalog = build_catalog("103", dict(prodkind=kind, codsc=kind, quo_rate="1"), tables,
                                    allow_code_variants=True)
            cls.cases += [(kind, ref, rows, replay(catalog, ref, rows)) for ref, rows in erp_quotes(kind).items()]

    def test_every_category_has_erp_quotes(self):
        counts = {k: sum(1 for c in self.cases if c[0] == k) for k in PRODKINDS}
        self.assertGreaterEqual(counts["CMTA"], 9, counts)
        self.assertGreaterEqual(counts["DTA"], 2, counts)
        self.assertGreaterEqual(counts["MTA"], 1, counts)

    def test_every_priced_row_matches_erp_except_known(self):
        seen = set()
        for kind, ref, rows, child in self.cases:
            with self.subTest(ref=ref):
                found = differences(ref, rows, child)
                unexpected = {p: d for p, d in found.items() if (ref, p) not in KNOWN}
                self.assertEqual(unexpected, {}, f"{ref} 與 ERP 不一致")
                seen.update((ref, p) for p in found)
        stale = set(KNOWN) - seen
        self.assertEqual(stale, set(), "已知差異已消失（主檔或引擎已修正），請同步更新 KNOWN")

    def test_total_cost_differs_only_by_known_amounts(self):
        for kind, ref, rows, child in self.cases:
            with self.subTest(ref=ref):
                ours = sum((Decimal(i["raw_cost"]) for i in child["items"] if i.get("raw_cost")), Decimal(0))
                erp = sum((erp_cost(r) for r in rows), Decimal(0))
                self.assertEqual((ours - erp).quantize(Decimal("0.01")),
                                 known_amount(ref, rows, child).quantize(Decimal("0.01")), ref)

    def test_default_usage_rows_are_marked(self):
        """DTA／MTA 主檔多數部件無 ordqty：以 1/1 計的列須標示，並彙整為備註。"""
        for kind, ref, rows, child in self.cases:
            marked = [i for i in child["items"] if i.get("default_usage")]
            notes = [i for i in child["issues"] if i["id"] == "default_usage"]
            with self.subTest(ref=ref):
                self.assertEqual(bool(marked), bool(notes))
                if kind != "CMTA":
                    self.assertTrue(marked, ref)

    def test_one_leg_set_per_table_in_every_erp_quote(self):
        """ERP 每張桌子固定 1 組 B001（shorthand「腳N片」不乘片數的依據）。"""
        for kind, ref, rows, child in self.cases:
            if kind != "CMTA":
                continue
            legs = [r for r in rows if r["path"] == r"CMTA\B001"]
            tables = next(r["qty"] for r in rows if r["path"] == r"CMTA\A001")
            self.assertEqual([r["qty"] for r in legs], [tables], ref)


if __name__ == "__main__":
    unittest.main()
