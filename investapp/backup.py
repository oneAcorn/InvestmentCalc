"""数据文件自动备份：上次保存（.bak）+ 每日归档（backups/）。

设计取舍：
  · .bak  —— 每次保存前把旧文件复制一份，只保留最近一次，用于“刚改错了”的即时回滚。
  · backups/ —— 每天首份保存后的状态归档一份，当天不再覆盖（当日改动靠 .bak 兜底），
                默认保留最近 30 天，用于“上个月是什么样”的回看与恢复。
  · 恢复前先把当前文件另存为 before-restore-*.json，避免恢复动作本身造成二次丢失。
"""
from __future__ import annotations

import os
import shutil
from datetime import date, datetime
from typing import List, Optional, Tuple

BAK_SUFFIX = ".bak"
BACKUP_DIRNAME = "backups"
DEFAULT_KEEP = 30


def backup_dir(path: str) -> str:
    return os.path.join(os.path.dirname(os.path.abspath(path)), BACKUP_DIRNAME)


def make_bak(path: str) -> Optional[str]:
    """把当前文件复制为 <path>.bak（文件存在才做）。返回 .bak 路径或 None。"""
    if not os.path.exists(path):
        return None
    bak = path + BAK_SUFFIX
    try:
        shutil.copy2(path, bak)
        return bak
    except OSError:
        return None


def daily_snapshot(path: str, keep: int = DEFAULT_KEEP,
                   today: Optional[date] = None) -> Optional[str]:
    """把 path 归档到 backups/<name>-YYYY-MM-DD.json；当天已有则跳过（不覆盖）。"""
    today = today or date.today()
    folder = backup_dir(path)
    stem = os.path.splitext(os.path.basename(path))[0]
    target = os.path.join(folder, f"{stem}-{today.isoformat()}.json")
    try:
        os.makedirs(folder, exist_ok=True)
        if not os.path.exists(target):
            shutil.copy2(path, target)
        prune(folder, keep)
        return target
    except OSError:
        return None


def prune(folder: str, keep: int) -> List[str]:
    """只保留最新的 keep 份归档；返回被删除的文件列表。"""
    if keep <= 0 or not os.path.isdir(folder):
        return []
    files = [os.path.join(folder, f) for f in os.listdir(folder)
             if f.lower().endswith(".json")]
    files.sort(key=lambda p: (os.path.getmtime(p), p))
    removed: List[str] = []
    for p in files[:-keep]:
        try:
            os.remove(p)
            removed.append(p)
        except OSError:
            pass
    return removed


def list_backups(path: str) -> List[Tuple[str, float]]:
    """.bak 与 backups/*.json 合并，按修改时间倒序（越新越靠前）。"""
    out: List[Tuple[str, float]] = []
    bak = path + BAK_SUFFIX
    if os.path.exists(bak):
        out.append((bak, os.path.getmtime(bak)))
    folder = backup_dir(path)
    if os.path.isdir(folder):
        for f in os.listdir(folder):
            if f.lower().endswith(".json"):
                p = os.path.join(folder, f)
                try:
                    out.append((p, os.path.getmtime(p)))
                except OSError:
                    continue
    out.sort(key=lambda x: x[1], reverse=True)
    return out


def restore(backup_path: str, target: str) -> Optional[str]:
    """用备份覆盖目标文件；先把当前文件另存为 before-restore-*.json 并返回该路径。"""
    safety = None
    if os.path.exists(target):
        folder = backup_dir(target)
        os.makedirs(folder, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        safety = os.path.join(folder, f"before-restore-{stamp}.json")
        shutil.copy2(target, safety)
    shutil.copy2(backup_path, target)
    return safety
