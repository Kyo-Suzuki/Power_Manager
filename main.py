import os
import sys
import json
import ctypes
import requests
import threading
from ctypes import wintypes
from PySide6.QtWidgets import (QApplication, QSystemTrayIcon, QMenu, QWidget, 
                               QVBoxLayout, QHBoxLayout, QLabel, QPushButton, 
                               QDialog, QCheckBox, QSpinBox, QComboBox, QListWidget, QListWidgetItem, QGroupBox, QDateTimeEdit, QKeySequenceEdit, QLineEdit)
from PySide6.QtGui import QIcon, QAction, QKeySequence, QFont, QCursor, QColor, QPainter, QPixmap
from PySide6.QtCore import Qt, QTimer, QThread, Signal, QDateTime, QObject, QAbstractNativeEventFilter

from power_api import power_api

def get_resource_path(relative_path):
    """リソース（EXE同梱またはスクリプト相対）の絶対パスを取得"""
    if hasattr(sys, '_MEIPASS'):
        # PyInstallerの一時解凍先
        return os.path.join(sys._MEIPASS, relative_path)
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), relative_path)

def get_app_dir():
    """設定ファイル(config.json)等を保存する、実行ファイル本体があるディレクトリを取得"""
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))

# バージョン情報の読み込み
def load_version():
    try:
        # version.json はリソースとして同梱されているため get_resource_path を使用
        v_path = get_resource_path("version.json")
        if os.path.exists(v_path):
            with open(v_path, "r", encoding="utf-8") as f:
                v_data = json.load(f)
                return v_data.get("version", "1.0.0")
    except Exception as e:
        print(f"Error loading version: {e}")
    return "1.0.0"

APP_VERSION = load_version()

# WM_QUERYENDSESSION 定数
WM_QUERYENDSESSION = 0x0011
WM_POWERBROADCAST = 0x0218
PBT_APMRESUMESUSPEND = 0x0007
WM_HOTKEY = 0x0312

def parse_hotkey_str(hk_str):
    if not hk_str:
        return 0, 0
    mod = 0
    if "Ctrl" in hk_str: mod |= 0x0002
    if "Alt" in hk_str: mod |= 0x0001
    if "Shift" in hk_str: mod |= 0x0004
    if "Meta" in hk_str or "Win" in hk_str: mod |= 0x0008
    
    # QKeySequence.PortableText では "+" キーが "Ctrl++" のように表現されることがある
    if hk_str.endswith("++"):
        key_str = "+"
    else:
        parts = hk_str.split("+")
        key_str = parts[-1].strip().upper()
    
    if not key_str or key_str in ("CTRL", "ALT", "SHIFT", "META", "WIN"):
        return mod, 0 # 修飾キーのみの状態
    
    vk = 0
    
    # 仮想キー(VK)のマッピング拡張
    SPECIAL_KEYS = {
        "RETURN": 0x0D, "ENTER": 0x0D, "ESC": 0x1B, "ESCAPE": 0x1B,
        "SPACE": 0x20, "PGUP": 0x21, "PAGEUP": 0x21, "PGDOWN": 0x22, "PAGEDOWN": 0x22,
        "END": 0x23, "HOME": 0x24, "LEFT": 0x25, "UP": 0x26, "RIGHT": 0x27, "DOWN": 0x28,
        "INS": 0x2D, "INSERT": 0x2D, "DEL": 0x2E, "DELETE": 0x2E,
        "PAUSE": 0x13, "PRTSCN": 0x2C, "PRINTSCREEN": 0x2C,
        "NUMPAD0": 0x60, "NUMPAD1": 0x61, "NUMPAD2": 0x62, "NUMPAD3": 0x63, 
        "NUMPAD4": 0x64, "NUMPAD5": 0x65, "NUMPAD6": 0x66, "NUMPAD7": 0x67, 
        "NUMPAD8": 0x68, "NUMPAD9": 0x69,
        "MULT": 0x6A, "MULTIPLY": 0x6A, "ADD": 0x6B, "SUB": 0x6D, "SUBTRACT": 0x6D,
        "DECIMAL": 0x6E, "DIV": 0x6F, "DIVIDE": 0x6F,
        "+": 0xBB, "-": 0xBD, ".": 0xBE, ",": 0xBC, "/": 0xBF, ";": 0xBA, ":": 0xBA,
        "[": 0xDB, "]": 0xDD, "\\": 0xDC, "@": 0xC0, "^": 0xDE
    }
    
    if key_str in SPECIAL_KEYS:
        vk = SPECIAL_KEYS[key_str]
    elif len(key_str) == 1:
        # VkKeyScanW を使って文字から仮想キーコードを取得
        res = ctypes.windll.user32.VkKeyScanW(ord(key_str))
        if res != -1:
            vk = res & 0xFF
        else:
            # フォールバック
            if 'A' <= key_str <= 'Z':
                vk = ord(key_str)
            elif '0' <= key_str <= '9':
                vk = ord(key_str)
    elif key_str.startswith('F') and key_str[1:].isdigit():
        vk = 0x70 + int(key_str[1:]) - 1
        
    return mod, vk

class MyKeySequenceEdit(QKeySequenceEdit):
    """キーを離した際（非修飾キー）に即座に確定させるカスタムクラス"""
    editingFinished = Signal()

    def keyReleaseEvent(self, event):
        super().keyReleaseEvent(event)
        key = event.key()
        # 非修飾キーが離されたら確定シグナルを発行してフォーカスを外す
        if key not in (Qt.Key_Control, Qt.Key_Shift, Qt.Key_Alt, Qt.Key_Meta, Qt.Key_unknown):
            self.editingFinished.emit()
            self.clearFocus()

class NativeEventFilter(QObject):
    def __init__(self, check_func, parent=None):
        super().__init__(parent)
        self.check_func = check_func
        # アプリケーションにインストールされるようにする

def get_app_dir():
    """実行ファイル(.exe)またはスクリプトがあるディレクトリを取得"""
    if getattr(sys, 'frozen', False):
        # PyInstallerで実行されている場合
        return os.path.dirname(sys.executable)
    else:
        # 通常のスクリプトとして実行されている場合
        return os.path.dirname(os.path.abspath(__file__))

class AppCheckDialog(QDialog):
    def __init__(self, apps, action_name="実行", parent=None):
        super().__init__(parent)
        self.setWindowTitle("起動中のアプリ警告")
        self.setWindowFlags(self.windowFlags() | Qt.WindowStaysOnTopHint)
        self.apps = apps
        self.action_name = action_name
        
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
        
        # リアルタイム更新用のタイマー
        self.refresh_timer = QTimer(self)
        self.refresh_timer.timeout.connect(self.refresh_apps)
        self.refresh_timer.start(500) # 0.5秒間隔
        
        layout.addWidget(self.list_widget)
        
        btn_layout = QHBoxLayout()
        self.btn_close_all = QPushButton("リストのアプリを閉じる")
        self.btn_close_all.clicked.connect(self.perform_close_apps)
        
        self.btn_continue = QPushButton(self.action_name)
        self.btn_continue.clicked.connect(self.accept_continue)
        
        self.btn_cancel = QPushButton("キャンセル")
        self.btn_cancel.clicked.connect(self.reject)
        
        btn_layout.addWidget(self.btn_close_all)
        btn_layout.addWidget(self.btn_continue)
        btn_layout.addWidget(self.btn_cancel)
        
        layout.addLayout(btn_layout)
        
        self.action = "cancel"
        self.auto_exec_countdown = -1 # 自動実行までの秒数 (-1は待機)

    def refresh_apps(self):
        """現在のアプリ状況を再スキャンしてリストを更新する"""
        current_apps = power_api.get_running_apps()
        
        # 全て閉じられた際の処理
        if not current_apps:
            self.list_widget.clear()
            item = QListWidgetItem("-- すべてのアプリが閉じられました --")
            item.setForeground(QColor(39, 174, 96)) # 緑色
            self.list_widget.addItem(item)
            self.btn_close_all.setText("全終了済み")
            self.btn_close_all.setEnabled(False)
            
            # カウントダウン開始 (実時間で5秒: 10ステップ)
            if self.auto_exec_countdown == -1:
                self.auto_exec_countdown = 10
            
            if self.auto_exec_countdown > 0:
                # 0.5秒刻みなので2で割って実際の秒数を表示
                display_sec = (self.auto_exec_countdown + 1) // 2
                self.btn_continue.setText(f"{self.action_name} ({display_sec})")
                self.auto_exec_countdown -= 1
            elif self.auto_exec_countdown == 0:
                self.accept_continue() # 自動実行
            return
        
        # アプリが残っている(または再出現した)場合はカウントダウンをリセット
        self.auto_exec_countdown = -1
        self.btn_continue.setText(self.action_name)

        # リストの更新
        self.apps = current_apps
        self.list_widget.clear()
        
        # ボタンの有効状態をアプリの有無で切り替える
        self.btn_close_all.setEnabled(True)
        self.btn_close_all.setText("リストのアプリを閉じる")
        
        from collections import Counter
        counts = Counter([app["app_name"] for app in self.apps])
        displayed_apps = set()
        for app in self.apps:
            app_name = app["app_name"]
            if app_name not in displayed_apps:
                count = counts[app_name]
                display_text = app_name if count == 1 else f"{app_name} ({count})"
                self.list_widget.addItem(display_text)
                displayed_apps.add(app_name)

    def perform_close_apps(self):
        for app in self.apps:
            power_api.close_app(app["hwnd"])
        # 信号送信直後も、アプリがまだ残っていればボタンは有効なまま（再送可能）にするため
        # ここでは無理に無効化せず refresh_apps に任せる

    def accept_continue(self):
        self.action = "continue"
        super().accept()

class SilentAlert(QDialog):
    """システム音を鳴らさないカスタマイズされた通知ダイアログ"""
    def __init__(self, title, message, parent=None, is_warning=False, show_cancel=False):
        super().__init__(parent)
        self.setWindowFlags(self.windowFlags() | Qt.WindowStaysOnTopHint | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        
        layout = QVBoxLayout(self)
        
        self.container = QWidget()
        bg_col = "rgba(255, 230, 230, 0.95)" if is_warning else "rgba(240, 248, 255, 0.95)"
        border_col = "#e74c3c" if is_warning else "#3498db"
        
        self.container.setStyleSheet(f"""
            QWidget {{ background-color: {bg_col}; border: 2px solid {border_col}; border-radius: 10px; }}
        """)
        c_layout = QVBoxLayout(self.container)
        
        title_lbl = QLabel(title)
        title_lbl.setStyleSheet(f"font-weight: bold; font-size: 16px; color: {border_col}; border: none;")
        c_layout.addWidget(title_lbl)
        
        msg_lbl = QLabel(message)
        msg_lbl.setStyleSheet("font-size: 14px; color: #333333; border: none;")
        msg_lbl.setWordWrap(True)
        c_layout.addWidget(msg_lbl)
        
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()
        
        self.btn_ok = QPushButton("OK")
        self.btn_ok.setFixedWidth(100)
        self.btn_ok.setStyleSheet(f"""
            QPushButton {{ background-color: {border_col}; color: white; border-radius: 5px; padding: 5px; }}
            QPushButton:hover {{ background-color: {border_col}; opacity: 0.8; }}
        """)
        self.btn_ok.clicked.connect(self.accept)
        btn_layout.addWidget(self.btn_ok)

        if show_cancel:
            self.btn_cancel = QPushButton("キャンセル")
            self.btn_cancel.setFixedWidth(100)
            self.btn_cancel.setStyleSheet("""
                QPushButton { background-color: #95a5a6; color: white; border-radius: 5px; padding: 5px; }
                QPushButton:hover { background-color: #7f8c8d; }
            """)
            self.btn_cancel.clicked.connect(self.reject)
            btn_layout.addWidget(self.btn_cancel)
        
        c_layout.addLayout(btn_layout)
        layout.addWidget(self.container)

class QuickActionPanel(QWidget):
    action_triggered = Signal(int)

    APP_FONT = "Tazugane Gothic StdN"  # カスタマイズ用フォント名

    def __init__(self):
        super().__init__()
        self.setWindowFlags(Qt.Popup | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        
        self.pending_action_id = None
        self.is_blink_bright = False
        self.blink_timer = QTimer(self)
        self.blink_timer.timeout.connect(self.do_blink)
        
        # サイズを固定（ヘッダー増量に伴い少し高さを拡張）
        self.setFixedSize(210, 205)
        
        layout = QVBoxLayout(self)
        layout.setContentsMargins(5, 5, 5, 5)
        
        self.container = QWidget()
        self.container.setStyleSheet("""
            QWidget { background-color: rgba(255, 255, 255, 230); border-radius: 5px; border: 1px solid #cccccc; }
        """)
        c_layout = QVBoxLayout(self.container)
        c_layout.setSpacing(6)
        
        self.header_lbl = QLabel("ステータス読み込み中...")
        self.header_lbl.setTextFormat(Qt.RichText)
        self.header_lbl.setStyleSheet(f"color: #333333; font-weight: bold; border: none; background: transparent; padding: 2px 0px; font-family: '{self.APP_FONT}'; font-size: 11px;")
        c_layout.addWidget(self.header_lbl)
        
        self.buttons = {}
        self.btn_colors = {}
        
        from PySide6.QtWidgets import QGridLayout
        grid_layout = QGridLayout()
        grid_layout.setSpacing(6) # 空白も少し詰める
        c_layout.addLayout(grid_layout)
        
        def add_menu_btn(text, action_id, bg_color, icon_char, row, col):
            btn = QPushButton()
            btn.setFixedSize(60, 60)
            btn.setCursor(Qt.PointingHandCursor)
            
            layout = QGridLayout(btn)
            layout.setContentsMargins(4, 4, 4, 4)
            layout.setSpacing(0)
            
            btn.icon_lbl = QLabel()
            btn.icon_lbl.setAttribute(Qt.WA_TransparentForMouseEvents)
            btn.icon_lbl.setAlignment(Qt.AlignCenter)
            
            # アイコン画像の読み込み (icon/icon_260414_XX.png)
            import os
            icon_filename = f"icon_260414_{action_id:02}.png"
            icon_path = os.path.join(os.path.dirname(__file__), "icon", icon_filename)
            if os.path.exists(icon_path):
                btn.original_pixmap = QPixmap(icon_path)
            else:
                btn.original_pixmap = None

            btn.original_text = text
            btn.text_lbl = QLabel(text)
            btn.text_lbl.setAttribute(Qt.WA_TransparentForMouseEvents)
            btn.text_lbl.setAlignment(Qt.AlignHCenter | Qt.AlignBottom) # 下揃え
            btn.text_lbl.setWordWrap(True)
            
            btn.num_lbl = QLabel(str(action_id))
            btn.num_lbl.setAttribute(Qt.WA_TransparentForMouseEvents)
            btn.num_lbl.setAlignment(Qt.AlignLeft | Qt.AlignTop)
            btn.num_lbl.setStyleSheet("padding: 2px;")
            
            # 数字はボタン全体の背面レイヤーとして絶対座標で配置（5px上にオフセット）
            btn.num_lbl.setParent(btn)
            btn.num_lbl.setGeometry(0, -5, 60, 60) # 上に少しずらす
            btn.num_lbl.setAlignment(Qt.AlignLeft | Qt.AlignTop)
            btn.num_lbl.lower() # 確実に背面に回す
            
            # メインの表示（アイコンとテキスト）を配置
            # アイコンは上揃え(AlignTop)にして、さらに少しマージンを設けて10px程度上に配置
            layout.addWidget(btn.icon_lbl, 0, 0, 1, 1, Qt.AlignHCenter | Qt.AlignTop)
            layout.addWidget(btn.text_lbl, 0, 0, 1, 1, Qt.AlignHCenter | Qt.AlignBottom)
            
            # アイコン個別のマージン（上を少し空けて位置を調整）
            btn.icon_lbl.setStyleSheet("border: none; background: transparent; padding-top: 8px;")
            
            # 下のマージンを2にして文字を少し浮かせる
            layout.setContentsMargins(0, 0, 0, 2) 
            
            self.set_btn_style(btn, bg_color, False)
            btn.clicked.connect(lambda: self.on_btn_clicked(action_id))
            grid_layout.addWidget(btn, row, col)
            self.buttons[action_id] = btn
            self.btn_colors[action_id] = bg_color
            return btn

        # テンキーレイアウト (Row 0: 4,5,6 / Row 1: 1,2,3)
        add_menu_btn("休止状態", 4, "#95a5a6", None, 0, 0)
        self.btn_toggle_block = add_menu_btn("ブロック", 5, "#e67e22", None, 0, 1)
        add_menu_btn("詳細設定", 6, "#9b59b6", None, 0, 2)
        
        add_menu_btn("ｼｬｯﾄﾀﾞｳﾝ", 1, "#e74c3c", None, 1, 0)
        add_menu_btn("再起動", 2, "#27ae60", None, 1, 1)
        add_menu_btn("スリープ", 3, "#3498db", None, 1, 2)
        
        layout.addWidget(self.container)

    def update_button_texts(self, reserved_action=0, reserved_time=None):
        # 現在の状態に合わせてボタンテキストとヘッダーを更新
        is_active = power_api.is_prevent_sleep_active
        block_text = "<span style='color:#e74c3c;'>有効</span>" if is_active else "解除"
        
        # 予約情報の文字列作成
        res_text = "なし"
        if reserved_action > 0 and reserved_time:
            from PySide6.QtCore import QDateTime
            now = QDateTime.currentDateTime()
            secs = now.secsTo(reserved_time)
            if secs > 0:
                mins = secs // 60
                hours = mins // 60
                mins = mins % 60
                
                # スリープブロックの予約(6, 7)なら「有効/解除」、他はアクション名
                if reserved_action == 6:
                    act_name = "有効"
                elif reserved_action == 7:
                    act_name = "解除"
                else:
                    act_name = {1:"シャットダウン", 2:"再起動", 3:"スリープ", 4:"休止"}.get(reserved_action, "実行")
                
                if hours > 0:
                    time_str = f"{hours}時間{mins}分"
                else:
                    time_str = f"{mins}分"
                
                # 予約がある場合は赤色で強調
                res_text = f"<span style='color:#e74c3c;'>{time_str}で{act_name}</span>"
        
        self.header_lbl.setText(f"スリープブロック: {block_text}<br>予約: {res_text}")

        # ブロックボタン自体のテキスト
        status_text = "解除" if is_active else "有効"
        self.btn_toggle_block.text_lbl.setText(f"ブロック")

    def get_rgba(self, hex_color, alpha):
        h = hex_color.lstrip('#')
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        return f"rgba({r}, {g}, {b}, {alpha})"

    def set_btn_style(self, btn, bg_color, is_highlighted):
        try:
            # アイコンの画像がある場合の処理
            if hasattr(btn, 'original_pixmap') and btn.original_pixmap:
                from PySide6.QtGui import QPainter, QColor
                # HIGHLIGHT時はアイコンを背景色に、通常時は白にする
                target_col = QColor(bg_color) if is_highlighted else QColor("white")
                
                temp_pixmap = btn.original_pixmap.copy()
                painter = QPainter(temp_pixmap)
                # PySide6では QPainter 内の enum を使用する
                painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
                painter.fillRect(temp_pixmap.rect(), target_col)
                painter.end()
                btn.icon_lbl.setPixmap(temp_pixmap.scaled(32, 32, Qt.KeepAspectRatio, Qt.SmoothTransformation))

            if is_highlighted:
                shadow_color = self.get_rgba(bg_color, 100) # 薄く
                btn.setStyleSheet(f"QPushButton {{ background-color: white; border: 2px solid {bg_color}; border-radius: 5px; }}")
                btn.icon_lbl.setStyleSheet(f"border: none; background: transparent; padding-top: 8px;")
                btn.text_lbl.setStyleSheet(f"color: {bg_color}; font-size: 12px; font-weight: bold; font-family: '{self.APP_FONT}'; border: none; background: transparent;")
                btn.num_lbl.setStyleSheet(f"color: {shadow_color}; font-size: 24px; font-weight: bold; font-family: '{self.APP_FONT}'; border: none; background: transparent;")
            else:
                btn.setStyleSheet(f"QPushButton {{ background-color: {bg_color}; border: none; border-radius: 5px; }}")
                btn.icon_lbl.setStyleSheet(f"border: none; background: transparent; padding-top: 8px;")
                btn.text_lbl.setStyleSheet(f"color: white; font-size: 12px; font-weight: bold; font-family: '{self.APP_FONT}'; border: none; background: transparent;")
                btn.num_lbl.setStyleSheet(f"color: rgba(255, 255, 255, 100); font-size: 24px; font-weight: bold; font-family: '{self.APP_FONT}'; border: none; background: transparent;")
        except Exception:
            import traceback
            traceback.print_exc()

    def on_btn_clicked(self, action_id):
        if action_id in (5, 6):
            # 5:ブロック切替, 6:詳細設定 は確認なしで即時実行
            self.reset_all()
            self.action_triggered.emit(action_id)
            self.hide()
            return
            
        if self.pending_action_id == action_id:
            # 2回目のクリック（またはキー）で確定
            self.reset_all()
            self.action_triggered.emit(action_id)
            self.hide()
        else:
            # 初回クリックで点滅状態へ
            self.reset_all()
            self.pending_action_id = action_id
            self.is_blink_bright = True
            self.set_btn_style(self.buttons[action_id], self.btn_colors[action_id], True)
            self.blink_timer.start(300) # 300ms間隔で点滅

    def reset_all(self):
        """全ボタンの状態を初期化する"""
        if hasattr(self, 'blink_timer'):
            self.blink_timer.stop()
        self.pending_action_id = None
        self.is_blink_bright = False
        for action_id, btn in self.buttons.items():
            self.set_btn_style(btn, self.btn_colors[action_id], False)
        self.update_button_texts()

    def do_blink(self):
        if self.pending_action_id and self.pending_action_id in self.buttons:
            self.is_blink_bright = not self.is_blink_bright
            btn = self.buttons[action_id := self.pending_action_id]
            color = self.btn_colors[action_id]
            self.set_btn_style(btn, color, self.is_blink_bright)

    def stop_blink(self):
        """点滅（状態）を停止しリセットする"""
        self.reset_all()

    def show_panel(self, rect, reserved_action=0, reserved_time=None):
        """トレイアイコンの座標(rect)を基準に表示位置を計算して表示"""
        self.update_button_texts(reserved_action, reserved_time)
        
        # アイコンの中央X座標
        center_x = rect.x() + (rect.width() // 2) + 60
        
        # 基本表示位置（アイコンの真上 - 隙間5px）
        new_x = center_x - (self.width() // 2)
        new_y = rect.y() - self.height() - 5
        
        # 画面端・タスクバー位置による補正
        from PySide6.QtWidgets import QApplication
        screen = QApplication.primaryScreen().availableGeometry()
        
        # 左右のはみ出し補正
        if new_x < screen.left(): new_x = screen.left()
        if new_x + self.width() > screen.right(): new_x = screen.right() - self.width()
        
        # 上下の表示位置補正（タスクバーが上にある場合などはアイコンの下に表示）
        if new_y < screen.top():
            # 上側に隙間がない場合は、アイコンの下側に配置する
            new_y = rect.y() + rect.height() + 5
        
        self.move(new_x, new_y)
        self.show()
        self.activateWindow()
        self.raise_()

    def focusOutEvent(self, event):
        # フォーカスが外れたら自分自身を破棄（Tray側で再生成されるため単に閉じるだけでOK）
        self.hide()
        self.deleteLater()
        super().focusOutEvent(event)

    def keyPressEvent(self, event):
        key = event.key()
        if key == Qt.Key_1: self.on_btn_clicked(1)
        elif key == Qt.Key_2: self.on_btn_clicked(2)
        elif key == Qt.Key_3: self.on_btn_clicked(3)
        elif key == Qt.Key_4: self.on_btn_clicked(4)
        elif key == Qt.Key_5: self.on_btn_clicked(5)
        elif key == Qt.Key_6: self.on_btn_clicked(6)
        elif key == Qt.Key_Return or key == Qt.Key_Enter:
            if self.pending_action_id:
                self.on_btn_clicked(self.pending_action_id)
        elif key == Qt.Key_Escape:
            if self.pending_action_id:
                self.stop_blink()
            else:
                self.hide()
        

class SettingsDialog(QDialog):
    def __init__(self, app_core, parent=None):
        super().__init__(parent)
        self.app_core = app_core
        self.setWindowTitle(f"Power Manager v{APP_VERSION} - 統合設定")
        self.setWindowIcon(QIcon(get_resource_path("icon/app_icon.ico")))
        self.resize(400, 450)
        self.setup_ui()

    def setup_ui(self):
        layout = QVBoxLayout(self)
        
        # --- ホットキー設定 ---
        group_hotkey = QGroupBox("グローバルショートカット (クイックパネル表示)")
        l_hotkey = QVBoxLayout()
        h_hotkey = QHBoxLayout()
        h_hotkey.addWidget(QLabel("ショートカットキー:"))
        
        self.key_edit = MyKeySequenceEdit()
        self.key_edit.setFocusPolicy(Qt.ClickFocus)
        self.key_edit.keySequenceChanged.connect(self.on_hotkey_changed)
        self.key_edit.editingFinished.connect(lambda: self.on_hotkey_changed(self.key_edit.keySequence()))
        h_hotkey.addWidget(self.key_edit)
        
        self.btn_clear_hotkey = QPushButton("クリア")
        self.btn_clear_hotkey.clicked.connect(self.clear_hotkey)
        h_hotkey.addWidget(self.btn_clear_hotkey)
        
        l_hotkey.addLayout(h_hotkey)
        group_hotkey.setLayout(l_hotkey)
        layout.addWidget(group_hotkey)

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
        self.cmb_action.addItem("再起動", 2)
        self.cmb_action.addItem("スリープ", 3)
        self.cmb_action.addItem("休止状態", 4)
        self.cmb_action.addItem("スリープブロック有効", 6)
        self.cmb_action.addItem("スリープブロック解除", 7)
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
        self.btn_set_wake = QPushButton("セットしてスリープ")
        self.btn_set_wake.clicked.connect(lambda: self.set_wake_timer(3))
        h_wake_btns.addWidget(self.btn_set_wake)
        
        self.btn_set_wake_hib = QPushButton("セットして休止")
        self.btn_set_wake_hib.clicked.connect(lambda: self.set_wake_timer(4))
        h_wake_btns.addWidget(self.btn_set_wake_hib)
        l_wake.addLayout(h_wake_btns)

        # --- ntfy 設定 ---
        # ntfy 復帰時通知チェックボックス
        self.chk_ntfy_on_resume = QCheckBox("復帰時にntfy通知を送信する")
        self.chk_ntfy_on_resume.toggled.connect(self.on_ntfy_on_resume_toggled)
        l_wake.addWidget(self.chk_ntfy_on_resume)

        h_ntfy = QHBoxLayout()
        h_ntfy.addWidget(QLabel("ntfyトピック名:"))
        self.ntfy_edit = QLineEdit()
        self.ntfy_edit.setPlaceholderText("例: my_pc_alarm")
        self.ntfy_edit.textChanged.connect(self.on_ntfy_changed)
        h_ntfy.addWidget(self.ntfy_edit)
        self.btn_test_ntfy = QPushButton("テスト送信")
        self.btn_test_ntfy.setFixedWidth(80)
        self.btn_test_ntfy.clicked.connect(self.test_ntfy)
        h_ntfy.addWidget(self.btn_test_ntfy)
        l_wake.addLayout(h_ntfy)
        
        self.lbl_wake_status = QLabel("前回の復帰結果: なし")
        self.lbl_wake_status.setStyleSheet("color: gray;")
        l_wake.addWidget(self.lbl_wake_status)
        
        group_wake.setLayout(l_wake)
        layout.addWidget(group_wake)
        
        # --- その他設定 (スタートアップ登録) ---
        group_misc = QGroupBox("ログイン時に自動起動 (UAC回避)")
        l_misc = QVBoxLayout()
        self.auto_start_cb = QCheckBox("Windowsログオン時に管理者権限で自動実行する")
        self.auto_start_cb.clicked.connect(self.toggle_auto_start)
        l_misc.addWidget(self.auto_start_cb)
        
        group_misc.setLayout(l_misc)
        layout.addWidget(group_misc)

        # 初期状態で入力欄にフォーカスが当たらないようにする
        self.setFocus()
        
        self.sync_with_core()

    def sync_with_core(self):
        """アプリ本体で保持されている状態(予約等)を画面に反映させる"""
        # ホットキーの同期
        if self.app_core.hotkey_str:
            self.key_edit.blockSignals(True)
            self.key_edit.setKeySequence(QKeySequence(self.app_core.hotkey_str))
            self.key_edit.blockSignals(False)
        else:
            self.key_edit.blockSignals(True)
            self.key_edit.clear()
            self.key_edit.blockSignals(False)

        # トグル状態の同期
        self.chk_block.setChecked(self.app_core.is_prevent_sleep_active())
        
        # 自動起動(スタートアップ)状態の同期
        is_reg = power_api.is_startup_task_registered()
        self.auto_start_cb.blockSignals(True)
        self.auto_start_cb.setChecked(is_reg)
        self.auto_start_cb.blockSignals(False)
        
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

        # ntfy設定の同期
        self.ntfy_edit.blockSignals(True)
        self.ntfy_edit.setText(self.app_core.ntfy_topic_name)
        self.ntfy_edit.blockSignals(False)

        self.chk_ntfy_on_resume.blockSignals(True)
        self.chk_ntfy_on_resume.setChecked(self.app_core.send_ntfy_on_resume)
        self.chk_ntfy_on_resume.blockSignals(False)

        # 有効状態の同期
        self.ntfy_edit.setEnabled(self.app_core.send_ntfy_on_resume)
        self.btn_test_ntfy.setEnabled(self.app_core.send_ntfy_on_resume)

    def on_block_toggled(self, checked):
        self.app_core.toggle_block(checked)

    def toggle_auto_start(self):
        enabled = self.auto_start_cb.isChecked()
        if enabled:
            # 現在実行中のパスを取得
            if getattr(sys, 'frozen', False):
                exe_path = sys.executable
            else:
                exe_path = os.path.abspath(sys.argv[0])
            
            success = power_api.register_startup_task(exe_path)
            if not success:
                from main import SilentAlert # クラス内で再参照
                dlg = SilentAlert("登録失敗", "タスクスケジューラへの登録に失敗しました。", self, is_warning=True)
                dlg.exec()
                self.auto_start_cb.setChecked(False)
            else:
                dlg = SilentAlert("登録完了", "管理者権限での自動起動タスクを登録しました。\n次回ログオン時から自動で起動します。", self)
                dlg.exec()
        else:
            power_api.unregister_startup_task()
            dlg = SilentAlert("解除完了", "自動起動設定を解除しました。", self)
            dlg.exec()

    def on_hotkey_changed(self, sequence):
        full_str = sequence.toString(QKeySequence.PortableText)
        if not full_str:
            self.app_core.set_hotkey("")
            self.key_edit.setStyleSheet("")
            self.key_edit.clearFocus()
            self.setFocus()
            return
            
        # 複数のキー（例: Ctrl+K, Ctrl+C）が入力された場合、最初の1つだけを採用する
        seq_str = full_str.split(',')[0].strip()
        
        mod, vk = parse_hotkey_str(seq_str)
        if vk == 0:
            # 修飾キーのみの状態、あるいは解析不能なキーの場合は何もしない（入力中とみなす）
            self.key_edit.setStyleSheet("border: 1px solid #3498db;") # 入力中（青枠）
            return
        
        # UIの表示を1つ目のキーだけに強制的に書き換え、シグナルを止めて無限ループを防ぐ
        self.key_edit.blockSignals(True)
        self.key_edit.setKeySequence(QKeySequence(seq_str))
        self.key_edit.blockSignals(False)

        success = self.app_core.set_hotkey(seq_str)
        if not success:
            self.key_edit.setStyleSheet("color: red; border: 1px solid red;")
            dlg = SilentAlert("登録失敗", f"「{seq_str}」はOSの予約キー（または他アプリが使用中）のため登録できません。\n別のキーの組み合わせをお試しください。", self, is_warning=True)
            dlg.exec()
            self.clear_hotkey()
        else:
            self.key_edit.setStyleSheet("") # 正常（枠線なし）
            self.key_edit.clearFocus()
            self.setFocus()

    def clear_hotkey(self):
        self.key_edit.blockSignals(True)
        self.key_edit.clear()
        self.key_edit.setStyleSheet("")
        self.key_edit.blockSignals(False)
        self.app_core.set_hotkey("")
        self.key_edit.clearFocus()
        self.setFocus()

    def on_ntfy_changed(self, text):
        self.app_core.ntfy_topic_name = text.strip()
        self.app_core.save_config()

    def test_ntfy(self):
        self.app_core.send_ntfy_notification("テスト通知")

    def on_ntfy_on_resume_toggled(self, checked):
        self.app_core.send_ntfy_on_resume = checked
        self.app_core.save_config()
        self.ntfy_edit.setEnabled(checked)
        self.btn_test_ntfy.setEnabled(checked)

    def set_reserve_action(self):
        dt = self.datetime_edit.dateTime()
        now = QDateTime.currentDateTime()
        msecs = now.msecsTo(dt)
        action_id = self.cmb_action.currentData()
        action_text = self.cmb_action.currentText()

        if msecs > 0:
            secs = msecs // 1000
            hours = secs // 3600
            mins = (secs % 3600) // 60
            
            # 日付の表現（今日/明日/日付）
            target_date = dt.date()
            today = now.date()
            if target_date == today:
                date_pref = "今日"
            elif target_date == today.addDays(1):
                date_pref = "明日"
            else:
                date_pref = target_date.toString("yyyy/MM/dd")
            
            time_display = f"{date_pref} {dt.toString('HH:mm:ss')}"
            time_rel = f"{hours}時間{mins}分後" if hours > 0 else f"{mins}分後"
            
            confirm_msg = f"今から 【{time_rel}】\n({time_display}) に\n[{action_text}] を実行します。\n\nよろしいですか？"
            
            dlg = SilentAlert("予約の確認", confirm_msg, self, show_cancel=True)
            if dlg.exec() == QDialog.Accepted:
                # OKが押された時点の時刻で再計算
                final_msecs = QDateTime.currentDateTime().msecsTo(dt)
                if final_msecs <= 0:
                    final_msecs = 100 # すでに過ぎている場合は0.1秒後に実行
                
                self.app_core.reserve_action(action_id, final_msecs, dt)
                self.sync_with_core()
        else:
            dlg = SilentAlert("エラー", "現在時刻より後の時間を指定してください。", self, is_warning=True)
            dlg.exec()

    def clear_reserve_clicked(self):
        self.app_core.cancel_reserve_action()
        self.sync_with_core()
        dlg = SilentAlert("解除", "予約を解除しました。", self)
        dlg.exec()

    def set_wake_timer(self, action_id):
        dt = self.wake_datetime.dateTime()
        now = QDateTime.currentDateTime()
        secs = now.secsTo(dt)
        
        target_name = "スリープ" if action_id == 3 else "休止状態"
        
        if secs > 0:
            hours = secs // 3600
            mins = (secs % 3600) // 60
            
            # 日付の表現
            target_date = dt.date()
            today = now.date()
            if target_date == today:
                date_pref = "今日"
            elif target_date == today.addDays(1):
                date_pref = "明日"
            else:
                date_pref = target_date.toString("yyyy/MM/dd")
            
            time_display = f"{date_pref} {dt.toString('HH:mm:ss')}"
            time_rel = f"{hours}時間{mins}分後" if hours > 0 else f"{mins}分後"
            
            # --- ここでOSの設定チェック & デバッグ出力 ---
            is_permitted = power_api.is_wake_timer_permitted()
            
            confirm_msg = f"今から 【{time_rel}】\n({time_display}) に復帰予約をし、\nシステムを【{target_name}】させます。"
            
            if not is_permitted:
                confirm_msg += "\n\n⚠️【重要：OS設定の警告】\n電源設定で『スリープ解除タイマーの許可』が無効です。\nこのままでは自動復帰が動作しません。"

            confirm_msg += "\n\nよろしいですか？"
            
            dlg = SilentAlert("復帰予約の確認", confirm_msg, self, show_cancel=True)
            if dlg.exec() == QDialog.Accepted:
                # 再計算
                final_secs = QDateTime.currentDateTime().secsTo(dt)
                if final_secs <= 0:
                    dlg_err = SilentAlert("エラー", "設定時刻を過ぎています。再度設定し直してください。", self, is_warning=True)
                    dlg_err.exec()
                    return

                if power_api.set_wake_timer(final_secs):
                    self.app_core.wake_target_time = dt
                    self.app_core.auto_block_on_wake = self.chk_auto_block.isChecked()
                    self.app_core.update_tray_icon()
                    self.app_core.save_config()
                    self.sync_with_core()
                    # 指定されたアクション（スリープ or 休止）を実行
                    self.app_core.execute_power_action(action_id, check_apps=False, force=True)
                else:
                    dlg_err = SilentAlert("エラー", "タイマーのセットに失敗しました。", self, is_warning=True)
                    dlg_err.exec()
        else:
            dlg = SilentAlert("エラー", "現在時刻より後の時間を指定してください。", self, is_warning=True)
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
        self.app.setWindowIcon(QIcon(get_resource_path("icon/app_icon.ico")))

        # OS再起動・シャットダウンのブロック機能 (WM_QUERYENDSESSION)
        self.app.installNativeEventFilter(self)

        # 変数の初期化
        self.reserved_action = 0
        self.reserved_time = None
        
        self.wake_target_time = None
        self.ntfy_topic_name = ""
        self.send_ntfy_on_resume = False
        self.auto_block_on_wake = False
        self.last_wake_result = "なし"
        self.hotkey_str = ""
        self.hotkey_id = 999 # RegisterHotKeyの識別ID
        
        self.reserve_timer = QTimer()
        self.reserve_timer.setSingleShot(True)
        self.reserve_timer.timeout.connect(self.on_reserve_timeout)

        self.tray = QSystemTrayIcon()
        self.update_tray_icon()
        self.tray.setVisible(True)
        
        # 設定のロード
        self.load_config()

        self.menu = QMenu()
        
        # バージョン情報（表示のみ）
        self.act_version = QAction(f"Power Manager v{APP_VERSION}", self.menu)
        self.act_version.setEnabled(False) # クリックできないようにする
        self.menu.addAction(self.act_version)
        self.menu.addSeparator()
        
        self.act_quit = QAction("終了", self.menu)
        self.act_quit.triggered.connect(self.quit_app)
        self.menu.addAction(self.act_quit)

        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self.on_tray_activated)

        self.quick_panel = None
        
        # 初回起動時にconfigを作成しておく
        self.save_config()

    def is_prevent_sleep_active(self):
        return power_api.is_prevent_sleep_active

    def load_config(self):
        try:
            cfg_path = os.path.join(get_app_dir(), "config.json")
            if os.path.exists(cfg_path):
                with open(cfg_path, "r", encoding="utf-8") as f:
                    cfg = json.load(f)
                    
                # ホットキーの復元
                hk_str = cfg.get("hotkey_str", "")
                self.set_hotkey(hk_str)

                # ntfy設定の復元
                self.ntfy_topic_name = cfg.get("ntfy_topic", "")

                # ntfy復帰時通知設定の復元
                self.send_ntfy_on_resume = cfg.get("send_ntfy_on_resume", False)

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
                        # 上限対策
                        MAX_TIMER_MSECS = 86400000
                        self.reserve_timer.start(int(min(msecs, MAX_TIMER_MSECS)))
                
                # 全て読み込んだ後にアイコンを最新状態に更新
                self.update_tray_icon()
        except Exception as e:
            print("config load error:", e)

    def save_config(self):
        try:
            rt_str = self.reserved_time.toString(Qt.ISODate) if self.reserved_time else None
            cfg = {
                "hotkey_str": self.hotkey_str,
                "prevent_sleep": power_api.is_prevent_sleep_active,
                "reserved_action": self.reserved_action,
                "reserved_time": rt_str,
                "ntfy_topic": self.ntfy_topic_name,
                "send_ntfy_on_resume": self.send_ntfy_on_resume
            }
            cfg_path = os.path.join(get_app_dir(), "config.json")
            with open(cfg_path, "w", encoding="utf-8") as f:
                json.dump(cfg, f, indent=4) # 見やすく保存
        except Exception as e:
            print("config save error:", e)

    def nativeEventFilter(self, eventType, message):
        if eventType == b"windows_generic_MSG" or eventType == b"windows_dispatcher_MSG":
            msg = ctypes.wintypes.MSG.from_address(message.__int__())
            if msg.message == WM_HOTKEY:
                if msg.wParam == self.hotkey_id:
                    # ホットキーが押されたらパネルを開く・閉じる処理
                    self.on_tray_activated(QSystemTrayIcon.Trigger)
                    return True, 0
                
            elif msg.message == WM_QUERYENDSESSION:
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

    def set_hotkey(self, hk_str):
        if self.hotkey_str:
            ctypes.windll.user32.UnregisterHotKey(0, self.hotkey_id)
        
        self.hotkey_str = hk_str
        success = True
        
        if hk_str:
            mod, vk = parse_hotkey_str(hk_str)
            if vk != 0:
                # RegisterHotKey(hWnd, id, fsModifiers, vk)
                res = ctypes.windll.user32.RegisterHotKey(0, self.hotkey_id, mod, vk)
                if not res:
                    print(f"Failed to register global hotkey: {hk_str} (mod={mod}, vk={vk})")
                    self.hotkey_str = "" # 登録できないキー
                    success = False
            else:
                self.hotkey_str = "" # そもそも解析できなかった
                success = False
        
        self.save_config()
        return success

    def send_ntfy_notification(self, message, title="Power Manager"):
        """ntfy.shへ通知を送信する（UIスレッドをブロックしないようスレッドを使用）"""
        topic = self.ntfy_topic_name.strip()
        if not topic:
            return

        def _task():
            try:
                url = f"https://ntfy.sh/{topic}"
                headers = {"Title": title}
                requests.post(url, data=message.encode('utf-8'), headers=headers, timeout=5)
            except Exception as e:
                print(f"ntfy notification failed: {e}")

        threading.Thread(target=_task, daemon=True).start()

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
            
            # 復帰通知の送信
            if self.send_ntfy_on_resume:
                resume_time_str = now.toString('HH:mm:ss')
                self.send_ntfy_notification(f"復帰しました ({resume_time_str})")
            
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
        elif color_name == "green":
            color = QColor(39, 174, 96) # 緑
        elif color_name == "orange":
            color = QColor(255, 128, 0)
        else:
            color = QColor(50, 150, 255) # 青
            
        painter.setBrush(color)
        painter.setPen(Qt.NoPen)
        # QRectを使用して整数座標で厳密に描画 (2, 2 から 60x60)
        painter.drawEllipse(2, 2, 60, 60)
        
        # 中央にアイコン(01)を合成する
        icon_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icon", "icon_260414_01.png")
        if os.path.exists(icon_path):
            img = QPixmap(icon_path)
            # 52x52で中央(6, 6)に整数配置。SmoothTransformationでブレを防止
            scaled_img = img.scaled(52, 52, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            painter.drawPixmap(6, 6, scaled_img)
            
        painter.end()
        return QIcon(pixmap)

    def update_tray_icon(self):
        prevent_active = power_api.is_prevent_sleep_active
        reservation_active = (self.reserved_action > 0)
        
        if prevent_active and reservation_active:
            self.tray.setIcon(self.draw_icon("orange"))
            tip = f"Power Manager (スリープ抑止中 & 予約あり: {self.reserved_time.toString('HH:mm')})"
            self.tray.setToolTip(tip)
        elif prevent_active:
            self.tray.setIcon(self.draw_icon("red"))
            self.tray.setToolTip("Power Manager (スリープ抑止: 有効)")
        elif reservation_active:
            self.tray.setIcon(self.draw_icon("green"))
            tip = f"Power Manager (予約あり: {self.reserved_time.toString('HH:mm')})"
            self.tray.setToolTip(tip)
        else:
            self.tray.setIcon(self.draw_icon("blue"))
            self.tray.setToolTip("Power Manager")

    def toggle_block(self, checked):
        power_api.set_prevent_sleep(checked)
        self.update_tray_icon()
        self.save_config()
        # 設定ダイアログが開いていればチェック状態を同期
        if hasattr(self, 'settings_dlg') and self.settings_dlg.isVisible():
            self.settings_dlg.chk_block.blockSignals(True)
            self.settings_dlg.chk_block.setChecked(checked)
            self.settings_dlg.chk_block.blockSignals(False)

    def on_tray_activated(self, reason):
        if reason == QSystemTrayIcon.Trigger: # 左クリック
            if hasattr(self, 'quick_panel') and self.quick_panel is not None and self.quick_panel.isVisible():
                self.quick_panel.hide()
                self.quick_panel.deleteLater()
                self.quick_panel = None
            else:
                # 完全に新しいインスタンスを毎度作成
                if hasattr(self, 'quick_panel') and self.quick_panel is not None:
                    self.quick_panel.deleteLater()
                self.quick_panel = QuickActionPanel()
                self.quick_panel.action_triggered.connect(self.on_quick_action)
                # アイコン座標と予約情報を渡して表示
                self.quick_panel.show_panel(
                    self.tray.geometry(), 
                    self.reserved_action, 
                    self.reserved_time
                )

    def on_quick_action(self, action_id):
        if action_id == 6:
            self.show_settings()
        elif action_id == 5:
            # スリープブロックのトグル実行
            current = power_api.is_prevent_sleep_active
            self.toggle_block(not current)
        else:
            self.execute_power_action(action_id)

    def show_settings(self):
        # 多重起動防止：すでに表示中なら前面へ（新規作成しない）
        if hasattr(self, 'settings_dlg') and self.settings_dlg is not None:
            try:
                if self.settings_dlg.isVisible():
                    self.settings_dlg.raise_()
                    self.settings_dlg.activateWindow()
                    return
            except Exception:
                pass # すでに破棄されている場合などは新規作成へ
        
        self.settings_dlg = SettingsDialog(self)
        self.settings_dlg.show()
        self.settings_dlg.raise_()
        self.settings_dlg.activateWindow()

    def reserve_action(self, action_idx, msecs, target_dt):
        self.reserved_action = action_idx
        self.reserved_time = target_dt
        
        # QTimerの上限対策 (24時間を1サイクルとして回す)
        MAX_TIMER_MSECS = 86400000
        self.reserve_timer.start(int(min(msecs, MAX_TIMER_MSECS)))
        
        self.update_tray_icon()
        self.save_config()
        
    def cancel_reserve_action(self):
        self.reserved_action = 0
        self.reserved_time = None
        self.reserve_timer.stop()
        self.update_tray_icon()
        self.save_config()
        
    def on_reserve_timeout(self):
        if not self.reserved_time:
            return
            
        now = QDateTime.currentDateTime()
        msecs = now.msecsTo(self.reserved_time)
        
        # まだ時間がある場合はタイマーを再始動 (QTimer上限対策)
        if msecs > 500:
            MAX_TIMER_MSECS = 86400000
            self.reserve_timer.start(int(min(msecs, MAX_TIMER_MSECS)))
            return

        if self.reserved_action > 0:
            act_idx = self.reserved_action
            self.cancel_reserve_action()
            
            id_map = {1:1, 2:2, 3:3, 4:4, 6:6, 7:7}
            action_id = id_map.get(act_idx)
            if action_id:
                # タイマーによる実行は「絶対権限」を持たせるため check_apps=False, force=True とする
                self.execute_power_action(action_id, check_apps=False, force=True)
            
            # 設定画面が開いていれば同期（「予約なし」の表示に戻す）
            if hasattr(self, 'settings_dlg') and self.settings_dlg.isVisible():
                self.settings_dlg.sync_with_core()

    def execute_power_action(self, action_id, check_apps=True, force=False):
        # スリープ抑止中（ブロック中）は、通常は操作を拒否する
        # ただしforce=True（タイマーなど）の場合は、ブロックを強制的に解除して実行する
        if power_api.is_prevent_sleep_active and action_id in (1, 2, 3, 4):
            if force:
                self.toggle_block(False)
            else:
                dlg = SilentAlert("操作拒否", "スリープ抑止（ブロック）機能が有効です。\n操作を実行するには、まずブロックを解除してください。", is_warning=True)
                dlg.exec()
                return

        # アプリチェックは「シャットダウン(1)」と「再起動(2)」のみ行う
        if check_apps and action_id in (1, 2):
            apps = power_api.get_running_apps()
            if apps:
                action_name = "シャットダウン" if action_id == 1 else "再起動"
                dlg = AppCheckDialog(apps, action_name=action_name)
                dlg.exec()
                if dlg.action == "cancel":
                    # 強制実行中にキャンセルされた場合はブロックを戻さない（ユーザーの明示的キャンセル）
                    return

        # 実行
        if action_id == 1:
            power_api.shutdown(force=force)
        elif action_id == 2:
            power_api.restart(force=force)
        elif action_id == 3:
            power_api.sleep(force=force)
        elif action_id == 4:
            power_api.hibernate(force=force)
        elif action_id == 6:
            self.toggle_block(True)
        elif action_id == 7:
            self.toggle_block(False)

    def quit_app(self):
        power_api.set_prevent_sleep(False)
        self.app.quit()

    def run(self):
        sys.exit(self.app.exec())


if __name__ == "__main__":
    app = TrayApplication()
    app.run()
