import PyInstaller.__main__
import os
import shutil

# アプリの名前
APP_NAME = "Power_Manager"
MAIN_SCRIPT = "main.py"
ICON_FOLDER = "icon"

def build():
    print(f"--- {APP_NAME} のビルドを開始します ---")

    # PyInstallerのオプション設定
    opts = [
        MAIN_SCRIPT,
        f"--name={APP_NAME}",
        "--onefile",           # 1つのEXEにまとめる
        "--noconsole",         # コンソール画面を表示しない
        "--uac-admin",         # 管理者権限を要求する
        "--clean",             # ビルド前にキャッシュをクリア
        f"--add-data={ICON_FOLDER}{os.pathsep}{ICON_FOLDER}", # アイコンフォルダを同梱
        "--icon=icon/app_icon.ico", # アプリアイコンを設定
    ]

    # ビルド実行
    PyInstaller.__main__.run(opts)

    print(f"\n--- ビルド完了 ---")
    print(f"dist/{APP_NAME}.exe が生成されました。")

if __name__ == "__main__":
    build()
