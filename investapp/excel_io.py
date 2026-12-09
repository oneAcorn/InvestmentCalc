"""Excel 导出 / 导入（可往返）。"""
from __future__ import annotations

import re
from datetime import date, datetime

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter

from .models import (BASE_CURRENCY, CURRENCIES, DEFAULT_TAG_COLOR,
                     INVESTMENT_TYPES, Portfolio, Investment, Snapshot,
                     Transaction, Tag, normalize_itype, parse_date)

HEADER_FILL = PatternFill("solid", fgColor="305496")
HEADER_FONT = Font(color="FFFFFF", bold=True)

INV_HEADERS = ["名称", "类型", "币种", "当前市值(条目币种)", "当前汇率", "备注", "标签",
               "账本", "大类"]
TX_HEADERS = ["投资名称", "日期", "类型", "金额(条目币种)", "汇率",
              "当日持仓市值(条目币种,可选)", "备注"]
TAG_HEADERS = ["标签名称", "颜色", "引用条目数"]
SET_HEADERS = ["项目", "值"]
SNAP_HEADERS = ["日期", "账本", "市值(人民币)"]

TAG_SPLIT = re.compile(r"[,，、;；\s]+")


def _split_tags(v) -> list[str]:
    if not v:
        return []
    return [x for x in TAG_SPLIT.split(str(v).strip()) if x]


NOTE_LINES = [
    "投资条目导出/导入说明",
    "",
    f"基础货币: {BASE_CURRENCY}",
    "",
    "投资 sheet 每行一个投资条目；交易 sheet 通过“投资名称”关联。",
    "标签 sheet 记录标签名称与颜色(十六进制)；投资 sheet 的“标签”列按(条目内)先后顺序"
    "列出多个标签，第一个即“按标签排序”的分组标签。",
    "“账本”列用于按账户/用途分开核算（如“股票账”“美元账”“存款账”），留空表示未分账本；"
    "账本列表由条目派生，不需要单独维护。",
    "“大类”列取 权益/固收/现金/另类，留空则按类型与标签自动推断。",
    "设置 sheet 记录界面偏好，如“按标签排序”是/否、估值日、各币种汇率更新日。",
    "快照 sheet 每行 = 日期 + 账本 + 当日市值(人民币)；用于计算时间加权收益与最大回撤。"
    "账本留空或写“未分账本”表示未分账本。",
    "",
    "类型取值: " + "、".join(INVESTMENT_TYPES),
    "币种取值: " + "、".join(CURRENCIES),
    "交易类型取值: 买入/卖出/存入/取出/申购/赎回/分红/利息",
    "（买入/申购/存入=投入资金；卖出/赎回/取出/分红/利息=收回资金）",
    "金额以条目币种记录(正数)；汇率 = 1 条目币种折合多少人民币(人民币条目填 1)。",
    "当日持仓市值可选，用于精确计算 TWRR(时间加权收益率)。",
    "当前市值为 0 且已有交易记录的条目，在程序中会归入“已清仓”列表。",
]


def _style_header(ws, ncols: int) -> None:
    for c in range(1, ncols + 1):
        cell = ws.cell(row=1, column=c)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center")


def export_to_excel(path: str, portfolio: Portfolio) -> None:
    wb = Workbook()

    ws_inv = wb.active
    ws_inv.title = "投资"
    ws_inv.append(INV_HEADERS)
    for inv in portfolio.investments:
        ws_inv.append([inv.name, inv.itype, inv.currency,
                       inv.current_value, inv.current_fx, inv.note,
                       "、".join(inv.tags), inv.book, inv.asset_class])
    _style_header(ws_inv, len(INV_HEADERS))

    ws_tag = wb.create_sheet("标签")
    ws_tag.append(TAG_HEADERS)
    for t in portfolio.tags:
        ws_tag.append([t.name, t.color, portfolio.tag_usage(t.name)])
    _style_header(ws_tag, len(TAG_HEADERS))

    ws_set = wb.create_sheet("设置")
    ws_set.append(SET_HEADERS)
    ws_set.append(["按标签排序", "是" if portfolio.sort_by_tag else "否"])
    ws_set.append(["估值日", portfolio.valuation_date.isoformat()
                   if portfolio.valuation_date else ""])
    ws_set.append(["汇率更新日", ";".join(
        f"{k}={v.isoformat()}" for k, v in portfolio.fx_updated.items())])
    _style_header(ws_set, len(SET_HEADERS))

    ws_snap = wb.create_sheet("快照")
    ws_snap.append(SNAP_HEADERS)
    for s in portfolio.snapshots:
        for book, v in s.values.items():
            ws_snap.append([s.date, book or "未分账本", v])
    _style_header(ws_snap, len(SNAP_HEADERS))
    for row in ws_snap.iter_rows(min_row=2, min_col=1, max_col=1):
        for cell in row:
            cell.number_format = "yyyy-mm-dd"

    ws_tx = wb.create_sheet("交易")
    ws_tx.append(TX_HEADERS)
    for inv in portfolio.investments:
        for t in sorted(inv.transactions, key=lambda x: x.date):
            ws_tx.append([inv.name, t.date, t.type, t.amount, t.fx,
                          t.holding_value, t.note])
    _style_header(ws_tx, len(TX_HEADERS))
    for row in ws_tx.iter_rows(min_row=2, min_col=2, max_col=2):
        for cell in row:
            cell.number_format = "yyyy-mm-dd"

    ws_note = wb.create_sheet("说明")
    for i, line in enumerate(NOTE_LINES, start=1):
        ws_note.cell(row=i, column=1, value=line)
    ws_note.column_dimensions["A"].width = 80

    for ws, widths in ((ws_inv, [22, 14, 8, 20, 12, 30, 24, 14, 10]),
                       (ws_tag, [20, 12, 14]),
                       (ws_set, [18, 40]),
                       (ws_snap, [14, 18, 18]),
                       (ws_tx, [22, 12, 10, 18, 10, 24, 30])):
        for i, w in enumerate(widths, start=1):
            ws.column_dimensions[get_column_letter(i)].width = w

    wb.save(path)


def import_from_excel(path: str) -> Portfolio:
    wb = load_workbook(path, data_only=True)
    if "投资" not in wb.sheetnames:
        raise ValueError("Excel 中缺少“投资”工作表")

    sort_by_tag = False
    valuation_date = None
    fx_updated: dict = {}
    if "设置" in wb.sheetnames:
        for r in wb["设置"].iter_rows(min_row=2, values_only=True):
            if not r or r[0] in (None, ""):
                continue
            key = str(r[0]).strip()
            val = str(r[1]).strip() if len(r) > 1 and r[1] else ""
            if key == "按标签排序":
                sort_by_tag = val in ("是", "真", "True", "true", "1", "yes", "Y")
            elif key == "估值日" and val:
                try:
                    valuation_date = parse_date(val)
                except (TypeError, ValueError):
                    pass
            elif key == "汇率更新日" and val:
                for part in val.split(";"):
                    if "=" not in part:
                        continue
                    k, v = part.split("=", 1)
                    try:
                        fx_updated[k.strip()] = parse_date(v.strip())
                    except (TypeError, ValueError):
                        continue

    tags: list[Tag] = []
    if "标签" in wb.sheetnames:
        for r in wb["标签"].iter_rows(min_row=2, values_only=True):
            if not r or r[0] in (None, ""):
                continue
            color = str(r[1]).strip() if len(r) > 1 and r[1] else ""
            tags.append(Tag(name=str(r[0]).strip(), color=color or DEFAULT_TAG_COLOR))

    ws_inv = wb["投资"]
    rows_inv = list(ws_inv.iter_rows(min_row=2, values_only=True))
    rows_inv = [r for r in rows_inv if r and r[0] not in (None, "")]

    investments = []
    names = set()
    for r in rows_inv:
        name = str(r[0]).strip()
        itype = normalize_itype(str(r[1]).strip() if r[1] else "理财")
        currency = str(r[2]).strip() if r[2] else "CNY"
        if name in names:
            raise ValueError(f"投资名称重复: {name}")
        if itype not in INVESTMENT_TYPES:
            raise ValueError(f"未知投资类型: {itype}")
        if currency not in CURRENCIES:
            raise ValueError(f"未知币种: {currency}")
        names.add(name)
        investments.append(Investment(
            name=name,
            itype=itype,
            currency=currency,
            current_value=float(r[3]) if r[3] is not None else 0.0,
            current_fx=float(r[4]) if r[4] else 1.0,
            note=str(r[5]).strip() if len(r) > 5 and r[5] else "",
            tags=_split_tags(r[6]) if len(r) > 6 else [],
            book=str(r[7]).strip() if len(r) > 7 and r[7] else "",
            asset_class=str(r[8]).strip() if len(r) > 8 and r[8] else "",
        ))

    if "交易" in wb.sheetnames:
        ws_tx = wb["交易"]
        for r in ws_tx.iter_rows(min_row=2, values_only=True):
            if not r or r[0] in (None, ""):
                continue
            inv = _find_by_name(investments, str(r[0]).strip())
            if inv is None:
                raise ValueError(f"交易引用了不存在的投资: {r[0]}")
            tdate = _to_date(r[1])
            ttype = str(r[2]).strip() if r[2] else "买入"
            amount = float(r[3]) if r[3] is not None else 0.0
            fx = float(r[4]) if r[4] else 1.0
            hval = float(r[5]) if r[5] is not None else None
            note = str(r[6]).strip() if len(r) > 6 and r[6] else ""
            inv.transactions.append(Transaction(
                date=tdate, type=ttype, amount=amount, fx=fx,
                holding_value=hval, note=note,
            ))

    snapshots = []
    if "快照" in wb.sheetnames:
        by_date: dict = {}
        for r in wb["快照"].iter_rows(min_row=2, values_only=True):
            if not r or r[0] in (None, ""):
                continue
            try:
                d = _to_date(r[0])
                value = float(r[2]) if len(r) > 2 and r[2] is not None else 0.0
            except (TypeError, ValueError):
                continue
            raw_book = str(r[1]).strip() if len(r) > 1 and r[1] else ""
            book = "" if raw_book in ("", "未分账本") else raw_book
            by_date.setdefault(d, {})[book] = value
        snapshots = [Snapshot(d, vals) for d, vals in sorted(by_date.items())]

    pf = Portfolio(investments, tags, sort_by_tag,
                   valuation_date=valuation_date, snapshots=snapshots,
                   fx_updated=fx_updated)
    # 标签 sheet 缺失或未覆盖时，按条目上出现的名称补建标签
    known = {t.name for t in pf.tags}
    for inv in pf.investments:
        inv.tags = list(dict.fromkeys(inv.tags))
        for name in inv.tags:
            if name not in known:
                pf.add_tag(name)
                known.add(name)
    return pf


def _find_by_name(investments, name):
    for inv in investments:
        if inv.name == name:
            return inv
    return None


def _to_date(v) -> date:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if isinstance(v, str):
        for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d"):
            try:
                return datetime.strptime(v.strip(), fmt).date()
            except ValueError:
                continue
    raise ValueError(f"无法解析日期: {v!r}")
