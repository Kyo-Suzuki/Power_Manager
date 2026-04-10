import os
import sys
import json
import ctypes
from ctypes import wintypes
from PySide6.QtWidgets import (QApplication, QSystemTrayIcon, QMenu, QWidget, 
                               QVBoxLayout, QHBoxLayout, QLabel, QPushButton, 
                               QDialog, QCheckBox, QSpinBox, QComboBox, QListWidget, QListWidgetItem, QGroupBox, QDateTimeEdit)
from PySide6.QtGui import QIcon, QAction, QKeySequence, QFont, QCursor, QColor, QPainter, QPixmap
from PySide6.QtCore import Qt, QTimer, QThread, Signal, QDateTime, QObject, QAbstractNativeEventFilter

from power_api import power_api

# WM_QUERYENDSESSION 定数
WM_QUERYENDSESSION = 0x0011

class NativeEventFilter(QObject):
    def __init__(self, check_func, parent=None):
        super().__init__(parent)
        self.check_func = check_func
        # アプリケーションにインストールされるようにする

class AppCheckDialog(QDialog):
    def __init__(self, apps, parent=None):
        super().__init__(parent)
        self.setWindowTitle("起動中のアプリ警告")
        self.setWindowFlags(self.windowFlags() | Qt.WindowStaysOnTopHint)
        self.apps = apps
        
        layout = QVBoxLayout(self)
        
        lbl = QLabel("以下のアプリケーションが起動中です。\nシャットダウン/スリープを阻害する可能性があります。\n閉じてから実行しますか？")
        layout.addWidget(lbl)
        
        self.list_widget = QListWidget()
        from collections import Counter
        counts = Counter([app["app_name"] for app in self.apps])
        
        displayed_apps = set()
        for app in self.apps:
            app_name = app["app_name"]
            if app_name not in displayed_apps:
                count = counts[app_name]
                display_text = app_name if count == 1 else f"{app_name} ({count})"
                item = QListWidgetItem(display_text)
                self.list_widget.addItem(item)
                displayed_apps.add(app_name)
        
        layout.addWidget(self.list_widget)
        
        btn_layout = QHBoxLayout()
        self.btn_close_all = QPushButton("リストのアプリを閉じて続行")
        self.btn_close_all.clicked.connect(self.accept)
        
        self.btn_ignore = QPushButton("無視して続行")
        self.btn_ignore.clicked.connect(self.ignore_and_accept)
        
        self.btn_cancel = QPushButton("キャンセル")
        self.btn_cancel.clicked.connect(self.reject)
        
        btn_layout.addWidget(self.btn_close_all)
        btn_layout.addWidget(self.btn_ignore)
        btn_layout.addWidget(self.btn_cancel)
        
        layout.addLayout(btn_layout)
        
        self.action = "cancel"

    def accept(self):
        self.action = "close_and_continue"
        super().accept()

    def ignore_and_accept(self):
        self.action = "ignore_and_continue"
        super().accept()


class QuickActionPanel(QWidget):
    action_triggered = Signal(int)

    def __init__(self):
        super().__init__()
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        
        self.label = QLabel(
            "キーボードショートカット待機中...\n\n"
            "[1] シャットダウン\n"
            "[2] スリープ\n"
            "[3] 再起動\n"
            "[4] 休止状態\n"
            "[5] または [S] 設定画面を開く\n\n"
            "[Esc] 閉じる"
        )
        self.label.setStyleSheet("""
            QLabel {
                background-color: rgba(30, 30, 30, 220);
                color: white;
                padding: 15px;
                border-radius: 8px;
                font-family: 'Segoe UI', 'Meiryo';
                font-size: 14px;
            }
        """)
        layout.addWidget(self.label)
        
    def keyPressEvent(self, event):
        key = event.key()
        if key == Qt.Key_1:
            self.action_triggered.emit(1)
            self.hide()
        elif key == Qt.Key_2:
            self.action_triggered.emit(2)
            self.hide()
        elif key == Qt.Key_3:
            self.action_triggered.emit(3)
            self.hide()
        elif key == Qt.Key_4:
            self.action_triggered.emit(4)
            self.hide()
        elif key == Qt.Key_5 or key == Qt.Key_S:
            self.action_triggered.emit(5)
            self.hide()
        elif key == Qt.Key_Escape:
            self.hide()
        else:
            super().keyPressEvent(event)

    def show_at_cursor(self):
        # 表示前にサイズを計算
        self.adjustSize()
        cursor_pos = QCursor.pos()
        
        # カーソル位置の少し上に、真ん中が来るようにX座標を計算
        new_x = cursor_pos.x() - (self.width() // 2)
        new_y = cursor_pos.y() - self.height() - 15  # カーソルより15px上
        
        # 画面の端からはみ出ないように補正
        from PySide6.QtGui import QGuiApplication
        screen = QGuiApplication.screenAt(cursor_pos)
        if screen:
            avail_rect = screen.availableGeometry()
            if new_x + self.width() > avail_rect.right():
                new_x = avail_rect.right() - self.width() - 5
            if new_x < avail_rect.left():
                new_x = avail_rect.left() + 5
            if new_y < avail_rect.top(): # 上すぎる場合は下に出す
                new_y = cursor_pos.y() + 15

        self.move(new_x, new_y)
        self.show()
        self.activateWindow()

class WaitTimerThread(QThread):
    finished_wait = Signal()

    def run(self):
        # ブロッキング呼び出し
        if power_api.wait_for_timer():
            self.finished_wait.emit()

class SettingsDialog(QDialog):
    def __init__(self, app_core, parent=None):
        super().__init__(parent)
        self.app_core = app_core
        self.setWindowTitle("Power Manager - 統合設定")
        self.resize(400, 400)
        self.setup_ui()

    def setup_ui(self):
        layout = QVBoxLayout(self)
        
        # --- スリープブロック ---
        group_block = QGroupBox("スリープ・シャットダウン抑止機能")
        l_block = QVBoxLayout()
        self.chk_block = QCheckBox("システムのスリープを強力にブロックする")
        self.chk_block.setChecked(power_api.is_prevent_sleep_active)
        self.chk_block.toggled.connect(self.on_block_toggled)
        l_block.addWidget(self.chk_block)
        group_block.setLayout(l_block)
        layout.addWidget(group_block)

        # --- 予約実行 ---
        group_reserve = QGroupBox("予約実行")
        l_reserve = QVBoxLayout()
        h_res_act = QHBoxLayout()
        h_res_act.addWidget(QLabel("アクション:"))
        self.cmb_action = QComboBox()
        self.cmb_action.addItems(["なし", "シャットダウン", "スリープ", "再起動", "休止状態"])
        h_res_act.addWidget(self.cmb_action)
        l_reserve.addLayout(h_res_act)
        
        h_res_time = QHBoxLayout()
        self.datetime_edit = QDateTimeEdit(QDateTime.currentDateTime())
        self.datetime_edit.setDisplayFormat("yyyy/MM/dd HH:mm:ss")
        h_res_time.addWidget(QLabel("実行時刻:"))
        h_res_time.addWidget(self.datetime_edit)
        l_reserve.addLayout(h_res_time)
        
        h_res_btns = QHBoxLayout()
        self.btn_set_reserve = QPushButton("予約をセット")
        self.btn_set_reserve.clicked.connect(self.set_reserve_action)
        h_res_btns.addWidget(self.btn_set_reserve)
        
        self.btn_clear_reserve = QPushButton("予約を解除")
        self.btn_clear_reserve.clicked.connect(self.clear_reserve_clicked)
        h_res_btns.addWidget(self.btn_clear_reserve)
        l_reserve.addLayout(h_res_btns)
        
        self.lbl_reserve_status = QLabel("現在の予約: なし")
        self.lbl_reserve_status.setStyleSheet("color: gray;")
        l_reserve.addWidget(self.lbl_reserve_status)
        
        group_reserve.setLayout(l_reserve)
        layout.addWidget(group_reserve)
        
        # --- 復帰タイマー ---
        group_wake = QGroupBox("復帰タイマー")
        l_wake = QVBoxLayout()
        
        h_wake_time = QHBoxLayout()
        self.wake_datetime = QDateTimeEdit(QDateTime.currentDateTime().addSecs(3600))
        self.wake_datetime.setDisplayFormat("yyyy/MM/dd HH:mm:ss")
        h_wake_time.addWidget(QLabel("スリープから復帰する時刻:"))
        h_wake_time.addWidget(self.wake_datetime)
        l_wake.addLayout(h_wake_time)
        
        self.chk_auto_block = QCheckBox("復帰直後に自動でスリープブロックをONにする")
        l_wake.addWidget(self.chk_auto_block)

        h_wake_btns = QHBoxLayout()
        self.btn_set_wake = QPushButton("復帰タイマーをセット")
        self.btn_set_wake.clicked.connect(self.set_wake_and_sleep)
        h_wake_btns.addWidget(self.btn_set_wake)
        
        self.btn_clear_wake = QPushButton("復帰設定を解除")
        self.btn_clear_wake.clicked.connect(self.clear_wake_clicked)
        h_wake_btns.addWidget(self.btn_clear_wake)
        l_wake.addLayout(h_wake_btns)
        
        self.lbl_wake_status = QLabel("現在の復帰設定: なし")
        self.lbl_wake_status.setStyleSheet("color: gray;")
        l_wake.addWidget(self.lbl_wake_status)
        
        
        group_wake.setLayout(l_wake)
        layout.addWidget(group_wake)
        
        self.sync_with_core()

    def sync_with_core(self):
        """アプリ本体で保持されている状態(予約等)を画面に反映させる"""
        # トグル状態の同期
        self.chk_block.setChecked(self.app_core.is_prevent_sleep_active())
        
        # 予約状態の同期
        if self.app_core.reserved_action > 0 and self.app_core.reserved_time:
            self.cmb_action.setCurrentIndex(self.app_core.reserved_action)
            self.datetime_edit.setDateTime(self.app_core.reserved_time)
            action_text = self.cmb_action.currentText()
            self.lbl_reserve_status.setText(f"現在の予約: {action_text} ({self.app_core.reserved_time.toString('yyyy/MM/dd HH:mm:ss')})")
            self.lbl_reserve_status.setStyleSheet("color: blue; font-weight: bold;")
        else:
            self.cmb_action.setCurrentIndex(0)
            self.datetime_edit.setDateTime(QDateTime.currentDateTime())
            self.lbl_reserve_status.setText("現在の予約: なし")
            self.lbl_reserve_status.setStyleSheet("color: gray;")

    def on_block_toggled(self, checked):
        self.app_core.toggle_block(checked)

    def set_reserve_action(self):
        dt = self.datetime_edit.dateTime()
        msecs = QDateTime.currentDateTime().msecsTo(dt)
        action_idx = self.cmb_action.currentIndex()
        action_text = self.cmb_action.currentText()
        
        if action_idx == 0:
            self.app_core.cancel_reserve_action()
            self.lbl_reserve_status.setText("現在の予約: なし")
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.information(self, "予約解除", "予約を解除しました。")
            return

        if msecs > 0:
            self.app_core.reserve_action(action_idx, msecs, dt)
            self.sync_with_core() # 表示更新
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.information(self, "予約完了", f"{dt.toString('yyyy/MM/dd HH:mm:ss')} に\n[{action_text}] を実行します。")
        else:
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.warning(self, "エラー", "現在時刻より後の時間を指定してください。")

    def clear_reserve_clicked(self):
        self.app_core.cancel_reserve_action()
        self.sync_with_core()
        from PySide6.QtWidgets import QMessageBox
        QMessageBox.information(self, "解除", "予約を解除しました。")

    def set_wake_and_sleep(self):
        dt = self.wake_datetime.dateTime()
        secs = QDateTime.currentDateTime().secsTo(dt)
        
        if secs <= 0:
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.warning(self, "エラー", "現在時刻より後の時間を指定してください。")
            return
            
        success = power_api.set_wake_timer(secs)
        if success:
            self.app_core.start_wake_thread(self.chk_auto_block.isChecked())
            self.sync_with_core()
            
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.information(self, "完了", f"{dt.toString('yyyy/MM/dd HH:mm:ss')} に復帰予約をしました。\nこれよりPCをスリープさせます。")
            self.app_core.execute_power_action(2, check_apps=False) # スリープ
        else:
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.critical(self, "エラー", "タイマーのセットに失敗しました。")

    def clear_wake_clicked(self):
        power_api.clear_wake_timer()
        self.lbl_wake_status.setText("現在の復帰設定: なし")
        self.lbl_wake_status.setStyleSheet("color: gray;")
        from PySide6.QtWidgets import QMessageBox
        QMessageBox.information(self, "解除", "復帰タイマーを解除しました。")

class TrayApplication(QAbstractNativeEventFilter):
    def __init__(self):
        super().__init__()
        self.app = QApplication(sys.argv)
        self.app.setQuitOnLastWindowClosed(False)

        # OS再起動・シャットダウンのブロック機能 (WM_QUERYENDSESSION)
        self.app.installNativeEventFilter(self)

        # 変数の初期化
        self.reserved_action = 0
        self.reserved_time = None
        self.wake_thread = None
        self.auto_block_on_wake = False
        self.reserve_timer = QTimer()
        self.reserve_timer.setSingleShot(True)
        self.reserve_timer.timeout.connect(self.on_reserve_timeout)

        self.tray = QSystemTrayIcon()
        self.update_tray_icon()
        self.tray.setVisible(True)
        
        # 設定のロード
        self.load_config()

        self.menu = QMenu()
        
        self.act_settings = QAction("統合設定・タイマー...", self.menu)
        self.act_settings.triggered.connect(self.show_settings)
        self.menu.addAction(self.act_settings)
        
        self.menu.addSeparator()

        self.act_shutdown = QAction("シャットダウン", self.menu)
        self.act_shutdown.triggered.connect(lambda: self.execute_power_action(1))
        self.menu.addAction(self.act_shutdown)

        self.act_sleep = QAction("スリープ", self.menu)
        self.act_sleep.triggered.connect(lambda: self.execute_power_action(2))
        self.menu.addAction(self.act_sleep)
        
        self.menu.addSeparator()
        
        self.act_block = QAction("システムスリープをブロック", self.menu)
        self.act_block.setCheckable(True)
        self.act_block.triggered.connect(self.toggle_block)
        self.menu.addAction(self.act_block)

        self.menu.addSeparator()

        self.act_quit = QAction("終了", self.menu)
        self.act_quit.triggered.connect(self.quit_app)
        self.menu.addAction(self.act_quit)

        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self.on_tray_activated)

        self.quick_panel = QuickActionPanel()
        self.quick_panel.action_triggered.connect(self.on_quick_action)
        
        # 初回起動のラグ対策 (ウォームアップ)
        self.quick_panel.setAttribute(Qt.WA_ShowWithoutActivating)
        self.quick_panel.setGeometry(-1000, -1000, 1, 1)
        self.quick_panel.show()
        QTimer.singleShot(100, self.quick_panel.hide)
        
        self.wake_thread = None
        self.auto_block_on_wake = False

    def is_prevent_sleep_active(self):
        return power_api.is_prevent_sleep_active

    def load_config(self):
        try:
            cfg_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")
            if os.path.exists(cfg_path):
                with open(cfg_path, "r", encoding="utf-8") as f:
                    cfg = json.load(f)
                    
                # ブロック機能の復元
                if cfg.get("prevent_sleep"):
                    power_api.set_prevent_sleep(True)
                    self.update_tray_icon()
                    
                # 予約の復元
                r_str = cfg.get("reserved_time")
                r_act = cfg.get("reserved_action", 0)
                if r_str and r_act > 0:
                    dt = QDateTime.fromString(r_str, Qt.ISODate)
                    msecs = QDateTime.currentDateTime().msecsTo(dt)
                    if msecs > 0:
                        self.reserved_action = r_act
                        self.reserved_time = dt
                        self.reserve_timer.start(msecs)
        except Exception as e:
            print("config load error:", e)

    def save_config(self):
        try:
            rt_str = self.reserved_time.toString(Qt.ISODate) if self.reserved_time else None
            cfg = {
                "prevent_sleep": power_api.is_prevent_sleep_active,
                "reserved_action": self.reserved_action,
                "reserved_time": rt_str
            }
            cfg_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")
            with open(cfg_path, "w", encoding="utf-8") as f:
                json.dump(cfg, f)
        except Exception as e:
            print("config save error:", e)

    def nativeEventFilter(self, eventType, message):
        if eventType == b"windows_generic_MSG" or eventType == b"windows_dispatcher_MSG":
            msg = ctypes.wintypes.MSG.from_address(message.__int__())
            if msg.message == WM_QUERYENDSESSION:
                if power_api.is_prevent_sleep_active:
                    # ブロック中ならシャットダウンをキャンセル
                    from PySide6.QtWidgets import QMessageBox
                    # 本当はここでダイアログを出すとOSのシャットダウンがタイムアウトになるので、トーストなどで知らせるかログを出す
                    # とりあえずブロックしてFALSEを返す
                    return True, 0
        return False, 0

    def draw_icon(self, color_name):
        pixmap = QPixmap(64, 64)
        pixmap.fill(Qt.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing)
        
        if color_name == "red":
            color = QColor(255, 50, 50)
        elif color_name == "yellow":
            color = QColor(255, 230, 0)
        else:
            color = QColor(50, 150, 255)
            
        painter.setBrush(color)
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(4, 4, 56, 56)
        painter.end()
        return QIcon(pixmap)

    def update_tray_icon(self):
        prevent_active = power_api.is_prevent_sleep_active
        reservation_active = (self.reserved_action > 0)
        
        if prevent_active:
            self.tray.setIcon(self.draw_icon("red"))
            self.tray.setToolTip("Power Manager (スリープ抑止: 有効)")
            if hasattr(self, 'act_block'):
                self.act_block.setChecked(True)
        elif reservation_active:
            self.tray.setIcon(self.draw_icon("yellow"))
            tip = f"Power Manager (予約あり: {self.reserved_time.toString('HH:mm')})"
            self.tray.setToolTip(tip)
            if hasattr(self, 'act_block'):
                self.act_block.setChecked(False)
        else:
            self.tray.setIcon(self.draw_icon("blue"))
            self.tray.setToolTip("Power Manager")
            if hasattr(self, 'act_block'):
                self.act_block.setChecked(False)

    def toggle_block(self, checked):
        power_api.set_prevent_sleep(checked)
        self.update_tray_icon()
        self.save_config()

    def on_tray_activated(self, reason):
        if reason == QSystemTrayIcon.Trigger: # 左クリック
            self.quick_panel.show_at_cursor()

    def on_quick_action(self, action_id):
        if action_id == 5:
            self.show_settings()
        else:
            self.execute_power_action(action_id)

    def show_settings(self):
        self.settings_dlg = SettingsDialog(self)
        self.settings_dlg.show()
        self.settings_dlg.raise_()

    def reserve_action(self, action_idx, msecs, target_dt):
        self.reserved_action = action_idx
        self.reserved_time = target_dt
        self.reserve_timer.start(msecs)
        self.update_tray_icon()
        self.save_config()
        
    def cancel_reserve_action(self):
        self.reserved_action = 0
        self.reserved_time = None
        self.reserve_timer.stop()
        self.update_tray_icon()
        self.save_config()
        
    def on_reserve_timeout(self):
        if self.reserved_action > 0:
            act = self.reserved_action
            self.cancel_reserve_action()
            self.execute_power_action(act, check_apps=True)

    def start_wake_thread(self, auto_block):
        self.auto_block_on_wake = auto_block
        self.wake_thread = WaitTimerThread()
        self.wake_thread.finished_wait.connect(self.on_wake_happened)
        self.wake_thread.start()

    def on_wake_happened(self):
        if self.auto_block_on_wake:
            power_api.set_prevent_sleep(True)
            self.update_tray_icon()

    def execute_power_action(self, action_id, check_apps=True):
        if power_api.is_prevent_sleep_active and action_id in (1, 2, 3, 4):
            from PySide6.QtWidgets import QMessageBox
            msgBox = QMessageBox()
            msgBox.setIcon(QMessageBox.Warning)
            msgBox.setWindowTitle("警告")
            msgBox.setText("現在スリープブロック機能が有効です。\n本当に実行しますか？")
            msgBox.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
            msgBox.setDefaultButton(QMessageBox.No)
            msgBox.setWindowFlags(msgBox.windowFlags() | Qt.WindowStaysOnTopHint)
            if msgBox.exec() != QMessageBox.Yes:
                return

        if check_apps and action_id in (1, 2, 3, 4):
            apps = power_api.get_running_apps()
            if apps:
                dlg = AppCheckDialog(apps)
                dlg.exec()
                if dlg.action == "cancel":
                    return
                elif dlg.action == "close_and_continue":
                    for app in apps:
                        power_api.close_app(app["hwnd"])
                    # 少し待機
                    QApplication.processEvents()

        # 実行
        if action_id == 1:
            power_api.shutdown()
        elif action_id == 2:
            power_api.sleep()
        elif action_id == 3:
            power_api.restart()
        elif action_id == 4:
            power_api.hibernate()

    def quit_app(self):
        power_api.set_prevent_sleep(False)
        self.app.quit()

    def run(self):
        sys.exit(self.app.exec())


if __name__ == "__main__":
    app = TrayApplication()
    app.run()
