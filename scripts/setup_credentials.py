"""setup_credentials.py — 本人輸入群益帳密，存進 Windows 認證管理員（名稱 skcom）

請雙擊「1_輸入帳密.bat」執行。帳密只存在這台電腦的 Windows 認證管理員。

    python setup_credentials.py            # 輸入並儲存
    python setup_credentials.py --delete   # 刪除

存在「控制台 → 認證管理員 → Windows 認證」，只有這個 Windows 使用者讀得到。
"""

import argparse
import getpass
import sys

try:
    import keyring
except ImportError:
    print("還沒裝 keyring，而且自動安裝失敗。請把這個視窗截圖給你的營業員。")
    sys.exit(1)

SERVICE = "skcom"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--delete", action="store_true")
    args = ap.parse_args()

    if args.delete:
        for key in ("id", "password"):
            try:
                keyring.delete_password(SERVICE, key)
            except keyring.errors.PasswordDeleteError:
                pass
        print("已刪除")
        return 0

    print("輸入群益網路下單的登入帳密（跟登入策略王、測試小程式用的是同一組）")
    print("輸入完請先關掉或遮住這個視窗再截圖，不要讓身分證字號出現在截圖裡。")
    print()
    uid = input("身分證字號: ").strip().upper()
    pwd = getpass.getpass("密碼（打字時畫面不會顯示，打完按 Enter）: ")
    pwd2 = getpass.getpass("再輸入一次密碼確認: ")
    if not uid or not pwd:
        print("帳號或密碼是空的，沒有儲存。請再雙擊一次。")
        return 1
    if pwd != pwd2:
        print("兩次密碼不一樣，沒有儲存。請再雙擊一次。")
        return 1
    keyring.set_password(SERVICE, "id", uid)
    keyring.set_password(SERVICE, "password", pwd)
    print("✅ 已存好。接著雙擊「2_啟動看盤工具.bat」。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
