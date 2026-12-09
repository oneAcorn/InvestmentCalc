"""UI 选择/删除/交易归属 回归验证（离屏）

注意：全程只在临时文件上读写，绝不触碰真实的 portfolio.json。
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import os
import tempfile
from datetime import date

from PySide6.QtWidgets import QApplication

from investapp.main_window import MainWindow
from investapp.models import Portfolio, Transaction

pf = os.path.join(tempfile.gettempdir(), "wb_invest_ui_test.json")
if os.path.exists(pf):
    os.remove(pf)

app = QApplication([])
w = MainWindow()
w.portfolio = Portfolio()          # 丢弃自动载入的真实数据
w.data_path = pf                   # 自动保存写到临时文件
w._current = None
w.refresh()
w.show()

w.add_investment()
w.add_investment()
w.portfolio.investments[0].name = "A甲"
w.portfolio.investments[1].name = "B乙"
w.portfolio.investments[0].current_value = 100.0  # 有市值 -> 留在持仓列表
w.portfolio.investments[0].transactions.append(Transaction(date(2024, 1, 1), "买入", 100, 1.0))
w.portfolio.investments[1].current_value = 200.0
w.portfolio.investments[1].transactions.append(Transaction(date(2024, 2, 1), "买入", 200, 1.0))
w.refresh()
app.processEvents()

# 1. 选中第二个条目 -> 交易表应显示乙的1行
w.active_list.setCurrentRow(1)
app.processEvents()
print("sel1:", w.current_investment().name, "rows:", w.tx_table.rowCount())

# 2. 选中第二个条目后添加交易 -> 应加到乙
w.portfolio.investments[1].transactions.append(Transaction(date(2024, 3, 1), "分红", 50, 1.0))
w._save_and_refresh()
app.processEvents()
print("cnt A/B:", len(w.portfolio.investments[0].transactions),
      len(w.portfolio.investments[1].transactions))

# 3. 切换条目 -> 交易表跟随变化
w.active_list.setCurrentRow(0)
app.processEvents()
print("sel2:", w.current_investment().name, "rows:", w.tx_table.rowCount())
w.active_list.setCurrentRow(1)
app.processEvents()
print("sel3:", w.current_investment().name, "rows:", w.tx_table.rowCount())

# 4. 选中乙再删除 -> 应删乙
target = w.current_investment().name
w.portfolio.remove(w.current_investment())
w._save_and_refresh()
app.processEvents()
print("deleted:", target, "remaining:", [i.name for i in w.portfolio.investments])
print("sel_after:", w.current_investment().name if w.current_investment() else None)

if os.path.exists(pf):
    os.remove(pf)
w.close()