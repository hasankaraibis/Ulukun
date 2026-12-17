"""Advanced → Effects: searchable effect gallery + full settings with (i) help."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QCursor, QIcon
from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QMenu, QPushButton,
                               QScrollArea, QVBoxLayout, QWidget)

from ... import modes
from ...effects import BY_NAME, EFFECTS
from ..swatch import swatch_pixmap
from ..widgets import Card, ParamForm, label

ALL = "__all__"
CATS = ["All", "Screen", "Basic", "Rainbow", "Motion", "Particles", "Audio"]


class EffectsPage(QWidget):
    def __init__(self, app) -> None:
        super().__init__()
        self.app, self.engine = app, app.engine
        self.target = ALL
        self.cat = "All"
        self._shown = None
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 16, 24, 20)
        v.setSpacing(12)
        v.addWidget(label("Effects", "h1"))

        top = QHBoxLayout()
        top.addWidget(label("Apply to", "muted"))
        self.target_box = QComboBox()
        self.target_box.setToolTip("All devices: the effect goes to every light. Pick one device to give it its "
                                   "own effect (this switches Devices to 'Separate').")
        self.target_box.currentIndexChanged.connect(self._target_changed)
        top.addWidget(self.target_box)
        top.addSpacing(12)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search effects…")
        self.search.textChanged.connect(self._filter)
        top.addWidget(self.search, 1)
        v.addLayout(top)

        chips = QHBoxLayout()
        self.chips = {}
        for c in CATS:
            b = QPushButton(c)
            b.setObjectName("chipbtn")
            b.setCheckable(True)
            b.setChecked(c == "All")
            b.clicked.connect(lambda _=False, c=c: self._set_cat(c))
            chips.addWidget(b)
            self.chips[c] = b
        chips.addStretch(1)
        v.addLayout(chips)

        body = QHBoxLayout()
        body.setSpacing(16)
        self.list = QListWidget()
        self.list.setViewMode(QListWidget.IconMode)
        self.list.setResizeMode(QListWidget.Adjust)
        self.list.setMovement(QListWidget.Static)
        self.list.setIconSize(QSize(132, 44))
        self.list.setGridSize(QSize(152, 86))
        self.list.setSpacing(6)
        self.list.setWordWrap(True)
        for e in EFFECTS:
            it = QListWidgetItem(QIcon(swatch_pixmap(e.name)), e.name)
            it.setData(Qt.UserRole, e.name)
            it.setToolTip(e.description)
            self.list.addItem(it)
        self.list.itemClicked.connect(self._picked)
        body.addWidget(self.list, 5)

        self.side = Card()
        self.side.setMinimumWidth(440)
        self.title = label("", "h2")
        self.desc = label("", "muted")
        self.side.lay.addWidget(self.title)
        self.side.lay.addWidget(self.desc)
        btns = QHBoxLayout()
        self.overlay_btn = QPushButton("Show capture areas on my screen")
        self.overlay_btn.setCheckable(True)
        self.overlay_btn.setToolTip("Draws a box on your monitor for every LED, showing exactly which part of the "
                                    "picture it copies. The boxes are invisible to the capture.")
        self.overlay_btn.toggled.connect(app.toggle_overlay)
        btns.addWidget(self.overlay_btn)
        self.key_btn = QPushButton("")
        self.key_btn.clicked.connect(lambda: app.edit_shortcut(self._action()))
        btns.addWidget(self.key_btn)
        btns.addStretch(1)
        self.side.lay.addLayout(btns)
        self.form = ParamForm()
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        holder = QWidget()
        hl = QVBoxLayout(holder)
        hl.setContentsMargins(0, 0, 8, 0)
        hl.addWidget(self.form)
        hl.addStretch(1)
        sc.setWidget(holder)
        self.side.lay.addWidget(sc, 1)
        save = QPushButton("Save current setup to a mode…")
        save.setToolTip("Store what the selected device(s) show (effect, settings, brightness) into one of the "
                        "Quick Mode buttons.")
        save.clicked.connect(self._save_menu)
        self.side.lay.addWidget(save)
        body.addWidget(self.side, 4)
        v.addLayout(body, 1)
        self.refresh()

    # ------------------------------------------------------------------------------------------
    def keys(self) -> list[str]:
        return self.engine.keys() if self.target == ALL else [self.target]

    def refresh(self) -> None:
        self.target_box.blockSignals(True)
        self.target_box.clear()
        self.target_box.addItem("All devices", ALL)
        for d in self.engine.devices:
            self.target_box.addItem(d.info.name, d.info.key)
        idx = self.target_box.findData(self.target)
        self.target_box.setCurrentIndex(max(0, idx))
        self.target = self.target_box.currentData()
        self.target_box.blockSignals(False)
        self._show()

    def _show(self, force: bool = False) -> None:
        keys = self.keys()
        if not keys:
            return
        name = self.engine.effect_name_for(keys[0])
        eff = self.engine.device_effect(keys[0])
        mixed = len({self.engine.effect_name_for(k) for k in keys}) > 1
        values = dict(eff.v)
        if "screen" in values:
            values["screen"] = self.engine.cfg["screen"]
        self.sync_overlay()
        self.refresh_shortcut()
        sig = (name, tuple(keys), self.engine.mode_for(keys[0]), mixed)
        if sig == self._shown and not force:
            self.form.set_values(values)     # a value may have been changed on another page
            return
        self._shown = sig
        mid = self.engine.mode_for(keys[0])
        self.title.setText(name + ("  (some devices differ)" if mixed else ""))
        extra = f" Part of the {modes.DEFAULT_MODES[mid]['name']} mode: changes are saved into it." \
            if mid in modes.DEFAULT_MODES else ""
        self.desc.setText(eff.description + extra)
        self.overlay_btn.setVisible(eff.uses_screen)
        self.form.clear()
        if not eff.params:
            self.form.add_widget(label("This effect has no settings.", "muted"))
        self.form.build(eff.params, values,
                        lambda k, val, n=name: self.app.set_param(self.keys(), n, k, val))
        for i in range(self.list.count()):
            it = self.list.item(i)
            if it.data(Qt.UserRole) == name:
                self.list.setCurrentItem(it)

    def _action(self) -> str | None:
        """What a shortcut for the shown effect would do: pick it, or the mode it is part of."""
        keys = self.keys()
        if not keys:
            return None
        mid = self.engine.mode_for(keys[0])
        return f"mode:{mid}" if mid in modes.DEFAULT_MODES else f"effect:{self.engine.effect_name_for(keys[0])}"

    def refresh_shortcut(self) -> None:
        self.app.shortcut_button(self.key_btn, self._action())

    def sync_overlay(self) -> None:
        """The button shows whether the capture boxes are on the screen right now."""
        self.overlay_btn.blockSignals(True)
        self.overlay_btn.setChecked(self.app.overlay.isVisible())
        self.overlay_btn.blockSignals(False)

    def _target_changed(self, _i) -> None:
        self.target = self.target_box.currentData()
        self._show()

    def _picked(self, item) -> None:
        self.app.apply_effect(item.data(Qt.UserRole), self.keys())
        self._show(force=True)

    def _set_cat(self, c: str) -> None:
        self.cat = c
        for k, b in self.chips.items():
            b.setChecked(k == c)
        self._filter()

    def _filter(self) -> None:
        q = self.search.text().strip().lower()
        for i in range(self.list.count()):
            it = self.list.item(i)
            cls = BY_NAME[it.data(Qt.UserRole)]
            ok = (self.cat == "All" or cls.category == self.cat) and (
                not q or q in cls.name.lower() or q in cls.description.lower())
            it.setHidden(not ok)

    def _save_menu(self) -> None:
        m = QMenu(self)
        for mid in modes.ORDER:
            a = m.addAction(f"Save into “{modes.DEFAULT_MODES[mid]['name']}”")
            a.triggered.connect(lambda _=False, mid=mid: self.app.save_into_mode(mid, self.keys()))
        m.exec(QCursor.pos())
