"""数据体检：把会让统计失真的录入问题找出来。

纯函数 `lint(portfolio)` 不依赖界面，方便测试；界面只负责展示与跳转。
分级：错误（算出来的数字一定不对）/ 警告（很可能不对）/ 提示（可以这样，但值得看一眼）。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import List, Optional

from .models import CASH_INCOME, Investment, Portfolio, infer_asset_class

LEVEL_ERROR = "错误"
LEVEL_WARN = "警告"
LEVEL_INFO = "提示"
_ORDER = {LEVEL_ERROR: 0, LEVEL_WARN: 1, LEVEL_INFO: 2}

_STOCK_CODE = re.compile(r"(?<!\d)(\d{6})(?!\d)")


@dataclass
class Issue:
    level: str
    subject: str                       # 条目名 / 账本 / 全局
    message: str
    inv: Optional[Investment] = None   # 可跳转的条目


def lint(portfolio: Portfolio, today: Optional[date] = None) -> List[Issue]:
    today = today or date.today()
    issues: List[Issue] = []

    def add(level, subject, message, inv=None):
        issues.append(Issue(level, subject, message, inv))

    for inv in portfolio.investments:
        txs = inv.sorted_transactions()
        paid = sum(t.amount for t in txs if t.amount > 0 and t.type in ("买入", "申购", "存入"))
        back = sum(t.amount for t in txs if t.type in ("卖出", "赎回", "取出"))

        if abs(inv.current_value_cny) < 1e-6 and not txs:
            add(LEVEL_INFO, inv.name, "空条目：还没有交易记录，市值为 0。", inv)

        # 金额与汇率
        for t in txs:
            if t.amount <= 0:
                add(LEVEL_ERROR, inv.name,
                    f"{t.date.isoformat()} 的「{t.type}」金额为 {t.amount:g}，必须为正数。", inv)
            if inv.currency == "CNY" and t.fx != 1.0:
                add(LEVEL_ERROR, inv.name,
                    f"{t.date.isoformat()} 是人民币条目，汇率应为 1，实际 {t.fx:g}。", inv)
            if inv.currency != "CNY" and t.fx <= 0:
                add(LEVEL_ERROR, inv.name,
                    f"{t.date.isoformat()} 的汇率为 {t.fx:g}，外币流水必须 > 0。", inv)
            if t.date > (portfolio.valuation_date or today):
                add(LEVEL_WARN, inv.name,
                    f"{t.date.isoformat()} 的交易日期晚于估值日，当前统计不会包含它。", inv)

        if inv.currency == "CNY" and inv.current_fx != 1.0:
            add(LEVEL_ERROR, inv.name,
                f"人民币条目的当前汇率为 {inv.current_fx:g}，应为 1。", inv)
        if inv.currency != "CNY" and inv.current_fx <= 0:
            add(LEVEL_ERROR, inv.name, "外币条目缺少当前汇率。", inv)

        # 注意：赎回/卖出金额通常已包含收益，因此“卖出 > 买入”是正常现象，
        # 不能用金额比较来判断卖超——要判断卖超需要份额字段，当前模型没有。
        # 只在“一分钱都没收回、市值却是 0”时提示，这基本只能是漏填市值。
        if paid > 0 and abs(inv.current_value_cny) < 1e-6 and back <= 0:
            add(LEVEL_WARN, inv.name,
                "有买入记录、没有任何卖出/赎回，但市值为 0——多半是漏填当前市值。", inv)

        # 同日同类型同金额重复
        seen = {}
        for t in txs:
            key = (t.date, t.type, round(t.amount, 6), t.fx)
            if key in seen:
                add(LEVEL_WARN, inv.name,
                    f"{t.date.isoformat()} 有两笔完全相同的「{t.type}」"
                    f"（{t.amount:,.2f}），可能是重复录入。", inv)
            seen[key] = True

        # 分红/利息为负
        for t in txs:
            if t.type in CASH_INCOME and t.amount < 0:
                add(LEVEL_INFO, inv.name,
                    f"{t.date.isoformat()} 的「{t.type}」是负数，现金收入一般应为正数。", inv)

        # 类型疑似填错：名称里带 6 位代码，却按“理财”记
        if inv.itype == "理财" and _STOCK_CODE.search(inv.name):
            add(LEVEL_WARN, inv.name,
                "名称里带 6 位代码，但类型是「理财」——若这是股票/ETF，"
                "类型填错会让分类统计失真。", inv)

        # 资产大类
        if not inv.asset_class and infer_asset_class(inv) == "未分类":
            add(LEVEL_INFO, inv.name, "资产大类未识别，可在右侧“大类”里指定。", inv)

    # 外币汇率更新
    curs = []
    for inv in portfolio.investments:
        if inv.currency != "CNY" and inv.currency not in curs:
            curs.append(inv.currency)
    for cur in curs:
        rates = {round(i.current_fx, 6) for i in portfolio.investments
                 if i.currency == cur}
        if len(rates) > 1:
            add(LEVEL_WARN, f"币种 {cur}",
                f"同一币种出现 {len(rates)} 个不同汇率，估值会互相矛盾，"
                "可用“工具→统一外币汇率”对齐。")
        upd = portfolio.fx_updated.get(cur)
        if upd is None:
            add(LEVEL_INFO, f"币种 {cur}", "还没记录汇率更新日，用时容易忘记是否已过期。")
        elif (today - upd).days > 7:
            add(LEVEL_WARN, f"币种 {cur}",
                f"汇率上次更新是 {upd.isoformat()}（{(today - upd).days} 天前），"
                "建议重新核对。")

    # 快照
    if not portfolio.snapshots:
        add(LEVEL_INFO, "估值快照", "还没有任何快照，无法计算组合 TWRR 与回撤；保存一次就会开始记录。")
    elif not portfolio.snapshot(today) and (portfolio.valuation_date or today) == today:
        add(LEVEL_INFO, "估值快照", f"今天（{today.isoformat()}）还没有快照。")
    books = set(portfolio.books) | {""}
    stale_books = sorted({b for s in portfolio.snapshots for b in s.values} - books)
    for b in stale_books:
        add(LEVEL_INFO, f"账本 {b or '未分账本'}",
            "快照里还留着这个账本，但当前条目里已经没有了（可能被改名）。")

    if portfolio.has_unnamed_book:
        n = portfolio.book_usage("")
        add(LEVEL_INFO, "账本", f"还有 {n} 个条目没分账本，汇总时会和其它账本混在一起。")

    if portfolio.valuation_date and portfolio.valuation_date != today:
        add(LEVEL_INFO, "估值日",
            f"当前在回看 {portfolio.valuation_date.isoformat()}，所有统计都按该日计算。")

    issues.sort(key=lambda i: _ORDER.get(i.level, 9))
    return issues
