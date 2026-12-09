"""账本（book）维度回归验证（离屏）

全程只在临时文件上读写，不触碰真实 portfolio.json。
"""

import json
import os
import sys
import tempfile
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtWidgets import QApplication

from investapp.excel_io import export_to_excel, import_from_excel
from investapp.main_window import MainWindow
from investapp.models import Investment, Portfolio, Transaction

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


# ------------------------------------------------------------ 模型
d = {"name": "旧条目", "itype": "股票", "currency": "CNY", "transactions": []}
check("缺 book 字段默认空", Investment.from_dict(d).book == "", Investment.from_dict(d).book)

inv = Investment(name="A", book="股票账", current_value=1000.0, current_fx=1.0,
                 transactions=[Transaction(date(2026, 1, 1), "买入", 1000.0, 1.0)])
check("to_dict 带 book", inv.to_dict().get("book") == "股票账", inv.to_dict().get("book"))
again = Investment.from_dict(inv.to_dict())
check("book 往返一致", again.book == "股票账", again.book)
check("book_label 空值显示未分账本",
      Investment(name="B").book_label == "未分账本",
      Investment(name="B").book_label)

pf = Portfolio([
    Investment(name="A", book="股票账"),
    Investment(name="B", book="美元账"),
    Investment(name="C"),
    Investment(name="D", book="股票账"),
])
check("books 派生去重保序", pf.books == ["股票账", "美元账"], pf.books)
check("books 不含未分账本", "" not in pf.books, pf.books)
check("book_usage 计数", pf.book_usage("股票账") == 2, pf.book_usage("股票账"))
check("has_unnamed_book", pf.has_unnamed_book is True, pf.has_unnamed_book)
check("rename_book 改动条数", pf.rename_book("股票账", "权益账") == 2)
check("rename_book 生效", pf.book_usage("权益账") == 2, pf.books)
check("rename_book 空名不改", pf.rename_book("权益账", "  ") == 0)

# ------------------------------------------------------------ Excel 往返
tmp_xlsx = os.path.join(tempfile.gettempdir(), "wb_books_test.xlsx")
export_to_excel(tmp_xlsx, pf)
back = import_from_excel(tmp_xlsx)
check("Excel 往返保留 book",
      back.find("A").book == "权益账" and back.find("C").book == "",
      [i.book for i in back.investments])
os.remove(tmp_xlsx)

# ------------------------------------------------------------ 界面
tmp = os.path.join(tempfile.gettempdir(), "wb_invest_books_test.json")
if os.path.exists(tmp):
    os.remove(tmp)

app = QApplication([])
w = MainWindow()
w.portfolio = Portfolio()
w.data_path = tmp
w._current = None
w.refresh()

w.portfolio.add_tag("银行")
w.portfolio.investments = [
    Investment(name="招行", itype="股票", book="股票账", current_value=10000.0,
               current_fx=1.0, tags=["银行"],
               transactions=[Transaction(date(2026, 1, 1), "买入", 9000.0, 1.0)]),
    Investment(name="美元理财", itype="理财", currency="USD", book="美元账",
               current_value=1000.0, current_fx=7.0, tags=["银行"],
               transactions=[Transaction(date(2026, 1, 1), "买入", 1000.0, 7.0)]),
    Investment(name="存款", itype="普通存款", current_value=5000.0, current_fx=1.0,
               transactions=[Transaction(date(2026, 1, 1), "存入", 5000.0, 1.0)]),
]
w.refresh()

check("全部账本 3 项", "共 3 项" in w.summary_label.text(), w.summary_label.text())
check("全部账本 列表 3 条", w.active_list.count() == 3, w.active_list.count())
check("账本下拉含两个账本", w.book_combo.count() == 4, w.book_combo.count())

# 标签筛选只影响列表，不改汇总
idx = w.filter_combo.findData("银行")
w.filter_combo.setCurrentIndex(idx)
check("标签筛选 列表 2 条", w.active_list.count() == 2, w.active_list.count())
check("标签筛选 不影响汇总", "共 3 项" in w.summary_label.text(), w.summary_label.text())

w.filter_combo.setCurrentIndex(w.filter_combo.findData(None))
check("清标签筛选 恢复 3 条", w.active_list.count() == 3, w.active_list.count())

# 账本筛选：列表 + 汇总都只看该账本
w.book_combo.setCurrentIndex(w.book_combo.findData("股票账"))
check("账本筛选 列表 1 条", w.active_list.count() == 1, w.active_list.count())
txt = w.summary_label.text()
check("账本筛选 汇总只算该账本", "共 1 项" in txt and "账本·股票账" in txt, txt)

# 新建条目继承当前账本
w.add_investment()
new_inv = w.portfolio.investments[-1]
check("新建条目继承账本", new_inv.book == "股票账", new_inv.book)

# 详情改账本 → 落盘
w.book_edit.setEditText("美元账")
w._commit_book()
check("改账本生效", new_inv.book == "美元账", new_inv.book)
check("改账本后列表更新", w.active_list.count() == 1, w.active_list.count())
with open(tmp, "r", encoding="utf-8") as f:
    saved = json.load(f)
saved_book = [i.get("book") for i in saved["investments"] if i["name"] == new_inv.name]
check("book 写进 JSON", saved_book == ["美元账"], saved_book)

# 重新载入后账本仍在
reload_pf = Portfolio.load_json(tmp)
check("重新载入保留账本", reload_pf.find(new_inv.name).book == "美元账",
      reload_pf.find(new_inv.name).book)
check("重新载入 books 派生正确", set(reload_pf.books) >= {"股票账", "美元账"}, reload_pf.books)

if os.path.exists(tmp):
    os.remove(tmp)

print(f"\n通过 {ok} 项，失败 {bad} 项")
sys.exit(1 if bad else 0)
