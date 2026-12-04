# 台股股期看盤（12/4 講座示範版）

> 📌 這是 12/4 AI 講座現場示範用的版本：個股頁不顯示「均振幅上緣／下緣」和「振幅達 5 日平均的位置」，其他功能與正式版相同。正式版：https://github.com/roganjack13-wq/tw-ssf-dashboard

用**你自己的群益 API 帳號**，在自己的電腦上看股票期貨的看盤小工具。雙擊就能用，不需要 AI、不需要寫程式。

> 🤖 **想讓 AI 帶你裝？** 把這個網址貼給 ChatGPT、Claude 或 Gemini，跟它說「請照 AI說明 一步一步帶我安裝」。（AI 助理請讀 [AI帶做說明.md](AI帶做說明.md)）
>
> 💻 **有桌面版 AI（Claude Code、Codex）？** 下載解壓後，在這個資料夾打開它，說「幫我安裝群益看盤」。它會自己裝 Python 套件、下載官方測試小程式與 API 元件；申請憑證、簽同意書、輸入密碼、按「是」要你本人做（見 [AGENTS.md](AGENTS.md)）。

> ⚠️ **這不是群益期貨／群益證券的官方軟體**，是使用群益公開的 SKCOM API 寫的開源工具。
> **只看盤，程式裡沒有任何下單、改單、刪單功能。**

## 功能

- 全部股票期貨標的清單（現股／股期近月切換）：成交價、漲跌、成交量、5 日平均振幅、今日振幅、47 日新高，可排序、可建自選清單
- 個股頁：現股股價／股期近月價與價差、當日最高最低、今日振幅對比 5 日平均振幅、相對大盤；日 K／5 分 K／走勢圖
- 這檔股票的新聞（鉅亨網、Google 新聞，用規則篩出相關的）與行事曆（過去兩年＋已公告的除權息、處置、停券、股東會）
- 網頁上登入群益（身分證字號＋密碼），可選擇記住；登出；證券／期貨連線燈號；有延遲的報價會標「延遲」

## 安裝前要先完成（群益官方「事前準備」）

https://www.capital.com.tw/apiforum/docs/preparations/

1. 申請**憑證**：下載群益「憑證精靈」https://www.capital.com.tw/web/#/certificate/ap ，安裝後登入、收手機驗證碼、申請憑證（登入群益 API 一定要有效憑證，只看盤也一樣）
2. 用**連線測試小程式**登入測試（請用 v6.0：https://www.capital.com.tw/Service2/download/api_zip/CapitalAPI_v6.0_SKCOMVerifyDJ.zip ，v5.0 太舊會出現 513）
3. 簽署 **API 同意書**（證券、期貨各自要簽）：https://tradeweb.capital.com.tw/Login.aspx?Source=L&Action=TSWEB/agreeList.aspx
4. 安裝群益 API 元件（官方流程：https://www.capital.com.tw/apiforum/docs/envSettings/registerSKCOM/process/ ）
   1. 到群益「下載專區」下載 API 元件壓縮檔並解壓縮：https://www.capital.com.tw/apiforum/downloads
   2. 進「元件」資料夾 → **x64**
   3. 執行 **`SKCOM_x64.exe`**，跳出「是否要安裝元件」按「**是**」，出現安裝成功就好

   看盤工具會自動從 Windows 找到裝好的元件；找不到時畫面會提醒（也可以用環境變數 `SKCOM_DLL` 指定 SKCOM.dll 的位置）。

不會的話，請你的群益營業員協助。

## 安裝

1. 安裝 **64 位元 Python 3.10 以上**：https://www.python.org/downloads/windows/ （安裝時勾選「Add python.exe to PATH」）
2. 下載這個專案：右上角綠色「Code」→「Download ZIP」，解壓縮到任一資料夾
3. 雙擊 **「2_啟動看盤工具.bat」**（第一次會自動安裝需要的套件：comtypes、keyring、pywin32）
4. 瀏覽器會打開 `http://127.0.0.1:8795/`，輸入身分證字號和密碼登入

詳細操作、常見錯誤代碼與處理方式見 **[使用說明.md](使用說明.md)**。

## 帳密與安全

- 帳密只在你的電腦上交給群益元件，不會傳到其他地方，也不會寫進任何檔案或記錄檔
- 勾「記住」才會存進 Windows 認證管理員（名稱 `skcom`）；按「登出」會刪掉
- 網頁只開在本機 `127.0.0.1`，其他電腦連不到

## 資料來源與免責聲明

資料來源：群益 API（使用者自己的帳號：報價、K 線）；臺灣期貨交易所、臺灣證券交易所、證券櫃檯買賣中心（股期清單、行事曆、群益未連線時的備用報價）；鉅亨網、Google 新聞（新聞）；Yahoo Finance（加權指數日 K）。

本工具只提供行情資訊與統計數字，**不構成任何投資建議、買賣訊號或目標價**；報價可能延遲或錯誤，交易請自行判斷並承擔風險。各資料來源的內容版權屬原提供者所有。

授權：MIT（見 [LICENSE](LICENSE)）；第三方元件見 [NOTICE.md](NOTICE.md)。
