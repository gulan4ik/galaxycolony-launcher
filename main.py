#!/usr/bin/env python3
"""Galaxy Colony Launcher — нативное окно на PySide6 в стиле мода.

Дизайн: глубокий космос, графит, циан #5be0ff, фиолет #a06bff, малиновый #ff4d6d.
Логика: core.py (Java 21, NeoForge 21.1.235, SHA-256 синхронизация, авторизация).
"""
from __future__ import annotations

import random
import sys
import threading

from PySide6.QtCore import Qt, QTimer, QPoint, QRectF
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen, QRadialGradient, QBrush
from PySide6.QtWidgets import (QApplication, QFrame, QLabel, QLineEdit, QPushButton,
                               QTextEdit, QVBoxLayout, QHBoxLayout, QProgressBar,
                               QWidget, QMessageBox, QGraphicsDropShadowEffect, QCheckBox,
                               QDialog, QSlider, QDialogButtonBox)
try:
    import fcntl
except ImportError:
    fcntl = None

import core

CYAN = "#5be0ff"
VIOLET = "#a06bff"
CRIMSON = "#ff4d6d"
BG = "#080a12"
CARD = "#121722"
BORDER = "#283246"
TEXT = "#e8edf7"
MUTED = "#8895ad"

QSS = f"""
QWidget#root {{ background: {BG}; color: {TEXT}; font-family: "Segoe UI", "SF Pro Text", system-ui; }}
QLabel {{ color: {TEXT}; background: transparent; }}
QLabel#title {{ font-size: 26px; font-weight: 800; color: {CYAN}; letter-spacing: 2px; }}
QLabel#sub {{ font-size: 11px; color: {MUTED}; letter-spacing: 1px; }}
QLabel#cardTitle {{ font-size: 14px; font-weight: 700; color: #d5e4ff; }}
QLabel#field {{ font-size: 11px; color: {MUTED}; }}
QLabel#badge {{ font-size: 10px; padding: 3px 9px; border-radius: 10px;
                background: #1b2232; color: {MUTED}; border: 1px solid {BORDER}; }}
QLabel#badgeOk {{ font-size: 10px; padding: 3px 9px; border-radius: 10px;
                  background: #12362e; color: #6ef0b5; border: 1px solid #1e6b52; }}
QLabel#status {{ font-size: 13px; color: #c9d9f2; }}
QFrame#card {{ background: {CARD}; border: 1px solid {BORDER}; border-radius: 12px; }}
QLineEdit {{ background: #0b0f18; border: 1px solid #2b354b; border-radius: 7px;
             padding: 8px 10px; color: {TEXT}; font-size: 13px; selection-background-color: #1e5f7a; }}
QLineEdit:focus {{ border: 1px solid {CYAN}; }}
QPushButton {{ background: #1b2436; color: #d8e4f8; border: 1px solid #33415c;
               border-radius: 7px; padding: 9px 14px; font-size: 12px; font-weight: 600; }}
QPushButton:hover {{ background: #243048; border-color: {CYAN}; }}
QPushButton:disabled {{ background: #151a25; color: #5d6880; border-color: #202838; }}
QPushButton#primary {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #1d7ea3,stop:1 #6b4bb5);
                       color: white; border: 1px solid #5be0ff; font-size: 13px; }}
QPushButton#primary:hover {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #2899c4,stop:1 #8660d9); }}
QPushButton#primary:disabled {{ background: #171d2a; color: #5d6880; border: 1px solid #202838; }}
QPushButton#danger {{ background: #2c1722; color: #ff8fa3; border: 1px solid #6b2b42; }}
QPushButton#win {{ background: transparent; border: 0; font-size: 14px; color: #8895ad; padding: 4px 10px; }}
QPushButton#win:hover {{ color: {CRIMSON}; }}
QProgressBar {{ background: #0c111c; border: 1px solid {BORDER}; border-radius: 6px; height: 10px; text-align: center; }}
QProgressBar::chunk {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 {CYAN},stop:1 {VIOLET}); border-radius: 5px; }}
QTextEdit {{ background: #090d16; border: 1px solid #212a3c; border-radius: 8px;
             color: #93a8c8; font-family: "SF Mono", "Consolas", monospace; font-size: 11px; padding: 8px; }}
"""


class StarBackground(QWidget):
    """Космический фон с градиентом, туманностью и звёздами."""
    def __init__(self, parent):
        super().__init__(parent)
        rnd = random.Random(42)
        self.stars = [(rnd.random(), rnd.random(), rnd.choice([0.6, 0.9, 1.2, 1.7]),
                       rnd.uniform(0.35, 0.95)) for _ in range(150)]

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        g = QLinearGradient(0, 0, w, h)
        g.setColorAt(0, QColor("#070a13"))
        g.setColorAt(0.55, QColor("#0d1220"))
        g.setColorAt(1, QColor("#120e20"))
        p.fillRect(self.rect(), g)
        # туманности
        for cx, cy, rad, col in [(0.12, 0.12, 0.55, (91, 224, 255, 34)),
                                 (0.90, 0.85, 0.60, (160, 107, 255, 34)),
                                 (0.70, 0.10, 0.35, (255, 77, 109, 16))]:
            rg = QRadialGradient(QPoint(int(w * cx), int(h * cy)), int(max(w, h) * rad))
            rg.setColorAt(0, QColor(*col))
            rg.setColorAt(1, QColor(0, 0, 0, 0))
            p.fillRect(self.rect(), QBrush(rg))
        for sx, sy, size, a in self.stars:
            p.setPen(QPen(QColor(210, 235, 255, int(255 * a)), 1))
            p.drawPoint(int(sx * w), int(sy * h))
            if size > 1.4:
                p.setPen(QPen(QColor(91, 224, 255, int(120 * a)), 1))
                p.drawEllipse(QPoint(int(sx * w), int(sy * h)), 2, 2)


class Emblem(QWidget):
    """Геометрическая эмблема Галактического Ядра."""
    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        cx, cy = self.width() / 2, self.height() / 2
        r = min(cx, cy) - 6
        for i, (rad, color, width) in enumerate([(r, QColor(CYAN), 2), (r * 0.74, QColor(VIOLET), 2),
                                                  (r * 0.44, QColor(CRIMSON), 2)]):
            p.setPen(QPen(color, width))
            p.drawEllipse(QRectF(cx - rad, cy - rad, rad * 2, rad * 2))
        p.setBrush(QBrush(QColor(91, 224, 255, 160)))
        p.setPen(Qt.NoPen)
        p.drawEllipse(QRectF(cx - 5, cy - 5, 10, 10))


class LauncherWindow(QWidget):
    def __init__(self):
        super().__init__()
        self._instance_lock = self._lock_instance()
        if self._instance_lock is None:
            QMessageBox.warning(None, "Galaxy Colony", "Лаунчер уже запущен.")
            raise SystemExit(0)
        self.ls = core.LauncherState()
        self.setWindowFlags(Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFixedSize(900, 650)
        self.setStyleSheet(QSS)
        self._drag = None

        root = QWidget(self)
        root.setObjectName("root")
        lay = QVBoxLayout(root)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.bg = StarBackground(root)
        lay.addWidget(self.bg)
        stack = QVBoxLayout(self.bg)
        stack.setContentsMargins(0, 0, 0, 0)
        stack.setSpacing(0)
        stack.addWidget(self.titlebar())
        body = QHBoxLayout()
        body.setContentsMargins(18, 6, 18, 18)
        body.setSpacing(16)
        stack.addLayout(body)
        body.addWidget(self.sidebar(), 0)
        body.addWidget(self.main_panel(), 1)

        self.setObjectName("root")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(root)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(250)
        if self.ls.token and self.ls.profile.get("password"):
            QTimer.singleShot(300, self.ls.sync)
        elif self.ls.token:
            core.set_status("Введите пароль и выполните вход", busy=False, ready=False)
        self.refresh()

    def titlebar(self):
        bar = QFrame()
        bar.setFixedHeight(36)
        hl = QHBoxLayout(bar)
        hl.setContentsMargins(16, 0, 10, 0)
        tag = QLabel("GALAXY COLONY // LAUNCHER   v1.0")
        tag.setObjectName("sub")
        hl.addWidget(tag)
        hl.addStretch()
        for text, slot, obj in [("─", self.showMinimized, "win"), ("✕", self.close, "danger")]:
            b = QPushButton(text)
            b.setObjectName(obj)
            b.setFixedWidth(30)
            b.clicked.connect(slot)
            hl.addWidget(b)
        settings = QPushButton("⚙")
        settings.setObjectName("win")
        settings.setFixedWidth(30)
        settings.clicked.connect(self.show_settings)
        hl.insertWidget(1, settings)
        return bar

    def _lock_instance(self):
        lock_path = core.APP / "launcher.lock"
        handle = lock_path.open("a+")
        try:
            if fcntl is not None:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            else:
                import msvcrt
                handle.seek(0)
                handle.write("1")
                handle.flush()
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            return handle
        except OSError:
            handle.close()
            return None

    def badge(self, text, ok=False):
        l = QLabel(text)
        l.setObjectName("badgeOk" if ok else "badge")
        return l

    def sidebar(self):
        side = QFrame()
        side.setFixedWidth(215)
        side.setObjectName("card")
        v = QVBoxLayout(side)
        v.setContentsMargins(18, 20, 18, 18)
        v.setSpacing(10)
        emb = Emblem()
        emb.setFixedSize(76, 76)
        v.addWidget(emb, alignment=Qt.AlignHCenter)
        t = QLabel("GALAXY\nCOLONY")
        t.setObjectName("title")
        t.setAlignment(Qt.AlignHCenter)
        v.addWidget(t)
        s = QLabel("ГАЛАКТИЧЕСКАЯ КОЛОНИЯ")
        s.setObjectName("sub")
        s.setAlignment(Qt.AlignHCenter)
        v.addWidget(s)
        v.addSpacing(18)
        self.bJava = self.badge("JAVA 21: —")
        self.bNeo = self.badge("NEOFORGE: —")
        for b in (self.bJava, self.bNeo):
            v.addWidget(b)
        v.addStretch()
        mini = QLabel("Minecraft 1.21.1\nNeoForge 21.1.235\nСервер: arcanum.mc-join.me")
        mini.setObjectName("sub")
        mini.setWordWrap(True)
        v.addWidget(mini)
        return side

    def card(self, title):
        c = QFrame()
        c.setObjectName("card")
        v = QVBoxLayout(c)
        v.setContentsMargins(16, 14, 16, 16)
        v.setSpacing(8)
        t = QLabel(title)
        t.setObjectName("cardTitle")
        v.addWidget(t)
        return c, v

    def main_panel(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(14)

        c1, v1 = self.card("АВТОРИЗАЦИЯ КОЛОНИИ")
        grid = QHBoxLayout()
        self.edUser = QLineEdit()
        self.edUser.setPlaceholderText("Email")
        self.edUser.setText(self.ls.profile.get("username", ""))
        self.edPass = QLineEdit()
        self.edPass.setPlaceholderText("Пароль")
        self.edPass.setEchoMode(QLineEdit.Password)
        self.edPass.setText(self.ls.profile.get("password", ""))
        for e in (self.edUser, self.edPass):
            grid.addWidget(e, 1)
        v1.addLayout(grid)
        btnrow = QHBoxLayout()
        bLogin = QPushButton("Войти")
        bLogin.setObjectName("primary")
        bLogin.clicked.connect(self.login)
        btnrow.addWidget(bLogin)
        self.chkRemember = QCheckBox("Запомнить меня")
        self.chkRemember.setChecked(core.TOKEN_FILE.exists())
        btnrow.addWidget(self.chkRemember)
        btnrow.addStretch()
        v1.addLayout(btnrow)
        v.addWidget(c1)

        c2, v2 = self.card("КЛИЕНТ И ОБНОВЛЕНИЯ")
        self.lblStatus = QLabel("Загрузка...")
        self.lblStatus.setObjectName("status")
        self.lblStatus.setWordWrap(True)
        v2.addWidget(self.lblStatus)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        v2.addWidget(self.progress)
        acts = QHBoxLayout()
        self.bSync = QPushButton("Проверить / докачать")
        self.bSync.clicked.connect(self.sync)
        self.bPlay = QPushButton("▶  ВОЙТИ В КОЛОНИЮ")
        self.bPlay.setObjectName("primary")
        self.bPlay.clicked.connect(self.play)
        bJava = QPushButton("Java 21")
        bJava.clicked.connect(self.install_java)
        acts.addWidget(self.bSync)
        acts.addWidget(self.bPlay, 1)
        acts.addWidget(bJava)
        v2.addLayout(acts)
        self.log = QTextEdit()
        self.log.setReadOnly(True)
        self.log.setFixedHeight(150)
        v2.addWidget(self.log)
        v.addWidget(c2, 1)
        return w

    # ----mouse drag----
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and e.position().y() < 38:
            self._drag = e.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):
        if self._drag:
            self.move(e.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, e):
        self._drag = None

    # ----UI actions----
    def refresh(self):
        s = core.STATE
        info = self.ls.info()
        self.bJava.setText("JAVA 21: " + ("OK" if info["java"] else "нет"))
        self.bJava.setObjectName("badgeOk" if info["java"] else "badge")
        self.bNeo.setText("NEOFORGE: " + ("OK" if info["neoforge"] else "нет"))
        self.bNeo.setObjectName("badgeOk" if info["neoforge"] else "badge")
        for b in (self.bJava, self.bNeo):
            b.style().unpolish(b); b.style().polish(b)
        self.lblStatus.setText(s["status"])
        self.progress.setMaximum(max(1, s["total"]))
        self.progress.setValue(s["progress"])
        self.bPlay.setEnabled(bool(s["ready"]))
        self.bSync.setEnabled(not s["busy"])
        self.log.setPlainText("\n".join(s["logs"]))

    def _call(self, fn):
        def run():
            try:
                fn()
            except Exception as e:
                core.log("Ошибка: " + str(e))
                core.set_status("Ошибка: " + str(e), busy=False)
        threading.Thread(target=run, daemon=True).start()

    def login(self):
        u, p = self.edUser.text().strip(), self.edPass.text()
        if not u or not p:
            core.log("Авторизация отменена: введите email и пароль")
            core.set_status("Введите email и пароль", busy=False, ready=False)
            return
        self._call(lambda: self.ls.save_token(
            core.api(self.ls.base, "/api/login", "POST", {"email": u, "password": p}),
            u, "", self.chkRemember.isChecked(), p))

    def sync(self):
        self._call(self.ls.sync)

    def install_java(self):
        core.set_status("Устанавливаю Java 21...", busy=True)
        self._call(lambda: (core.log("Java: " + (core.find_java() or core.install_java())),
                            core.set_status("Java 21 готова", busy=False)))

    def play(self):
        if core.neoforge_profile_path().exists():
            info = self.ls.info()
            mc = info["minecraft_name"] or info["username"]
            uuid = info["uuid"] or core.offline_uuid(mc)
            try:
                core.launch_client(mc, uuid, info.get("signed_token") or info["access_token"] or self.ls.token,
                                   ram_gb=core.configured_ram_gb())
            except Exception as exc:
                core.set_status("Ошибка запуска: " + str(exc), busy=False, ready=True)
                core.log("Ошибка запуска: " + str(exc))
            self.refresh()

    def show_settings(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Настройки Galaxy Colony")
        dialog.setModal(True)
        dialog.setMinimumWidth(390)
        layout = QVBoxLayout(dialog)
        title = QLabel("ПАМЯТЬ КЛИЕНТА")
        title.setObjectName("cardTitle")
        layout.addWidget(title)
        total = core.system_ram_gb()
        maximum = core.max_ram_gb()
        value = core.configured_ram_gb()
        label = QLabel(f"Система: {total} ГБ  •  доступно для Minecraft: до {maximum} ГБ")
        label.setObjectName("sub")
        layout.addWidget(label)
        amount = QLabel(f"{value} ГБ")
        amount.setAlignment(Qt.AlignCenter)
        layout.addWidget(amount)
        slider = QSlider(Qt.Horizontal)
        slider.setMinimum(2); slider.setMaximum(maximum); slider.setValue(value)
        slider.valueChanged.connect(lambda n: amount.setText(f"{n} ГБ"))
        layout.addWidget(slider)
        hint = QLabel("Больше памяти не всегда означает больше FPS. Для этого модпака обычно достаточно 4–8 ГБ.")
        hint.setWordWrap(True); hint.setObjectName("sub")
        layout.addWidget(hint)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(lambda: (core.save_ram_gb(slider.value()), dialog.accept()))
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.exec()


def main():
    app = QApplication(sys.argv)
    w = LauncherWindow()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
