"""工單簡寫 → 正式條件。對話式報價（chat.py）送進解析器前的前處理；不讀資料庫、不計價。

expand(lines, catalog) -> (lines, notes)
  每一行若含已知的工單簡寫，改寫成解析器（semantic_normalization）認得的正式寫法；
  notes 逐筆說明改寫了什麼，讓使用者看得到。

原則
====
* 只改寫成「主檔裡確實存在」的名稱；主檔沒有對應時保留原文，交給報價單紅字提示。
* 多個候選（例如單鋁的銀／黑）不替使用者選：改寫成解析器的型別化寫法，由既有的人工選擇詢問。
* 位置類（孔靠單、格靠單）照舊交給解析器標示「待訂單核對」，不推定坐標。
* 依金額推定、非原文明寫的對照（格＝隔板40高、摺疊腳每桌 2 支、桌腳用同尺寸木腳）都在 notes 標示「推定」。

對照來源：logs/test_sem.txt 的工單與目標單價，以主檔成本 ×1.1 反推（2026-12-10）。

CMTA 環式會議桌（工單：「彎角75X75-----2(圓孔1靠單/格靠單)」＋全單共用行）
  彎角A×B            → 1/4圓A*B（主檔有此尺寸時）
  圓孔N／圓孔*N      → N孔6公分圓（直徑取主檔唯一的桌面圓孔直徑）
  單鋁A×B*N          → 面N孔A×B單掀鋁（銀／黑由詢問選擇）
  …靠單／…置中      → 孔靠單／孔置中（接在圓孔、單鋁之後）
  格靠單／格置中     → 原樣保留，另加「隔板40高 隔板靠單／隔板置中」（推定）
  胡817              → 817胡；撕膜 → 撕保護膜；無走線槽 → 不加桌下走線槽（移除）
  腳N片(不挖走線孔)  → 另加「環式腳」，每桌 1 組（ERP 慣例；寬度由詢問選擇；「不挖走線孔」照舊交給解析器）
  共用色號（817胡）  → 腳、隔板加同色系 MDF 色紙「4*8*3mm MDF胡桃紙」（ERP 慣例；解析器只套桌面）
  @單價              → 移除（目標價不是規格）
  整份貼上時，最後一個品項之後只含上述全單說明的行加「共用：」（原本只會套到最後一項）。

DTA 餐桌（工單：「6尺胡桃圓桶腳+3.5尺轉盤+1.3尺鋁圈」，沒有數量）
  N尺…+…           → 品項「N尺圓-----1」（未寫數量以 1 張計，notes 標示）
  胡桃／紅寶石／白碎石 → 桌面尺寸 胡桃2317／紅寶石／白碎石
  圓桶腳／八腳桶(+方底盤)／簡單腳 → N尺用圓桶腳／N尺用八角桶(/方底)／N尺用簡單腳
  M尺轉盤 → 轉盤尺寸 M尺圓；X尺鋁圈 → 鋁圈X尺；鐵盤 → 鐵盤
  摺疊腳+X尺折腳 → 每桌2個 X*…折腳（每桌 2 支為推定）

MTA 會議桌（工單：「90X180 船型會議桌+V型腳」＋規格說明行）
  A×B …船型… → 品項「船型桌 A*B-----1」（主檔尺寸可補零比對：90*180 → 090*180）
  客戶指定美耐板（桌面桌腳全貼）→ 桌面 指定美耐板、腳 客訂美耐板顏色
  全貼松耐特… → 桌面／腳 松耐特原木
  桌面N個L公分黑鋁毛刷盒 → 每桌N個 L*13.5黑鋁單掀
  桌緣白橡木色漆 → 白橡漆
  拼接（120X120X2片、215+215二合）、V腳大小、雙腳型、「同上」不改寫，保留原文。
"""
from __future__ import annotations

from decimal import Decimal
import os
import re

from . import semantic_normalization as normalization
from .dynamic_v1 import _ITEM, _norm

_NUM = r"\d+(?:\.\d+)?"
_DIM = re.compile(rf"({_NUM})\s*[xX×*]\s*({_NUM})")
_PRICE = re.compile(r"\s*@\s*[\d,]+(?:\.\d+)?\s*$")
_SLASH = re.compile(r"\s*[/／]\s*")
_PLUS = re.compile(r"\s*[+＋]\s*")
_POSITION = {"靠單": "孔靠單", "置中": "孔置中"}
# 「格」依金額推定為隔板40高（logs/test_sem.txt 兩張 CMTA 單擬合，91～96%）。
DIVIDER_LABEL = "隔板40高"
# 解析器已認得、屬全單說明的簡寫（semantic_normalization.normalize）；用於判斷是否改為「共用：」。
_ORDER_WORDS = re.compile(r"817胡(?:桃)?|噴胡(?:桃)?|噴紅木|噴白橡|紅胡340|面808白橡|腳白橡紙|(?:有)?桌下走線"
                          r"|腳\s*(?:[1-9]\d*|兩)片不挖走[線縣]孔|腳粒鎖好|撕保護膜|單面置物[版板]|面?無孔|無木腳")
_ORDER_ALIASES = {"胡817": "817胡"}
_NOTE_ONLY = "工序備註，主檔沒有對應、不計價，只記在對話紀錄"
_DROP = {"無走線槽": "不加桌下走線槽", "無桌下走線槽": "不加桌下走線槽",
         "腳粒鎖好": _NOTE_ONLY, "撕膜": _NOTE_ONLY, "撕保護膜": _NOTE_ONLY}
_DTA_COLORS = {"胡桃": "胡桃2317"}
# ERP 色紙色系：桌面色號 → MDF 色紙（4*8*3mm MDF胡桃紙／白橡紙／紅木紙）。
_PAPER_HUES = {"817": "胡桃", "808": "白橡", "340": "紅木"}
_LEGS = re.compile(r"腳\s*([1-9]\d*|兩)片")
# 全單桌面色號（解析器只套桌面）；隔板、腳另以「部位 主檔顏色名稱」明示。
_COLOR = re.compile(r"(?<![腳板])(?:面)?(\d{3})胡(?:桃)?|紅胡(\d{3})|面(\d{3})白橡")


class _Master:
    """catalog 的名稱查詢：依部位名稱（labels）與部位區域（桌面／隔板／腳）。"""

    def __init__(self, catalog):
        self.cat = catalog
        self.by_label, self.paths = {}, {}
        for path, options in catalog["options"].items():
            node = catalog["nodes"].get(path)
            label = catalog["labels"].get(node["optnoc"], "") if node else ""
            area = normalization.path_traits(catalog, path)[0] if node else None
            for option in options:
                self.by_label.setdefault(label, []).append((area, option["codsc"]))
                self.paths.setdefault(_norm(option["codsc"]), []).append((path, option["code"]))

    def names(self, label=None, area=None):
        return [name for lab, rows in self.by_label.items() if label is None or lab == label
                for a, name in rows if area is None or a == area]

    def has(self, name, label=None, area=None):
        return _norm(name) in {_norm(n) for n in self.names(label, area)}

    def formal(self, name):
        """解析器會把中文之間的「/」當分段（如「5尺用八角桶/方底」），此時改用明示路徑「規格[path]=code」。"""
        if not re.search(r"[\u4e00-\u9fff][/／][\u4e00-\u9fff]", name):
            return name
        found = self.paths.get(_norm(name), [])
        return f"規格[{found[0][0]}]={found[0][1]}" if len(found) == 1 else name

    def size(self, a, b, prefix=""):
        """主檔桌面尺寸中與 a×b 數值相同者（可補零：90*180 → 090*180）；prefix 為外型前綴（1/4圓）。"""
        want = (Decimal(a), Decimal(b))
        for name in self.names("桌面尺寸"):
            body = name[len(prefix):] if prefix and name.startswith(prefix) else None if prefix else name
            found = body is not None and _DIM.fullmatch(body.strip())
            if found and (Decimal(found[1]), Decimal(found[2])) == want:
                return name
        return None

    def paper(self, code, area, label=None):
        """色號對應的 MDF 色紙（817 → 4*8*3mm MDF胡桃紙）；label 限定部位（隔板40高）。主檔唯一時才回傳。"""
        hue = _PAPER_HUES.get(code)
        if hue is None:
            return None
        found = set()
        for path, options in self.cat["options"].items():
            if path not in self.cat["nodes"]:
                continue
            part, node_label, ancestors = normalization.path_traits(self.cat, path)
            if part == area and "貼紙" in node_label and (label is None or label in ancestors.split("/")):
                found.update(o["codsc"] for o in options if o["codsc"].endswith(hue + "紙"))
        return found.pop() if len(found) == 1 else None

    def leg_size(self):
        """木腳尺寸各規格的共同名稱（45寬環式腳／55寬環式腳 → 環式腳），交給詢問選擇寬度。"""
        names = sorted({name for lab, rows in self.by_label.items() if "腳" in lab and "尺寸" in lab
                        for a, name in rows if a == "legs"})
        if len(names) == 1:
            return names[0]
        common = os.path.commonprefix([n[::-1] for n in names])[::-1]
        common = re.sub(r"^[寬高長深]", "", common)
        return common if len(common) >= 2 and common.endswith("腳") else None

    def round_hole_diameter(self):
        sizes = {m[1] for name in self.names() if "圓孔" in name
                 for m in [re.search(rf"({_NUM})\s*(?:公分|cm)", name, re.I)] if m}
        return sizes.pop() if len(sizes) == 1 else None


def expand(lines, catalog):
    master, notes, out = _Master(catalog), [], []
    stripped = []
    for line in lines:
        price = _PRICE.search(line)
        if price and line[:price.start()].strip():
            notes.append(f"工單簡寫：已忽略單價標註「{price[0].strip()}」（目標價不是規格）")
            line = line[:price.start()].rstrip()
        stripped.append(line)
    rewritten = [_line(line, master, notes) for line in stripped]
    _apply_order_parts(rewritten, stripped, master, notes)
    items = [n for n, (kind, _) in enumerate(rewritten) if kind == "item"]
    for n, (kind, new) in enumerate(rewritten):
        if kind == "order" and len(items) >= 2 and n > items[-1]:
            new = ["共用：" + text for text in new]
        out.extend(new)
    return out, notes


def _apply_order_parts(rewritten, original, master, notes):
    """全單說明行的「腳N片」與桌面色號，依 ERP 實際報價（docs/ordopt1.txt）延伸到腳與隔板。

    * 腳N片 → <木腳尺寸共同名稱>（環式腳）：ERP 每張桌子固定 1 組 B001，「N片」是一組腳的側板數，
      不乘片數；寬度由詢問選擇。「不挖走線孔」照舊交給解析器。
    * 色號（817胡）→ 腳與隔板用同色系的 MDF 色紙（ERP 胡桃系訂單：腳、隔板皆 4*8*3mm MDF胡桃紙）：
      有腳時加「腳 <胡桃紙>」，有「格」的品項加「隔板40高 <胡桃紙>」。
      已寫腳面材（腳白橡紙）或腳尺寸時不重複加入。"""
    orders = [n for n, (kind, _) in enumerate(rewritten) if kind == "order"]
    text = "\n".join("/".join(rewritten[n][1]) for n in orders)
    codes = {next(g for g in m.groups() if g) for m in _COLOR.finditer(text)}
    code = codes.pop() if len(codes) == 1 else None
    leg_material = re.search(r"腳\s*(?:白橡紙|\d{3})", text)
    written_size = any(re.search(r"寬\S*腳", "\n".join(new)) for _, new in rewritten)
    done = False
    for n in orders:
        found = _LEGS.search(original[n])
        if not found or done:
            continue
        done = True
        size = master.leg_size()
        if written_size or size is None or "無木腳" in text:
            notes.append(f"工單簡寫：「{found[0]}」未加入腳尺寸（{'已寫腳尺寸' if written_size else '主檔沒有木腳尺寸或已寫無木腳'}）")
            continue
        added = [size]
        paper = code and not leg_material and master.paper(code, "legs")
        if paper:
            added.append(f"腳 {paper}")
        rewritten[n][1].extend(added)
        notes.append(f"工單簡寫：「{found[0]}」→「{'、'.join(added)}」（依 ERP 每桌 1 組腳；腳寬由詢問選擇）")
    paper = code and master.paper(code, "divider", DIVIDER_LABEL)
    if not paper:
        return
    line = f"局部：{DIVIDER_LABEL} {paper}"
    hits = [new for kind, new in rewritten
            if kind == "item" and any(x.startswith(f"局部：{DIVIDER_LABEL} 隔板") for x in new)]
    for new in hits:
        new.append(line)
    if hits:
        notes.append(f"工單簡寫：共用色號 {code} → 隔板「{DIVIDER_LABEL} {paper}」（依 ERP 隔板用色紙）")


def _line(line, master, notes):
    """回傳 (種類, [改寫後各行])；種類為 item／order／other。"""
    item = _ITEM.fullmatch(line)
    if item:
        return "item", _cmta_item(line, item, master, notes)
    if "+" in line or "＋" in line:
        dta = _dta_item(line, master, notes)
        if dta:
            return "item", dta
    mta = _mta_item(line, master, notes)
    if mta:
        return "item", mta
    order = _order_line(line, notes)
    if order is not None:
        return "order", order
    mta_spec = _mta_spec(line, master, notes)
    return ("other", mta_spec) if mta_spec else ("other", [line])


# ── CMTA ─────────────────────────────────────────────
def _cmta_item(line, item, master, notes):
    description, qty, suffix = item[1], item[2], item[3].strip()
    corner = re.search(rf"彎角\s*{_DIM.pattern}", description)
    if corner:
        size = master.size(corner[1], corner[2], prefix="1/4圓")
        if size:
            description = description[:corner.start()] + size + description[corner.end():]
            notes.append(f"工單簡寫：「{corner[0]}」→「{size}」")
    inner = re.fullmatch(r"[(（](.*)[)）]", suffix)
    segments = _SLASH.split(inner[1] if inner else suffix) if suffix else []
    new_segments, extra = [], []
    for seg in segments:
        mapped = _cmta_segment(seg, master)
        if mapped is None:
            new_segments.append(seg)
            continue
        parts, local, remark = mapped
        new_segments.extend(parts)
        extra.extend(local)
        notes.append(f"工單簡寫：「{seg}」→「{'/'.join(parts + local)}」" + (f"（{remark}）" if remark else ""))
    if description == item[1] and new_segments == segments:
        return [line]
    body = "/".join(new_segments)
    return [f"{description.strip()}-----{qty}" + (f"({body})" if body else "")] + ["局部：" + e for e in extra]


def _cmta_segment(seg, master):
    """回傳 ([品項行內片段], [局部條件行], 說明) 或 None（不認得）。"""
    hole = re.fullmatch(r"圓孔\s*[*xX×]?\s*([1-9]\d*)\s*(靠單|置中)?", seg)
    if hole:
        diameter = master.round_hole_diameter()
        if diameter is None:
            return None
        return [f"{hole[1]}孔{diameter}公分圓"] + ([_POSITION[hole[2]]] if hole[2] else []), [], None
    alu = re.fullmatch(rf"單鋁\s*({_NUM}\s*[xX×*]\s*{_NUM})\s*[*xX×]\s*([1-9]\d*)\s*(靠單|置中)?", seg)
    if alu:
        # 只寫鋁盒（不加矩形挖孔，主檔沒有該孔）；銀／黑由詢問選擇。鋁盒位置主檔沒有對應，只記錄。
        dims = re.sub(r"\s*[xX×*]\s*", "X", alu[1])
        return [f"{alu[2]}個單掀鋁{dims}"], [], (f"鋁盒{alu[3]}主檔沒有對應，只記在對話紀錄" if alu[3] else None)
    divider = re.fullmatch(r"格(靠單|置中)", seg)
    if divider:
        spec = f"隔板{divider[1]}"
        if master.has(spec, DIVIDER_LABEL):
            # 格靠單保留（解析器標示待訂單核對）；格置中已由「隔板置中」表達，不重複。
            return [seg] if divider[1] == "靠單" else [], [f"{DIVIDER_LABEL} {spec}"], "格＝隔板40高為依金額推定"
    return None


def _order_line(line, notes):
    """整行只含全單說明簡寫時回傳改寫後的行（可能為空），否則 None。"""
    if re.match(r"(?:共用|第[1-9]\d*項|局部|配件)", line):
        return None
    segments = [s for s in _SLASH.split(line.strip()) if s]
    if not segments:
        return None
    kept, changed = [], False
    for seg in segments:
        if seg in _DROP:
            notes.append(f"工單簡寫：「{seg}」→ {_DROP[seg]}（不加入條件）")
            changed = True
        elif seg in _ORDER_ALIASES:
            notes.append(f"工單簡寫：「{seg}」→「{_ORDER_ALIASES[seg]}」")
            kept.append(_ORDER_ALIASES[seg])
            changed = True
        elif _ORDER_WORDS.fullmatch(seg):
            kept.append(seg)
        elif _LEGS.fullmatch(seg):
            changed = True  # 片數由 _apply_order_parts 改寫為腳尺寸行
        else:
            return None
    return (["/".join(kept)] if kept else []) if changed or kept else None


# ── DTA ──────────────────────────────────────────────
def _dta_item(line, master, notes):
    segments = [s for s in _PLUS.split(line.strip()) if s]
    head = re.fullmatch(rf"({_NUM})尺(.*)", segments[0])
    if not head or not master.has(f"{head[1]}尺圓", "桌面尺寸"):
        return None
    feet, rest, specs, guesses = head[1], head[2].strip(), [], []
    for word, name in sorted({**{c: c for c in ("紅寶石", "白碎石")}, **_DTA_COLORS}.items(),
                             key=lambda kv: len(kv[0]), reverse=True):
        if rest.startswith(word) and master.has(name, "美耐板顏色", "tabletop"):
            specs.append(f"桌面尺寸 {name}")
            rest = rest[len(word):].strip()
            break
    tail = [rest] if rest else []
    others = tail + segments[1:]
    used = set()
    for n, seg in enumerate(others):
        if n in used:
            continue
        mapped = _dta_segment(seg, feet, others, n, used, master, guesses)
        specs.extend(mapped if mapped else [seg])
    specs.insert(0, f"桌面尺寸 {feet}尺圓")  # 品項行用「主檔配置」：N尺圓 可能同時是轉盤尺寸
    notes.append(f"工單簡寫：「{line.strip()}」→ 品項「主檔配置-----1」＋「{'、'.join(specs)}」（未寫數量，以 1 張計）")
    notes.extend(f"⚠️ 推定：{g}，請確認" for g in guesses)
    return ["主檔配置-----1"] + [f"局部：{master.formal(s)}" for s in specs]


def _dta_segment(seg, feet, others, n, used, master, guesses):
    rest = others[n + 1:]
    if seg in ("圓桶腳", "圓桶"):
        name = f"{feet}尺用圓桶腳"
        return [name] if master.has(name) else None
    if seg in ("簡單腳",):
        name = f"{feet}尺用簡單腳"
        return [name] if master.has(name) else None
    if seg in ("八腳桶", "八角桶"):
        base = next((i for i, s in enumerate(rest, n + 1) if s in ("方底盤", "方底", "圓底盤", "圓底")), None)
        if base is not None:
            used.add(base)
            name = f"{feet}尺用八角桶/{'方底' if '方' in others[base] else '圓底'}"
        else:
            name = f"{feet}尺用八角桶"
        return [name] if master.has(name) else None
    if seg in ("摺疊腳", "折疊腳"):
        fold = next((i for i, s in enumerate(rest, n + 1) if re.fullmatch(rf"{_NUM}尺折腳", s)), None)
        if fold is None:
            return None
        used.add(fold)
        size = re.match(_NUM, others[fold])[0]
        names = [x for x in master.names("折疊腳") if x.startswith(f"{size}*")]
        if len(names) != 1:
            return None
        guesses.append(f"「{seg}+{others[fold]}」每桌 2 支 {names[0]}")
        return [f"每桌2個{names[0]}"]
    folding = re.fullmatch(rf"({_NUM})尺折腳", seg)
    if folding:
        names = [x for x in master.names("折疊腳") if x.startswith(f"{folding[1]}*")]
        return names[:1] if len(names) == 1 else None
    turntable = re.fullmatch(rf"({_NUM})尺轉盤", seg)
    if turntable:
        name = f"{turntable[1]}尺圓"
        return [f"轉盤尺寸 {name}"] if master.has(name, "轉盤尺寸") else None
    ring = re.fullmatch(rf"({_NUM})尺鋁圈", seg)
    if ring:
        name = f"鋁圈{ring[1]}尺"
        return [name] if master.has(name) else None
    if seg == "鐵盤" and master.has("鐵盤"):
        return ["鐵盤"]
    return None


# ── MTA ──────────────────────────────────────────────
def _mta_item(line, master, notes):
    if _ITEM.search(line) or "-----" in line:
        return None
    text = re.sub(r"^\s*[1-9]\d*\s*[.、]\s*", "", line.strip())
    if re.search(r"\d\s*(?:張|桌|台|組)\s*$", text):
        return None  # 已寫數量的口語品項交給 chat 的 _LOOSE_ITEM
    shapes = [s for s in master.names("桌面外型") if s.endswith("桌") and s[:-1] in text]
    size = _DIM.search(text)
    if len(shapes) != 1 or not size:
        return None
    found = master.size(size[1], size[2])
    label = found or f"{size[1]}*{size[2]}"
    rest = text.replace(size[0], " ", 1)
    joined = re.search(r"[(（]([^)）]*)[)）]", rest)
    if joined:
        rest = rest.replace(joined[0], " ")
        notes.append(f"⚠️ 工單簡寫：拼接「{joined[1]}」主檔沒有對應，未計入，請確認")
    specs = []
    for seg in re.split(r"\s*[+＋，,]\s*", rest):
        seg = re.sub(r"^(?:尺寸|公分)|(?:尺寸|公分)$", "", seg.strip()).strip()
        if not seg or shapes[0][:-1] in seg:
            continue
        specs.append(_mta_leg(seg, master))
    notes.append(f"工單簡寫：「{line.strip()}」→ 品項「{shapes[0]} {label}-----1」（未寫數量，以 1 張計）"
                 + ("" if found else "；主檔沒有此尺寸"))
    return [f"{shapes[0]} {label}-----1"] + [f"局部：{s}" for s in specs]


def _mta_spec(line, master, notes):
    """MTA 規格說明行（整行比對，不吃掉「列席 …」等作用對象）；沒有可改寫片段時回傳 None。"""
    text = line.strip()
    out = []
    custom = re.fullmatch(r"(?:客戶|客)指定美耐板(?:色號)?(?:\s*[，,]\s*(桌面)?\s*[，,]?\s*(桌腳)?全貼美耐板)?", text)
    sonite = re.fullmatch(r"(桌面)?\s*[，,]?\s*(桌腳)?全貼(松耐特\S*)", text)
    if custom or sonite:
        found = custom or sonite
        areas = [a for a, word in (("tabletop", found[1]), ("legs", found[2])) if word] or ["tabletop", "legs"]
        for area, prefix in (("tabletop", "桌面"), ("legs", "腳")):
            if area not in areas:
                continue
            names = ([n for n in master.names("美耐板顏色", area) if "指定" in n or "客訂" in n] if custom
                     else [n for n in master.names("美耐板顏色", area) if n.startswith("松耐特")])
            if len(names) == 1:
                out.append(f"{prefix} {names[0]}")
        if not out:
            return None
    else:
        changed = False
        for seg in [s for s in re.split(r"\s*[，,+＋]\s*", text) if s]:
            if _mta_leg(seg, master) != seg:
                out.append(_mta_leg(seg, master))
                changed = True
                continue
            box = re.fullmatch(r"(?:桌面)?([1-9]\d*)個\s*([1-9]\d*)公分(黑|銀)鋁毛刷盒", seg)
            paint = re.fullmatch(r"桌緣(\S{2})\S*?色?漆", seg)
            names = ([n for n in master.names("鋁毛刷盒") if n.startswith(f"{box[2]}*") and f"{box[3]}鋁" in n] if box
                     else [n for n in master.names("桌緣噴漆") if n.startswith(paint[1])] if paint else [])
            if len(names) == 1:
                out.append(f"每桌{box[1]}個{names[0]}" if box else names[0])
                changed = True
            else:
                out.append(seg)
        if not changed:
            return None
    notes.append(f"工單簡寫：「{text}」→「{'、'.join(out)}」")
    return out


def _mta_leg(seg, master):
    """「V型腳」→「V腳」：主檔有 V腳(大)／V腳(小) 時交給詢問選擇。"""
    if re.fullmatch(r"V型?腳", seg, re.I) and any(n.startswith("V腳") for n in master.names("桌腳")):
        return "V腳"
    return seg
