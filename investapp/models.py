"""数据模型：投资条目、交易记录、投资组合。

现金流符号约定（与 Excel XIRR 一致）：
    投入（买入/申购/存入）-> 负现金流
    收回（卖出/赎回/取出/分红/利息）-> 正现金流
    期末市值 -> 正现金流
外币条目：金额以条目币种记录，另有 汇率 = 1 单位条目币种兑换多少人民币。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date
from typing import Dict, List, Optional

BASE_CURRENCY = "CNY"

INVESTMENT_TYPES = ["普通存款", "股票", "ETF", "基金", "理财"]
CURRENCIES = ["CNY", "USD", "HKD", "EUR", "JPY", "GBP"]
# 资产大类：与 itype 分开——itype 是“记账形态”，大类才是配置口径
ASSET_CLASSES = ["权益", "固收", "现金", "另类"]
ASSET_CLASS_UNSET = "未分类"

TRANSACTION_TYPES = ["买入", "卖出", "存入", "取出", "申购", "赎回", "分红", "利息"]

MONEY_IN = {"买入", "申购", "存入"}
MONEY_OUT = {"卖出", "赎回", "取出", "分红", "利息"}
# 现金收入：属于“收回”，但性质是持仓产生的现金流，需要单独统计
CASH_INCOME = {"分红", "利息"}

# 账本：把资产按“账户/用途”分开核算（股票账、美元账、存款账…）。
# 空字符串表示未分账本，界面显示为“未分账本”。
BOOK_UNNAMED = ""
BOOK_UNNAMED_LABEL = "未分账本"

DEFAULT_FX = {"CNY": 1.0, "USD": 7.20, "HKD": 0.92, "EUR": 7.80, "JPY": 0.048, "GBP": 9.10}

# 标签可选颜色（新建标签时按顺序取默认值，用户可改）
TAG_COLORS = [
    "#c0392b", "#e67e22", "#c9a227", "#27ae60", "#2980b9",
    "#8e44ad", "#16a085", "#7f8c8d", "#2c3e50", "#c2185b",
]
DEFAULT_TAG_COLOR = "#2980b9"


def parse_date(value) -> date:
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        return date.fromisoformat(value.strip())
    raise ValueError(f"无法解析日期: {value!r}")


def normalize_itype(value: str) -> str:
    """兼容旧数据：外币理财类型已并入“理财”（币种由 currency 字段表达）。"""
    if value == "外币理财":
        return "理财"
    return value


def infer_asset_class(inv: "Investment") -> str:
    """资产大类：显式指定的优先，否则按标签与类型推断。"""
    if inv.asset_class:
        return inv.asset_class
    if "固收" in inv.tags:
        return "固收"
    if inv.itype == "普通存款":
        return "现金"
    if inv.itype in ("股票", "ETF"):
        return "权益"
    if inv.itype == "基金":
        return "权益"
    if inv.itype == "理财":
        return "固收"
    return ASSET_CLASS_UNSET


@dataclass
class Tag:
    """投资标签：名称 + 颜色，供条目多选关联。"""
    name: str
    color: str = DEFAULT_TAG_COLOR

    def to_dict(self) -> dict:
        return {"name": self.name, "color": self.color}

    @staticmethod
    def from_dict(d: dict) -> "Tag":
        return Tag(name=str(d.get("name", "")).strip(),
                   color=str(d.get("color") or DEFAULT_TAG_COLOR))


@dataclass
class Transaction:
    date: date
    type: str = "买入"
    amount: float = 0.0      # 以条目币种计的正数金额
    fx: float = 1.0          # 条目币种 -> 人民币 汇率（人民币条目为 1.0）
    holding_value: Optional[float] = None  # 当日整仓市值（条目币种），用于精确 TWRR，可留空
    note: str = ""

    @property
    def signed(self) -> float:
        """投资者视角现金流：投入为负、收回为正。"""
        return -self.amount if self.type in MONEY_IN else self.amount

    @property
    def signed_cny(self) -> float:
        return self.signed * self.fx


@dataclass
class Investment:
    name: str
    itype: str = "理财"
    currency: str = "CNY"
    current_value: float = 0.0   # 条目币种
    current_fx: float = 1.0      # 估值时的汇率
    note: str = ""
    tags: List[str] = field(default_factory=list)   # 关联的标签名（可多个）
    transactions: List[Transaction] = field(default_factory=list)
    book: str = ""                # 所属账本；空=未分账本
    asset_class: str = ""         # 资产大类；空=按 itype/标签推断

    @property
    def book_label(self) -> str:
        return self.book or BOOK_UNNAMED_LABEL

    @property
    def asset_class_label(self) -> str:
        return infer_asset_class(self)

    @property
    def current_value_cny(self) -> float:
        return self.current_value * self.current_fx

    @property
    def is_cleared(self) -> bool:
        """已清仓：当前市值为 0 且已有交易记录（新建的空条目不算清仓）。"""
        return abs(self.current_value_cny) < 1e-6 and bool(self.transactions)

    def sorted_transactions(self) -> List[Transaction]:
        return sorted(self.transactions, key=lambda t: t.date)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "itype": self.itype,
            "currency": self.currency,
            "current_value": self.current_value,
            "current_fx": self.current_fx,
            "note": self.note,
            "book": self.book,
            "asset_class": self.asset_class,
            "tags": list(self.tags),
            "transactions": [
                {
                    "date": t.date.isoformat(),
                    "type": t.type,
                    "amount": t.amount,
                    "fx": t.fx,
                    "holding_value": t.holding_value,
                    "note": t.note,
                }
                for t in self.transactions
            ],
        }

    @staticmethod
    def from_dict(d: dict) -> "Investment":
        txs = []
        for td in d.get("transactions", []):
            txs.append(
                Transaction(
                    date=parse_date(td["date"]),
                    type=td.get("type", "买入"),
                    amount=float(td.get("amount", 0.0)),
                    fx=float(td.get("fx", 1.0)),
                    holding_value=(None if td.get("holding_value") is None
                                   else float(td["holding_value"])),
                    note=td.get("note", ""),
                )
            )
        return Investment(
            name=d["name"],
            itype=normalize_itype(d.get("itype", "理财")),
            currency=d.get("currency", "CNY"),
            current_value=float(d.get("current_value", 0.0)),
            current_fx=float(d.get("current_fx", 1.0)),
            note=d.get("note", ""),
            tags=[str(x) for x in (d.get("tags") or []) if str(x).strip()],
            transactions=txs,
            book=str(d.get("book") or "").strip(),
            asset_class=str(d.get("asset_class") or "").strip(),
        )


@dataclass
class Snapshot:
    """单日估值快照：记录每个账本当日的市值（人民币）。

    只存市值，不存净投入——净投入可由交易流水按日期重算，避免两处口径打架。
    """
    date: date
    values: Dict[str, float] = field(default_factory=dict)   # 账本(空=未分账本) -> 市值

    @property
    def total(self) -> float:
        return sum(self.values.values())

    def value_of(self, book: Optional[str]) -> float:
        """book=None 取全部账本合计。"""
        return self.total if book is None else self.values.get(book, 0.0)

    def to_dict(self) -> dict:
        return {"date": self.date.isoformat(),
                "values": {k: round(v, 2) for k, v in self.values.items()}}

    @staticmethod
    def from_dict(d: dict) -> "Snapshot":
        vals = {}
        for k, v in (d.get("values") or {}).items():
            try:
                vals[str(k)] = float(v)
            except (TypeError, ValueError):
                continue
        return Snapshot(parse_date(d["date"]), vals)


class Portfolio:
    def __init__(self, investments: Optional[List[Investment]] = None,
                 tags: Optional[List[Tag]] = None,
                 sort_by_tag: bool = False,
                 valuation_date: Optional[date] = None,
                 snapshots: Optional[List["Snapshot"]] = None,
                 fx_updated: Optional[Dict[str, date]] = None):
        self.investments: List[Investment] = investments if investments is not None else []
        self.tags: List[Tag] = tags if tags is not None else []
        self.sort_by_tag: bool = bool(sort_by_tag)   # 界面偏好：列表按标签排序
        # 估值日：所有统计以它为准；None 表示按当天处理（载入时补成 today）
        self.valuation_date: Optional[date] = valuation_date
        self.snapshots: List["Snapshot"] = sorted(
            snapshots or [], key=lambda s: s.date)
        # 各币种汇率最后一次更新的日期
        self.fx_updated: Dict[str, date] = dict(fx_updated or {})

    def find(self, name: str) -> Optional[Investment]:
        for inv in self.investments:
            if inv.name == name:
                return inv
        return None

    def add(self, inv: Investment) -> None:
        self.investments.append(inv)

    def remove(self, inv: Investment) -> None:
        if inv in self.investments:
            self.investments.remove(inv)

    # ------------------------------------------------------------ 标签
    @property
    def active(self) -> List[Investment]:
        return [i for i in self.investments if not i.is_cleared]

    @property
    def cleared(self) -> List[Investment]:
        return [i for i in self.investments if i.is_cleared]

    def find_tag(self, name: str) -> Optional[Tag]:
        for t in self.tags:
            if t.name == name:
                return t
        return None

    def tag_color(self, name: str) -> str:
        t = self.find_tag(name)
        return t.color if t else DEFAULT_TAG_COLOR

    def add_tag(self, name: str, color: str = "") -> Optional[Tag]:
        """新建标签；重名返回已有标签，名称为空返回 None。"""
        name = (name or "").strip()
        if not name:
            return None
        exist = self.find_tag(name)
        if exist is not None:
            return exist
        used = {t.color for t in self.tags}
        if not color:
            color = next((c for c in TAG_COLORS if c not in used), TAG_COLORS[len(self.tags) % len(TAG_COLORS)])
        tag = Tag(name=name, color=color)
        self.tags.append(tag)
        return tag

    def update_tag(self, old_name: str, new_name: str, color: str) -> bool:
        """改名/改色；改名会同步更新所有条目的标签引用。"""
        tag = self.find_tag(old_name)
        if tag is None:
            return False
        new_name = (new_name or "").strip()
        if not new_name:
            return False
        other = self.find_tag(new_name)
        if other is not None and other is not tag:
            return False  # 与新名称冲突
        if new_name != old_name:
            for inv in self.investments:
                inv.tags = [new_name if t == old_name else t for t in inv.tags]
                inv.tags = list(dict.fromkeys(inv.tags))
            tag.name = new_name
        tag.color = color or tag.color
        return True

    def remove_tag(self, name: str) -> None:
        """删除标签，并从所有条目上移除该标签。"""
        self.tags = [t for t in self.tags if t.name != name]
        for inv in self.investments:
            inv.tags = [t for t in inv.tags if t != name]

    def move_tag(self, name: str, delta: int) -> bool:
        """在标签管理里上移(-1)/下移(+1)，决定“按标签排序”的分组先后。"""
        names = [t.name for t in self.tags]
        if name not in names:
            return False
        i = names.index(name)
        j = i + delta
        if not 0 <= j < len(self.tags):
            return False
        self.tags[i], self.tags[j] = self.tags[j], self.tags[i]
        return True

    def tag_rank(self, name: str) -> int:
        """标签在分组排序中的序号；未知标签排在最后。"""
        for i, t in enumerate(self.tags):
            if t.name == name:
                return i
        return len(self.tags)

    def ensure_tags(self, names) -> None:
        """确保这些标签存在于标签表中（导入时用于补建未知标签）。"""
        for n in names:
            self.add_tag(n)

    def tag_usage(self, name: str) -> int:
        return sum(1 for inv in self.investments if name in inv.tags)

    # ------------------------------------------------------------ 账本
    @property
    def books(self) -> List[str]:
        """账本列表：从条目上派生（按首次出现顺序），未分账本(空)不在此列。"""
        out: List[str] = []
        for inv in self.investments:
            b = inv.book.strip()
            if b and b not in out:
                out.append(b)
        return out

    def book_usage(self, name: str) -> int:
        return sum(1 for inv in self.investments if inv.book == name)

    @property
    def has_unnamed_book(self) -> bool:
        return any(not inv.book for inv in self.investments)

    def rename_book(self, old: str, new: str) -> int:
        """把 old 账本下的条目全部改到 new；返回改动条数（new 为空则不改）。"""
        new = (new or "").strip()
        if not new or new == old:
            return 0
        n = 0
        for inv in self.investments:
            if inv.book == old:
                inv.book = new
                n += 1
        return n

    # ------------------------------------------------------------ 估值快照
    def values_by_book(self) -> Dict[str, float]:
        """当前各账本市值（人民币）；未分账本记在空串键下。"""
        out: Dict[str, float] = {}
        for inv in self.investments:
            key = inv.book
            out[key] = out.get(key, 0.0) + inv.current_value_cny
        return out

    def record_snapshot(self, d: date) -> Snapshot:
        """记录/更新某日快照（同日重复调用=覆盖，保留当日最后一次估值）。"""
        snap = Snapshot(d, self.values_by_book())
        self.upsert_snapshot(snap)
        return snap

    def upsert_snapshot(self, snap: Snapshot) -> None:
        for i, s in enumerate(self.snapshots):
            if s.date == snap.date:
                self.snapshots[i] = snap
                return
        self.snapshots.append(snap)
        self.snapshots.sort(key=lambda s: s.date)

    def snapshot(self, d: date) -> Optional[Snapshot]:
        for s in self.snapshots:
            if s.date == d:
                return s
        return None

    def remove_snapshot(self, d: date) -> bool:
        n = len(self.snapshots)
        self.snapshots = [s for s in self.snapshots if s.date != d]
        return len(self.snapshots) != n

    def to_dict(self) -> dict:
        return {"base_currency": BASE_CURRENCY,
                "sort_by_tag": self.sort_by_tag,
                "valuation_date": (self.valuation_date.isoformat()
                                   if self.valuation_date else None),
                "fx_updated": {k: v.isoformat() for k, v in self.fx_updated.items()},
                "tags": [t.to_dict() for t in self.tags],
                "investments": [i.to_dict() for i in self.investments],
                "snapshots": [s.to_dict() for s in self.snapshots]}

    @staticmethod
    def from_dict(d: dict) -> "Portfolio":
        tags = [Tag.from_dict(x) for x in (d.get("tags") or [])]
        invs = [Investment.from_dict(x) for x in d.get("investments", [])]
        vd = d.get("valuation_date")
        try:
            valuation_date = parse_date(vd) if vd else None
        except (TypeError, ValueError):
            valuation_date = None
        snaps = []
        for sd in (d.get("snapshots") or []):
            try:
                snaps.append(Snapshot.from_dict(sd))
            except (KeyError, TypeError, ValueError):
                continue
        fx_updated: Dict[str, date] = {}
        for k, v in (d.get("fx_updated") or {}).items():
            try:
                fx_updated[str(k)] = parse_date(v)
            except (TypeError, ValueError):
                continue
        pf = Portfolio(invs, tags, bool(d.get("sort_by_tag", False)),
                       valuation_date=valuation_date, snapshots=snaps,
                       fx_updated=fx_updated)
        # 兼容旧数据：条目上出现但标签表里没有的名称自动补建
        known = {t.name for t in pf.tags}
        for inv in pf.investments:
            inv.tags = list(dict.fromkeys(t for t in inv.tags if t.strip()))
            for name in inv.tags:
                if name not in known:
                    pf.add_tag(name)
                    known.add(name)
        return pf

    def save_json(self, path: str) -> None:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f, ensure_ascii=False, indent=2)

    @staticmethod
    def load_json(path: str) -> "Portfolio":
        with open(path, "r", encoding="utf-8") as f:
            return Portfolio.from_dict(json.load(f))
