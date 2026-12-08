# 建構資料

| 檔案 | 內容 |
|---|---|
| `fetch.py` | 下載真實資料到 `raw/` |
| `build.py` | 讀 `raw/`，加上合成資料，輸出 `data/*.csv` |
| `raw/` | 下載好的原始資料（`games.json` 約 1 GB，未放進 repo） |
| `data/` | 18 張表的 CSV，空白代表 NULL |

```bash
pip install -r requirements.txt
python3 build.py
```

# 前端
| 檔案 | 內容 |
|---|---|
| `web/schema.sql` | 建表 |
| `web/load_db.py` | 建立 `gamedb` 資料庫，執行 `schema.sql`，匯入 `data/*.csv` |
| `web/app.py` | 網站 |
| `web/templates/`、`web/static/` | 頁面、樣式與遊戲封面圖 |
# mac
```bash
brew install postgresql@17
brew services start postgresql@17
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python web/load_db.py
.venv/bin/python web/app.py      
# opne http://127.0.0.1:5050
```
# windows
1. 到 https://www.postgresql.org/download/windows/ 下載 PostgreSQL 安裝程式並安裝。安裝時設定的 `postgres` 密碼要記下來。
2. 在專案根目錄開 PowerShell 執行：

```powershell
py -m venv .venv
.venv\Scripts\pip install -r requirements.txt
$env:PGUSER = "postgres"
$env:PGPASSWORD = "你安裝時設的密碼"
.venv\Scripts\python web\load_db.py
.venv\Scripts\python web\app.py
# 打開 http://127.0.0.1:5050
```

