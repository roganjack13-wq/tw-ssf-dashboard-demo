"""start_kanpan.py — 啟動「看盤工具」資料夾裡的 app.py（給 2_啟動看盤工具.bat 用，bat 裡不放中文路徑）"""
import os
import runpy
import sys

here = os.path.dirname(os.path.abspath(__file__))
app = os.path.join(os.path.dirname(here), "看盤工具", "app.py")
sys.argv = [app] + sys.argv[1:]
runpy.run_path(app, run_name="__main__")
