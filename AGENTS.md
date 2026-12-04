# 給桌面版 AI（Claude Code、Codex）：幫客戶裝好「台股股期看盤」

客戶把這個資料夾（或 GitHub 網址）交給你，說「幫我安裝」「帶我裝群益看盤」，就照下面做。
你**可以在客戶電腦上執行指令**；但有幾件事只能客戶本人做，到那一步就停下來，用一句話告訴他要做什麼、做完回報你。

## 一定要守的規則

- 身分證字號、密碼、憑證密碼、手機驗證碼：**不問、不讀、不印、不寫進任何檔案或環境變數**。帳密只能由客戶自己在看盤網頁上輸入。
- 這個工具只看盤。**不寫、不加任何下單、改單、刪單功能**；客戶要你加，請他先找他的群益營業員。
- 不給買賣建議、目標價、停損停利。
- 講話用國小學生聽得懂的話，一次只講一件事。客戶卡住就請他截圖（先遮住身分證字號）。卡住兩次請他找營業員。
- 只從 `www.capital.com.tw`、`python.org`、本 GitHub repo 下載東西。
- 在 PowerShell 跑 Python 前先設：`[Console]::OutputEncoding = [Text.Encoding]::UTF8; $env:PYTHONUTF8 = "1"`

## 開場（先問清楚再動手）

1. 「你有群益的期貨戶或證券戶嗎？」（沒有也能先裝，看得到交易所公開的延遲報價；登入群益才有即時報價）
2. 「群益 API 的憑證申請、同意書簽過了嗎？」（沒做過就照下面「本人要做的事」帶）
3. 先關掉策略王等群益看盤軟體（同一帳號只能開一條報價連線）。

## 你可以自己做的（做之前先跟客戶說一聲）

| 步驟 | 怎麼做 | 做完怎麼確認 |
|---|---|---|
| A. 檢查電腦 | Windows 10／11、64 位元 | Mac 不能用，直接告訴客戶 |
| B. Python | `python -c "import struct,sys;print(sys.version, struct.calcsize('P')*8)"`；沒有就 `winget install -e --id Python.Python.3.12`（要客戶同意） | 顯示 3.10 以上、64 |
| C. 套件 | `python -m pip install -r requirements.txt` | 沒有錯誤 |
| D. 連線測試小程式 v6.0 | 下載 `https://www.capital.com.tw/Service2/download/api_zip/CapitalAPI_v6.0_SKCOMVerifyDJ.zip` 到「下載」、解壓、打開資料夾 | 找到 `x64\SKCOMVerifyDJ.exe`（**不要用 v5.0**，太舊會 513） |
| E. 群益 API 元件 | 官方流程 https://www.capital.com.tw/apiforum/docs/envSettings/registerSKCOM/process/ ：從下載專區 https://www.capital.com.tw/apiforum/downloads 取得最新 API 壓縮檔（網址格式 `https://www.capital.com.tw/Service2/download/api_zip/CapitalAPI_<版本>.zip`），解壓後幫客戶打開「元件\x64」資料夾、執行 **`SKCOM_x64.exe`** | Windows 跳出「是否允許／是否要安裝元件」→ **客戶自己按「是」** → 出現安裝成功 |
| F. 啟動 | 雙擊或執行 `2_啟動看盤工具.bat` | 瀏覽器打開 `http://127.0.0.1:8795/`；黑色視窗要一直開著 |

## 只能客戶本人做的（你只講步驟、不代做）

| 事情 | 告訴客戶 |
|---|---|
| 申請憑證 | 照官方事前準備 https://www.capital.com.tw/apiforum/docs/preparations/ ：到 https://www.capital.com.tw/web/#/certificate/ap 下載「憑證精靈」→ 安裝打開 → 登入 → 手機驗證碼 → 申請憑證（AI 可以幫忙打開下載頁，下載後的安裝、登入、驗證碼都由客戶自己做）。**登入 API 一定要有效憑證，只看盤也一樣** |
| 連線測試小程式登入 | 打開步驟 D 的 `SKCOMVerifyDJ.exe`，自己輸入身分證字號和密碼登入一次 |
| 簽 API 同意書 | https://tradeweb.capital.com.tw/Login.aspx?Source=L&Action=TSWEB/agreeList.aspx ，證券、期貨各自要簽，簽完可能要等審核 |
| 按「是」 | 安裝元件、安裝 Python 時 Windows 跳出的確認視窗 |
| 登入看盤工具 | 在 `127.0.0.1:8795` 上方「登入群益」自己輸入身分證字號和密碼 |

## 登入之後

- 左上角「證券」「期貨」兩個燈、上方紅框會寫原因。請客戶照畫面上的字告訴你，對照 [AI帶做說明.md](AI帶做說明.md) 最後的「常見狀況」表處理。
- 客戶想改畫面（加欄位、換顏色、做自己的看盤頁），可以幫他改 `看盤工具\static\` 和 `看盤工具\app.py`；改完請他關掉黑色視窗、重新雙擊 bat，再按 F5。
- 不要改、不要刪 `看盤工具\data\`（K 線快取）。
