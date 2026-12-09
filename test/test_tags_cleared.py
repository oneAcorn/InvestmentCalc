"""标签 / 已清仓列表 回归验证（离屏）

全程只在临时文件上读写，不触碰真实 portfolio.json。
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import os
import tempfile
from datetime import date

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from investapp.main_window import MainWindow, TagManagerDialog, TagSelectDialog
from investapp.models import Investment, Portfolio, Transaction

tmp = os.path.join(tempfile.gettempdir(), "wb_invest_tags_test.json")
if os.path.exists(tmp):
    os.remove(tmp)

app = QApplication([])
w = MainWindow()
w.portfolio = Portfolio()
w.data_path = tmp
w._current = None
w.refresh()
w.resize(1200, 780)
w.show()
app.processEvents()

ok = 0
bad = 0


def check(label, cond, extra=""):
    global ok, bad
    if cond:
        ok += 1
        print(f"  [ok] {label}")
    else:
        bad += 1
        print(f"  [FAIL] {label} {extra}")


# ---------- 标签基础
w.portfolio.add_tag("招商", "#c0392b")
w.portfolio.add_tag("同花顺", "#e67e22")
check("新建两个标签", [t.name for t in w.portfolio.tags] == ["招商", "同花顺"])
check("颜色已保存", w.portfolio.tag_color("招商") == "#c0392b")
check("重名不重复创建", w.portfolio.add_tag("招商").name == "招商" and len(w.portfolio.tags) == 2)

# ---------- 建条目
w.add_investment()
a = w.current_investment()
a.name = "招商中银稳富"
a.current_value = 10000.0
a.tags = ["招商"]
w.add_investment()
b = w.current_investment()
b.name = "同花顺红利ETF"
b.current_value = 5000.0
b.tags = ["同花顺", "招商"]
w.refresh()
app.processEvents()
check("两个条目都在持仓列表", w.active_list.count() == 2 and w.cleared_list.count() == 0)
check("列表标题计数", w.active_title.text() == "投资条目（2）" and w.cleared_title.text() == "已清仓（0）")

# ---------- 标签筛选
w.filter_combo.setCurrentIndex(1)  # 无标签
app.processEvents()
check("筛选“无标签” 为空", w.active_list.count() == 0)
w.filter_combo.setCurrentIndex(2)  # 第一个标签
app.processEvents()
by_tag = {w.filter_combo.itemData(2): w.active_list.count()}
w.filter_combo.setCurrentIndex(0)
app.processEvents()
check("按标签筛选有效", list(by_tag.values()) == [2], str(by_tag))

# ---------- 清仓
a.transactions.append(Transaction(date(2025, 5, 20), "申购", 10000.0, 1.0))
w._select_inv(a)
w.value_spin.setValue(0.0)
w._on_value_editing_finished()
app.processEvents()
check("市值归 0 后进入已清仓", [i.name for i in w.portfolio.cleared] == ["招商中银稳富"])
check("已清仓列表 1 行", w.cleared_list.count() == 1)
check("已清仓条目仍可编辑", w.name_edit.isEnabled() and w.value_spin.isEnabled()
      and w.btn_tx_add.isEnabled() and w.tag_btn.isEnabled())
check("清仓提示可见（仅提示，不锁编辑）", w.cleared_hint.isVisible())
check("持仓列表只剩 1 项", w.active_list.count() == 1)

# ---------- 已清仓条目改回非 0 市值 -> 自动回持仓列表
w._select_inv(a)
app.processEvents()
w.value_spin.setValue(8800.0)
w._on_value_editing_finished()
app.processEvents()
check("市值改回非 0 后自动回到持仓列表",
      a in w.portfolio.active and w.cleared_list.count() == 0,
      str([i.name for i in w.portfolio.active]))
check("回到持仓后选中项仍是它", w.current_investment() is a)

# ---------- 空条目不算清仓
w.add_investment()
c = w.current_investment()
app.processEvents()
check("无交易的空条目留在持仓列表", not c.is_cleared and c in w.portfolio.active)

# ---------- 标签改名 / 删除同步
w.portfolio.update_tag("招商", "招商银行", "#c0392b")
w.refresh()
app.processEvents()
check("改名同步到条目", "招商银行" in b.tags and "招商" not in b.tags)
w.portfolio.remove_tag("同花顺")
w.refresh()
app.processEvents()
check("删除标签后条目上消失", b.tags == ["招商银行"])

# ---------- 保存 / 重载
w._auto_save()
pf2 = Portfolio.load_json(tmp)
check("重载标签", [(t.name) for t in pf2.tags] == ["招商银行"])
check("重载条目标签", pf2.find("同花顺红利ETF").tags == ["招商银行"])

# ---------- 弹窗可实例化
d1 = TagManagerDialog(w, w.portfolio)
d1.show()
app.processEvents()
check("标签管理弹窗有 1 行", d1.listw.count() == 1)
d1.close()
d2 = TagSelectDialog(w, w.portfolio, ["招商银行"])
d2.show()
app.processEvents()
check("标签选择弹窗回填勾选", d2.selected_tags() == ["招商银行"])
d2.close()

# ---------- 滚动后点击必须命中同一行（回归：曾因点击时重建列表导致偏移）
for i in range(6):
    inv = Investment(name=f"清仓{i}", current_value=0.0)
    inv.transactions.append(Transaction(date(2025, 1, 1), "买入", 100.0, 1.0))
    w.portfolio.add(inv)
for i in range(10):
    inv = Investment(name=f"持仓{i}", current_value=1000.0 + i)
    inv.transactions.append(Transaction(date(2025, 1, 1), "买入", 1000.0, 1.0))
    w.portfolio.add(inv)
w._current = None
w.resize(420, 760)
w.refresh()
app.processEvents()


def click_hits(listw, idx, label):
    rect = listw.visualItemRect(listw.item(idx))
    QTest.mouseClick(listw.viewport(), Qt.LeftButton, Qt.NoModifier,
                     QPoint(rect.center().x(), rect.center().y()))
    app.processEvents()
    expected = listw.item(idx).data(Qt.UserRole)
    check(f"点击命中 {label}", w.current_investment() is expected
          and listw.currentRow() == idx)


cl, al = w.cleared_list, w.active_list
click_hits(cl, 0, "已清仓首行")
cl.verticalScrollBar().setValue(cl.verticalScrollBar().maximum())
app.processEvents()
click_hits(cl, cl.count() - 1, "已清仓滚动后末行")
al.verticalScrollBar().setValue(al.verticalScrollBar().maximum())
app.processEvents()
click_hits(al, al.count() - 1, "持仓滚动后末行")
click_hits(al, al.count() - 3, "持仓倒数第3行")
al.verticalScrollBar().setValue(0)
app.processEvents()
click_hits(al, 1, "持仓滚动回顶部")
check("点另一列表会取消前一个选中", cl.currentRow() == -1)

# ---------- 按标签排序
w.portfolio = Portfolio()
for n, c in (("招商", "#c0392b"), ("同花顺", "#e67e22"), ("支付宝", "#2980b9")):
    w.portfolio.add_tag(n, c)
for name, tags in (("A同花顺债", ["同花顺"]), ("B招商银行", ["招商"]), ("C无标签", []),
                   ("D招商+同花顺", ["招商", "同花顺"]), ("E支付宝", ["支付宝"]),
                   ("F招商2", ["招商"])):
    inv = Investment(name=name, current_value=1000.0)
    inv.tags = tags
    inv.transactions.append(Transaction(date(2025, 1, 1), "买入", 1000.0, 1.0))
    w.portfolio.add(inv)
w.sort_tag_check.setChecked(False)
w._current = None
w.refresh()
app.processEvents()


def names(listw):
    return [listw.item(i).data(Qt.UserRole).name for i in range(listw.count())]


check("默认保持录入顺序",
      names(w.active_list) == ["A同花顺债", "B招商银行", "C无标签", "D招商+同花顺",
                               "E支付宝", "F招商2"])

w.sort_tag_check.setChecked(True)
app.processEvents()
check("按标签排序：分组顺序=标签管理顺序，组内保持录入序，无标签最后",
      names(w.active_list) == ["B招商银行", "D招商+同花顺", "F招商2", "A同花顺债",
                               "E支付宝", "C无标签"], str(names(w.active_list)))
check("排序后选中项不丢", w.current_investment() is not None)

w.portfolio.move_tag("支付宝", -2)   # 支付宝提到最前
w.refresh()
app.processEvents()
check("标签上移后分组顺序随之变化",
      names(w.active_list)[0] == "E支付宝", str(names(w.active_list)))
w.portfolio.move_tag("支付宝", 2)    # 移回原位
w.refresh()
app.processEvents()

click_hits(w.active_list, len(names(w.active_list)) - 1, "排序状态下末行")
w.active_list.verticalScrollBar().setValue(0)
app.processEvents()
click_hits(w.active_list, 0, "排序状态下首行")

w.sort_tag_check.setChecked(False)
app.processEvents()
check("关闭排序恢复录入顺序",
      names(w.active_list)[0] == "A同花顺债")

# ---------- 条目内标签左右移 -> 影响按标签排序的分组
w.portfolio = Portfolio()
for n, c in (("招商", "#c0392b"), ("同花顺", "#e67e22"), ("基金", "#2980b9")):
    w.portfolio.add_tag(n, c)
# 录入顺序特意定为 B、C、A：A 换首标签后要跨过 C
specs = [("B", ["招商"]), ("C", ["基金", "招商"]), ("A", ["同花顺", "基金"])]
for name, tags in specs:
    inv = Investment(name=name, current_value=1000.0)
    inv.tags = list(tags)
    inv.transactions.append(Transaction(date(2025, 1, 1), "买入", 1000.0, 1.0))
    w.portfolio.add(inv)
w._current = None
w.sort_tag_check.setChecked(True)
w.refresh()
app.processEvents()
check("分组按第一个标签：招商0 < 同花顺1 < 基金2",
      names(w.active_list) == ["B", "A", "C"], str(names(w.active_list)))

w._select_inv(w.portfolio.find("A"))
app.processEvents()
w._move_current_tag("基金", -1)          # A: 同花顺,基金 -> 基金,同花顺
check("左移后条目内顺序改变", w.portfolio.find("A").tags == ["基金", "同花顺"],
      str(w.portfolio.find("A").tags))
check("第一个标签变了，排序分组随之改变（A 落到基金组、排到 C 之后）",
      names(w.active_list) == ["B", "C", "A"], str(names(w.active_list)))

w._move_current_tag("同花顺", -1)        # 再移回去
check("右移恢复后分组也恢复",
      w.portfolio.find("A").tags == ["同花顺", "基金"]
      and names(w.active_list) == ["B", "A", "C"], str(names(w.active_list)))

# ---------- 选择标签弹窗：顺序即条目顺序
d3 = TagSelectDialog(w, w.portfolio, w.portfolio.find("A").tags)
d3.show()
app.processEvents()
check("弹窗里已选标签排在前面且保持顺序",
      d3._ordered()[:2] == ["同花顺", "基金"] and d3.selected_tags() == ["同花顺", "基金"],
      str(d3._ordered()))
d3.listw.setCurrentRow(1)                # 选中“基金”
d3._move(-1)
check("弹窗上移改变条目顺序", d3.selected_tags() == ["基金", "同花顺"],
      str(d3.selected_tags()))
d3.listw.setCurrentRow(0)
d3._move(1)
check("弹窗下移改变条目顺序", d3.selected_tags() == ["同花顺", "基金"],
      str(d3.selected_tags()))
d3.close()

# ---------- 按标签排序的勾选状态：JSON / Excel 落盘
w.sort_tag_check.setChecked(True)
app.processEvents()
w._auto_save()
pf3 = Portfolio.load_json(tmp)
check("JSON 保存了勾选状态", pf3.sort_by_tag is True)
check("JSON 保存了条目内标签顺序", pf3.find("A").tags == ["同花顺", "基金"])

w4 = MainWindow()
w4.portfolio = Portfolio.load_json(tmp)
w4.data_path = tmp
w4._apply_sort_pref()
check("重新载入后勾选状态回填", w4.sort_tag_check.isChecked() is True)
w4.close()

from investapp.excel_io import export_to_excel, import_from_excel
xlsx = os.path.join(tempfile.gettempdir(), "wb_invest_sort.xlsx")
export_to_excel(xlsx, w.portfolio)
pf_x = import_from_excel(xlsx)
check("Excel 往返保留勾选状态", pf_x.sort_by_tag is True)
check("Excel 往返保留条目内标签顺序", pf_x.find("A").tags == ["同花顺", "基金"])
w.portfolio.sort_by_tag = False
export_to_excel(xlsx, w.portfolio)
check("Excel 往返保留未勾选状态", import_from_excel(xlsx).sort_by_tag is False)
os.path.exists(xlsx) and os.remove(xlsx)

w.close()
if os.path.exists(tmp):
    os.remove(tmp)
print(f"\n通过 {ok} 项，失败 {bad} 项")
raise SystemExit(0 if bad == 0 else 1)
