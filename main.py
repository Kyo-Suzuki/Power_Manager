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
WM_POWERBROADCAST = 0x0218
PBT_APMRESUMESUSPEND = 0x0007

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

class SilentAlert(QDialog):
    """システム音を鳴らさないカスタマイズされた通知ダイアログ"""
    def __init__(self, title, message, parent=None, is_warning=False, show_cancel=False):
        super().__init__(parent)
        self.setWindowFlags(self.windowFlags() | Qt.WindowStaysOnTopHint | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        
        bg = QWidget()
        bg.setStyleSheet("""
            QWidget {
                background-color: #ffffff;
                border: 1px solid #cccccc;
                border-radius: 8px;
            }
        """)
        bg_layout = QVBoxLayout(bg)
        bg_layout.setContentsMargins(20, 20, 20, 20)
        
        lbl_title = QLabel(title)
        color = "#c0392b" if is_warning else "#2980b9"
        lbl_title.setStyleSheet(f"color: {color}; font-weight: bold; font-size: 16px; border: none; background: transparent;")
        bg_layout.addWidget(lbl_title)
        
        bg_layout.addSpacing(10)
        
        lbl_msg = QLabel(message)
        lbl_msg.setStyleSheet("color: #333333; font-size: 14px; border: none; background: transparent;")
        lbl_msg.setWordWrap(True)
        bg_layout.addWidget(lbl_msg)
        
        bg_layout.addSpacing(20)
        
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()
        
        if show_cancel:
            btn_no = QPushButton("いいえ")
            btn_no.setCursor(Qt.PointingHandCursor)
            btn_no.setStyleSheet("""
                QPushButton {
                    background-color: #f1f2f6; color: #333; border: 1px solid #ccc; padding: 8px 20px; border-radius: 4px; font-weight: bold;
                }
                QPushButton:hover { background-color: #dfe4ea; }
            """)
            btn_no.clicked.connect(self.reject)
            btn_layout.addWidget(btn_no)
            
            btn_yes = QPushButton("はい")
            btn_yes.setCursor(Qt.PointingHandCursor)
            btn_yes.setStyleSheet("""
                QPushButton {
                    background-color: #e74c3c; color: white; border: none; padding: 8px 20px; border-radius: 4px; font-weight: bold;
                }
                QPushButton:hover { background-color: #c0392b; }
            """)
            btn_yes.clicked.connect(self.accept)
            btn_layout.addWidget(btn_yes)
        else:
            btn_ok = QPushButton("OK")
            btn_ok.setCursor(Qt.PointingHandCursor)
            btn_ok.setStyleSheet("""
                QPushButton {
                    background-color: #3498db; color: white; border: none; padding: 8px 20px; border-radius: 4px; font-weight: bold;
                }
                QPushButton:hover { background-color: #2980b9; }
            """)
            btn_ok.clicked.connect(self.accept)
            btn_layout.addWidget(btn_ok)
            
        bg_layout.addLayout(btn_layout)
        layout.addWidget(bg)
        self.resize(300, 150)

class QuickActionPanel(QWidget):
    action_triggered = Signal(int)

    def __init__(self):
        super().__init__()
        self.setWindowFlags(Qt.Popup | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        
        self.current_action_id = None
        # サイズを固定して、画面切り替え時のガタつきを防ぐ
        self.setFixedSize(250, 330)
        
        layout = QVBoxLayout(self)
        layout.setContentsMargins(5, 5, 5, 5)
        
        # スタックウィジェットで画面を切り替える
        from PySide6.QtWidgets import QStackedWidget
        self.stack = QStackedWidget()
        
        # --- ページ1: メニュー選択 ---
        self.menu_page = QWidget()
        m_layout = QVBoxLayout(self.menu_page)
        m_layout.setContentsMargins(0,0,0,0)
        
        container = QWidget()
        container.setStyleSheet("""
            QWidget { background-color: rgba(255, 255, 255, 245); border-radius: 10px; border: 1px solid #cccccc; }
        """)
        c_layout = QVBoxLayout(container)
        c_layout.setSpacing(6)
        
        lbl = QLabel("クイックアクション")
        lbl.setStyleSheet("color: #333333; font-weight: bold; border: none; background: transparent; padding: 5px;")
        c_layout.addWidget(lbl)
        
        def add_menu_btn(text, action_id, bg_color):
            btn = QPushButton(text)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setStyleSheet(f"""
                QPushButton {{ background-color: {bg_color}; color: white; border: none; padding: 10px; border-radius: 5px; font-size: 14px; text-align: left; font-weight: bold; }}
                QPushButton:hover {{ background-color: transparent; color: {bg_color}; border: 2px solid {bg_color}; padding: 8px; }}
            """)
            btn.clicked.connect(lambda: self.prepare_action(action_id, text))
            c_layout.addWidget(btn)

        add_menu_btn(" [1] シャットダウン", 1, "#e74c3c")
        add_menu_btn(" [2] スリープ", 2, "#3498db")
        add_menu_btn(" [3] 再起動", 3, "#27ae60")
        add_menu_btn(" [4] 休止状態", 4, "#95a5a6")
        c_layout.addSpacing(5)
        add_menu_btn(" [5] 詳細設定・タイマー", 5, "#9b59b6")
        
        m_layout.addWidget(container)
        self.stack.addWidget(self.menu_page)
        
        # --- ページ2: 確定確認 ---
        self.confirm_page = QWidget()
        conf_layout = QVBoxLayout(self.confirm_page)
        conf_layout.setContentsMargins(0,0,0,0)
        
        conf_container = QWidget()
        conf_container.setStyleSheet("QWidget { background-color: white; border-radius: 10px; border: 2px solid #333; }")
        cc_layout = QVBoxLayout(conf_container)
        cc_layout.setContentsMargins(10, 10, 10, 10)
        
        # 画面全体をクリックで確定にするための大きなボタン
        self.btn_main_confirm = QPushButton("")
        self.btn_main_confirm.setCursor(Qt.PointingHandCursor)
        self.btn_main_confirm.setStyleSheet("""
            QPushButton { 
                background-color: #f9f9f9; color: #d35400; border: 1px dashed #ccc; padding: 20px; 
                border-radius: 8px; font-size: 16px; font-weight: bold; text-align: center;
            }
            QPushButton:hover { background-color: #fff3e0; border: 1px solid #d35400; }
        """)
        self.btn_main_confirm.clicked.connect(self.commit_action)
        cc_layout.addWidget(self.btn_main_confirm, 1) # 1を指定して広げる
        
        cc_layout.addSpacing(10)
        
        # キャンセルボタンを下に配置
        self.btn_cancel = QPushButton("キャンセル (Esc)")
        self.btn_cancel.setCursor(Qt.PointingHandCursor)
        self.btn_cancel.setStyleSheet("""
            QPushButton { background-color: #95a5a6; color: white; border: none; padding: 8px; border-radius: 4px; font-weight: bold; }
            QPushButton:hover { background-color: #7f8c8d; }
        """)
        self.btn_cancel.clicked.connect(self.back_to_menu)
        cc_layout.addWidget(self.btn_cancel)
        
        conf_layout.addWidget(conf_container)
        self.stack.addWidget(self.confirm_page)
        
        layout.addWidget(self.stack)

    def prepare_action(self, action_id, text):
        if action_id == 5: 
            self.action_triggered.emit(5)
            self.hide()
            return
            
        self.current_action_id = action_id
        clean_text = text.split("] ")[-1]
        self.btn_main_confirm.setText(f"【{clean_text}】\n\nここをクリックするか\nEnterで実行確定")
        self.stack.setCurrentIndex(1)

    def commit_action(self):
        if self.current_action_id:
            self.action_triggered.emit(self.current_action_id)
            self.hide()

    def back_to_menu(self):
        self.current_action_id = None
        self.stack.setCurrentIndex(0)

    def keyPressEvent(self, event):
        key = event.key()
        if self.stack.currentIndex() == 0:
            if key == Qt.Key_1: self.prepare_action(1, "シャットダウン")
            elif key == Qt.Key_2: self.prepare_action(2, "スリープ")
            elif key == Qt.Key_3: self.prepare_action(3, "再起動")
            elif key == Qt.Key_4: self.prepare_action(4, "休止状態")
            elif key == Qt.Key_5: self.prepare_action(5, "詳細設定")
            elif key == Qt.Key_Escape: self.hide()
        else: # 確定画面
            if key == Qt.Key_Return or key == Qt.Key_Enter:
                self.commit_action()
            elif key == Qt.Key_Escape:
                self.back_to_menu()
        
    def focusOutEvent(self, event):
        self.hide()
        super().focusOutEvent(event)

    def show_at_cursor(self):
        self.current_action_id = None
        self.stack.setCurrentIndex(0)
        cursor_pos = QCursor.pos()
        new_x = cursor_pos.x() - (self.width() // 2)
        new_y = cursor_pos.y() - self.height() - 15
        
        from PySide6.QtGui import QGuiApplication
        screen = QGuiApplication.screenAt(cursor_pos)
        if screen:
            avail_rect = screen.availableGeometry()
            if new_x + self.width() > avail_rect.right(): new_x = avail_rect.right() - self.width() - 5
            if new_x < avail_rect.left(): new_x = avail_rect.left() + 5
            if new_y < avail_rect.top(): new_y = cursor_pos.y() + 15

        self.move(new_x, new_y)
        self.show()
        self.activateWindow()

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
        self.cmb_action.addItem("シャットダウン", 1)
        self.cmb_action.addItem("スリープ", 2)
        self.cmb_action.addItem("再起動", 3)
        self.cmb_action.addItem("休止状態", 4)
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
        
        self.lbl_wake_status = QLabel("前回の復帰結果: なし")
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
            idx = self.cmb_action.findData(self.app_core.reserved_action)
            if idx >= 0:
                self.cmb_action.setCurrentIndex(idx)
            self.datetime_edit.setDateTime(self.app_core.reserved_time)
            
            action_text = self.cmb_action.itemText(idx) if idx >= 0 else str(self.app_core.reserved_action)
            self.lbl_reserve_status.setText(f"現在の予約: {action_text} ({self.app_core.reserved_time.toString('yyyy/MM/dd HH:mm:ss')})")
            self.lbl_reserve_status.setStyleSheet("color: blue; font-weight: bold;")
        else:
            self.lbl_reserve_status.setText("現在の予約: なし")
            self.lbl_reserve_status.setStyleSheet("color: gray;")

        
        # 復帰結果の同期
        res = self.app_core.last_wake_result
        self.lbl_wake_status.setText(f"前回の復帰結果: {res}")
        if res == "なし":
            self.lbl_wake_status.setStyleSheet("color: gray;")
        else:
            self.lbl_wake_status.setStyleSheet("color: #27ae60; font-weight: bold;")

    def on_block_toggled(self, checked):
        self.app_core.toggle_block(checked)

    def set_reserve_action(self):
        dt = self.datetime_edit.dateTime()
        msecs = QDateTime.currentDateTime().msecsTo(dt)
        action_id = self.cmb_action.currentData()
        action_text = self.cmb_action.currentText()

        if msecs > 0:
            self.app_core.reserve_action(action_id, msecs, dt)
            self.sync_with_core() # 表示更新
            dlg = SilentAlert("予約完了", f"{dt.toString('yyyy/MM/dd HH:mm:ss')} に\n[{action_text}] を実行します。", self)
            dlg.exec()
        else:
            dlg = SilentAlert("エラー", "現在時刻より後の時間を指定してください。", self, is_warning=True)
            dlg.exec()

    def clear_reserve_clicked(self):
        self.app_core.cancel_reserve_action()
        self.sync_with_core()
        dlg = SilentAlert("解除", "予約を解除しました。", self)
        dlg.exec()

    def set_wake_and_sleep(self):
        dt = self.wake_datetime.dateTime()
        secs = QDateTime.currentDateTime().secsTo(dt)
        
        if secs <= 0:
            dlg = SilentAlert("エラー", "現在時刻より後の時間を指定してください。", self, is_warning=True)
            dlg.exec()
            return
            
        success = power_api.set_wake_timer(secs)
        if success:
            self.app_core.wake_target_time = dt
            self.app_core.auto_block_on_wake = self.chk_auto_block.isChecked()
            self.sync_with_core()
            
            dlg = SilentAlert("完了", f"{dt.toString('yyyy/MM/dd HH:mm:ss')} に復帰予約をしました。\nこれよりPCをスリープさせます。", self)
            dlg.exec()
            self.app_core.execute_power_action(2, check_apps=False) # スリープ
        else:
            dlg = SilentAlert("エラー", "タイマーのセットに失敗しました。", self, is_warning=True)
            dlg.exec()

    def clear_wake_clicked(self):
        power_api.clear_wake_timer()
        self.app_core.wake_target_time = None
        self.sync_with_core()
        dlg = SilentAlert("解除", "復帰タイマーを解除しました。", self)
        dlg.exec()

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
        
        self.wake_target_time = None
        self.auto_block_on_wake = False
        self.last_wake_result = "なし"
        
        self.reserve_timer = QTimer()
        self.reserve_timer.setSingleShot(True)
        self.reserve_timer.timeout.connect(self.on_reserve_timeout)

        self.tray = QSystemTrayIcon()
        self.update_tray_icon()
        self.tray.setVisible(True)
        
        # 設定のロード
        self.load_config()

        self.menu = QMenu()
        self.act_quit = QAction("終了", self.menu)
        self.act_quit.triggered.connect(self.quit_app)
        self.menu.addAction(self.act_quit)

        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self.on_tray_activated)

        self.quick_panel = QuickActionPanel()
        self.quick_panel.action_triggered.connect(self.on_quick_action)
        
        # 初回表示の高速化（ウォームアップ）:
        # 一度内部で画像としてレンダリングさせることで、フォントやスタイルの計算を事前に終わらせます
        # 画面には出さないため、「勝手に閉じる」などのバグは起きません
        self.quick_panel.grab()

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
            
            # システムの復帰を検知
            elif msg.message == WM_POWERBROADCAST:
                if msg.wParam == PBT_APMRESUMESUSPEND:
                    self.handle_system_resume()
                    
        return False, 0

    def handle_system_resume(self):
        if self.wake_target_time:
            now = QDateTime.currentDateTime()
            # 予定時刻との差分（秒）を計算
            diff_secs = now.secsTo(self.wake_target_time)
            
            # 手動かタイマーかの判定（予定時刻より前 [diff_secs > 0] に起きたら手動復帰とみなす）
            if diff_secs > 0:
                self.last_wake_result = f"手動で復帰 ({now.toString('HH:mm:ss')})"
            else:
                self.last_wake_result = f"タイマーで復帰成功 ({now.toString('HH:mm:ss')})"
                
                # 自動ブロック
                if self.auto_block_on_wake:
                    power_api.set_prevent_sleep(True)
                    
            power_api.clear_wake_timer()
            self.wake_target_time = None
            
            self.update_tray_icon()
            self.save_config()
            
            # 開いている設定画面があれば表示を更新する
            if hasattr(self, 'settings_dlg') and self.settings_dlg.isVisible():
                self.settings_dlg.sync_with_core()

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
        elif reservation_active:
            self.tray.setIcon(self.draw_icon("yellow"))
            tip = f"Power Manager (予約あり: {self.reserved_time.toString('HH:mm')})"
            self.tray.setToolTip(tip)
        else:
            self.tray.setIcon(self.draw_icon("blue"))
            self.tray.setToolTip("Power Manager")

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

    def execute_power_action(self, action_id, check_apps=True):
        # スリープ抑止中（ブロック中）は、本ソフトからの操作を一切拒否する
        if power_api.is_prevent_sleep_active and action_id in (1, 2, 3, 4):
            dlg = SilentAlert("操作拒否", "スリープ抑止（ブロック）機能が有効です。\n操作を実行するには、まずブロックを解除してください。", is_warning=True)
            dlg.exec()
            return

        # アプリチェックは「シャットダウン(1)」と「再起動(3)」のみ行う
        if check_apps and action_id in (1, 3):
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
