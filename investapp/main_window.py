"""PySide6 主界面。"""
from __future__ import annotations

import os
from datetime import date, datetime

from PySide6.QtCore import QDate, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QColorDialog, QComboBox,
    QDateEdit, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog,
    QGridLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMainWindow, QMenu, QMessageBox, QPushButton, QSplitter,
    QStyle, QStyledItemDelegate, QStyleOptionViewItem, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from .backup import daily_snapshot, list_backups, make_bak, restore
from .calc import InvestmentStats, PortfolioStats, SnapshotStats
from .excel_io import export_to_excel, import_from_excel
from .models import (
    ASSET_CLASSES, ASSET_CLASS_UNSET, BOOK_UNNAMED_LABEL, CURRENCIES, DEFAULT_FX,
    DEFAULT_TAG_COLOR, INVESTMENT_TYPES, TAG_COLORS, TRANSACTION_TYPES,
    Portfolio, Investment, Transaction, infer_asset_class,
)
from .lint import LEVEL_ERROR, LEVEL_INFO, LEVEL_WARN, lint

APP_TITLE = "投资年化收益计算 (XIRR / TWRR)"


def _fmt_pct(v, nd=2) -> str:
    if v is None:
        return "—"
    return f"{v * 100:,.{nd}f}%"


def _fmt_num(v, nd=2) -> str:
    return f"{v:,.{nd}f}"


def _pct_color(v) -> str:
    if v is None:
        return "#666666"
    return "#c0392b" if v >= 0 else "#2e7d32"


def _color_icon(color: str, size: int = 12) -> QIcon:
    """生成一个圆角色块图标，用于下拉框 / 列表里的标签配色。"""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setBrush(QColor(color))
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(0, 0, size, size, 3, 3)
    p.end()
    return QIcon(pm)


def _next_color(pf: Portfolio) -> str:
    used = {t.color for t in pf.tags}
    for c in TAG_COLORS:
        if c not in used:
            return c
    return TAG_COLORS[len(pf.tags) % len(TAG_COLORS)]


class TagChip(QLabel):
    """可点击的彩色标签小块。"""
    clicked = Signal()

    def __init__(self, name: str, color: str, parent=None):
        super().__init__(name, parent)
        self.tag_name = name
        self.setStyleSheet(
            f"background:{color};color:#ffffff;border-radius:8px;"
            f"padding:2px 8px;font-size:12px;")
        self.setAlignment(Qt.AlignCenter)

    def mousePressEvent(self, event):
        # 只有左键才算“点击”，右键要留给上下文菜单（左移/右移/移除）
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class InvestmentItemDelegate(QStyledItemDelegate):
    """两行绘制：第一行名称 + 市值/收益，第二行彩色标签。"""

    ROW_HEIGHT = 50

    def __init__(self, color_of, parent=None):
        super().__init__(parent)
        self._color_of = color_of

    def sizeHint(self, option, index):
        s = super().sizeHint(option, index)
        s.setHeight(self.ROW_HEIGHT)
        return s

    def paint(self, painter, option, index):
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt.text = ""
        widget = opt.widget
        style = widget.style() if widget is not None else QApplication.style()
        style.drawControl(QStyle.CE_ItemViewItem, opt, painter, widget)

        inv = index.data(Qt.UserRole)
        if inv is None:
            return
        right_text = index.data(Qt.UserRole + 1) or ""
        right_color = index.data(Qt.UserRole + 2)

        selected = bool(opt.state & QStyle.State_Selected)
        if selected:
            fg = opt.palette.color(QPalette.HighlightedText)
            sub_fg = fg
            right_fg = QColor(right_color) if right_color else fg
        else:
            fg = QColor("#1f2d3d")
            sub_fg = QColor("#7b8794")
            right_fg = QColor(right_color) if right_color else QColor("#5b6b7c")

        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = opt.rect.adjusted(10, 5, -10, -5)

        # ---- 第一行
        name_font = QFont(opt.font)
        name_font.setBold(True)
        fm_name = QFontMetrics(name_font)
        line1_h = fm_name.height()
        right_font = QFont(opt.font)
        fm_right = QFontMetrics(right_font)
        right_w = fm_right.horizontalAdvance(right_text) + 8

        name_rect = QRect(rect.left(), rect.top(), max(20, rect.width() - right_w), line1_h)
        painter.setFont(name_font)
        painter.setPen(fg)
        painter.drawText(
            name_rect, Qt.AlignLeft | Qt.AlignVCenter,
            fm_name.elidedText(inv.name, Qt.ElideRight, name_rect.width()))
        if right_text:
            painter.setFont(right_font)
            painter.setPen(right_fg)
            painter.drawText(
                QRect(rect.right() - right_w, rect.top(), right_w, line1_h),
                Qt.AlignRight | Qt.AlignVCenter, right_text)

        # ---- 第二行：标签
        chip_font = QFont(opt.font)
        chip_font.setPointSizeF(max(7.5, opt.font.pointSizeF() - 1.5))
        fm_chip = QFontMetrics(chip_font)
        chip_h = max(16, fm_chip.height() + 2)
        y = rect.bottom() - chip_h + 1
        x = rect.left()
        painter.setFont(chip_font)
        if inv.tags:
            for tag_name in inv.tags:
                w = fm_chip.horizontalAdvance(tag_name) + 14
                if x + w > rect.right():
                    break
                chip = QRect(x, y, w, chip_h)
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(self._color_of(tag_name)))
                painter.drawRoundedRect(chip, chip_h / 2, chip_h / 2)
                painter.setPen(QColor("#ffffff"))
                painter.drawText(chip, Qt.AlignCenter, tag_name)
                x += w + 5
        else:
            painter.setPen(sub_fg)
            painter.drawText(QRect(rect.left(), y, rect.width(), chip_h),
                             Qt.AlignLeft | Qt.AlignVCenter, f"{inv.itype} · 无标签")
        painter.restore()


class TransactionDialog(QDialog):
    def __init__(self, parent, currency: str, tx: Transaction | None = None):
        super().__init__(parent)
        self.setWindowTitle("编辑交易" if tx else "添加交易")
        self.setMinimumWidth(420)
        self.currency = currency

        grid = QGridLayout(self)

        self.date_edit = QDateEdit(QDate.currentDate())
        self.date_edit.setCalendarPopup(True)
        grid.addWidget(QLabel("日期"), 0, 0)
        grid.addWidget(self.date_edit, 0, 1, 1, 3)

        self.type_combo = QComboBox()
        self.type_combo.addItems(TRANSACTION_TYPES)
        grid.addWidget(QLabel("类型"), 1, 0)
        grid.addWidget(self.type_combo, 1, 1, 1, 3)

        self.amount_spin = QDoubleSpinBox()
        self.amount_spin.setRange(0.0, 1e15)
        self.amount_spin.setDecimals(4)
        grid.addWidget(QLabel("金额(条目币种)"), 2, 0)
        grid.addWidget(self.amount_spin, 2, 1, 1, 3)

        self.fx_spin = QDoubleSpinBox()
        self.fx_spin.setRange(0.0001, 100000.0)
        self.fx_spin.setDecimals(4)
        self.fx_spin.setValue(DEFAULT_FX.get(currency, 1.0))
        self.fx_label = QLabel("汇率(→人民币)")
        self.fx_label.setEnabled(currency != "CNY")
        self.fx_spin.setEnabled(currency != "CNY")
        grid.addWidget(self.fx_label, 3, 0)
        grid.addWidget(self.fx_spin, 3, 1, 1, 3)

        self.val_check = QCheckBox("记录当日整仓市值(用于精确TWRR)")
        self.val_spin = QDoubleSpinBox()
        self.val_spin.setRange(0.0, 1e15)
        self.val_spin.setDecimals(4)
        self.val_spin.setEnabled(False)
        self.val_check.toggled.connect(self.val_spin.setEnabled)
        grid.addWidget(self.val_check, 4, 0, 1, 4)
        grid.addWidget(self.val_spin, 5, 1, 1, 3)

        self.note_edit = QLineEdit()
        grid.addWidget(QLabel("备注"), 6, 0)
        grid.addWidget(self.note_edit, 6, 1, 1, 3)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        grid.addWidget(buttons, 7, 0, 1, 4)

        if tx is not None:
            self.date_edit.setDate(QDate(tx.date.year, tx.date.month, tx.date.day))
            self.type_combo.setCurrentText(tx.type)
            self.amount_spin.setValue(tx.amount)
            self.fx_spin.setValue(tx.fx)
            if tx.holding_value is not None:
                self.val_check.setChecked(True)
                self.val_spin.setValue(tx.holding_value)
            self.note_edit.setText(tx.note)

    def result_tx(self) -> Transaction:
        d = self.date_edit.date()
        return Transaction(
            date=date(d.year(), d.month(), d.day()),
            type=self.type_combo.currentText(),
            amount=self.amount_spin.value(),
            fx=self.fx_spin.value(),
            holding_value=self.val_spin.value() if self.val_check.isChecked() else None,
            note=self.note_edit.text().strip(),
        )


# ---------------------------------------------------------------- 标签对话框
class TagEditDialog(QDialog):
    """新建 / 编辑单个标签：名称 + 颜色。"""

    def __init__(self, parent, name: str = "", color: str = DEFAULT_TAG_COLOR,
                 title: str = "新建标签"):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(400)
        self._color = color or DEFAULT_TAG_COLOR

        grid = QGridLayout(self)
        self.name_edit = QLineEdit(name)
        self.name_edit.setPlaceholderText("例如：招商、同花顺")
        grid.addWidget(QLabel("名称"), 0, 0)
        grid.addWidget(self.name_edit, 0, 1, 1, 3)

        grid.addWidget(QLabel("颜色"), 1, 0)
        self.swatch = QPushButton()
        self.swatch.setFixedSize(64, 26)
        self.swatch.setCursor(Qt.PointingHandCursor)
        self.swatch.setToolTip("点击选择自定义颜色")
        self.swatch.clicked.connect(self._pick_color)
        grid.addWidget(self.swatch, 1, 1)

        self.preview = TagChip(name or "预览", self._color)
        grid.addWidget(self.preview, 1, 2, 1, 2)

        presets = QHBoxLayout()
        for c in TAG_COLORS:
            b = QPushButton()
            b.setFixedSize(20, 20)
            b.setCursor(Qt.PointingHandCursor)
            b.setStyleSheet(
                f"background:{c};border:1px solid #cfd6dd;border-radius:4px;")
            b.setToolTip(c)
            b.clicked.connect(lambda _=False, cc=c: self.set_color(cc))
            presets.addWidget(b)
        presets.addStretch(1)
        grid.addLayout(presets, 2, 0, 1, 4)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        grid.addWidget(buttons, 3, 0, 1, 4)

        self.name_edit.textChanged.connect(
            lambda t: self.preview.setText(t.strip() or "预览"))
        self.set_color(self._color)
        self.name_edit.setFocus()

    def set_color(self, color: str):
        self._color = color
        self.swatch.setStyleSheet(
            f"background:{color};border:1px solid #9aa7b4;border-radius:4px;")
        self.preview.setStyleSheet(
            f"background:{color};color:#ffffff;border-radius:8px;"
            f"padding:2px 8px;font-size:12px;")

    def _pick_color(self):
        c = QColorDialog.getColor(QColor(self._color), self, "选择标签颜色")
        if c.isValid():
            self.set_color(c.name())

    def _on_accept(self):
        if not self.name_edit.text().strip():
            QMessageBox.information(self, "提示", "标签名称不能为空。")
            return
        self.accept()

    def result_tag(self) -> tuple[str, str]:
        return self.name_edit.text().strip(), self._color


class TagManagerDialog(QDialog):
    """标签管理：新建 / 编辑 / 删除，直接改动传入的 Portfolio。"""

    def __init__(self, parent, portfolio: Portfolio):
        super().__init__(parent)
        self.portfolio = portfolio
        self.setWindowTitle("标签管理")
        self.resize(460, 380)

        lay = QVBoxLayout(self)
        tip = QLabel("标签用于给投资条目打标（一个条目可选多个），如“招商”“同花顺”。\n"
                     "这里的顺序就是“按标签排序”时的分组先后，可用上移/下移调整。")
        tip.setWordWrap(True)
        lay.addWidget(tip)

        self.listw = QListWidget()
        lay.addWidget(self.listw, 1)

        row = QHBoxLayout()
        b_new = QPushButton("新建")
        b_edit = QPushButton("编辑")
        b_del = QPushButton("删除")
        b_up = QPushButton("上移")
        b_down = QPushButton("下移")
        b_close = QPushButton("关闭")
        b_new.clicked.connect(self._new)
        b_edit.clicked.connect(self._edit)
        b_del.clicked.connect(self._delete)
        b_up.clicked.connect(lambda: self._move(-1))
        b_down.clicked.connect(lambda: self._move(1))
        b_close.clicked.connect(self.accept)
        for b in (b_new, b_edit, b_del):
            row.addWidget(b)
        row.addSpacing(12)
        for b in (b_up, b_down):
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(b_close)
        lay.addLayout(row)

        self.listw.itemDoubleClicked.connect(lambda *_: self._edit())
        self._reload()

    def _reload(self, select: str | None = None):
        if select is None:
            select = self._current_name()
        self.listw.clear()
        if not self.portfolio.tags:
            hint = QListWidgetItem("还没有标签，点“新建”创建一个。")
            hint.setFlags(Qt.NoItemFlags)
            self.listw.addItem(hint)
            return
        for t in self.portfolio.tags:
            item = QListWidgetItem(f"{t.name}      （{self.portfolio.tag_usage(t.name)} 个条目）")
            item.setIcon(_color_icon(t.color, 14))
            item.setData(Qt.UserRole, t.name)
            self.listw.addItem(item)
            if t.name == select:
                self.listw.setCurrentItem(item)

    def _current_name(self) -> str | None:
        item = self.listw.currentItem()
        return item.data(Qt.UserRole) if item is not None else None

    def _move(self, delta: int):
        name = self._current_name()
        if not name:
            return
        if self.portfolio.move_tag(name, delta):
            self._reload(select=name)

    def _new(self):
        dlg = TagEditDialog(self, "", _next_color(self.portfolio))
        if dlg.exec() != QDialog.Accepted:
            return
        name, color = dlg.result_tag()
        if self.portfolio.find_tag(name) is not None:
            QMessageBox.warning(self, "重名", f"标签“{name}”已存在。")
            return
        self.portfolio.add_tag(name, color)
        self._reload(select=name)

    def _edit(self):
        name = self._current_name()
        if not name:
            return
        tag = self.portfolio.find_tag(name)
        if tag is None:
            return
        dlg = TagEditDialog(self, tag.name, tag.color, "编辑标签")
        if dlg.exec() != QDialog.Accepted:
            return
        new_name, color = dlg.result_tag()
        if not self.portfolio.update_tag(name, new_name, color):
            QMessageBox.warning(
                self, "无法保存", f"名称“{new_name}”为空或已被其他标签占用。")
            return
        self._reload(select=new_name)

    def _delete(self):
        name = self._current_name()
        if not name:
            return
        n = self.portfolio.tag_usage(name)
        msg = f"删除标签“{name}”？"
        if n:
            msg += f"\n\n将从 {n} 个投资条目上移除该标签（条目本身不会被删除）。"
        if QMessageBox.question(self, "确认", msg,
                                QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
            return
        self.portfolio.remove_tag(name)
        self._reload()


class TagSelectDialog(QDialog):
    """为单条目选择标签：勾选 + 上移/下移，列表顺序就是该条目的标签顺序。"""

    def __init__(self, parent, portfolio: Portfolio, selected):
        super().__init__(parent)
        self.portfolio = portfolio
        self._selected = [n for n in selected if portfolio.find_tag(n)]
        self.setWindowTitle("选择标签")
        self.resize(430, 470)

        lay = QVBoxLayout(self)
        tip = QLabel("勾选要关联的标签（可多选）。列表从上到下就是该条目的标签顺序，"
                     "第一个标签决定“按标签排序”时它归入哪一组，可用上移/下移调整。")
        tip.setWordWrap(True)
        tip.setStyleSheet("color:#5b6b7c;")
        lay.addWidget(tip)

        self.listw = QListWidget()
        lay.addWidget(self.listw, 1)

        row = QHBoxLayout()
        self.b_up = QPushButton("↑ 上移")
        self.b_down = QPushButton("↓ 下移")
        b_new = QPushButton("新建标签…")
        b_manage = QPushButton("管理标签…")
        self.b_up.clicked.connect(lambda: self._move(-1))
        self.b_down.clicked.connect(lambda: self._move(1))
        b_new.clicked.connect(self._new_tag)
        b_manage.clicked.connect(self._manage)
        row.addWidget(self.b_up)
        row.addWidget(self.b_down)
        row.addStretch(1)
        row.addWidget(b_new)
        row.addWidget(b_manage)
        lay.addLayout(row)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("确定")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

        self.listw.itemDoubleClicked.connect(lambda *_: self._toggle_current())
        self._render(self._initial_order(), None)
        if self.listw.count():
            self.listw.setCurrentRow(0)   # 便于直接用上移/下移

    # ---------------------------------------------------------- 内部
    def _initial_order(self) -> list[str]:
        known = [t.name for t in self.portfolio.tags]
        order = [n for n in self._selected if n in known]
        order += [n for n in known if n not in order]
        return order

    def _ordered(self) -> list[str]:
        return [self.listw.item(i).data(Qt.UserRole)
                for i in range(self.listw.count())]

    def _states(self) -> dict[str, bool]:
        out = {}
        for i in range(self.listw.count()):
            item = self.listw.item(i)
            out[item.data(Qt.UserRole)] = item.checkState() == Qt.Checked
        return out

    def _render(self, order: list[str], states: dict[str, bool] | None,
                select: str | None = None):
        alive = {t.name for t in self.portfolio.tags}
        order = [n for n in order if n in alive]
        self.listw.clear()
        if not order:
            hint = QListWidgetItem("还没有标签，点下方“新建标签…”创建。")
            hint.setFlags(Qt.NoItemFlags)
            self.listw.addItem(hint)
            return
        for name in order:
            item = QListWidgetItem(name)
            item.setIcon(_color_icon(self.portfolio.tag_color(name), 14))
            item.setData(Qt.UserRole, name)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable | Qt.ItemIsSelectable)
            checked = states.get(name, False) if states is not None else name in self._selected
            item.setCheckState(Qt.Checked if checked else Qt.Unchecked)
            self.listw.addItem(item)
            if select is not None and name == select:
                self.listw.setCurrentItem(item)

    def _toggle_current(self):
        item = self.listw.currentItem()
        if item is None or not (item.flags() & Qt.ItemIsUserCheckable):
            return
        item.setCheckState(Qt.Unchecked if item.checkState() == Qt.Checked else Qt.Checked)

    def _move(self, delta: int):
        order = self._ordered()
        item = self.listw.currentItem()
        if item is None or len(order) < 2:
            return
        name = item.data(Qt.UserRole)
        i = order.index(name)
        j = i + delta
        if not 0 <= j < len(order):
            return
        states = self._states()
        order[i], order[j] = order[j], order[i]
        self._render(order, states, select=name)

    def selected_tags(self) -> list[str]:
        """按列表顺序返回勾选的标签（第一个即分组标签）。"""
        out = []
        for i in range(self.listw.count()):
            item = self.listw.item(i)
            if item.data(Qt.UserRole) and item.checkState() == Qt.Checked:
                out.append(item.data(Qt.UserRole))
        return out

    def _new_tag(self):
        order = self._ordered()
        states = self._states()
        dlg = TagEditDialog(self, "", _next_color(self.portfolio))
        if dlg.exec() != QDialog.Accepted:
            return
        name, color = dlg.result_tag()
        if self.portfolio.find_tag(name) is not None:
            QMessageBox.warning(self, "重名", f"标签“{name}”已存在。")
        else:
            self.portfolio.add_tag(name, color)
            order.append(name)
            states[name] = True
        self._render(order, states, select=name)

    def _manage(self):
        order = self._ordered()
        states = self._states()
        TagManagerDialog(self, self.portfolio).exec()
        alive = [t.name for t in self.portfolio.tags]
        order = [n for n in order if n in alive] + [n for n in alive if n not in order]
        self._render(order, states)


class SnapshotDialog(QDialog):
    """估值快照：每日市值序列 + TWRR + 最大回撤，可按账本看。"""

    def __init__(self, parent, window):
        super().__init__(parent)
        self.win = window
        self.setWindowTitle("估值快照")
        self.resize(620, 500)
        lay = QVBoxLayout(self)

        row = QHBoxLayout()
        row.addWidget(QLabel("范围"))
        self.scope = QComboBox()
        self.scope.setMinimumWidth(180)
        self.scope.currentIndexChanged.connect(lambda *_: self.reload())
        row.addWidget(self.scope, 1)
        lay.addLayout(row)

        self.stats = QLabel()
        self.stats.setWordWrap(True)
        self.stats.setTextFormat(Qt.RichText)
        self.stats.setStyleSheet(
            "background:#eef4fb;border:1px solid #b8cfe0;padding:8px;border-radius:4px;")
        lay.addWidget(self.stats)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(
            ["日期", "市值(人民币)", "累计净投入", "账面收益"])
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        lay.addWidget(self.table, 1)

        btns = QHBoxLayout()
        b_rec = QPushButton("记录/更新当日")
        b_del = QPushButton("删除选中")
        b_close = QPushButton("关闭")
        b_rec.clicked.connect(self.record_today)
        b_del.clicked.connect(self.delete_selected)
        b_close.clicked.connect(self.accept)
        btns.addWidget(b_rec)
        btns.addWidget(b_del)
        btns.addStretch(1)
        btns.addWidget(b_close)
        lay.addLayout(btns)

        self._reload_scopes()
        self.reload()

    def _reload_scopes(self):
        cur = self.scope.currentData()
        pf = self.win.portfolio
        self.scope.blockSignals(True)
        self.scope.clear()
        self.scope.addItem(f"全部账本（{len(pf.snapshots)} 天）", None)
        for b in pf.books:
            self.scope.addItem(b, b)
        if pf.has_unnamed_book:
            self.scope.addItem(BOOK_UNNAMED_LABEL, "")
        idx = 0
        for i in range(self.scope.count()):
            if self.scope.itemData(i) == cur:
                idx = i
                break
        self.scope.setCurrentIndex(idx)
        self.scope.blockSignals(False)

    def reload(self):
        pf = self.win.portfolio
        book = self.scope.currentData()
        st = SnapshotStats(pf, book)
        label = "全部账本" if book is None else (book or BOOK_UNNAMED_LABEL)
        if st.n_points < 2:
            self.stats.setText(
                f"<b>{label}</b>：已有 {st.n_points} 个快照日。"
                "至少要有两个不同日期的快照才能算 TWRR 与回撤——"
                "每天首次保存会自动记一条，用几天就有了；也可以手动“记录/更新当日”。")
        else:
            end_value = st.points[-1][1]
            invested = st.cum_invested(st.end)
            days = (st.end - st.start).days
            self.stats.setText(
                f"<b>{label}</b>　{st.start.isoformat()} → {st.end.isoformat()}"
                f"（{days} 天，{st.n_points} 个快照）<br>"
                f"TWRR(年化): <b style='color:{_pct_color(st.twrr)}'>{_fmt_pct(st.twrr)}</b>"
                f"　|　区间累计: <span style='color:{_pct_color(st.tot_return)}'>"
                f"{_fmt_pct(st.tot_return)}</span>"
                f"　|　最大回撤: <span style='color:{_pct_color(st.mdd)}'>"
                f"{_fmt_pct(st.mdd)}</span><br>"
                f"期末市值: ¥{_fmt_num(end_value)}　累计净投入: ¥{_fmt_num(invested)}"
                f"　账面收益: <span style='color:{_pct_color(end_value - invested)}'>"
                f"¥{_fmt_num(end_value - invested)}</span>")

        self.table.setRowCount(len(st.points))
        for r, (d, v) in enumerate(reversed(st.points)):
            invested = st.cum_invested(d)
            self.table.setItem(r, 0, QTableWidgetItem(d.isoformat()))
            self.table.setItem(r, 1, QTableWidgetItem(_fmt_num(v)))
            self.table.setItem(r, 2, QTableWidgetItem(_fmt_num(invested)))
            item = QTableWidgetItem(_fmt_num(v - invested))
            item.setForeground(QColor(_pct_color(v - invested)))
            self.table.setItem(r, 3, item)
            self.table.item(r, 0).setData(Qt.UserRole, d.isoformat())
        for col, w in enumerate([110, 150, 150, 150]):
            self.table.horizontalHeader().resizeSection(col, w)
        self.table.horizontalHeader().setStretchLastSection(True)

    def record_today(self):
        d = self.win._val_date()
        self.win.portfolio.record_snapshot(d)
        self.win._auto_save()
        self._reload_scopes()
        self.reload()

    def delete_selected(self):
        row = self.table.currentRow()
        if row < 0:
            QMessageBox.information(self, "删除快照", "请先选中一行。")
            return
        iso = self.table.item(row, 0).data(Qt.UserRole)
        d = date.fromisoformat(iso)
        ret = QMessageBox.question(self, "确认", f"删除 {iso} 的估值快照？",
                                   QMessageBox.Yes | QMessageBox.No)
        if ret != QMessageBox.Yes:
            return
        self.win.portfolio.remove_snapshot(d)
        self.win._auto_save(record_snapshot=False)   # 删除后不要又被自动补回来
        self._reload_scopes()
        self.reload()


class LintDialog(QDialog):
    """数据体检：列出会让统计失真的录入问题，双击可跳到对应条目。"""

    LEVEL_COLORS = {LEVEL_ERROR: "#c0392b", LEVEL_WARN: "#b9770e",
                    LEVEL_INFO: "#5b6b7c"}

    def __init__(self, parent, window):
        super().__init__(parent)
        self.win = window
        self.issues = []
        self.setWindowTitle("数据体检")
        self.resize(760, 520)
        lay = QVBoxLayout(self)

        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.summary.setTextFormat(Qt.RichText)
        self.summary.setStyleSheet(
            "background:#eef4fb;border:1px solid #b8cfe0;padding:8px;border-radius:4px;")
        lay.addWidget(self.summary)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["级别", "对象", "问题"])
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.cellDoubleClicked.connect(self._jump)
        self.table.setWordWrap(True)
        lay.addWidget(self.table, 1)

        btns = QHBoxLayout()
        b_reload = QPushButton("重新检查")
        b_close = QPushButton("关闭")
        b_reload.clicked.connect(self.reload)
        b_close.clicked.connect(self.accept)
        btns.addWidget(b_reload)
        btns.addStretch(1)
        btns.addWidget(b_close)
        lay.addLayout(btns)

        self.reload()

    def reload(self):
        self.issues = lint(self.win.portfolio)
        n_err = sum(1 for i in self.issues if i.level == LEVEL_ERROR)
        n_warn = sum(1 for i in self.issues if i.level == LEVEL_WARN)
        n_info = sum(1 for i in self.issues if i.level == LEVEL_INFO)
        if not self.issues:
            self.summary.setText("<b>没有发现问题。</b>汇率、金额、快照看起来都正常。")
        else:
            self.summary.setText(
                f"共 <b>{len(self.issues)}</b> 项："
                f"<span style='color:{self.LEVEL_COLORS[LEVEL_ERROR]}'>错误 {n_err}</span> · "
                f"<span style='color:{self.LEVEL_COLORS[LEVEL_WARN]}'>警告 {n_warn}</span> · "
                f"<span style='color:{self.LEVEL_COLORS[LEVEL_INFO]}'>提示 {n_info}</span>"
                "　（双击一行可跳到对应条目）")

        self.table.setRowCount(len(self.issues))
        for r, it in enumerate(self.issues):
            c0 = QTableWidgetItem(it.level)
            c0.setForeground(QColor(self.LEVEL_COLORS.get(it.level, "#5b6b7c")))
            self.table.setItem(r, 0, c0)
            self.table.setItem(r, 1, QTableWidgetItem(it.subject))
            self.table.setItem(r, 2, QTableWidgetItem(it.message))
        for col, w in enumerate([70, 150, 480]):
            self.table.horizontalHeader().resizeSection(col, w)
        self.table.horizontalHeader().setStretchLastSection(True)

    def _jump(self, row, _col):
        if 0 <= row < len(self.issues):
            inv = self.issues[row].inv
            if inv is not None:
                self.accept()
                self.win._select_inv(inv)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_TITLE)
        self.resize(1180, 760)
        self.portfolio = Portfolio()
        self.data_path = None
        self._loading = False
        self._editable = False
        self._current: Investment | None = None

        self._build_ui()
        self._load_initial_data()
        self._apply_sort_pref()
        self.refresh()

    # ------------------------------------------------------------ UI 构建
    def _build_ui(self):
        menu = self.menuBar()
        fm = menu.addMenu("文件")
        fm.addAction("打开数据…", self.open_json)
        fm.addAction("另存数据…", self.save_json_as)
        fm.addSeparator()
        fm.addAction("从备份恢复…", self.restore_backup)
        fm.addSeparator()
        fm.addAction("退出", self.close)

        tm = menu.addMenu("工具")
        tm.addAction("标签管理…", self.manage_tags)
        tm.addAction("账本管理…", self.manage_books)
        tm.addSeparator()
        tm.addAction("估值快照…", self.show_snapshots)
        tm.addAction("统一外币汇率…", self.align_fx)
        tm.addAction("数据体检…", self.show_lint)
        tm.addSeparator()
        tm.addAction("导出 Excel…", self.export_excel)
        tm.addAction("导入 Excel…", self.import_excel)

        hm = menu.addMenu("帮助")
        hm.addAction("使用说明", self.show_about)

        splitter = QSplitter(Qt.Horizontal)
        splitter.addWidget(self._build_left())
        splitter.addWidget(self._build_right())
        splitter.setSizes([340, 840])
        self.setCentralWidget(splitter)
        self.statusBar().showMessage("就绪")

    def _build_left(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(8, 8, 4, 8)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("搜索名称 / 代码 / 备注 / 标签")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setToolTip("只过滤左侧列表，不影响右侧汇总（汇总由“账本”决定范围）。")
        self.search_edit.textChanged.connect(self._on_search_changed)
        lay.addWidget(self.search_edit)

        book_row = QHBoxLayout()
        book_row.addWidget(QLabel("账本"))
        self.book_combo = QComboBox()
        self.book_combo.setMinimumWidth(120)
        self.book_combo.setToolTip(
            "账本用于把资产分开核算：选中某个账本后，列表与汇总只统计该账本。\n"
            "标签筛选只影响列表显示，不影响汇总。")
        self.book_combo.currentIndexChanged.connect(self._on_book_changed)
        book_row.addWidget(self.book_combo, 1)
        lay.addLayout(book_row)

        flt_row = QHBoxLayout()
        flt_row.addWidget(QLabel("标签筛选"))
        self.filter_combo = QComboBox()
        self.filter_combo.setMinimumWidth(120)
        self.filter_combo.currentIndexChanged.connect(self._on_filter_changed)
        flt_row.addWidget(self.filter_combo, 1)
        lay.addLayout(flt_row)

        self.sort_tag_check = QCheckBox("按标签排序")
        self.sort_tag_check.setToolTip(
            "勾选后，同一标签的条目排在一起；多标签条目按第一个标签归组，无标签的排最后。\n"
            "分组先后在“工具→标签管理”里用上移/下移调整。")
        self.sort_tag_check.toggled.connect(self._on_sort_changed)
        lay.addWidget(self.sort_tag_check)

        split = QSplitter(Qt.Vertical)

        # 持仓列表
        top = QWidget()
        tlay = QVBoxLayout(top)
        tlay.setContentsMargins(0, 0, 0, 0)
        self.active_title = QLabel("投资条目")
        self.active_title.setStyleSheet("font-weight:bold;")
        tlay.addWidget(self.active_title)
        self.active_list = QListWidget()
        self.active_list.setItemDelegate(
            InvestmentItemDelegate(lambda n: self.portfolio.tag_color(n), self.active_list))
        self.active_list.setUniformItemSizes(True)
        self.active_list.setAlternatingRowColors(False)
        self.active_list.currentRowChanged.connect(
            lambda *_: self._handle_select(self.active_list))
        tlay.addWidget(self.active_list, 1)

        btn_row = QHBoxLayout()
        btn_new = QPushButton("新建")
        btn_del = QPushButton("删除")
        btn_new.clicked.connect(self.add_investment)
        btn_del.clicked.connect(self.delete_investment)
        btn_row.addWidget(btn_new)
        btn_row.addWidget(btn_del)
        tlay.addLayout(btn_row)
        split.addWidget(top)

        # 已清仓列表
        bottom = QWidget()
        blay = QVBoxLayout(bottom)
        blay.setContentsMargins(0, 0, 0, 0)
        self.cleared_title = QLabel("已清仓")
        self.cleared_title.setStyleSheet("font-weight:bold;color:#5b6b7c;")
        blay.addWidget(self.cleared_title)
        self.cleared_list = QListWidget()
        self.cleared_list.setItemDelegate(
            InvestmentItemDelegate(lambda n: self.portfolio.tag_color(n), self.cleared_list))
        self.cleared_list.setUniformItemSizes(True)
        self.cleared_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.cleared_list.customContextMenuRequested.connect(self._cleared_menu)
        self.cleared_list.currentRowChanged.connect(
            lambda *_: self._handle_select(self.cleared_list))
        blay.addWidget(self.cleared_list, 1)
        hint = QLabel("市值为 0 的条目自动归入此表，仍可正常编辑；右键可移回持仓或删除。")
        hint.setWordWrap(True)
        hint.setStyleSheet("color:#8a97a6;font-size:11px;")
        blay.addWidget(hint)
        split.addWidget(bottom)

        split.setSizes([420, 220])
        lay.addWidget(split, 1)
        return w

    def _build_right(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(4, 8, 8, 8)

        date_bar = QHBoxLayout()
        date_bar.addWidget(QLabel("估值日"))
        self.date_edit = QDateEdit()
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setDisplayFormat("yyyy-MM-dd")
        self.date_edit.setToolTip(
            "所有统计以该日期为准。改成历史日期可回看当时的结论（配合估值快照）；\n"
            "只有估值日为今天时，保存才会自动记录当日快照。")
        self.date_edit.dateChanged.connect(self._on_date_changed)
        date_bar.addWidget(self.date_edit)
        self.btn_today = QPushButton("回到今天")
        self.btn_today.clicked.connect(self._goto_today)
        date_bar.addWidget(self.btn_today)
        date_bar.addStretch(1)
        lay.addLayout(date_bar)

        self.summary_label = QLabel()
        self.summary_label.setWordWrap(True)
        self.summary_label.setStyleSheet(
            "background:#f4f6f8;border:1px solid #d0d0d0;padding:8px;border-radius:4px;")
        lay.addWidget(self.summary_label)

        form = QGridLayout()
        form.addWidget(QLabel("名称"), 0, 0)
        self.name_edit = QLineEdit()
        self.name_edit.editingFinished.connect(self._commit_name)
        form.addWidget(self.name_edit, 0, 1)

        form.addWidget(QLabel("类型"), 0, 2)
        self.itype_combo = QComboBox()
        self.itype_combo.addItems(INVESTMENT_TYPES)
        self.itype_combo.currentIndexChanged.connect(self._commit_itype)
        form.addWidget(self.itype_combo, 0, 3)

        form.addWidget(QLabel("币种"), 1, 0)
        self.currency_combo = QComboBox()
        self.currency_combo.addItems(CURRENCIES)
        self.currency_combo.currentIndexChanged.connect(self._commit_currency)
        form.addWidget(self.currency_combo, 1, 1)

        form.addWidget(QLabel("当前市值(条目币种)"), 1, 2)
        self.value_spin = QDoubleSpinBox()
        self.value_spin.setRange(0.0, 1e15)
        self.value_spin.setDecimals(2)
        self.value_spin.valueChanged.connect(self._commit_value)
        self.value_spin.editingFinished.connect(self._on_value_editing_finished)
        form.addWidget(self.value_spin, 1, 3)

        form.addWidget(QLabel("当前汇率(→人民币)"), 2, 0)
        self.fx_spin = QDoubleSpinBox()
        self.fx_spin.setRange(0.0001, 100000.0)
        self.fx_spin.setDecimals(4)
        self.fx_spin.valueChanged.connect(self._commit_fx)
        form.addWidget(self.fx_spin, 2, 1)

        form.addWidget(QLabel("备注"), 2, 2)
        self.note_edit = QLineEdit()
        self.note_edit.editingFinished.connect(self._commit_note)
        form.addWidget(self.note_edit, 2, 3)

        form.addWidget(QLabel("标签"), 3, 0)
        self.tag_area = QWidget()
        self.chip_layout = QHBoxLayout(self.tag_area)
        self.chip_layout.setContentsMargins(0, 0, 0, 0)
        self.chip_layout.setSpacing(5)
        form.addWidget(self.tag_area, 3, 1, 1, 2)
        self.tag_btn = QPushButton("选择标签…")
        self.tag_btn.clicked.connect(self.choose_tags)
        form.addWidget(self.tag_btn, 3, 3)

        form.addWidget(QLabel("账本"), 4, 0)
        self.book_edit = QComboBox()
        self.book_edit.setEditable(True)
        self.book_edit.setInsertPolicy(QComboBox.NoInsert)
        self.book_edit.setToolTip("留空=未分账本；可直接输入新账本名（如“股票账”“美元账”）。")
        self.book_edit.currentIndexChanged.connect(self._commit_book)
        self.book_edit.lineEdit().editingFinished.connect(self._commit_book)
        form.addWidget(self.book_edit, 4, 1)
        self.book_hint = QLabel("留空=未分账本，可直接输入新账本")
        self.book_hint.setStyleSheet("color:#8a97a6;font-size:11px;")
        form.addWidget(self.book_hint, 4, 2, 1, 2)

        form.addWidget(QLabel("大类"), 5, 0)
        self.class_combo = QComboBox()
        self.class_combo.addItem(ASSET_CLASS_UNSET, "")
        for c in ASSET_CLASSES:
            self.class_combo.addItem(c, c)
        self.class_combo.setToolTip("资产大类，用于配置口径统计；留空则按类型与标签推断。")
        self.class_combo.currentIndexChanged.connect(self._commit_class)
        form.addWidget(self.class_combo, 5, 1)
        self.class_hint = QLabel("")
        self.class_hint.setStyleSheet("color:#8a97a6;font-size:11px;")
        form.addWidget(self.class_hint, 5, 2, 1, 2)
        lay.addLayout(form)

        self.cleared_hint = QLabel(
            "当前市值为 0：本条目在下方“已清仓”列表中，仍可正常编辑；"
            "把市值改回非 0 会自动回到持仓列表。")
        self.cleared_hint.setWordWrap(True)
        self.cleared_hint.setStyleSheet(
            "background:#eef4fb;border:1px solid #c3d5e6;color:#41627e;"
            "padding:6px;border-radius:4px;")
        self.cleared_hint.setVisible(False)
        lay.addWidget(self.cleared_hint)

        self.stats_label = QLabel()
        self.stats_label.setWordWrap(True)
        self.stats_label.setTextFormat(Qt.RichText)
        self.stats_label.setStyleSheet(
            "background:#eef4fb;border:1px solid #b8cfe0;padding:8px;border-radius:4px;")
        lay.addWidget(self.stats_label)

        lay.addWidget(QLabel("交易记录 (买入/申购/存入=投入, 其余=收回)"))
        self.tx_table = QTableWidget()
        self.tx_table.setColumnCount(7)
        self.tx_table.setHorizontalHeaderLabels(
            ["日期", "类型", "金额(条目币种)", "汇率", "人民币金额", "当日市值", "备注"])
        self.tx_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.tx_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.tx_table.cellDoubleClicked.connect(lambda *_: self.edit_transaction())
        lay.addWidget(self.tx_table)

        row = QHBoxLayout()
        self.btn_tx_add = QPushButton("添加交易")
        self.btn_tx_edit = QPushButton("编辑交易")
        self.btn_tx_del = QPushButton("删除交易")
        self.btn_tx_add.clicked.connect(self.add_transaction)
        self.btn_tx_edit.clicked.connect(self.edit_transaction)
        self.btn_tx_del.clicked.connect(self.delete_transaction)
        row.addWidget(self.btn_tx_add)
        row.addWidget(self.btn_tx_edit)
        row.addWidget(self.btn_tx_del)
        row.addStretch(1)
        lay.addLayout(row)
        return w

    # ------------------------------------------------------------ 数据载入
    def _load_initial_data(self):
        candidate = self._default_data_path()
        if os.path.exists(candidate):
            try:
                self.portfolio = Portfolio.load_json(candidate)
                self.data_path = candidate
            except Exception as e:
                QMessageBox.warning(self, "载入失败", f"无法载入 {candidate}:\n{e}")

    def current_investment(self) -> Investment | None:
        return self._current

    # ------------------------------------------------------------ 估值日
    def _val_date(self) -> date:
        return self.portfolio.valuation_date or date.today()

    def _sync_date_edit(self):
        d = self._val_date()
        prev = self._loading
        self._loading = True
        try:
            self.date_edit.setDate(QDate(d.year, d.month, d.day))
        finally:
            self._loading = prev

    def _set_val_date(self, d: date):
        if self.portfolio.valuation_date == d:
            return
        self.portfolio.valuation_date = d
        self._auto_save()
        self._show_detail(self._current)

    def _on_date_changed(self, qd: QDate):
        if self._loading:
            return
        self._set_val_date(date(qd.year(), qd.month(), qd.day()))

    def _goto_today(self):
        d = date.today()
        self._sync_date_edit()
        self._set_val_date(d)

    # ------------------------------------------------------------ 刷新
    def refresh(self):
        """完整刷新：重建列表、表单、统计、交易表。用于结构性变化。"""
        self._loading = True
        try:
            cur = self._current
            if cur is not None and cur not in self.portfolio.investments:
                cur = None
            self._sync_date_edit()
            self._reload_books()
            self._reload_filter()
            cur = self._reload_lists(cur)
            self._current = cur
        finally:
            self._loading = False
        self._show_detail(cur)

    def _show_detail(self, inv: Investment | None):
        """只刷新右侧详情/统计/交易表，绝不动左侧列表（列表重建会让点击命错行）。"""
        prev = self._loading
        self._loading = True
        try:
            self._load_detail(inv)
            self._load_stats(inv)
            self._load_transactions(inv)
            self._update_summary()
        finally:
            self._loading = prev

    def _reload_books(self):
        """重建账本下拉，尽量保留当前选择。"""
        cur = self.book_combo.currentData()
        self.book_combo.blockSignals(True)
        self.book_combo.clear()
        self.book_combo.addItem(f"全部账本  ({len(self.portfolio.investments)})", None)
        for b in self.portfolio.books:
            self.book_combo.addItem(f"{b}  ({self.portfolio.book_usage(b)})", b)
        if self.portfolio.has_unnamed_book:
            self.book_combo.addItem(
                f"{BOOK_UNNAMED_LABEL}  ({self.portfolio.book_usage('')})", "")
        idx = 0
        for i in range(self.book_combo.count()):
            if self.book_combo.itemData(i) == cur:
                idx = i
                break
        self.book_combo.setCurrentIndex(idx)
        self.book_combo.blockSignals(False)

    def _on_search_changed(self):
        if self._loading:
            return
        self.refresh()

    def _on_book_changed(self):
        if self._loading:
            return
        self.refresh()

    def _book_accepts(self, inv: Investment) -> bool:
        book = self.book_combo.currentData()
        return book is None or inv.book == book

    def _fill_book_options(self, current: str):
        """右侧账本下拉：未分账本置顶，其余为已有账本。"""
        books = self.portfolio.books
        self.book_edit.blockSignals(True)
        self.book_edit.clear()
        self.book_edit.addItem(BOOK_UNNAMED_LABEL, "")
        self.book_edit.addItems(books)
        idx = 0
        if current:
            if current not in books:
                self.book_edit.addItem(current)
            idx = self.book_edit.findText(current)
            idx = idx if idx >= 0 else 0
        self.book_edit.setCurrentIndex(idx)
        self.book_edit.blockSignals(False)

    def _commit_class(self):
        if self._loading:
            return
        inv = self.current_investment()
        if inv is None:
            return
        new = self.class_combo.currentData() or ""
        if new == inv.asset_class:
            return
        inv.asset_class = new
        self._save_and_refresh()

    def _commit_book(self):
        if self._loading:
            return
        inv = self.current_investment()
        if inv is None:
            return
        new = self.book_edit.currentText().strip()
        if new == BOOK_UNNAMED_LABEL:
            new = ""
        if new == inv.book:
            return
        inv.book = new
        self._save_and_refresh()

    def _reload_filter(self):
        """重建标签筛选下拉，尽量保留当前选择。"""
        flt = self.filter_combo.currentData()
        self.filter_combo.blockSignals(True)
        self.filter_combo.clear()
        self.filter_combo.addItem("全部标签", None)
        self.filter_combo.addItem("无标签", "")
        for t in self.portfolio.tags:
            self.filter_combo.addItem(_color_icon(t.color), f"{t.name}  ({self.portfolio.tag_usage(t.name)})", t.name)
        idx = 0
        if flt is not None:
            for i in range(self.filter_combo.count()):
                if self.filter_combo.itemData(i) == flt:
                    idx = i
                    break
        self.filter_combo.setCurrentIndex(idx)
        self.filter_combo.blockSignals(False)

    def _filter_accepts(self, inv: Investment) -> bool:
        kw = self.search_edit.text().strip().lower()
        if kw:
            hay = " ".join([inv.name, inv.note, inv.book, inv.asset_class,
                            " ".join(inv.tags)]).lower()
            if kw not in hay:
                return False
        flt = self.filter_combo.currentData()
        if flt is None:
            return True
        if flt == "":
            return not inv.tags
        return flt in inv.tags

    def _sorted(self, invs: list[Investment]) -> list[Investment]:
        """按标签分组排序：组顺序=标签管理里的顺序，组内保持录入顺序，无标签排最后。"""
        if not self.sort_tag_check.isChecked() or not invs:
            return invs
        ranks = {t.name: i for i, t in enumerate(self.portfolio.tags)}
        last = len(ranks)
        # 稳定排序：同一分组内保留原有先后
        return sorted(invs, key=lambda inv: ranks.get(inv.tags[0], last) if inv.tags else last)

    def _reload_lists(self, cur: Investment | None) -> Investment | None:
        active = self._sorted([i for i in self.portfolio.active
                               if self._filter_accepts(i) and self._book_accepts(i)])
        cleared = self._sorted([i for i in self.portfolio.cleared
                                if self._filter_accepts(i) and self._book_accepts(i)])
        sb_active = self.active_list.verticalScrollBar().value()
        sb_cleared = self.cleared_list.verticalScrollBar().value()

        self.active_list.blockSignals(True)
        self.cleared_list.blockSignals(True)
        try:
            self._fill_list(self.active_list, active)
            self._fill_list(self.cleared_list, cleared)
            self.active_list.verticalScrollBar().setValue(sb_active)
            self.cleared_list.verticalScrollBar().setValue(sb_cleared)
            self.active_title.setText(f"投资条目（{len(active)}）")
            self.cleared_title.setText(f"已清仓（{len(cleared)}）")

            if cur is not None and cur not in self.portfolio.investments:
                cur = None
            target_list = None
            if cur is not None:
                if cur.is_cleared and cur in cleared:
                    target_list = self.cleared_list
                elif not cur.is_cleared and cur in active:
                    target_list = self.active_list
            if target_list is None:  # 当前项被筛掉：退回第一个可见条目
                if active:
                    target_list, cur = self.active_list, active[0]
                elif cleared:
                    target_list, cur = self.cleared_list, cleared[0]
                else:
                    cur = None
            if target_list is None:
                self.active_list.setCurrentRow(-1)
                self.cleared_list.setCurrentRow(-1)
            else:
                other = (self.cleared_list if target_list is self.active_list
                         else self.active_list)
                other.setCurrentRow(-1)
                item = self._item_of(target_list, cur)
                row = target_list.row(item) if item is not None else -1
                target_list.setCurrentRow(row)
                if item is not None:
                    target_list.scrollToItem(item, QAbstractItemView.EnsureVisible)
        finally:
            self.active_list.blockSignals(False)
            self.cleared_list.blockSignals(False)
        return cur

    @staticmethod
    def _item_of(listw: QListWidget, inv: Investment):
        for i in range(listw.count()):
            item = listw.item(i)
            if item.data(Qt.UserRole) is inv:
                return item
        return None

    def _fill_list(self, listw: QListWidget, invs):
        listw.clear()
        for inv in invs:
            item = QListWidgetItem(inv.name)
            item.setData(Qt.UserRole, inv)
            self._decorate_item(item, inv)
            listw.addItem(item)

    def _decorate_item(self, item: QListWidgetItem, inv: Investment):
        """填充条目右侧摘要文字/颜色与提示。"""
        st = InvestmentStats(inv, self._val_date())
        if inv.is_cleared:
            text = f"{_fmt_num(st.profit)}  {_fmt_pct(st.simple_return)}"
            item.setData(Qt.UserRole + 1, text)
            item.setData(Qt.UserRole + 2, _pct_color(st.simple_return))
            tip = (f"{inv.name} · {inv.itype} · 已清仓\n"
                   f"累计投入 ¥{_fmt_num(st.paid)}  累计收益 ¥{_fmt_num(st.profit)}"
                   f" ({_fmt_pct(st.simple_return)})\n"
                   f"XIRR {_fmt_pct(st.xirr)}   交易 {len(inv.transactions)} 笔")
        else:
            cur_prefix = "" if inv.currency == "CNY" else f"{inv.currency} "
            item.setData(Qt.UserRole + 1, f"{cur_prefix}¥{_fmt_num(inv.current_value_cny)}")
            item.setData(Qt.UserRole + 2, None)
            tags = "、".join(inv.tags) if inv.tags else "无"
            tip = (f"{inv.name} · {inv.itype} · {inv.currency}\n"
                   f"市值 {_fmt_num(inv.current_value)} → ¥{_fmt_num(inv.current_value_cny)}\n"
                   f"累计投入 ¥{_fmt_num(st.paid)}  收益 ¥{_fmt_num(st.profit)}"
                   f" ({_fmt_pct(st.simple_return)})\n"
                   f"XIRR {_fmt_pct(st.xirr)}   标签：{tags}")
        item.setToolTip(tip)

    def _update_list_text(self, inv: Investment | None):
        if inv is None:
            return
        for listw in (self.active_list, self.cleared_list):
            item = self._item_of(listw, inv)
            if item is not None and item.data(Qt.UserRole) is inv:
                self._decorate_item(item, inv)
                listw.viewport().update()

    def _recalc(self):
        """轻量刷新：只更新统计/汇总/交易表与列表文本，不回填表单输入框。"""
        inv = self.current_investment()
        self._update_list_text(inv)
        self._load_stats(inv)
        self._load_transactions(inv)
        self._update_summary()

    def _load_detail(self, inv: Investment | None):
        prev = self._loading
        self._loading = True
        try:
            if inv is None:
                self.name_edit.clear()
                self.itype_combo.setCurrentIndex(0)
                self.currency_combo.setCurrentIndex(0)
                self.value_spin.setValue(0)
                self.fx_spin.setValue(1.0)
                self.note_edit.clear()
                self._fill_book_options("")
                self.class_combo.setCurrentIndex(0)
                self.class_hint.setText("")
            else:
                self.name_edit.setText(inv.name)
                self.itype_combo.setCurrentText(inv.itype)
                self.currency_combo.setCurrentText(inv.currency)
                self.value_spin.setValue(inv.current_value)
                self.fx_spin.setValue(inv.current_fx)
                self.note_edit.setText(inv.note)
                self._fill_book_options(inv.book)
                idx = self.class_combo.findData(inv.asset_class)
                self.class_combo.setCurrentIndex(idx if idx >= 0 else 0)
                self.class_hint.setText(
                    "（留空按类型推断为 " + infer_asset_class(inv) + "）"
                    if not inv.asset_class else "")
        finally:
            self._loading = prev
        self._set_editable(inv is not None)
        self.cleared_hint.setVisible(inv is not None and inv.is_cleared)
        self._load_tags(inv if inv is not None else None)

    def _load_tags(self, inv: Investment | None):
        while self.chip_layout.count():
            it = self.chip_layout.takeAt(0)
            w = it.widget()
            if w is not None:
                # 先摘掉再删除：deleteLater 生效前旧控件仍会按旧尺寸重绘
                w.hide()
                w.setParent(None)
                w.deleteLater()
        if inv is None or not inv.tags:
            lbl = QLabel("（无标签）")
            lbl.setStyleSheet("color:#9aa7b4;")
            self.chip_layout.addWidget(lbl)
            self.chip_layout.addStretch(1)
            return
        for idx, name in enumerate(inv.tags):
            chip = TagChip(name, self.portfolio.tag_color(name))
            first = idx == 0 and len(inv.tags) > 1
            extra = "（第一个标签=分组标签，右键可左移/右移）" if first else "（右键可左移/右移）"
            chip.setToolTip(f"标签：{name}{extra}；左键点击移除")
            chip.setCursor(Qt.PointingHandCursor)
            chip.clicked.connect(lambda n=name: self._remove_tag(n))
            chip.setContextMenuPolicy(Qt.CustomContextMenu)
            chip.customContextMenuRequested.connect(
                lambda pos, n=name, c=chip: self._chip_menu(n, c, pos))
            self.chip_layout.addWidget(chip)
        self.chip_layout.addStretch(1)

    def _chip_menu(self, name: str, chip: TagChip, pos):
        inv = self.current_investment()
        if inv is None or name not in inv.tags:
            return
        i = inv.tags.index(name)
        menu = QMenu(self)
        act_left = menu.addAction("← 左移一位")
        act_right = menu.addAction("右移一位 →")
        act_left.setEnabled(i > 0)
        act_right.setEnabled(i < len(inv.tags) - 1)
        menu.addSeparator()
        act_del = menu.addAction("移除该标签")
        act = menu.exec(chip.mapToGlobal(pos))
        if act is act_left:
            self._move_current_tag(name, -1)
        elif act is act_right:
            self._move_current_tag(name, 1)
        elif act is act_del:
            self._remove_tag(name)

    def _set_editable(self, on: bool):
        self._editable = on
        for w in (self.name_edit, self.itype_combo, self.currency_combo,
                  self.value_spin, self.note_edit, self.tag_btn, self.book_edit,
                  self.class_combo):
            w.setEnabled(on)
        for b in (self.btn_tx_add, self.btn_tx_edit, self.btn_tx_del):
            b.setEnabled(on)
        self._sync_fx_enabled()

    def _load_stats(self, inv: Investment | None):
        if inv is None:
            self.stats_label.setText(
                "请在左侧新建投资条目，然后在右侧填写交易记录和当前市值。")
            return
        st = InvestmentStats(inv, self._val_date())
        c = inv.currency
        head = f"<b>{inv.name}</b>  |  {inv.itype}  |  {c}  |  {inv.book_label}"
        if inv.is_cleared:
            head += "  |  <span style='color:#8a6d1f'>已清仓</span>"
        if inv.tags:
            head += "  |  " + " ".join(
                f"<span style='background:{self.portfolio.tag_color(t)};color:#fff'>"
                f"&nbsp;{t}&nbsp;</span>" for t in inv.tags)
        html = [
            head,
            f"当前市值: {_fmt_num(inv.current_value)} {c}  ≈ ¥{_fmt_num(st.value_cny)}",
            f"累计投入(人民币): ¥{_fmt_num(st.paid)}",
            f"累计收益(人民币): ¥<b>{_fmt_num(st.profit)}</b>  "
            f"<span style='color:{_pct_color(st.simple_return)}'>"
            f"({_fmt_pct(st.simple_return)})</span>",
        ]
        if st.cash_income_cny:
            income = f"现金收入(分红+利息): ¥{_fmt_num(st.cash_income_cny)}"
            if st.cash_income_12m_cny:
                income += f"   |   近12个月: ¥{_fmt_num(st.cash_income_12m_cny)}"
            html.append(income)
        days = st.hold_days()
        if days is not None:
            html.append(f"持有天数: {days}")
        approx = " <span style='color:#888'>*按成本估算</span>" if (
            st.twrr is not None and not any(t.holding_value is not None for t in st.txs)
        ) else ""
        html.append(f"<b>XIRR(年化):</b> <span style='color:{_pct_color(st.xirr)}'>"
                    f"{_fmt_pct(st.xirr)}</span>   |   "
                    f"<b>TWRR(年化):</b> <span style='color:{_pct_color(st.twrr)}'>"
                    f"{_fmt_pct(st.twrr)}</span>{approx}")
        if c != "CNY":
            fc = st.profit_fc
            approx_fc = " <span style='color:#888'>*按成本估算</span>" if (
                st.twrr_fc is not None and not any(t.holding_value is not None for t in st.txs)
            ) else ""
            html.append(f"外币收益: {_fmt_num(fc)} {c}   汇率变动: {_fmt_pct(st.fx_change)}"
                        + (f"（加权成本汇率 {_fmt_num(st.fx_cost, 4)}）"
                           if st.fx_cost else ""))
            html.append(f"外币口径(不含汇率) XIRR: "
                        f"<span style='color:{_pct_color(st.xirr_fc)}'>{_fmt_pct(st.xirr_fc)}</span>"
                        f"   |   TWRR: "
                        f"<span style='color:{_pct_color(st.twrr_fc)}'>{_fmt_pct(st.twrr_fc)}</span>"
                        f"{approx_fc}")
        self.stats_label.setText("<br>".join(html))

    def _load_transactions(self, inv: Investment | None):
        self.tx_table.setRowCount(0)
        if inv is None:
            return
        txs = inv.sorted_transactions()
        self.tx_table.setRowCount(len(txs))
        for i, t in enumerate(txs):
            self.tx_table.setItem(i, 0, QTableWidgetItem(t.date.isoformat()))
            self.tx_table.setItem(i, 1, QTableWidgetItem(t.type))
            self.tx_table.setItem(i, 2, QTableWidgetItem(_fmt_num(t.amount, 4)))
            self.tx_table.setItem(i, 3, QTableWidgetItem(_fmt_num(t.fx, 4)))
            self.tx_table.setItem(i, 4, QTableWidgetItem(f"¥{_fmt_num(t.signed_cny, 2)}"))
            self.tx_table.setItem(i, 5, QTableWidgetItem(
                _fmt_num(t.holding_value, 2) if t.holding_value is not None else ""))
            self.tx_table.setItem(i, 6, QTableWidgetItem(t.note))
        header = self.tx_table.horizontalHeader()
        for col, w in enumerate([90, 70, 110, 70, 110, 110, 140]):
            header.resizeSection(col, w)
        header.setStretchLastSection(True)

    def _update_summary(self):
        today = self._val_date()
        all_inv = [i for i in self.portfolio.investments if self._book_accepts(i)]
        act = [i for i in all_inv if not i.is_cleared]
        clr = [i for i in all_inv if i.is_cleared]
        ps = PortfolioStats(all_inv, today)
        ps_clr = PortfolioStats(clr, today) if clr else None
        book = self.book_combo.currentData()
        title = "投资组合" if book is None else f"账本·{book or BOOK_UNNAMED_LABEL}"
        parts = [
            f"<b>{title}</b>  共 {len(all_inv)} 项（持仓 {len(act)} / 已清仓 {len(clr)}）",
            f"持仓市值: ¥{_fmt_num(ps.total_value_cny)}   "
            f"累计投入: ¥{_fmt_num(ps.paid)}   "
            f"累计收益: ¥<span style='color:{_pct_color(ps.profit)}'>{_fmt_num(ps.profit)}</span> "
            f"({_fmt_pct(ps.simple_return)})",
            f"在仓 XIRR(年化): <span style='color:{_pct_color(ps.xirr_active)}'>"
            f"{_fmt_pct(ps.xirr_active)}</span>   |   含已清仓 XIRR: "
            f"<span style='color:{_pct_color(ps.xirr)}'>{_fmt_pct(ps.xirr)}</span>",
        ]
        if ps.cash_income_12m_cny:
            parts.append(
                f"近12个月现金收入(分红+利息): ¥{_fmt_num(ps.cash_income_12m_cny)}"
                f"（占在仓市值 {_fmt_pct(ps.cash_yield_12m)}）")
        fx_txt = self._fx_summary()
        if fx_txt:
            parts.append(fx_txt)
        cls_txt = self._class_summary(act)
        if cls_txt:
            parts.append(cls_txt)
        if ps_clr is not None:
            parts.append(
                f"已清仓累计收益: ¥<span style='color:{_pct_color(ps_clr.profit)}'>"
                f"{_fmt_num(ps_clr.profit)}</span> ({_fmt_pct(ps_clr.simple_return)})   "
                f"已清仓 XIRR: <span style='color:{_pct_color(ps_clr.xirr)}'>"
                f"{_fmt_pct(ps_clr.xirr)}</span>")
        self.summary_label.setText("<br>".join(parts))

    # ------------------------------------------------------------ 事件
    def _handle_select(self, listw: QListWidget):
        """点击列表条目：只切换右侧详情，不重建列表。"""
        if self._loading:
            return
        item = listw.currentItem()
        if item is None:
            return
        inv = item.data(Qt.UserRole)
        if inv is None:
            return
        other = (self.cleared_list if listw is self.active_list
                 else self.active_list)
        if other.currentRow() != -1:
            other.blockSignals(True)
            other.setCurrentRow(-1)
            other.blockSignals(False)
        if inv is self._current:
            return  # 同一条目重复点击，详情已经是它
        self._current = inv
        self._show_detail(inv)

    def _on_filter_changed(self):
        if self._loading:
            return
        self.refresh()

    def _on_sort_changed(self):
        if self._loading:
            return
        want = self.sort_tag_check.isChecked()
        if self.portfolio.sort_by_tag != want:
            self.portfolio.sort_by_tag = want
            self._auto_save()          # 勾选状态随数据一起存盘
        self.refresh()

    def _apply_sort_pref(self):
        """把数据里的“按标签排序”偏好回填到勾选框（不触发保存）。"""
        prev = self._loading
        self._loading = True
        try:
            self.sort_tag_check.setChecked(self.portfolio.sort_by_tag)
        finally:
            self._loading = prev

    def _select_inv(self, inv: Investment):
        self._current = inv
        self.refresh()

    def _cleared_menu(self, pos):
        item = self.cleared_list.itemAt(pos)
        if item is None:
            return
        inv = item.data(Qt.UserRole)
        if inv is None:
            return
        menu = QMenu(self)
        menu.addAction("查看数据", lambda: self._select_inv(inv))
        menu.addAction("移回持仓（重新填写市值）…", lambda: self._restore_inv(inv))
        menu.addSeparator()
        menu.addAction("删除条目…", lambda: self._delete_inv(inv))
        menu.exec(self.cleared_list.mapToGlobal(pos))

    def _selected_or_warn(self) -> Investment | None:
        inv = self.current_investment()
        if inv is None:
            QMessageBox.information(self, "提示", "请先在左侧选择一个投资条目。")
        return inv

    def _commit_name(self):
        if self._loading:
            return
        inv = self.current_investment()
        if inv is None:
            return
        new_name = self.name_edit.text().strip()
        if not new_name:
            self.name_edit.setText(inv.name)
            return
        if any(i.name == new_name and i is not inv for i in self.portfolio.investments):
            QMessageBox.warning(self, "重名", "投资名称不能重复。")
            self.name_edit.setText(inv.name)
            return
        if new_name == inv.name:
            return
        inv.name = new_name
        self._save_and_refresh()

    def _commit_itype(self):
        if self._loading:
            return
        inv = self.current_investment()
        if inv and inv.itype != self.itype_combo.currentText():
            inv.itype = self.itype_combo.currentText()
            self._save_and_refresh()

    def _commit_currency(self):
        if self._loading:
            return
        inv = self.current_investment()
        if inv:
            new_cur = self.currency_combo.currentText()
            if new_cur == inv.currency:
                return
            inv.currency = new_cur
            if new_cur == "CNY":
                inv.current_fx = 1.0
            else:
                inv.current_fx = DEFAULT_FX.get(new_cur, 1.0)
            self._sync_fx_enabled()
            self._save_and_refresh()

    def _sync_fx_enabled(self):
        non_cny = self.currency_combo.currentText() != "CNY"
        self.fx_spin.setEnabled(non_cny and self._editable)

    def _commit_value(self):
        if self._loading:
            return
        inv = self.current_investment()
        if inv:
            inv.current_value = self.value_spin.value()
            self._save_and_recalc()

    def _on_value_editing_finished(self):
        """市值填完后判断是否需要在“持仓 / 已清仓”之间挪动，避免输入过程被打断。"""
        if self._loading:
            return
        inv = self.current_investment()
        if inv is None:
            return
        in_cleared = self._item_of(self.cleared_list, inv) is not None
        if inv.is_cleared == in_cleared:
            return
        msg = ("市值为 0，已移入已清仓列表" if inv.is_cleared
               else "市值已恢复，已移回持仓列表")
        self.statusBar().showMessage(f"“{inv.name}”{msg}", 6000)
        # 延后到事件循环：此时可能在鼠标事件里（失焦），直接重建列表会让点击命错行
        QTimer.singleShot(0, self.refresh)

    def _commit_fx(self):
        if self._loading:
            return
        inv = self.current_investment()
        if inv:
            inv.current_fx = self.fx_spin.value()
            self._save_and_recalc()

    def _commit_note(self):
        if self._loading:
            return
        inv = self.current_investment()
        if inv and inv.note != self.note_edit.text().strip():
            inv.note = self.note_edit.text().strip()
            self._save_and_refresh()

    def _save_and_refresh(self):
        self._auto_save()
        self.refresh()

    def _save_and_recalc(self):
        self._auto_save()
        self._recalc()

    def _default_data_path(self) -> str:
        return os.path.normpath(os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "..", "portfolio.json"))

    def _auto_save(self, record_snapshot: bool = True):
        path = self.data_path or self._default_data_path()
        try:
            today = date.today()
            # 只在“看今天”时记录快照：历史日期不改写当日数据
            if record_snapshot and self.portfolio.valuation_date in (None, today):
                self.portfolio.valuation_date = today
                self.portfolio.record_snapshot(today)
            make_bak(path)                 # 保存前保留上一版，改错了可回滚
            self.portfolio.save_json(path)
            daily_snapshot(path)           # 每天首份保存后的状态归档一份
        except Exception as e:
            QMessageBox.warning(self, "保存失败", str(e))
        else:
            if self.data_path is None:
                self.data_path = path

    # ------------------------------------------------------------ 标签
    def choose_tags(self):
        inv = self.current_investment()
        if inv is None:
            QMessageBox.information(self, "提示", "请先在左侧选择一个投资条目。")
            return
        dlg = TagSelectDialog(self, self.portfolio, inv.tags)
        accepted = dlg.exec() == QDialog.Accepted
        if accepted:
            inv.tags = dlg.selected_tags()
        self._save_and_refresh()  # 弹窗内可能已新建/管理过标签

    def _remove_tag(self, name: str):
        inv = self.current_investment()
        if inv is None:
            return
        if name in inv.tags:
            inv.tags = [t for t in inv.tags if t != name]
            self._save_and_refresh()

    def _move_current_tag(self, name: str, delta: int):
        """调整该条目内标签的先后；第一个标签决定“按标签排序”的分组。"""
        inv = self.current_investment()
        if inv is None or name not in inv.tags:
            return
        i = inv.tags.index(name)
        j = i + delta
        if not 0 <= j < len(inv.tags):
            return
        inv.tags[i], inv.tags[j] = inv.tags[j], inv.tags[i]
        self.statusBar().showMessage(
            f"“{inv.name}”标签顺序：{' › '.join(inv.tags)}"
            f"（第一个标签决定按标签排序的分组）", 6000)
        self._save_and_refresh()

    def manage_tags(self):
        TagManagerDialog(self, self.portfolio).exec()
        self._save_and_refresh()

    def _class_summary(self, act) -> str:
        total = sum(i.current_value_cny for i in act)
        if total <= 0:
            return ""
        buckets = {}
        for inv in act:
            k = infer_asset_class(inv)
            buckets[k] = buckets.get(k, 0.0) + inv.current_value_cny
        order = ASSET_CLASSES + [ASSET_CLASS_UNSET]
        bits = [f"{k} {buckets[k] / total * 100:.1f}%" for k in order if buckets.get(k)]
        return "大类: " + " · ".join(bits)

    def show_lint(self):
        LintDialog(self, self).exec()

    def _fx_summary(self) -> str:
        """汇总栏的汇率行：同币种汇率一致时显示数值与更新日，超过 7 天标黄提示。"""
        curs = []
        for inv in self.portfolio.investments:
            if inv.currency != "CNY" and inv.currency not in curs:
                curs.append(inv.currency)
        bits = []
        real_today = date.today()
        for cur in curs:
            items = [i for i in self.portfolio.investments if i.currency == cur]
            rates = {round(i.current_fx, 6) for i in items}
            if len(rates) == 1:
                txt = f"{cur} {rates.pop():.4f}"
            else:
                txt = f"<span style='color:#c0392b'>{cur} 汇率不一致</span>"
            upd = self.portfolio.fx_updated.get(cur)
            if upd:
                age = (real_today - upd).days
                stamp = f"{upd.month:02d}-{upd.day:02d}"
                if age > 7:
                    txt += (f"<span style='color:#c0392b'>（{stamp} 更新，"
                            f"{age} 天前）</span>")
                else:
                    txt += f"（{stamp} 更新）"
            bits.append(txt)
        return "汇率: " + "  ".join(bits) if bits else ""

    def apply_fx(self, currency: str, rate: float) -> int:
        """把某币种的全部条目汇率统一为 rate，并记录更新日；返回改动条数。"""
        if currency == "CNY" or rate <= 0:
            return 0
        items = [i for i in self.portfolio.investments if i.currency == currency]
        for inv in items:
            inv.current_fx = rate
        self.portfolio.fx_updated[currency] = date.today()
        return len(items)

    def align_fx(self):
        """把同一币种的所有条目统一到一个汇率，并记录更新日。"""
        curs = []
        for inv in self.portfolio.investments:
            if inv.currency != "CNY" and inv.currency not in curs:
                curs.append(inv.currency)
        if not curs:
            QMessageBox.information(self, "统一外币汇率", "当前没有外币条目。")
            return
        cur, ok = QInputDialog.getItem(self, "统一外币汇率", "选择币种：",
                                       curs, 0, False)
        if not ok or not cur:
            return
        items = [i for i in self.portfolio.investments if i.currency == cur]
        cur_rate = items[0].current_fx
        rate, ok = QInputDialog.getDouble(
            self, "统一外币汇率",
            f"1 {cur} = ? 人民币（将应用到 {len(items)} 个条目）：",
            cur_rate, 0.0001, 100000.0, 4)
        if not ok:
            return
        n = self.apply_fx(cur, rate)
        self._auto_save()
        self.refresh()
        self.statusBar().showMessage(
            f"已把 {n} 个 {cur} 条目的汇率统一为 {rate:.4f}", 8000)

    def show_snapshots(self):
        SnapshotDialog(self, self).exec()

    def manage_books(self):
        """账本管理：账本由条目派生，这里只做重命名（未分账本不可改名）。"""
        books = self.portfolio.books
        if not books:
            QMessageBox.information(
                self, "账本管理",
                "还没有账本。\n\n在右侧详情的“账本”下拉里直接输入名称"
                "（如“股票账”“美元账”）即可创建，新建条目会继承当前筛选的账本。")
            return
        items = [f"{b}  ({self.portfolio.book_usage(b)} 项)" for b in books]
        item, ok = QInputDialog.getItem(self, "账本管理", "选择要重命名的账本：",
                                        items, 0, False)
        if not ok or not item:
            return
        old = books[items.index(item)]
        new, ok = QInputDialog.getText(self, "重命名账本",
                                       f"把“{old}”改为（留空取消）：", text=old)
        if not ok:
            return
        new = new.strip()
        if not new or new == old:
            return
        if new in books:
            QMessageBox.warning(self, "重命名账本", f"账本“{new}”已存在。")
            return
        n = self.portfolio.rename_book(old, new)
        self._save_and_refresh()
        self.statusBar().showMessage(f"已把“{old}”改名为“{new}”，共 {n} 项", 6000)

    # ------------------------------------------------------------ 增删投资
    def add_investment(self):
        n = len(self.portfolio.investments) + 1
        name = f"投资{n}"
        while self.portfolio.find(name):
            n += 1
            name = f"投资{n}"
        inv = Investment(name=name, book=self.book_combo.currentData() or "")
        self.portfolio.add(inv)
        self._current = inv
        self.refresh()
        self.name_edit.setFocus()
        self.name_edit.selectAll()
        msg = f"已新建“{name}”"
        if inv.book:
            msg += f"（账本：{inv.book}）"
        self.statusBar().showMessage(msg + "，填写市值与交易后自动计算收益", 6000)

    def delete_investment(self):
        inv = self._selected_or_warn()
        if inv is None:
            return
        self._delete_inv(inv)

    def _delete_inv(self, inv: Investment):
        ret = QMessageBox.question(
            self, "确认", f"删除投资条目“{inv.name}”及其全部交易记录？",
            QMessageBox.Yes | QMessageBox.No)
        if ret != QMessageBox.Yes:
            return
        self.portfolio.remove(inv)
        if self._current is inv:
            self._current = None
        self._save_and_refresh()

    def _restore_inv(self, inv: Investment):
        val, ok = QInputDialog.getDouble(
            self, "移回持仓",
            f"为“{inv.name}”填写当前市值（{inv.currency}）：",
            max(0.01, inv.current_value or 0.01), 0.01, 1e15, 2)
        if not ok:
            return
        inv.current_value = val
        self._current = inv
        self._save_and_refresh()

    # ------------------------------------------------------------ 交易增删改
    def add_transaction(self):
        inv = self._selected_or_warn()
        if inv is None:
            return
        dlg = TransactionDialog(self, inv.currency)
        if dlg.exec() == QDialog.Accepted:
            inv.transactions.append(dlg.result_tx())
            self._save_and_refresh()

    def edit_transaction(self):
        inv = self._selected_or_warn()
        if inv is None:
            return
        row = self.tx_table.currentRow()
        txs = inv.sorted_transactions()
        if not (0 <= row < len(txs)):
            QMessageBox.information(self, "提示", "请先在表格中选择一行交易。")
            return
        old = txs[row]
        dlg = TransactionDialog(self, inv.currency, old)
        if dlg.exec() == QDialog.Accepted:
            new = dlg.result_tx()
            i = inv.transactions.index(old)
            inv.transactions[i] = new
            self._save_and_refresh()

    def delete_transaction(self):
        inv = self._selected_or_warn()
        if inv is None:
            return
        row = self.tx_table.currentRow()
        txs = inv.sorted_transactions()
        if not (0 <= row < len(txs)):
            QMessageBox.information(self, "提示", "请先在表格中选择一行交易。")
            return
        old = txs[row]
        inv.transactions.remove(old)
        self._save_and_refresh()

    # ------------------------------------------------------------ 文件操作
    def open_json(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "打开数据", "", "数据文件 (*.json);;所有文件 (*)")
        if not path:
            return
        try:
            self.portfolio = Portfolio.load_json(path)
        except Exception as e:
            QMessageBox.critical(self, "打开失败", f"无法打开 {path}:\n{e}")
            return
        self.data_path = path
        self._current = None
        self._apply_sort_pref()
        self.refresh()

    def save_json_as(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "另存数据", "portfolio.json", "数据文件 (*.json)")
        if not path:
            return
        try:
            self.portfolio.save_json(path)
            daily_snapshot(path)
        except Exception as e:
            QMessageBox.critical(self, "保存失败", str(e))
            return
        self.data_path = path

    def restore_backup(self):
        """从 .bak 或每日归档恢复；恢复前把当前数据另存一份 before-restore。"""
        path = self.data_path or self._default_data_path()
        items = list_backups(path)
        if not items:
            QMessageBox.information(
                self, "从备份恢复",
                "还没有备份。\n\n每次保存会自动生成同名 .bak，"
                "并把每天首份保存的状态归档到 backups/ 目录。")
            return
        labels = [f"{datetime.fromtimestamp(ts).strftime('%Y-%m-%d %H:%M')}    "
                  f"{os.path.basename(p)}" for p, ts in items]
        item, ok = QInputDialog.getItem(self, "从备份恢复",
                                        "选择备份（越靠上越新）：", labels, 0, False)
        if not ok or not item:
            return
        chosen = items[labels.index(item)][0]
        ret = QMessageBox.question(
            self, "确认恢复",
            f"将用以下备份覆盖当前数据：\n{chosen}\n\n"
            "当前数据会先另存为 backups/before-restore-*.json。继续？",
            QMessageBox.Yes | QMessageBox.No)
        if ret != QMessageBox.Yes:
            return
        try:
            safety = restore(chosen, path)
            self.portfolio = Portfolio.load_json(path)
        except Exception as e:
            QMessageBox.critical(self, "恢复失败", str(e))
            return
        self.data_path = path
        self._current = None
        self._apply_sort_pref()
        self.refresh()
        msg = f"已从 {os.path.basename(chosen)} 恢复"
        if safety:
            msg += f"；原数据存于 {os.path.basename(safety)}"
        self.statusBar().showMessage(msg, 10000)

    def export_excel(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "导出 Excel", "投资数据.xlsx", "Excel 文件 (*.xlsx)")
        if not path:
            return
        try:
            export_to_excel(path, self.portfolio)
        except Exception as e:
            QMessageBox.critical(self, "导出失败", str(e))
            return
        QMessageBox.information(self, "导出成功", f"已导出到:\n{path}")

    def import_excel(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "导入 Excel", "", "Excel 文件 (*.xlsx)")
        if not path:
            return
        try:
            new_pf = import_from_excel(path)
        except Exception as e:
            QMessageBox.critical(self, "导入失败", str(e))
            return
        if (self.portfolio.investments or self.data_path):
            ret = QMessageBox.question(
                self, "确认", "导入将覆盖当前全部数据，是否继续？",
                QMessageBox.Yes | QMessageBox.No)
            if ret != QMessageBox.Yes:
                return
        self.portfolio = new_pf
        self.data_path = None
        self._current = None
        self._apply_sort_pref()
        self.refresh()
        QMessageBox.information(
            self, "导入成功",
            f"已导入 {len(new_pf.investments)} 个投资条目、{len(new_pf.tags)} 个标签。")

    def show_about(self):
        msg = (
            "<b>投资年化收益计算 (XIRR / TWRR)</b><br><br>"
            "支持：普通存款、股票、ETF、基金、理财。<br>"
            "任意类型均可选择币种；选择非人民币币种即按外币投资处理，"
            "每笔交易记录汇率，期末用当前汇率估值，人民币收益自动包含汇率波动。<br><br>"
            "<b>标签</b>：在“工具→标签管理”里新建标签并设置颜色（如“招商”“同花顺”），"
            "然后在条目详情里点“选择标签…”为条目勾选多个标签；"
            "点标签块可直接移除。左侧顶部可按标签筛选。<br>"
            "<b>按标签排序</b>：勾选左侧“按标签排序”后，同一标签的条目排在一起；"
            "多标签条目按第一个标签归组，无标签的排在最后；"
            "分组先后就是“标签管理”里的顺序，可用上移/下移调整。"
            "该勾选状态会存进 JSON 与 Excel（“设置”页）。<br>"
            "<b>条目内标签顺序</b>：在条目详情的标签行，右键某个标签可左移/右移（左键点击是移除）；"
            "也可以打开“选择标签…”用上移/下移调整，第一个标签即为分组标签。<br><br>"
            "<b>已清仓列表</b>：当前市值为 0 且已有交易记录的条目会自动归入下方"
            "“已清仓”列表，仍可正常编辑（改市值、改交易、改标签都可以）；"
            "把市值改回非 0 会自动回到持仓列表；右键可“移回持仓”或删除。<br><br>"
            "<b>现金流约定</b>：买入/申购/存入 = 投入资金(负)；"
            "卖出/赎回/取出/分红/利息 = 收回资金(正)；当前市值作为期末正现金流。<br><br>"
            "<b>XIRR</b>：按交易日折算的人民币口径内部收益率(年化)。<br>"
            "<b>TWRR</b>：时间加权收益率。填“当日整仓市值”后计算精确值；"
            "未填时按成本估算(打星标注)。<br><br>"
            "<b>外币理财</b>：每笔交易记录汇率，期末用当前汇率估值，"
            "人民币收益已自动包含汇率波动；另显示“外币口径(不含汇率)”的 XIRR/TWRR。<br><br>"
            "数据默认保存到程序目录下的 portfolio.json，"
            "可通过“文件→另存数据”更换位置；"
            "Excel 导出后也可再导入(可往返，含标签)。"
        )
        QMessageBox.information(self, "使用说明", msg)
