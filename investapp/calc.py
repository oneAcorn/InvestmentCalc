"""收益计算：XIRR、TWRR、累计收益、汇率分解。"""
from __future__ import annotations

from datetime import date
from typing import List, Optional

from .models import CASH_INCOME, Investment, Transaction


# ---------------------------------------------------------------- XIRR
def xirr(dates: List[date], amounts: List[float],
         max_iter: int = 300, tol: float = 1e-12) -> Optional[float]:
    """内部收益率(年化)。amounts 为现金流(投入为负、收回/期末市值为正)，单位为人民币。

    求解 sum(amount_i * (1+r)^(-(d_i - d_0)/365)) = 0。
    """
    if len(dates) != len(amounts) or len(dates) == 0:
        return None
    if all(a > 0 for a in amounts) or all(a < 0 for a in amounts):
        return None

    t0 = min(dates)
    days = [(d - t0).days for d in dates]

    def f(r: float) -> float:
        return sum(a * (1.0 + r) ** (-d / 365.0) for d, a in zip(days, amounts))

    lo, hi = -0.999999, 10.0
    flo, fhi = f(lo), f(hi)

    if flo * fhi > 0:
        for _ in range(120):
            if flo * fhi <= 0:
                break
            hi *= 2.0
            fhi = f(hi)
            if hi > 1e15:
                break
    if flo * fhi > 0:  # 极负收益：向 -1 方向继续寻找
        lo = -0.99999999
        flo = f(lo)

    if flo * fhi > 0:
        return None  # 无解

    for _ in range(max_iter):
        mid = (lo + hi) / 2.0
        fm = f(mid)
        if abs(fm) < tol or (hi - lo) < tol:
            return mid
        if flo * fm <= 0.0:
            hi = mid
        else:
            lo, flo = mid, fm
    return (lo + hi) / 2.0


# ---------------------------------------------------------------- TWRR
def twrr(dates: List[date], amounts: List[float],
         valuations: Optional[List[Optional[float]]],
         end_date: date, end_value: float) -> Optional[float]:
    """时间加权收益率(年化)。

    amounts: 外部现金流(投入为负、收回为正，人民币)。
    valuations[i]: 第 i 笔现金流发生当日、该笔交易前的整仓市值(人民币)；
        可传 None(用成本估算)或整体传 None。
    end_date/end_value: 估值日与期末市值(人民币)。
    """
    if not dates or not amounts or len(dates) != len(amounts):
        return None
    if end_value is None or end_value < 0:
        return None
    pairs = sorted(zip(dates, amounts))
    prod = 1.0
    after = 0.0  # 上一笔现金流之后的市值(人民币)
    first_date = pairs[0][0]
    for i, (d, a) in enumerate(pairs):
        v_before = None
        if valuations is not None:
            v_before = valuations[i]
        if v_before is None:
            v_before = after  # 无估值时按成本(上笔后市值)估算
        if after > 0:
            prod *= v_before / after
        after = v_before - a  # 现金流为投资者视角：投入(负)使组合市值增加
    if after <= 0:
        return None
    prod *= end_value / after
    if prod <= 0:
        return None
    total_days = (end_date - first_date).days
    if total_days <= 0:
        return None
    return prod ** (365.0 / total_days) - 1.0


# ---------------------------------------------------------------- 单条投资
class InvestmentStats:
    def __init__(self, inv: Investment, valuation_date: date):
        self.inv = inv
        self.valuation_date = valuation_date
        txs = inv.sorted_transactions()
        self.txs = txs
        self.flows_cny = [t.signed_cny for t in txs]
        self.flows_fc = [t.signed for t in txs]
        self.dates = [t.date for t in txs]
        self.value_cny = inv.current_value_cny

        self.paid = -sum(a for a in self.flows_cny if a < 0)
        self.received = sum(a for a in self.flows_cny if a > 0)
        self.profit = self.value_cny + sum(self.flows_cny)
        self.simple_return = (self.profit / self.paid) if self.paid > 0 else None

        # 外币口径收益（仅对外币条目有意义）
        self.paid_fc = -sum(a for a in self.flows_fc if a < 0)
        self.profit_fc = None
        if inv.current_fx:
            self.profit_fc = self.value_cny / inv.current_fx + sum(self.flows_fc)

        # 现金收入（分红 + 利息）：持仓自身产生的现金流，与“卖出回收”区分
        self.cash_income_cny = sum(t.amount * t.fx for t in txs
                                   if t.type in CASH_INCOME)
        self.cash_income_12m_cny = sum(
            t.amount * t.fx for t in txs
            if t.type in CASH_INCOME and 0 <= (valuation_date - t.date).days <= 365
        )

        # 汇率变动：用加权平均成本汇率（多笔买入时首笔汇率会失真）
        self.fx_change = None
        self.fx_cost = None
        if inv.currency != "CNY" and txs:
            weighted = (self.paid / self.paid_fc) if self.paid_fc else None
            base = weighted or txs[0].fx
            if base:
                self.fx_cost = weighted
                self.fx_change = inv.current_fx / base - 1.0

        # XIRR（人民币口径，期末市值作为最后一笔正现金流）
        self.xirr = None
        if txs and self.value_cny >= 0:
            r = xirr(self.dates + [valuation_date], self.flows_cny + [self.value_cny])
            self.xirr = r

        # TWRR
        self.twrr = None
        if txs and self.value_cny >= 0:
            has_val = any(t.holding_value is not None for t in txs)
            vals = None
            if has_val:
                vals = [
                    (t.holding_value * t.fx) if t.holding_value is not None else None
                    for t in txs
                ]
            self.twrr = twrr(self.dates, self.flows_cny, vals,
                             valuation_date, self.value_cny)

        # 外币口径（不含汇率影响）：以外币自身的现金流与期末市值计算
        self.xirr_fc = None
        self.twrr_fc = None
        if inv.currency != "CNY" and txs and inv.current_value >= 0:
            r = xirr(self.dates + [valuation_date], self.flows_fc + [inv.current_value])
            self.xirr_fc = r
            has_val = any(t.holding_value is not None for t in txs)
            vals = None
            if has_val:
                vals = [t.holding_value if t.holding_value is not None else None
                        for t in txs]
            self.twrr_fc = twrr(self.dates, self.flows_fc, vals,
                                valuation_date, inv.current_value)

    def hold_days(self) -> Optional[int]:
        if not self.dates:
            return None
        return (self.valuation_date - self.dates[0]).days


# ---------------------------------------------------------------- 组合汇总
class PortfolioStats:
    """组合汇总。

    两个 XIRR 口径必须分开看：
      xirr        —— 含已清仓，全历史资金加权（反映“这个账户做过的一切”）
      xirr_active —— 仅在仓条目（反映“当前这套持仓的表现”）
    已清仓条目只有历史现金流、没有期末市值，混进来会把回收款当成收益，
    导致 xirr 失真（清仓越多偏得越厉害）。
    """

    def __init__(self, investments: List[Investment], valuation_date: date):
        self.valuation_date = valuation_date
        self.dates, self.flows, self.total_value_cny, self.paid, self.received = \
            self._walk(investments)

        self.profit = self.total_value_cny + sum(self.flows)
        self.simple_return = (self.profit / self.paid) if self.paid > 0 else None
        self.xirr = self._xirr(self.dates, self.flows, self.total_value_cny)

        # 在仓口径
        active = [i for i in investments if not i.is_cleared]
        self.active: List[Investment] = active
        a_dates, a_flows, a_value, a_paid, a_received = self._walk(active)
        self.active_dates = a_dates
        self.active_flows = a_flows
        self.active_value_cny = a_value
        self.active_paid = a_paid
        self.active_received = a_received
        self.active_profit = a_value + sum(a_flows)
        self.active_simple_return = (self.active_profit / a_paid) if a_paid > 0 else None
        self.xirr_active = self._xirr(a_dates, a_flows, a_value)

        # 现金收入（分红 + 利息）：现金流口径的核心指标
        self.cash_income_cny = self._cash_income(investments, None)
        self.cash_income_12m_cny = self._cash_income(active, 365)
        self.cash_yield_12m = (
            self.cash_income_12m_cny / a_value if a_value > 0 else None)

        self.twrr = None  # 组合级 TWRR 需逐日估值，未提供时不做组合级估算


    def _xirr(self, dates, flows, end_value):
        if not dates:
            return None
        return xirr(dates + [self.valuation_date], flows + [end_value])

    @staticmethod
    def _walk(investments: List[Investment]):
        dates: List[date] = []
        flows: List[float] = []
        total = 0.0
        paid = 0.0
        received = 0.0
        for inv in investments:
            txs = inv.sorted_transactions()
            for t in txs:
                dates.append(t.date)
                flows.append(t.signed_cny)
            total += inv.current_value_cny
            paid += -sum(a for a in (t.signed_cny for t in txs) if a < 0)
            received += sum(a for a in (t.signed_cny for t in txs) if a > 0)
        return dates, flows, total, paid, received

    def _cash_income(self, investments: List[Investment], days: Optional[int]):
        total = 0.0
        for inv in investments:
            for t in inv.sorted_transactions():
                if t.type not in CASH_INCOME:
                    continue
                if days is not None and not 0 <= (self.valuation_date - t.date).days <= days:
                    continue
                total += t.amount * t.fx
        return total


# ---------------------------------------------------------------- 快照序列
class SnapshotStats:
    """基于估值快照的时间加权收益（TWRR）与最大回撤。

    口径：
      · 区间收益 r = V_end / (V_start + 区间净投入) - 1，即假设新增资金在区间初投入；
      · TWRR 由各区间收益连乘后按日历天数年化；
      · 回撤画在“连乘净值曲线”上，剔除资金进出的影响；
      · book=None 取全部账本合计，否则只取该账本（要求该快照里有这个账本）。
    """

    def __init__(self, portfolio, book: Optional[str] = None):
        self.book = book
        pts = []
        for s in portfolio.snapshots:
            if book is None:
                pts.append((s.date, s.total))
            elif book in s.values:
                pts.append((s.date, s.values[book]))
        pts.sort(key=lambda x: x[0])
        self.points = pts
        self.start = pts[0][0] if pts else None
        self.end = pts[-1][0] if pts else None
        self.n_points = len(pts)

        flows: dict = {}
        for inv in portfolio.investments:
            if book is not None and inv.book != book:
                continue
            for t in inv.transactions:
                flows[t.date] = flows.get(t.date, 0.0) + t.signed_cny
        self.flows = flows

        self.returns = []          # [(date, 区间收益, 连乘净值)]
        self.twrr = None
        self.tot_return = None
        self.mdd = None
        if len(pts) < 2:
            return

        index = 1.0
        peak = 1.0
        mdd = 0.0
        for i in range(1, len(pts)):
            d0, v0 = pts[i - 1]
            d1, v1 = pts[i]
            inflow = -sum(a for d, a in flows.items() if d0 < d <= d1)
            base = v0 + inflow
            if base <= 0:
                self.returns.append((d1, None, index))
                continue
            r = v1 / base - 1.0
            index *= (1.0 + r)
            peak = max(peak, index)
            if peak > 0:
                mdd = min(mdd, index / peak - 1.0)
            self.returns.append((d1, r, index))

        self.tot_return = index - 1.0
        self.mdd = mdd
        days = (pts[-1][0] - pts[0][0]).days
        if days > 0 and index > 0:
            self.twrr = index ** (365.0 / days) - 1.0

    def cum_invested(self, upto: Optional[date] = None) -> float:
        """截至某日的累计净投入（投入为正；不含该日之后的流水）。"""
        total = 0.0
        for d, a in self.flows.items():
            if upto is not None and d > upto:
                continue
            total -= a
        return total
