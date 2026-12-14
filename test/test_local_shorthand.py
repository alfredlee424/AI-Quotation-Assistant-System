"""工單簡寫改寫（local_quote/shorthand.py）：CMTA 用 docs/ord*.txt 離線主檔走完整對話；DTA／MTA 用小型合成主檔。

工單樣本取自 logs/test_sem.txt（@ 後為目標未稅單價，不是規格）。"""
from decimal import Decimal
import unittest

from local_quote import shorthand
from test_local_chat import DOCS, SEM, session

PAPER_DIVIDER = "局部：隔板40高 4*8*3mm MDF胡桃紙"
FULL_VIBE = """彎角75X75--------------2(圓孔1靠單/格靠單)    @6100
平直75X240----------------1(單鋁13.5X40*1靠單/格靠單)  @9600
平直75X150----------------6(單鋁13.5X40*1置中/格置中)  @7400
平彎75X150---------------2(單鋁13.5X40*1置中/格置中)  @7400
胡817/噴胡
桌下走線/腳2片不挖走線孔
腳粒鎖好/撕膜"""


def synthetic(prodkind, parts):
    """parts: [(path, 部位名稱, [(code, 規格名稱)])]；只含 shorthand 與 path_traits 需要的欄位。"""
    nodes, labels, options = {}, {}, {}
    for path, label, specs in parts:
        parent, _, code = path.rpartition("\\")
        nodes[path] = dict(pathf=parent, optnoc=code)
        labels[code] = label
        options[path] = [dict(code=c, codsc=name, path=path) for c, name in specs]
    return dict(prodkind=prodkind, nodes=nodes, labels=labels, options=options)


DTA = synthetic("DTA", [
    (r"DTA\A001", "桌面尺寸", [("C003", "5尺圓"), ("C004", "5.5尺圓"), ("C005", "6尺圓")]),
    (r"DTA\A001\S052", "美耐板顏色", [("C002", "紅寶石"), ("C003", "胡桃2317")]),
    (r"DTA\B003", "桌腳", []),
    (r"DTA\B003\S071", "折疊腳", [("C004", "2.8*3.1折腳")]),
    (r"DTA\B003\S075", "木腳八角型", [("C003", "5尺用八角桶/圓底"), ("C004", "5尺用八角桶/方底")]),
    (r"DTA\B003\S076", "木腳圓桶型", [("C004", "6尺用圓桶腳")]),
    (r"DTA\C001", "轉盤尺寸", [("C002", "3.5尺圓"), ("C003", "3尺圓"), ("C006", "5尺圓")]),
    (r"DTA\C001\S061", "五金", [("C001", "鋁圈1.3尺"), ("C007", "鐵盤")]),
])
MTA = synthetic("MTA", [
    (r"MTA\A001", "桌面尺寸", [("C003", "090*180"), ("C010", "120*240")]),
    (r"MTA\A001\S010", "桌面外型", [("C003", "船型桌"), ("C004", "長方桌")]),
    (r"MTA\A001\S015", "桌緣噴漆", [("C002", "白橡漆"), ("C004", "胡桃漆")]),
    (r"MTA\A001\S020", "鋁毛刷盒", [("C004", "60*13.5銀鋁單掀"), ("C005", "60*13.5黑鋁單掀")]),
    (r"MTA\A001\S052", "美耐板顏色", [("C001", "2317胡桃美耐板"), ("C002", "松耐特原木"), ("C003", "指定美耐板")]),
    (r"MTA\B003", "桌腳", [("C003", "V腳(大)"), ("C004", "V腳(小)"), ("C006", "中桶(90)")]),
    (r"MTA\B003\S052", "美耐板顏色", [("C001", "2317胡桃美耐板"), ("C002", "客訂美耐板顏色"), ("C003", "松耐特原木")]),
])


class DtaMtaShorthandTests(unittest.TestCase):
    def test_dta_line_becomes_master_configuration_item_with_part_specs(self):
        lines, notes = shorthand.expand(["6尺胡桃圓桶腳+3.5尺轉盤+1.3尺鋁圈@6100"], DTA)
        self.assertEqual(lines, ["主檔配置-----1", "局部：桌面尺寸 6尺圓", "局部：桌面尺寸 胡桃2317",
                                 "局部：6尺用圓桶腳", "局部：轉盤尺寸 3.5尺圓", "局部：鋁圈1.3尺"])
        self.assertIn("已忽略單價標註「@6100」", notes[0])
        self.assertIn("未寫數量，以 1 張計", notes[1])

    def test_dta_name_with_slash_uses_explicit_path_and_missing_leg_size_is_kept(self):
        lines, _ = shorthand.expand(["5尺胡桃八腳桶+方底盤+3尺轉盤+鐵盤"], DTA)
        self.assertIn(r"局部：規格[DTA\B003\S075]=C004", lines)  # 「/」會被解析器當分段
        self.assertIn("局部：鐵盤", lines)
        lines, _ = shorthand.expand(["5.5尺胡桃圓桶腳+3.5尺轉盤+1.3尺鋁圈"], DTA)
        self.assertIn("局部：圓桶腳", lines)  # 主檔沒有 5.5尺用圓桶腳：保留原文，由詢問選擇

    def test_dta_folding_legs_are_marked_as_estimated(self):
        lines, notes = shorthand.expand(["6尺胡桃+摺疊腳+2.8尺折腳"], DTA)
        self.assertEqual(lines[-1], "局部：每桌2個2.8*3.1折腳")
        self.assertTrue(any(n.startswith("⚠️ 推定") for n in notes))

    def test_mta_item_and_spec_lines(self):
        lines, notes = shorthand.expand(["90X180 船型會議桌+V型腳  @12000", "客戶指定美耐板色號，桌面桌腳全貼美耐板",
                                         "桌面2個60公分黑鋁毛刷盒", "V型腳+中桶腳，桌緣白橡木色漆"], MTA)
        self.assertEqual(lines, ["船型桌 090*180-----1", "局部：V腳", "桌面 指定美耐板", "腳 客訂美耐板顏色",
                                 "每桌2個60*13.5黑鋁單掀", "V腳", "中桶腳", "白橡漆"])
        lines, notes = shorthand.expand(["120X240 (120X120X2片)船型會議桌", "桌面，桌腳全貼松耐特9070T"], MTA)
        self.assertEqual(lines, ["船型桌 120*240-----1", "桌面 松耐特原木", "腳 松耐特原木"])
        self.assertTrue(any("拼接「120X120X2片」" in n for n in notes))

    def test_lines_that_are_not_shorthand_are_untouched(self):
        for line in ("船型桌 120*240 2張", "列席 桌緣黑色漆", "上板 3.5夾板", "1", "材質規格同上"):
            self.assertEqual(shorthand.expand([line], MTA), ([line], []), line)


@unittest.skipUnless((DOCS / "ordstr.txt").exists() and SEM.exists(), "主檔匯出或 logs/sem.txt 不存在")
class CmtaShorthandTests(unittest.TestCase):
    def test_sem_input_is_not_rewritten(self):
        chat = session()
        chat.send("CMTA")
        text = SEM.read_text(encoding="utf-8").split("============== Input")[1].split("============= Result")[0]
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        self.assertEqual(shorthand.expand(lines, chat.catalog), (lines, []))

    def test_work_order_paste_is_rewritten_and_only_real_gaps_remain(self):
        chat = session()
        chat.send("CMTA")
        reply = chat.send(FULL_VIBE)
        self.assertEqual(chat.source_text.splitlines(), [
            "1/4圓75*75-----2(1孔6公分圓/孔靠單/格靠單)", "局部：隔板40高 隔板靠單", PAPER_DIVIDER,
            "平直75X240-----1(1個單掀鋁13.5X40/格靠單)", "局部：隔板40高 隔板靠單", PAPER_DIVIDER,
            "平直75X150-----6(1個單掀鋁13.5X40)", "局部：隔板40高 隔板置中", PAPER_DIVIDER,
            "平彎75X150-----2(1個單掀鋁13.5X40)", "局部：隔板40高 隔板置中", PAPER_DIVIDER,
            "共用：817胡/噴胡", "共用：桌下走線/腳2片不挖走線孔", "共用：環式腳", "共用：腳 4*8*3mm MDF胡桃紙"])
        self.assertIn("依 ERP 每桌 1 組腳", reply)
        self.assertIn("格＝隔板40高為依金額推定", reply)
        self.assertIn("「撕膜」→ 工序備註", reply)
        self.assertIn("1. 40*13.5銀鋁單掀\n2. 40*13.5黑鋁單掀", reply)  # 銀／黑不猜，照舊詢問
        for item in chat.quote()["items"]:
            self.assertFalse([g for g in item["gaps"] if "客製化新件" in g or "衝突" in g], item["name"])
            self.assertIn("缺規格：桌面／美耐板顏色", item["gaps"])  # 工單沒寫的材料仍列為缺漏
        self.assertTrue(all(any("桌下走線" in g for g in i["gaps"]) for i in chat.quote()["items"]))

    def test_one_leg_set_per_table_and_walnut_paper_on_legs_and_divider(self):
        """依 ERP（docs/ordopt1.txt）：每桌 1 組腳，「腳N片」不乘片數；胡桃系的腳與隔板用 MDF胡桃紙。"""
        def answer(text, choose_leg="60寬環式腳"):
            chat = session()
            chat.send("CMTA")
            reply = chat.send(text)
            for _ in range(12):
                if "請選擇" not in reply:
                    break
                question = [line for line in reply.splitlines() if "請選擇" in line][-1]
                reply = chat.send(choose_leg if "環式腳" in reply.split(question)[1] else "1")
            return chat.children[0], chat.quote()["items"][0]

        head = "彎角75X75--------------1(圓孔1靠單/格靠單)\n胡817/噴胡\n"
        child, two = answer(head + "桌下走線/腳2片不挖走線孔")
        _, one = answer(head + "桌下走線/腳1片不挖走線孔")
        self.assertEqual(two["unit_price"], one["unit_price"])  # 片數不乘腳
        chosen = {s["path"]: s["codsc"] for s in child["selections"].values()}
        self.assertEqual(chosen[r"CMTA\B001\S005\S008"], "4*8*3mm MDF胡桃紙")
        self.assertEqual(chosen[r"CMTA\A001\S050\S005\S008"], "4*8*3mm MDF胡桃紙")
        self.assertEqual(chosen[r"CMTA\B001\W001\W020"], "色紙貼合")  # 色紙 → 自動帶色紙貼合，不再詢問
        self.assertNotIn(r"CMTA\B001\S005\S001", chosen)  # 腳不用 817 美耐皿
        legs = [i for i in child["items"] if i["path"].startswith("CMTA\\B001") and i.get("raw_cost")]
        self.assertEqual({i["qty"] for i in legs}, {"1"})
        plain = answer(head + "桌下走線/腳2片")[1]  # 未寫不挖走線孔：同樣加腳，不留未知片段
        self.assertFalse([g for g in plain["gaps"] if "客製化新件" in g])

    def test_side_position_is_a_note_not_a_gap(self):
        """「靠單」只缺靠哪一邊、不影響金額：列備註，品項可完整（logs chat_quote_20261211_111319）。"""
        chat = session()
        chat.send("CMTA")
        reply = chat.send("彎角75X75--------------1(圓孔1靠單/格靠單)\n胡817/噴胡\n桌下走線/腳2片不挖走線孔")
        self.assertIn("📝 備註：「孔靠單」位置待圖面／訂單核對（不影響金額）", reply)
        for _ in range(12):
            if "請選擇" not in reply:
                break
            reply = chat.send("60寬環式腳" if "1. 45寬環式腳" in reply else "1")
        item = chat.quote()["items"][0]
        self.assertTrue(item["ready"], item["gaps"])
        self.assertEqual(item["gaps"], [])
        self.assertEqual(item["notes"], ["「孔靠單」位置待圖面／訂單核對（不影響金額）",
                                         "「格靠單」位置待圖面／訂單核對（不影響金額）"])
        self.assertIn("✅ 全部 1 項已完整", reply)

    def test_leg_size_is_not_added_twice_or_when_legs_are_forbidden(self):
        chat = session()
        chat.send("CMTA")
        lines, notes = shorthand.expand(["彎角75X75-----1", "共用：", "817胡/腳2片不挖走線孔/無木腳"], chat.catalog)
        self.assertFalse([line for line in lines if "環式腳" in line])
        lines, _ = shorthand.expand(["彎角75X75-----1(55寬環式腳)", "腳2片不挖走線孔"], chat.catalog)
        self.assertFalse([line for line in lines if line == "環式腳"])

    def test_single_order_line_applies_to_the_current_item_only(self):
        chat = session()
        chat.send("CMTA")
        chat.send("平直60*150-----1\n平直60*180-----1")
        reply = chat.send("胡817")
        self.assertIn("「胡817」→「817胡」", reply)
        self.assertEqual(chat.source_text.splitlines()[-1], "第2項：817胡")


if __name__ == "__main__":
    unittest.main()
