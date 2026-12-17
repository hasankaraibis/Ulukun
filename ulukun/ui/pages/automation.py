"""Advanced → Automation: Auto Cinema, lights off with the PC, evening schedule. All OFF by default."""
from __future__ import annotations

from PySide6.QtCore import QTime
from PySide6.QtWidgets import (QCheckBox, QComboBox, QHBoxLayout, QLineEdit, QScrollArea, QTimeEdit, QVBoxLayout,
                               QWidget)

from ... import modes
from ..widgets import Card, InfoButton, ToggleSwitch, check, label


def _switch_row(card: Card, text: str, on: bool, accent: str, slot) -> ToggleSwitch:
    sw = ToggleSwitch(on, accent)
    sw.toggled.connect(slot)
    card.header.addWidget(sw)
    return sw


class AutomationPage(QWidget):
    def __init__(self, app) -> None:
        super().__init__()
        self.app, self.engine = app, app.engine
        a = self.engine.cfg["automation"]
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 16, 24, 20)
        outer.addWidget(label("Automation", "h1"))
        outer.addWidget(label("Everything here is optional and off until you switch it on.", "muted"))
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        holder = QWidget()
        v = QVBoxLayout(holder)
        v.setContentsMargins(0, 8, 8, 0)
        v.setSpacing(12)
        sc.setWidget(holder)
        outer.addWidget(sc, 1)

        # --- auto cinema
        c = Card("Auto Cinema", "When a video plays fullscreen in a video app or browser, switch to Cinema mode. "
                 "When you leave fullscreen, your previous lights come back.", icon="")
        self.cinema = _switch_row(c, "", a["auto_cinema"], app.accent, lambda on: self._set("auto_cinema", bool(on)))
        row = QHBoxLayout()
        row.addWidget(label("Video apps", ""))
        row.addWidget(InfoButton("Video apps", "Programs that count as video players, separated by commas "
                                 "(the .exe name). Browsers are included because streaming sites play there.\n"
                                 "Note: any fullscreen window of these apps counts, e.g. a browser game in F11 "
                                 "fullscreen."))
        self.apps = QLineEdit(", ".join(a["video_apps"]))
        self.apps.editingFinished.connect(self._apps_changed)
        row.addWidget(self.apps, 1)
        c.lay.addLayout(row)
        self.cinema_status = label("", "muted")
        c.lay.addWidget(self.cinema_status)
        v.addWidget(c)

        # --- lights off with the PC
        c = Card("Lights off with your PC", "Turn the lights off when you're away, and back on when you return.",
                 icon="")
        self.offs = {}
        for key, text, help_text in (
                ("off_on_lock", "When the PC is locked (Win+L)",
                 "Lights go off on the lock screen and come back when you unlock."),
                ("off_on_sleep", "When the PC goes to sleep",
                 "Lights go off right before sleep. After waking up, Ulukun reconnects the devices and turns them back "
                 "on."),
                ("off_on_monitor", "When the monitor turns off",
                 "Lights go off when Windows turns the screen off after inactivity, and come back when it turns on.")):
            self.offs[key] = check(text, a[key], lambda on, key=key: self._set(key, bool(on)), help_text)
            c.lay.addWidget(self.offs[key])
        v.addWidget(c)

        # --- schedule
        c = Card("Evening schedule", "Use a calmer mode at night automatically, then switch back in the morning.",
                 icon="")
        self.schedule = _switch_row(c, "", a["schedule"], app.accent,
                                    lambda on: self._set("schedule", bool(on), resched=True))
        row = QHBoxLayout()
        row.addWidget(label("From", ""))
        self.t_start = QTimeEdit(QTime.fromString(a["schedule_start"], "HH:mm"))
        self.t_start.setDisplayFormat("HH:mm")
        self.t_start.timeChanged.connect(lambda t: self._set("schedule_start", t.toString("HH:mm"), resched=True))
        row.addWidget(self.t_start)
        row.addWidget(label("to", ""))
        self.t_end = QTimeEdit(QTime.fromString(a["schedule_end"], "HH:mm"))
        self.t_end.setDisplayFormat("HH:mm")
        self.t_end.timeChanged.connect(lambda t: self._set("schedule_end", t.toString("HH:mm"), resched=True))
        row.addWidget(self.t_end)
        row.addSpacing(16)
        row.addWidget(label("use mode", ""))
        self.mode = QComboBox()
        for mid in modes.ORDER:
            self.mode.addItem(modes.DEFAULT_MODES[mid]["name"], mid)
        self.mode.setCurrentIndex(max(0, self.mode.findData(a["schedule_mode"])))
        self.mode.currentIndexChanged.connect(
            lambda _i: self._set("schedule_mode", self.mode.currentData(), resched=True))
        row.addWidget(self.mode)
        row.addWidget(InfoButton("Evening schedule", "Between these times Ulukun switches to the chosen mode. At the "
                                 "end time it goes back to what you had before, unless you changed the lights "
                                 "yourself in between. Times can pass midnight (e.g. 23:00 to 07:00)."))
        row.addStretch(1)
        c.lay.addLayout(row)
        v.addWidget(c)
        v.addStretch(1)

    def _set(self, key: str, value, resched: bool = False) -> None:
        self.engine.cfg["automation"][key] = value
        self.engine.save()
        if resched:
            self.app.automation.schedule_changed()

    def _apps_changed(self) -> None:
        apps = [x.strip().lower() for x in self.apps.text().split(",") if x.strip()]
        self._set("video_apps", apps)

    def refresh(self) -> None:
        """Show what was changed from outside this page. Sends nothing."""
        a = self.engine.cfg["automation"]
        todo = [(self.cinema, self.cinema.setChecked, a["auto_cinema"]),
                (self.schedule, self.schedule.setChecked, a["schedule"]),
                (self.apps, self.apps.setText, ", ".join(a["video_apps"])),
                (self.t_start, self.t_start.setTime, QTime.fromString(a["schedule_start"], "HH:mm")),
                (self.t_end, self.t_end.setTime, QTime.fromString(a["schedule_end"], "HH:mm")),
                (self.mode, self.mode.setCurrentIndex, max(0, self.mode.findData(a["schedule_mode"])))]
        for key, w in self.offs.items():
            box = w.findChild(QCheckBox)
            todo.append((box, box.setChecked, a[key]))
        for w, show, value in todo:
            w.blockSignals(True)
            show(value)
            w.blockSignals(False)
            w.update()

    def tick(self) -> None:
        a = self.engine.cfg["automation"]
        self.cinema_status.setText(self.app.automation.status if a["auto_cinema"] else "Off.")
