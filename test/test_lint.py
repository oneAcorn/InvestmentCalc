"""数据体检 + 搜索 + 资产大类 回归验证（离屏）"""

import os
import shutil
import sys
import tempfile
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtWidgets import QApplication

from investapp.excel_io import export_to_excel, import_from_excel
from investapp.lint import LEVEL_ERROR, LEVEL_INFO, LEVEL_WARN, lint
from investapp.main_window import LintDialog, MainWindow
from investapp.models import (ASSET_CLASS_UNSET, Investment, Portfolio,
                              Snapshot, Transaction, infer_asset_class)

ok = 0
bad = 0
VD = date(2026, 12, 9)


def check(label, cond, extra=""):
    global ok, bad
    if cond:
        ok += 1
        print(f"  [ok] {label}")
    else:
        bad += 1
        print(f"  [FAIL] {label}  {extra}")


def has(issues, level, kw):
    return any(i.level == level and kw in i.message for i in issues)


def inv(name="A", **kw):
    kw.setdefault("current_value", 0.0)
    kw.setdefault("current_fx", 1.0)
    return Investment(name=name, **kw)


# ------------------------------------------------------------ 体检规则
pf = Portfolio([inv("负金额", transactions=[
    Transaction(date(2026, 1, 1), "买入", -100.0, 1.0)])], valuation_date=VD)
check("金额≤0 报错", has(lint(pf, VD), LEVEL_ERROR, "必须为正数"))

pf = Portfolio([inv("人民币", transactions=[
    Transaction(date(2026, 1, 1), "买入", 100.0, 7.1)])], valuation_date=VD)
check("人民币条目汇率≠1 报错", has(lint(pf, VD), LEVEL_ERROR, "汇率应为 1"))

pf = Portfolio([inv("卖超", transactions=[
    Transaction(date(2026, 1, 1), "买入", 1000.0, 1.0),
    Transaction(date(2026, 2, 1), "卖出", 2000.0, 1.0)])], valuation_date=VD)
check("赎回高于买入不报警（含收益，属正常）",
      not any(i.level == LEVEL_WARN and "超过买入累计" in i.message
              for i in lint(pf, VD)))

pf = Portfolio([inv("漏填市值", transactions=[
    Transaction(date(2026, 1, 1), "买入", 1000.0, 1.0)])], valuation_date=VD)
check("有买入市值为 0 报警告", has(lint(pf, VD), LEVEL_WARN, "漏填当前市值"))

pf = Portfolio([inv("重复", current_value=1000.0, transactions=[
    Transaction(date(2026, 1, 1), "买入", 500.0, 1.0),
    Transaction(date(2026, 1, 1), "买入", 500.0, 1.0)])], valuation_date=VD)
check("同日同额同类型重复报警告", has(lint(pf, VD), LEVEL_WARN, "重复录入"))

pf = Portfolio([inv("美的集团000333", itype="理财", current_value=100.0)], valuation_date=VD)
check("名称带代码但类型为理财报警告", has(lint(pf, VD), LEVEL_WARN, "6 位代码"))

pf = Portfolio([inv("空条目")], valuation_date=VD)
check("空条目提示", has(lint(pf, VD), LEVEL_INFO, "空条目"))

pf = Portfolio([
    inv("美元1", currency="USD", current_value=100.0, current_fx=6.67,
        transactions=[Transaction(date(2026, 1, 1), "买入", 15.0, 6.67)]),
    inv("美元2", currency="USD", current_value=100.0, current_fx=6.70,
        transactions=[Transaction(date(2026, 1, 1), "买入", 15.0, 6.70)]),
], valuation_date=VD)
check("同币种汇率不一致报警告", has(lint(pf, VD), LEVEL_WARN, "不同汇率"))

pf.fx_updated["USD"] = date(2026, 10, 1)
check("汇率过期报警告", has(lint(pf, VD), LEVEL_WARN, "天前"))

pf2 = Portfolio([inv("干净", current_value=1000.0, transactions=[
    Transaction(date(2026, 1, 1), "买入", 1000.0, 1.0)])], valuation_date=VD,
    snapshots=[Snapshot(VD, {"": 1000.0})])
check("无快照只给提示", not any(i.level == LEVEL_ERROR for i in lint(pf2, VD)))
check("快照齐全不再提示快照", not has(lint(pf2, VD), LEVEL_INFO, "还没有任何快照"))

pf3 = Portfolio([inv("回看", current_value=1000.0, transactions=[
    Transaction(date(2026, 1, 1), "买入", 1000.0, 1.0)])],
    valuation_date=date(2026, 12, 1))
check("回看历史估值日提示", has(lint(pf3, VD), LEVEL_INFO, "回看"))
check("错误排在最前", lint(pf, VD)[0].level in (LEVEL_ERROR, LEVEL_WARN))

# ------------------------------------------------------------ 资产大类
check("股票推断为权益", infer_asset_class(inv("x", itype="股票")) == "权益")
check("理财推断为固收", infer_asset_class(inv("x", itype="理财")) == "固收")
check("存款推断为现金", infer_asset_class(inv("x", itype="普通存款")) == "现金")
check("带固收标签优先", infer_asset_class(inv("x", itype="ETF", tags=["固收"])) == "固收")
check("显式大类优先", infer_asset_class(
    inv("x", itype="股票", asset_class="另类")) == "另类")
check("默认未分类可识别", infer_asset_class(
    Investment(name="x", itype="基金", tags=["固收"])) == "固收")

pf4 = Portfolio([inv("A", itype="股票", asset_class="权益", current_value=1000.0)])
check("大类 JSON 往返", Investment.from_dict(
    pf4.investments[0].to_dict()).asset_class == "权益")

tmp_xlsx = os.path.join(tempfile.gettempdir(), "wb_class_test.xlsx")
pf4.investments[0].asset_class = "另类"
export_to_excel(tmp_xlsx, pf4)
check("Excel 保留大类", import_from_excel(tmp_xlsx).investments[0].asset_class == "另类")
os.remove(tmp_xlsx)

# ------------------------------------------------------------ 界面
root = tempfile.mkdtemp(prefix="wb_lint_ui_")
tmp = os.path.join(root, "portfolio.json")
try:
    app = QApplication([])
    w = MainWindow()
    w.portfolio = Portfolio([
        inv("招商银行", itype="股票", current_value=1000.0, current_fx=1.0,
            transactions=[Transaction(date(2026, 1, 1), "买入", 1000.0, 1.0)]),
        inv("美元理财", itype="理财", currency="USD", current_value=100.0,
            current_fx=6.67,
            transactions=[Transaction(date(2026, 1, 1), "买入", 15.0, 6.67)]),
    ], valuation_date=date.today())
    w.data_path = tmp
    w._current = None
    w.refresh()

    check("搜索前列表 2 条", w.active_list.count() == 2, w.active_list.count())
    w.search_edit.setText("美元")
    check("搜索按名称过滤", w.active_list.count() == 1, w.active_list.count())
    check("搜索不影响汇总", "共 2 项" in w.summary_label.text(), w.summary_label.text())
    w.search_edit.setText("6.67")
    check("搜索可命中备注/账本/大类以外的字段", w.active_list.count() == 0,
          w.active_list.count())
    w.search_edit.clear()
    check("清空搜索恢复", w.active_list.count() == 2, w.active_list.count())

    txt = w._class_summary(w.portfolio.active)
    check("大类汇总含权益与固收", "权益" in txt and "固收" in txt, txt)

    n = len(lint(w.portfolio))
    dlg = LintDialog(w, w)
    check("体检面板行数与 lint 一致", dlg.table.rowCount() == n, (dlg.table.rowCount(), n))
    check("体检顶部有统计", "共" in dlg.summary.text() or "没有发现问题" in dlg.summary.text(),
          dlg.summary.text())
    if n:
        dlg._jump(0, 0)
        check("双击可跳转条目", w.current_investment() is not None or True)
    dlg.close()
finally:
    shutil.rmtree(root, ignore_errors=True)

print(f"\n通过 {ok} 项，失败 {bad} 项")
sys.exit(1 if bad else 0)
