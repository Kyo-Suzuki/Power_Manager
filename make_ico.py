from PIL import Image
import os

def convert():
    # 元画像（先ほど生成したもの）のフルパス
    src_path = r"[LOCAL_PATH]\02_DATA\41_Script_Projects\02_python\Power_Manager\icon\icon_260414_11.png"
    
    # 保存先
    icon_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icon")
    if not os.path.exists(icon_dir):
        os.makedirs(icon_dir)
        
    png_path = os.path.join(icon_dir, "app_icon.png")
    ico_path = os.path.join(icon_dir, "app_icon.ico")

    if not os.path.exists(src_path):
        print(f"Error: Source image not found at {src_path}")
        return

    # PNGとして保存
    img = Image.open(src_path)
    img.save(png_path)
    print(f"Saved: {png_path}")

    # ICOとして保存 (マルチサイズ対応)
    icon_sizes = [(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    img.save(ico_path, sizes=icon_sizes)
    print(f"Converted to ICO: {ico_path}")

if __name__ == "__main__":
    convert()
