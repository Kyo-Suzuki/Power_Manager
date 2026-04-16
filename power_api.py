import ctypes
from ctypes import wintypes
import os
import subprocess
import re

# Windows DLLs
kernel32 = ctypes.windll.kernel32
user32 = ctypes.windll.user32
powrprof = ctypes.windll.PowrProf

# 定数
# SetThreadExecutionState
ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
ES_DISPLAY_REQUIRED = 0x00000002

# SuspendState
# 第1引数: bHibernate (Trueで休止, Falseでスタンバイ)
# 第2引数: bForce
# 第3引数: bWakeupEventsDisabled

# CreateWaitableTimer flags
CREATE_WAITABLE_TIMER_MANUAL_RESET = 0x00000001

# API定義の準備
CreateWaitableTimer = kernel32.CreateWaitableTimerW
CreateWaitableTimer.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
CreateWaitableTimer.restype = wintypes.HANDLE

SetWaitableTimer = kernel32.SetWaitableTimer
SetWaitableTimer.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.LARGE_INTEGER), wintypes.LONG, ctypes.c_void_p, ctypes.c_void_p, wintypes.BOOL]
SetWaitableTimer.restype = wintypes.BOOL

CancelWaitableTimer = kernel32.CancelWaitableTimer
CancelWaitableTimer.argtypes = [wintypes.HANDLE]
CancelWaitableTimer.restype = wintypes.BOOL

CloseHandle = kernel32.CloseHandle
CloseHandle.argtypes = [wintypes.HANDLE]
CloseHandle.restype = wintypes.BOOL

WaitForSingleObject = kernel32.WaitForSingleObject
WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
WaitForSingleObject.restype = wintypes.DWORD

INFINITE = 0xFFFFFFFF


class PowerAPI:
    def __init__(self):
        self.wake_timer_handle = None
        self._prevent_sleep_active = False

    def shutdown(self, force=False):
        f_flag = "/f" if force else ""
        subprocess.Popen(f"shutdown /s {f_flag} /t 0", shell=True, creationflags=subprocess.CREATE_NO_WINDOW)

    def restart(self, force=False):
        f_flag = "/f" if force else ""
        subprocess.Popen(f"shutdown /r {f_flag} /t 0", shell=True, creationflags=subprocess.CREATE_NO_WINDOW)

    def sleep(self, force=False):
        # 0: Standby, force, 0: NO wake disabled
        powrprof.SetSuspendState(0, 1 if force else 0, 0)

    def hibernate(self, force=False):
        # 1: Hibernate, force, 0: NO wake disabled
        powrprof.SetSuspendState(1, 1 if force else 0, 0)

    def set_prevent_sleep(self, enable: bool):
        if enable:
            # スリープとディスプレイオフを防止
            kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED)
            self._prevent_sleep_active = True
        else:
            # 元に戻す
            kernel32.SetThreadExecutionState(ES_CONTINUOUS)
            self._prevent_sleep_active = False

    @property
    def is_prevent_sleep_active(self):
        return self._prevent_sleep_active

    def set_wake_timer(self, seconds_from_now: int):
        """指定秒数後に復帰するタイマーをセットする"""
        if self.wake_timer_handle:
            CancelWaitableTimer(self.wake_timer_handle)
            CloseHandle(self.wake_timer_handle)
            self.wake_timer_handle = None

        self.wake_timer_handle = CreateWaitableTimer(None, True, "PowerManagerWakeTimer")
        if not self.wake_timer_handle:
            return False

        # 100-nanosecond intervals (負の値は現在からの相対時間)
        due_time = wintypes.LARGE_INTEGER()
        due_time.value = int(-seconds_from_now * 10000000)

        # fResume = True (OSを復帰させる)
        success = SetWaitableTimer(self.wake_timer_handle, ctypes.byref(due_time), 0, None, None, True)
        return bool(success)
        
    def is_wake_timer_permitted(self):
        """OS側の『スリープ解除タイマーの許可』が有効になっているかチェックする"""
        try:
            # エイリアス: SUB_SLEEP, RTCWAKE を使用
            result = subprocess.check_output(
                "powercfg /query SCHEME_CURRENT SUB_SLEEP RTCWAKE",
                shell=True, encoding="cp932", errors="replace", creationflags=0x08000000 
            )
            
            # コロンの後の「0x0000000x」形式をすべて抽出
            indices = re.findall(r": (0x[0-9a-fA-F]+)", result)
            if indices:
                # 1:有効 以外（0:無効、2:重要なタイマーのみ）はすべて警告対象(False)とする
                for idx_str in indices:
                    if int(idx_str, 16) != 1:
                        return False
            return True
        except:
            pass
        return True
        
    def wait_for_timer(self):
        """タイマーが発火するまでブロックする（別スレッドで呼ぶこと）"""
        if self.wake_timer_handle:
            WaitForSingleObject(self.wake_timer_handle, INFINITE)
            return True
        return False

    def clear_wake_timer(self):
        if self.wake_timer_handle:
            CancelWaitableTimer(self.wake_timer_handle)
            CloseHandle(self.wake_timer_handle)
            self.wake_timer_handle = None

    def get_running_apps(self):
        """シャットダウンを阻害しそうな表示中ウィンドウ（タスクマネージャの「アプリ」相当）を取得する"""
        apps = []
        my_pid = os.getpid()
        
        WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        
        # 判定用の値を定義
        GW_OWNER = 4
        user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
        user32.GetWindow.restype = ctypes.c_void_p  # 0(NULL)を確実に判定するため
        
        # 除外するEXE名（OS常駐プロセス）
        EXCLUDE_EXES = {
            "shellexperiencehost.exe", "searchhost.exe", "textinputhost.exe",
            "systemsettings.exe", "applicationframehost.exe", "startmenuexperiencehost.exe"
        }
        # 除外するウィンドウタイトル
        EXCLUDE_TITLES = {"Program Manager", "Settings", "設定", "Microsoft Text Input Application"}
        
        def enum_windows_proc(hwnd, lParam):
            if not user32.IsWindowVisible(hwnd):
                return True
            
            # オーナーを持つウィンドウ（サブウィンドウ等）は除外
            owner = user32.GetWindow(hwnd, GW_OWNER)
            if owner: # 0(NULL)以外なら除外
                return True
            
            length = user32.GetWindowTextLengthW(hwnd)
            if length == 0:
                return True
                
            buff = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buff, length + 1)
            title = buff.value.strip()
            
            if not title or title in EXCLUDE_TITLES:
                return True
            
            # ツールウィンドウ属性を除外
            ExStyle = user32.GetWindowLongW(hwnd, -20)
            if ExStyle & 0x00000080: # WS_EX_TOOLWINDOW
                return True
            
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == my_pid:
                return True
            
            h_proc = kernel32.OpenProcess(0x1000, False, pid)
            app_name = "Unknown"
            if h_proc:
                path_buff = ctypes.create_unicode_buffer(260)
                size = wintypes.DWORD(260)
                if kernel32.QueryFullProcessImageNameW(h_proc, 0, path_buff, ctypes.byref(size)):
                    app_name = os.path.basename(path_buff.value)
                kernel32.CloseHandle(h_proc)

            if app_name.lower() in EXCLUDE_EXES:
                return True
                
            apps.append({
                "hwnd": hwnd, 
                "title": title, 
                "app_name": app_name
            })
            return True

        user32.EnumWindows(WNDENUMPROC(enum_windows_proc), 0)
        return apps

    def close_app(self, hwnd):
        """指定のウィンドウにSC_CLOSE(右上の×ボタン押下相当)を送る"""
        WM_SYSCOMMAND = 0x0112
        SC_CLOSE = 0xF060
        # 物理的な×ボタンクリックをシミュレートし、正規の終了プロセスを促す
        user32.PostMessageW(hwnd, WM_SYSCOMMAND, SC_CLOSE, 0)

    def register_startup_task(self, exe_path):
        """タスクスケジューラに管理者権限でログイン時実行するタスクを登録する"""
        task_name = "PowerManagerAutoStart"
        # スペースを含むパスに対応するため、ダブルクォートを適切にネストさせる
        # 参考: schtasks /create /tn "Name" /tr "\"C:\Path\To\Exe.exe\"" ...
        inner_path = f'\\"{exe_path}\\"'
        cmd = f'schtasks /create /tn "{task_name}" /tr "{inner_path}" /sc ONLOGON /rl highest /f'
        try:
            res = subprocess.run(cmd, shell=True, capture_output=True, text=True, creationflags=0x08000000)
            if res.returncode != 0:
                print(f"Task registration failed: {res.stderr}")
                return False
            return True
        except Exception as e:
            print(f"Exception during task registration: {e}")
            return False

    def unregister_startup_task(self):
        """登録したタスクを削除する"""
        task_name = "PowerManagerAutoStart"
        cmd = f'schtasks /delete /tn "{task_name}" /f'
        try:
            res = subprocess.run(cmd, shell=True, capture_output=True, text=True, creationflags=0x08000000)
            return res.returncode == 0
        except:
            return False

    def is_startup_task_registered(self):
        """タスクが登録されているか確認する"""
        task_name = "PowerManagerAutoStart"
        cmd = f'schtasks /query /tn "{task_name}"'
        try:
            # shell=Trueで実行し、エラーが出なければ登録済みとみなす
            subprocess.run(cmd, shell=True, check=True, capture_output=True, creationflags=0x08000000)
            return True
        except:
            return False

power_api = PowerAPI()
