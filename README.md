# 初始資料集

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
