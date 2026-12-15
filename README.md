# 配息計算機

試算安聯人壽投資型保單月配息基金的配息、配置和入帳日。iPad Safari 打開後可以「加入主畫面」，全螢幕使用，離線也能開。

## 檔案

| 檔案 | 用途 |
| --- | --- |
| `index.html` | App 本體（計算規則和原本的網頁版相同） |
| `data.json` | 自動更新的淨值、配息、含息報酬、標準差和匯率（市場匯率加台銀平常價差的估計值；台銀網站會擋自動抓取） |
| `funds.json` | 要自動更新哪些基金（安聯標的代碼 ↔ MoneyDJ 代碼） |
| `scripts/update_data.py` | 抓 MoneyDJ 和匯率資料的程式 |
| `.github/workflows/update-and-deploy.yml` | 每個工作天台灣時間 09:40、17:40 自動更新資料並發布網頁 |
| `sw.js`、`manifest.webmanifest`、`icons/` | 離線使用和主畫面圖示 |

## 資料怎麼合併

1. 內建資料（寫在 index.html 裡）
2. `data.json` 的自動資料
3. 你在 App 裡手動改的數字、自己新增的基金：只存在這台裝置的瀏覽器（localStorage），不會上傳

同一個數字，自動資料和手動修改**看時間先後，較新的優先**。例如你早上手動改了淨值，下午自動更新抓到新的淨值後，就會換成新的。基金資料下方有「清除我在這台裝置的修改」按鈕，可以回到自動資料。

## 新增要自動更新的基金

在 GitHub 打開 `funds.json`，按鉛筆圖示編輯，照格式加一行：

```json
{"id": "USDEQ1234", "code": "ABC12", "src": "off", "name": "基金名稱"}
```

- `id`：安聯人壽標的代碼（App 裡新增基金時填的「代碼」也要用這個）
- `code`：MoneyDJ 代碼，就是 MoneyDJ 基金網址 `?a=` 後面那段
- `src`：境外基金填 `off`，境內（投信）基金填 `on`

存檔後到 Actions 頁手動執行一次，或等下一次自動更新。

## 手動更新資料

GitHub repo →「Actions」→ 左邊「更新資料並發布網頁」→「Run workflow」。

`data.json` 裡的 `errors` 會列出這次沒抓到的項目；沒抓到的項目會保留上一次的值。
