"""Choosing a keyboard shortcut: the dialog that records the keys, and the list in Settings."""
from __future__ import annotations

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtWidgets import (QComboBox, QDialog, QHBoxLayout, QLabel, QMessageBox, QPushButton, QVBoxLayout, QWidget)

from .. import hotkeys
from . import theme
from .widgets import InfoButton, label

HELP = ("Press this shortcut anywhere in Windows, even when Ulukun is hidden, and all your lights change.\n\n"
        "Use at least two of Ctrl, Alt and Shift together with another key, for example Ctrl+Alt+R. "
        "An effect starts with the settings you last gave it.\n\n"
        "Each mode or effect can have one shortcut.")
QT_MODS = ((Qt.ControlModifier, hotkeys.MOD_CONTROL), (Qt.AltModifier, hotkeys.MOD_ALT),
           (Qt.ShiftModifier, hotkeys.MOD_SHIFT), (Qt.MetaModifier, hotkeys.MOD_WIN))


class KeyField(QLabel):
    """Shows the keys while they are pressed."""

    pressed = Signal(int, int)           # modifiers, key
    held = Signal(int)                   # only modifiers so far
    enter = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("keyfield")
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumHeight(74)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.PointingHandCursor)

    @staticmethod
    def _mods(e) -> int:
        # Qt leaves out Ctrl and Alt when they type a character (AltGr), so ask Windows as well
        return sum(m for q, m in QT_MODS if e.modifiers() & q) | hotkeys.held_modifiers()

    def mousePressEvent(self, e) -> None:
        self.setFocus()

    def event(self, e) -> bool:
        if e.type() == QEvent.ShortcutOverride:                      # every key belongs to this field
            e.accept()
            return True
        if e.type() == QEvent.KeyPress and e.key() in (Qt.Key_Tab, Qt.Key_Backtab) \
                and not e.modifiers() & (Qt.ControlModifier | Qt.AltModifier):
            return super().event(e)                                  # Tab moves on to the buttons
        if e.type() == QEvent.KeyPress:
            self.keyPressEvent(e)
            return True
        return super().event(e)

    def keyPressEvent(self, e) -> None:
        if e.isAutoRepeat():
            return
        vk = e.nativeVirtualKey() or (e.key() if e.key() < 0x100 else 0)
        mods = self._mods(e)
        if vk in hotkeys.MODIFIER_KEYS or e.key() in (Qt.Key_Control, Qt.Key_Alt, Qt.Key_AltGr, Qt.Key_Shift,
                                                      Qt.Key_Meta):
            self.held.emit(mods)
        elif not mods and e.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.enter.emit()
        elif not mods and e.key() == Qt.Key_Escape:
            e.ignore()
            self.window().reject()
        elif vk:
            self.pressed.emit(mods, vk)

    def keyReleaseEvent(self, e) -> None:
        if not e.isAutoRepeat():
            self.held.emit(self._mods(e))


class ShortcutDialog(QDialog):
    """Pick an action (unless it is given) and press its keys. After Save: .action and .keys."""

    def __init__(self, app, action: str | None = None) -> None:
        super().__init__(app)
        self.app, self.cfg = app, app.engine.cfg
        self.action = action
        self.keys: hotkeys.Keys | None = None
        self.setObjectName("shortcut")
        self.setWindowTitle("Keyboard shortcut")
        self.setMinimumWidth(460)
        self.setSizeGripEnabled(False)
        v = QVBoxLayout(self)
        v.setContentsMargins(22, 18, 22, 18)
        v.setSpacing(12)

        head = QHBoxLayout()
        self.title = label("", "h2")
        head.addWidget(self.title)
        head.addWidget(InfoButton("Keyboard shortcut", HELP))
        head.addStretch(1)
        v.addLayout(head)

        self.box: QComboBox | None = None
        if action is None:
            self.title.setText("New shortcut for")
            taken = hotkeys.bindings(self.cfg)
            self.box = QComboBox()
            self.box.setMaxVisibleItems(16)
            for a, name in hotkeys.ACTIONS.items():
                self.box.addItem(name + (f"  ({hotkeys.text(taken[a])})" if a in taken else ""), a)
            # start at the first one that has no shortcut yet
            self.box.setCurrentIndex(next((i for i, a in enumerate(hotkeys.ACTIONS) if a not in taken), 0))
            self.action = self.box.currentData()
            self.box.currentIndexChanged.connect(self._picked)
            self.box.activated.connect(lambda _i: self.field.setFocus())
            v.addWidget(self.box)
        else:
            self.title.setText(f"Shortcut for {hotkeys.ACTIONS[action]}")

        self.field = KeyField()
        self.field.pressed.connect(self.press)
        self.field.held.connect(self._held)
        self.field.enter.connect(self._save)
        v.addWidget(self.field)
        self.note = label("", "muted")
        self.note.setMinimumHeight(54)
        self.note.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        v.addWidget(self.note)

        btns = QHBoxLayout()
        self.remove_btn = QPushButton("Remove shortcut")
        self.remove_btn.clicked.connect(self._remove)
        btns.addWidget(self.remove_btn)
        btns.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        btns.addWidget(cancel)
        self.save_btn = QPushButton("Save")
        self.save_btn.setObjectName("primary")
        self.save_btn.clicked.connect(self._save)
        btns.addWidget(self.save_btn)
        for b in (self.remove_btn, cancel, self.save_btn):
            b.setAutoDefault(False)
        v.addLayout(btns)

        self._picked()
        self.field.setFocus()
        theme.dark_title_bar(int(self.winId()))

    # ------------------------------------------------------------------------------------------
    def _picked(self, _i: int = 0) -> None:
        if self.box is not None:
            self.action = self.box.currentData()
        self.remove_btn.setVisible(self.action in hotkeys.bindings(self.cfg))
        if self.keys:
            self.press(*self.keys)               # the note depends on the action
        else:
            self._held(0)
            self._say("Hold Ctrl and Alt, then press a letter or a number.")
            self.save_btn.setEnabled(False)

    def _held(self, mods: int) -> None:
        if self.keys:
            return                               # keep showing what was recorded
        now = hotkeys.bindings(self.cfg).get(self.action)
        idle = f"Now: {hotkeys.text(now)}" if now else "Press the keys now"
        self.field.setText(" + ".join([*hotkeys.mod_names(mods), "…"]) if hotkeys.mod_names(mods) else idle)

    def _say(self, text: str, warn: bool = False) -> None:
        self.note.setText(("⚠ " if warn else "") + text)

    def press(self, mods: int, vk: int) -> None:
        """These keys were pressed: show them and say whether they can be used."""
        self.keys = None
        self.save_btn.setEnabled(False)
        self.field.setText(" + ".join([*hotkeys.mod_names(mods), hotkeys.key_name(vk)]))
        why = hotkeys.problem(mods, vk)
        if why:
            self._say(why, True)
            return
        keys = (mods, vk)
        if not self.app.shortcut_is_free(keys):
            self._say(f"Another app already uses {hotkeys.text(keys)}. Press different keys.", True)
            return
        self.keys = keys
        self.save_btn.setEnabled(True)
        notes = []
        other = hotkeys.action_for(self.cfg, keys)
        if other and other != self.action:
            notes.append(f"{hotkeys.ACTIONS[other]} uses these keys now. If you save, it loses them.")
        ch = hotkeys.typed_character(keys)
        if ch:
            notes.append(f"On your keyboard, AltGr types “{ch}” with this key. You can't type it that way while "
                         "this shortcut is on.")
        if not self.cfg.get("hotkeys_enabled", True):
            notes.append("Shortcuts are switched off. Saving switches them on.")
        self._say("\n".join(notes) or "These keys are free.", bool(notes))

    def _save(self) -> None:
        if self.keys:
            self.accept()

    def _remove(self) -> None:
        self.keys = None
        self.accept()


class ShortcutList(QWidget):
    """All shortcuts, each with a button to change it and one to remove it."""

    def __init__(self, app) -> None:
        super().__init__()
        self.app, self.cfg = app, app.engine.cfg
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)
        self.rows_box = QVBoxLayout()
        self.rows_box.setSpacing(6)
        v.addLayout(self.rows_box)
        self.rows: dict[str, QWidget] = {}
        h = QHBoxLayout()
        self.add_btn = QPushButton("+  Add shortcut…")
        self.add_btn.setToolTip("Give any mode or effect its own shortcut.")
        self.add_btn.clicked.connect(lambda: app.edit_shortcut())
        h.addWidget(self.add_btn)
        h.addStretch(1)
        self.reset_btn = QPushButton("Reset shortcuts")
        self.reset_btn.setToolTip("Back to the original shortcuts. The ones you added are removed.")
        self.reset_btn.clicked.connect(self._reset)
        h.addWidget(self.reset_btn)
        v.addLayout(h)

    def refresh(self) -> None:
        for w in self.rows.values():
            self.rows_box.removeWidget(w)
            w.hide()                             # deleted later: it may hold the button just clicked
            w.deleteLater()
        self.rows = {}
        for action, keys in hotkeys.bindings(self.cfg).items():
            self.rows[action] = w = self._row(action, keys)
            self.rows_box.addWidget(w)
        self.reset_btn.setEnabled(bool(self.cfg.get("hotkeys")))

    def _row(self, action: str, keys: hotkeys.Keys) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(QLabel(hotkeys.ACTIONS[action]))
        h.addStretch(1)
        ch = hotkeys.typed_character(keys)
        note = ""
        if action in self.app.hotkeys_failed:
            note = "⚠ Doesn't work: another app uses these keys"
        elif ch and self.cfg.get("hotkeys_enabled", True):
            note = f"Blocks AltGr+{hotkeys.key_name(keys[1])} for typing “{ch}”"
        w.note = QLabel(note)
        w.note.setObjectName("muted")
        h.addWidget(w.note)
        w.change = QPushButton(hotkeys.text(keys))
        w.change.setMinimumWidth(130)
        w.change.setToolTip("Change this shortcut.")
        w.change.setCursor(Qt.PointingHandCursor)
        w.change.clicked.connect(lambda: self.app.edit_shortcut(action))
        h.addWidget(w.change)
        w.remove = QPushButton("✕")
        w.remove.setFixedWidth(34)
        w.remove.setStyleSheet("padding:7px 0;")
        w.remove.setToolTip("Remove this shortcut.")
        w.remove.setCursor(Qt.PointingHandCursor)
        w.remove.clicked.connect(lambda: self.app.set_shortcut(action, None))
        h.addWidget(w.remove)
        return w

    def _reset(self) -> None:
        if QMessageBox.question(self.window(), "Reset shortcuts", "Go back to the original shortcuts? The ones you "
                                "added or changed are lost.") == QMessageBox.Yes:
            self.cfg["hotkeys"] = {}
            self.app.engine.save()
            self.app.update_hotkeys()
