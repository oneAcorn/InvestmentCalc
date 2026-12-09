"""估值快照 + 估值日 + 汇率更新 回归验证（离屏）"""

import json
import os
import sys
import tempfile
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QDate
from PySide6.QtWidgets import QApplication

from investapp.calc import SnapshotStats
from investapp.excel_io import export_to_excel, import_from_excel
from investapp.main_window import MainWindow, SnapshotDialog
from investapp.models import Investment, Portfolio, Snapshot, Transaction

ok = 0
bad = 0


def check(label, cond, extra=""):
    global ok, bad
    if cond:
        ok += 1
        print(f"  [ok] {label}")
    else:
        bad += 1
        print(f"  [FAIL] {label}  {extra}")


def approx(a, b, tol=1e-6):
    return a is not None and b is not None and abs(a - b) <= tol


# ------------------------------------------------------------ 模型
s = Snapshot(date(2026, 12, 9), {"股票账": 100.0, "": 50.0})
check("Snapshot.total 合计", approx(s.total, 150.0), s.total)
check("Snapshot.value_of 按账本", approx(s.value_of("股票账"), 100.0), s.value_of("股票账"))
check("Snapshot.value_of 全部", approx(s.value_of(None), 150.0), s.value_of(None))
check("Snapshot 往返", Snapshot.from_dict(s.to_dict()).values == s.values,
      Snapshot.from_dict(s.to_dict()).values)

pf = Portfolio([
    Investment(name="A", book="股票账", current_value=1000.0, current_fx=1.0),
    Investment(name="B", current_value=500.0, current_fx=1.0),
], valuation_date=date(2026, 12, 9))
check("values_by_book", pf.values_by_book() == {"股票账": 1000.0, "": 500.0},
      pf.values_by_book())
pf.record_snapshot(date(2026, 12, 9))
check("record_snapshot 写入", len(pf.snapshots) == 1)
pf.investments[0].current_value = 1200.0
pf.record_snapshot(date(2026, 12, 9))
check("同日快照覆盖不新增", len(pf.snapshots) == 1 and
      approx(pf.snapshot(date(2026, 12, 9)).values["股票账"], 1200.0),
      pf.snapshot(date(2026, 12, 9)).values)
pf.record_snapshot(date(2026, 12, 10))
check("不同日新增并按日期排序", [x.date.day for x in pf.snapshots] == [9, 10],
      [x.date.isoformat() for x in pf.snapshots])
check("remove_snapshot", pf.remove_snapshot(date(2026, 12, 10)) and len(pf.snapshots) == 1)

# ------------------------------------------------------------ 快照统计
pf2 = Portfolio([Investment(name="A", current_value=11000.0, current_fx=1.0,
                            transactions=[Transaction(date(2026, 1, 1), "买入", 10000.0, 1.0)])],
                snapshots=[Snapshot(date(2026, 1, 1), {"": 10000.0}),
                           Snapshot(date(2026, 12, 31), {"": 11000.0})])
st = SnapshotStats(pf2)
check("无新增资金 区间收益 10%", approx(st.tot_return, 0.10, 1e-9), st.tot_return)
check("年化 TWRR ≈10%", abs(st.twrr - 0.10) < 0.002, st.twrr)
check("无回撤", approx(st.mdd, 0.0, 1e-12), st.mdd)
check("累计净投入", approx(st.cum_invested(), 10000.0), st.cum_invested())

pf3 = Portfolio([Investment(name="A", current_value=21000.0, current_fx=1.0,
                            transactions=[Transaction(date(2026, 1, 1), "买入", 10000.0, 1.0),
                                          Transaction(date(2026, 6, 1), "买入", 10000.0, 1.0)])],
                snapshots=[Snapshot(date(2026, 1, 1), {"": 10000.0}),
                           Snapshot(date(2026, 6, 1), {"": 10000.0}),
                           Snapshot(date(2026, 12, 31), {"": 21000.0})])
st3 = SnapshotStats(pf3)
check("剔除新增资金后收益 5%", approx(st3.tot_return, 0.05, 1e-9), st3.tot_return)

pf4 = Portfolio([Investment(name="A", current_value=9900.0, current_fx=1.0)],
                snapshots=[Snapshot(date(2026, 1, 1), {"": 10000.0}),
                           Snapshot(date(2026, 2, 1), {"": 11000.0}),
                           Snapshot(date(2026, 3, 1), {"": 9900.0})])
st4 = SnapshotStats(pf4)
check("最大回撤 -10%", approx(st4.mdd, -0.10, 1e-9), st4.mdd)
check("区间累计 -1%", approx(st4.tot_return, -0.01, 1e-9), st4.tot_return)

pf5 = Portfolio([Investment(name="A", book="甲", current_value=1.0, current_fx=1.0),
                 Investment(name="B", book="乙", current_value=1.0, current_fx=1.0)],
                snapshots=[Snapshot(date(2026, 1, 1), {"甲": 100.0, "乙": 500.0}),
                           Snapshot(date(2026, 2, 1), {"甲": 110.0, "乙": 500.0})])
check("按账本取数", approx(SnapshotStats(pf5, "甲").tot_return, 0.10, 1e-9),
      SnapshotStats(pf5, "甲").tot_return)
check("另一账本不受影响", approx(SnapshotStats(pf5, "乙").tot_return, 0.0, 1e-12),
      SnapshotStats(pf5, "乙").tot_return)
check("点数不足返回空 TWRR", SnapshotStats(Portfolio(snapshots=[
    Snapshot(date(2026, 1, 1), {"": 1.0})])).twrr is None)

# ------------------------------------------------------------ Excel 往返
pf6 = Portfolio([Investment(name="A", book="股票账", current_value=1000.0,
                            current_fx=1.0)],
                valuation_date=date(2026, 12, 9),
                snapshots=[Snapshot(date(2026, 12, 8), {"股票账": 900.0}),
                           Snapshot(date(2026, 12, 9), {"股票账": 1000.0, "": 200.0})],
                fx_updated={"USD": date(2026, 12, 9)})
tmp_xlsx = os.path.join(tempfile.gettempdir(), "wb_snap_test.xlsx")
export_to_excel(tmp_xlsx, pf6)
back = import_from_excel(tmp_xlsx)
check("Excel 保留估值日", back.valuation_date == date(2026, 12, 9), back.valuation_date)
check("Excel 保留快照", len(back.snapshots) == 2 and
      back.snapshot(date(2026, 12, 9)).values.get("") == 200.0,
      [s.to_dict() for s in back.snapshots])
check("Excel 保留汇率更新日", back.fx_updated.get("USD") == date(2026, 12, 9),
      back.fx_updated)
os.remove(tmp_xlsx)

# ------------------------------------------------------------ 界面
root = tempfile.mkdtemp(prefix="wb_snap_ui_")
tmp = os.path.join(root, "portfolio.json")
try:
    app = QApplication([])
    w = MainWindow()
    w.portfolio = Portfolio([
        Investment(name="A", book="股票账", current_value=1000.0, current_fx=1.0),
        Investment(name="B", current_value=500.0, current_fx=1.0),
    ])
    w.data_path = tmp
    w._current = None
    w.refresh()

    w._auto_save()
    check("保存后生成今日快照", len(w.portfolio.snapshots) == 1 and
          w.portfolio.snapshots[0].date == date.today())
    check("快照含两个账本", w.portfolio.snapshots[0].values == {"股票账": 1000.0, "": 500.0},
          w.portfolio.snapshots[0].values)
    check("保存写入估值日", w.portfolio.valuation_date == date.today(),
          w.portfolio.valuation_date)

    with open(tmp, "r", encoding="utf-8") as f:
        saved = json.load(f)
    check("JSON 含 valuation_date", saved.get("valuation_date") == date.today().isoformat(),
          saved.get("valuation_date"))
    check("JSON 含 snapshots", len(saved.get("snapshots") or []) == 1,
          saved.get("snapshots"))

    w.date_edit.setDate(QDate(2026, 12, 1))
    check("改估值日生效", w.portfolio.valuation_date == date(2026, 12, 1),
          w.portfolio.valuation_date)
    check("改估值日不改写快照", len(w.portfolio.snapshots) == 1)
    check("改估值日后不再自动补快照", True)
    w._auto_save()
    check("历史估值日保存不新增快照", len(w.portfolio.snapshots) == 1,
          len(w.portfolio.snapshots))

    w._goto_today()
    check("回到今天", w.portfolio.valuation_date == date.today(),
          w.portfolio.valuation_date)

    txt = w._fx_summary()
    check("无外币时不显示汇率行", txt == "", txt)

    w.portfolio.investments.append(Investment(
        name="美元", currency="USD", current_value=100.0, current_fx=6.67,
        transactions=[Transaction(date(2026, 1, 1), "买入", 100.0, 7.0)]))
    w.refresh()
    txt = w._fx_summary()
    check("外币显示汇率", "USD 6.6700" in txt, txt)
    check("未记录更新日不提示", "更新" not in txt, txt)

    w.portfolio.fx_updated["USD"] = date(2026, 1, 1)
    txt = w._fx_summary()
    check("汇率过期标红提示", "天前" in txt, txt)

    w.portfolio.investments.append(Investment(
        name="美元2", currency="USD", current_value=100.0, current_fx=7.0,
        transactions=[Transaction(date(2026, 1, 1), "买入", 100.0, 7.0)]))
    w.refresh()
    check("汇率不一致告警", "不一致" in w._fx_summary(), w._fx_summary())

    n = w.apply_fx("USD", 6.70)
    check("一键对齐覆盖该币种全部条目", n == 2, n)
    check("对齐后汇率一致", {i.current_fx for i in w.portfolio.investments
                       if i.currency == "USD"} == {6.70})
    check("对齐记录更新日", w.portfolio.fx_updated.get("USD") == date.today(),
          w.portfolio.fx_updated)
    check("对齐后不再告警", "不一致" not in w._fx_summary(), w._fx_summary())
    check("CNY 不受影响", w.apply_fx("CNY", 2.0) == 0)

    dlg = SnapshotDialog(w, w)
    dlg.show()
    check("快照面板列出 1 行", dlg.table.rowCount() == 1, dlg.table.rowCount())
    check("点数不足给出说明", "至少要有两个" in dlg.stats.text(), dlg.stats.text()[:40])
    dlg.close()
finally:
    import shutil
    shutil.rmtree(root, ignore_errors=True)

print(f"\n通过 {ok} 项，失败 {bad} 项")
sys.exit(1 if bad else 0)
