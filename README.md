# PR TIMES Scraper (Streamlit)

## 日本語版

### 概要
PR TIMES の新着プレスリリースをスクレイピングして  
会社名 / タイトル / カテゴリ / キーワード / 本文冒頭 / URL を抽出できるツールです。  
Streamlit を利用してブラウザ上で操作できます。

---

### セットアップ

```bash
# 仮想環境を作成（任意）
python -m venv .venv
.\.venv\Scripts\activate   # Windows
# source .venv/bin/activate   # macOS/Linux

# 必要なライブラリをインストール
pip install -r requirements.txt
requirements.txt の例:

nginx
コピーする
編集する
streamlit
requests
beautifulsoup4
lxml
pandas
使い方
アプリを起動する

bash
コピーする
編集する
streamlit run app.py
ブラウザで http://localhost:8501 にアクセスする

サイドバーから各設定を入力する

抽出したいページ数: 「もっと見る」をクリックする回数を指定

アクセス間ディレイ秒: 連続リクエスト間の待機秒数

取得件数の上限: 処理件数を制限（テスト時に便利）

キーワード検索: タイトルや本文に含まれる語で絞り込み

単体URLテスト: 個別の記事URLを指定してその1件だけ解析

「実行」ボタンを押すと、結果が表形式で表示され、CSV ダウンロードボタンも利用可能

機能
キーワード検索
タイトル / カテゴリ / キーワード / 本文冒頭 / URL に部分一致する記事を抽出。
公式サイトの検索窓と完全一致ではありません。内部的に部分一致フィルタで再現しています。

抽出ページ数指定
「もっと見る」で読み込む回数を指定できます。

0 = 最初の一覧ページ（約20件）

1 = さらに「もっと見る」で追加（約40件）

…というように増加します。

件数上限
max_items によって処理件数を制限できます（テストに便利）。

単体URL解析
記事URLを入力すると、その1件だけを解析できます。

CSV出力
抽出結果を CSV としてダウンロード可能。

出力項目
項目	説明
title	プレスリリースタイトル
company	配信元企業名
categories	ビジネスカテゴリ
keywords	キーワードタグ
lead	本文冒頭のリード文
url	記事URL

注意事項
本ツールは教育目的・技術検証用に作成したものです。

PR TIMES のサイト構造変更により、動作しなくなる可能性があります。

利用の際は PR TIMES の利用規約に従い、過度なアクセスを避けてください。

アクセス間隔 (delay 秒) を十分に確保してください。

今後の拡張案
公式の検索結果ページを直接クロールする機能（現在は新着一覧ベース + フィルタ方式）

日付指定や期間フィルタ

グラフ化や可視化機能

English Version
Overview
This is a tool to scrape the latest press releases from PR TIMES and extract:
Company name / Title / Categories / Keywords / Lead text / URL.
It runs on Streamlit and provides an interactive browser-based interface.

Setup
bash
コピーする
編集する
# (Optional) create virtual environment
python -m venv .venv
.\.venv\Scripts\activate   # Windows
# source .venv/bin/activate   # macOS/Linux

# Install required libraries
pip install -r requirements.txt
Example requirements.txt:

nginx
コピーする
編集する
streamlit
requests
beautifulsoup4
lxml
pandas
Usage
Run the app

bash
コピーする
編集する
streamlit run app.py
Open http://localhost:8501 in your browser

Configure options from the sidebar:

Pages to crawl: number of times to follow "Load More"

Delay seconds: wait time between requests

Max items: limit number of processed articles (useful for testing)

Keyword search: filter by words appearing in title/body/categories/keywords/URL

Single URL test: analyze only one specific article

Click "Run" and results will appear in a table. A CSV download button will also be available.

Features
Keyword filtering
Extracts articles whose Title / Categories / Keywords / Lead text / URL contain the given keywords.
This is not identical to PR TIMES’ official search, but implemented as a simple substring filter.

Page crawling depth
Controls how many times the "Load More" button is followed.

0 = only the first page (~20 items)

1 = one "Load More" (~40 items)

and so on.

Max items
Limit the number of processed items (useful for testing).

Single URL analysis
Enter a specific article URL to parse only that one.

CSV export
Download the extracted results as a CSV file.

Output Fields
Field	Description
title	Press release title
company	Company name
categories	Business categories
keywords	Keyword tags
lead	Lead paragraph text
url	Article URL

Notes
This tool is for educational and technical demonstration purposes.

It may break if PR TIMES changes its site structure.

Please follow PR TIMES’ Terms of Service and avoid excessive requests.

Adjust delay (seconds) to avoid overloading the site.

Possible Future Enhancements
Crawl official search result pages directly (instead of new arrival + filter).

Date or time-range filtering.

Visualization features (graphs, charts).