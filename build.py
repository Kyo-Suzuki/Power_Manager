import PyInstaller.__main__
import os
import shutil
import json

# アプリの名前
APP_NAME = "Power_Manager"
MAIN_SCRIPT = "main.py"
ICON_FOLDER = "icon"

def generate_version_info():
    """version.jsonを読み込んでbuild/version_info.txtを動的に生成する"""
    try:
        # buildフォルダの存在確認
        if not os.path.exists("build"):
            os.makedirs("build")

        with open("version.json", "r", encoding="utf-8") as f:
            v_data = json.load(f)
            ver_str = v_data.get("version", "1.0.0")
            company = v_data.get("company", "")
            copyright = v_data.get("copyright", "")
            description = v_data.get("description", "Power Manager")
            
        # 1.0.2 -> (1, 0, 2, 0) 形式に変換
        v_parts = [int(p) for p in ver_str.split(".")]
        while len(v_parts) < 4:
            v_parts.append(0)
        v_tuple = tuple(v_parts)

        info_content = f"""
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={v_tuple},
    prodvers={v_tuple},
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
    ),
  kids=[
    StringFileInfo(
      [
      StringTable(
        u'041104b0',
        [StringStruct(u'CompanyName', u'{company}'),
        StringStruct(u'FileDescription', u'{description}'),
        StringStruct(u'FileVersion', u'{ver_str}'),
        StringStruct(u'InternalName', u'{APP_NAME}'),
        StringStruct(u'LegalCopyright', u'{copyright}'),
        StringStruct(u'OriginalFilename', u'{APP_NAME}.exe'),
        StringStruct(u'ProductName', u'{description}'),
        StringStruct(u'ProductVersion', u'{ver_str}')])
      ]), 
    VarFileInfo([VarStruct(u'Translation', [1041, 1200])])
  ]
)
"""
        version_file_path = os.path.join("build", "version_info.txt")
        with open(version_file_path, "w", encoding="utf-8") as f:
            f.write(info_content.strip())
        print(f"--- {version_file_path} を更新しました (v{ver_str}) ---")
        return True
    except Exception as e:
        print(f"Error generating version info: {e}")
        return False

def build():
    print(f"--- {APP_NAME} のビルドを開始します ---")

    # バージョン情報の同期
    if not generate_version_info():
        print("警告: バージョン情報の生成に失敗しました。")

    # PyInstallerのオプション設定
    dist_path = os.path.join("dist", APP_NAME)
    opts = [
        MAIN_SCRIPT,
        f"--name={APP_NAME}",
        f"--distpath={dist_path}", # 出力先を dist/Power_Manager に設定
        "--onefile",           # 1つのEXEにまとめる
        "--noconsole",         # コンソール画面を表示しない
        "--uac-admin",         # 管理者権限を要求する
        "--clean",             # ビルド前にキャッシュをクリア
        f"--add-data={ICON_FOLDER}{os.pathsep}{ICON_FOLDER}", # アイコンフォルダを同梱
        "--add-data=version.json;.", # version.json自体も実行バイナリに同梱
        "--icon=icon/app_icon.ico", # アプリアイコンを設定
        f"--version-file={os.path.join('build', 'version_info.txt')}", # buildフォルダ内のファイルを参照
    ]

    # ビルド実行
    PyInstaller.__main__.run(opts)

    print(f"\n--- ビルド完了 ---")
    print(f"{dist_path}/{APP_NAME}.exe が生成されました。")

if __name__ == "__main__":
    build()
