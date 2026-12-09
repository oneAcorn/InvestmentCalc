"""自动备份回归验证（离屏）

覆盖 .bak、每日归档、保留份数、恢复与界面 _auto_save 挂钩。
全程只在临时目录读写。
"""

import json
import os
import shutil
import sys
import tempfile
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtWidgets import QApplication

from investapp.backup import (backup_dir, daily_snapshot, list_backups,
                              make_bak, prune, restore)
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


def write_json(path, name):
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"investments": [{"name": name}]}, f, ensure_ascii=False)


def read_name(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)["investments"][0]["name"]


root = tempfile.mkdtemp(prefix="wb_backup_")
try:
    data = os.path.join(root, "portfolio.json")

    # ---- make_bak ----
    check("无文件时不生成 .bak", make_bak(data) is None)
    write_json(data, "第一版")
    bak = make_bak(data)
    check("生成 .bak", bak == data + ".bak" and os.path.exists(bak), bak)
    check(".bak 内容与源一致", read_name(bak) == "第一版", read_name(bak))

    write_json(data, "第二版")
    make_bak(data)
    check(".bak 覆盖为上一版", read_name(bak) == "第二版", read_name(bak))

    # ---- daily_snapshot ----
    snap = daily_snapshot(data, keep=30, today=date(2026, 12, 9))
    check("生成当日归档", snap is not None and os.path.exists(snap), snap)
    check("归档文件名带日期", os.path.basename(snap) == "portfolio-2026-12-09.json",
          os.path.basename(snap))
    check("归档目录在数据旁", backup_dir(data) == os.path.join(root, "backups"),
          backup_dir(data))

    write_json(data, "第三版")
    same = daily_snapshot(data, keep=30, today=date(2026, 12, 9))
    check("当日归档不覆盖", same == snap and read_name(snap) == "第二版", read_name(snap))

    # ---- prune 保留份数 ----
    folder = backup_dir(data)
    for i in range(1, 6):
        p = os.path.join(folder, f"portfolio-2026-11-0{i}.json")
        write_json(p, f"旧{i}")
        os.utime(p, (1_700_000_000 + i, 1_700_000_000 + i))
    removed = prune(folder, keep=3)
    left = sorted(f for f in os.listdir(folder) if f.endswith(".json"))
    check("prune 删掉多余归档", len(removed) == 3, removed)
    check("prune 保留最新 3 份", len(left) == 3, left)

    # ---- list_backups 排序 ----
    items = list_backups(data)
    check("list_backups 含 .bak", any(p.endswith(".bak") for p, _ in items), items)
    check("list_backups 按时间倒序", all(items[i][1] >= items[i + 1][1]
                                     for i in range(len(items) - 1)),
          [os.path.basename(p) for p, _ in items])

    # ---- restore ----
    write_json(data, "当前版")
    safety = restore(bak, data)
    check("恢复后内容来自备份", read_name(data) == "第二版", read_name(data))
    check("恢复前另存 before-restore",
          safety is not None and os.path.exists(safety)
          and read_name(safety) == "当前版",
          safety)
finally:
    shutil.rmtree(root, ignore_errors=True)

# ---- 界面：_auto_save 挂钩 ----
root2 = tempfile.mkdtemp(prefix="wb_backup_ui_")
tmp = os.path.join(root2, "portfolio.json")
try:
    app = QApplication([])
    w = MainWindow()
    w.portfolio = Portfolio([Investment(
        name="旧名", itype="股票", current_value=1000.0, current_fx=1.0,
        transactions=[Transaction(date(2026, 1, 1), "买入", 1000.0, 1.0)])])
    w.data_path = tmp
    w._current = None
    w._auto_save()

    check("首次保存不留 .bak", not os.path.exists(tmp + ".bak"))
    check("首次保存生成当日归档", os.path.isdir(backup_dir(tmp))
          and len([f for f in os.listdir(backup_dir(tmp)) if f.endswith(".json")]) == 1)

    w.portfolio.investments[0].name = "新名"
    w._auto_save()
    check("第二次保存留下上一版 .bak", os.path.exists(tmp + ".bak"))
    check(".bak 是修改前的内容", read_name(tmp + ".bak") == "旧名", read_name(tmp + ".bak"))
    check("当日归档仍是最早一份", read_name(tmp + ".bak") != read_name(tmp)
          and len([f for f in os.listdir(backup_dir(tmp)) if f.endswith(".json")]) == 1)
    check("主文件已是新内容", read_name(tmp) == "新名", read_name(tmp))
finally:
    shutil.rmtree(root2, ignore_errors=True)

print(f"\n通过 {ok} 项，失败 {bad} 项")
sys.exit(1 if bad else 0)
