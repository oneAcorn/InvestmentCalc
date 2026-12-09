"""计算与 Excel 往返验证（python test/test_calc.py）。"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from datetime import date

from investapp.calc import InvestmentStats, PortfolioStats, twrr, xirr
from investapp.excel_io import export_to_excel, import_from_excel
from investapp.models import Investment, Portfolio, Transaction

PASS = 0


def check(name, cond, detail=""):
    global PASS
    if cond:
        PASS += 1
        print(f"  [ok] {name}")
    else:
        print(f"  [FAIL] {name}  {detail}")


def approx(a, b, tol=1e-9):
    return abs(a - b) <= tol


# ---- XIRR ----
dates = [date(2023, 1, 1), date(2024, 1, 1)]
flows = [-10000.0, 11000.0]
r = xirr(dates, flows)
check("XIRR 一年 10%", approx(r, 0.1), r)

dates = [date(2023, 1, 1), date(2023, 7, 1), date(2024, 1, 1)]
flows = [-1000.0, -1000.0, 2100.0]
r = xirr(dates, flows)
check("XIRR 两笔投入", r is not None, r)
if r is not None:
    # 回代校验 NPV≈0
    t0 = dates[0]
    npv = sum(a * (1 + r) ** (-((d - t0).days) / 365.0) for d, a in zip(dates, flows))
    check("XIRR 回代 NPV≈0", abs(npv) < 1e-6, npv)

check("XIRR 空输入", xirr([], []) is None)
check("XIRR 全同号", xirr(dates, [-1, -1, -1]) is None)

# ---- TWRR ----
dates = [date(2023, 1, 1), date(2023, 7, 1)]
flows = [-10000.0, -5000.0]
vals = [0.0, 11000.0]  # 交易前市值
r = twrr(dates, flows, vals, date(2024, 1, 1), 17600.0)
check("TWRR 两期各10%=21%", approx(r, 0.21), r)

dates = [date(2023, 1, 1)]
flows = [-10000.0]
r = twrr(dates, flows, None, date(2024, 1, 1), 11000.0)
check("TWRR 无估值=按成本10%", approx(r, 0.1), r)

# ---- 组合模型统计 ----
inv1 = Investment(name="存款", itype="普通存款", currency="CNY",
                  current_value=11000.0, current_fx=1.0,
                  transactions=[
                      Transaction(date(2023, 1, 1), "存入", 10000.0, 1.0),
                  ])
inv2 = Investment(name="美元理财", itype="理财", currency="USD",
                  current_value=11000.0, current_fx=7.7,
                  transactions=[
                      Transaction(date(2023, 1, 1), "买入", 10000.0, 7.0),
                  ])
st2 = InvestmentStats(inv2, date(2024, 1, 1))
check("外币人民币收益", approx(st2.profit, 84700 - 70000, 1e-6), st2.profit)
check("外币收益USD", approx(st2.profit_fc, 1000.0, 1e-6), st2.profit_fc)
check("外币XIRR=21%", approx(st2.xirr, 0.21, 1e-6), st2.xirr)
check("外币口径XIRR(不含汇率)=10%", approx(st2.xirr_fc, 0.10, 1e-6), st2.xirr_fc)

# 旧数据兼容：外币理财 类型并入 理财
from investapp.models import Investment as _Inv
migrated = _Inv.from_dict({"name": "旧", "itype": "外币理财", "transactions": []}).itype
check("外币理财迁移为理财", migrated == "理财", migrated)

pf = Portfolio([inv1, inv2])
ps = PortfolioStats(pf.investments, date(2024, 1, 1))
check("组合总市值", approx(ps.total_value_cny, 11000 + 84700, 1e-6), ps.total_value_cny)
check("组合XIRR", ps.xirr is not None, ps.xirr)

# ---- 汇率变动：加权平均成本汇率（不能只看首笔） ----
inv_w = Investment(name="多笔美元", itype="理财", currency="USD",
                   current_value=2000.0, current_fx=6.67,
                   transactions=[
                       Transaction(date(2025, 1, 1), "买入", 1000.0, 7.0),
                       Transaction(date(2025, 6, 1), "买入", 1000.0, 7.4),
                   ])
st_w = InvestmentStats(inv_w, date(2025, 12, 31))
check("加权成本汇率=7.2", approx(st_w.fx_cost, 7.2, 1e-9), st_w.fx_cost)
check("汇率变动按加权成本", approx(st_w.fx_change, 6.67 / 7.2 - 1, 1e-9), st_w.fx_change)
check("汇率变动不是首笔口径", not approx(st_w.fx_change, 6.67 / 7.0 - 1, 1e-9), st_w.fx_change)

# ---- 组合 XIRR：在仓 / 含已清仓 两个口径分开 ----
act = Investment(name="在仓", itype="股票", current_value=12000.0, current_fx=1.0,
                 transactions=[Transaction(date(2023, 1, 1), "买入", 10000.0, 1.0)])
clr = Investment(name="已清仓", itype="股票", current_value=0.0, current_fx=1.0,
                 transactions=[
                     Transaction(date(2023, 1, 1), "买入", 10000.0, 1.0),
                     Transaction(date(2024, 1, 1), "卖出", 15000.0, 1.0),
                 ])
ps2 = PortfolioStats([act, clr], date(2025, 1, 1))
ps_only = PortfolioStats([act], date(2025, 1, 1))
check("在仓XIRR == 只算在仓条目", approx(ps2.xirr_active, ps_only.xirr, 1e-9), ps2.xirr_active)
check("含已清仓XIRR 与在仓口径不同", not approx(ps2.xirr, ps2.xirr_active, 1e-6), ps2.xirr)
check("在仓市值不含已清仓", approx(ps2.active_value_cny, 12000.0, 1e-6), ps2.active_value_cny)

# ---- 现金收入：分红/利息单列，与卖出回收区分 ----
inc = Investment(name="红利", itype="股票", current_value=10000.0, current_fx=1.0,
                 transactions=[
                     Transaction(date(2023, 1, 1), "买入", 10000.0, 1.0),
                     Transaction(date(2024, 3, 1), "分红", 300.0, 1.0),
                     Transaction(date(2025, 6, 1), "利息", 200.0, 1.0),
                 ])
st_inc = InvestmentStats(inc, date(2025, 12, 31))
check("累计现金收入=500", approx(st_inc.cash_income_cny, 500.0, 1e-9), st_inc.cash_income_cny)
check("近12个月现金收入=200", approx(st_inc.cash_income_12m_cny, 200.0, 1e-9),
      st_inc.cash_income_12m_cny)
ps3 = PortfolioStats([inc], date(2025, 12, 31))
check("近12个月现金收益率=2%", approx(ps3.cash_yield_12m, 0.02, 1e-9), ps3.cash_yield_12m)
check("现金收入不计入已清仓", ps2.cash_income_12m_cny == 0.0, ps2.cash_income_12m_cny)

# ---- Excel 往返 ----
import os
import tempfile

inv3 = Investment(name="股票", itype="股票", currency="CNY", current_value=5200.0,
                  current_fx=1.0,
                  transactions=[
                      Transaction(date(2024, 3, 1), "买入", 5000.0, 1.0,
                                  holding_value=5000.0, note="首笔"),
                      Transaction(date(2024, 6, 1), "分红", 200.0, 1.0),
                  ])
pf2 = Portfolio([inv1, inv2, inv3])
tmp = os.path.join(tempfile.gettempdir(), "test_portfolio.xlsx")
export_to_excel(tmp, pf2)
pf3 = import_from_excel(tmp)
ok = len(pf3.investments) == 3
ok = ok and pf3.find("存款").transactions[0].amount == 10000.0
ok = ok and pf3.find("股票").transactions[0].holding_value == 5000.0
ok = ok and pf3.find("股票").transactions[0].note == "首笔"
ok = ok and pf3.find("美元理财").transactions[0].fx == 7.0
check("Excel 导出/导入往返", ok)
os.remove(tmp)

print(f"\n通过 {PASS} 项检查")
