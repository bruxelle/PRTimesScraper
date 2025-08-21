import argparse
import csv
import time
import sys
from typing import List, Dict, Optional
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

BASE = "https://prtimes.jp"
LIST_URL = "https://prtimes.jp/main/html/newarrival"

HEADERS = {
    # 最低限のヘッダでブロックされにくく
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ja,en;q=0.9",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Connection": "keep-alive",
}

TIMEOUT = 20


def fetch(url: str) -> Optional[requests.Response]:
    try:
        resp = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
        if resp.status_code == 200 and "text/html" in resp.headers.get("Content-Type", ""):
            return resp
        else:
            print(f"[warn] non-200 or non-html: {url} -> {resp.status_code}", file=sys.stderr)
            return None
    except requests.RequestException as e:
        print(f"[warn] request error: {url} -> {e}", file=sys.stderr)
        return None


def parse_list_links(html: str) -> List[str]:
    """
    新着一覧ページ（/main/html/newarrival）から詳細ページURLを抽出。
    a[href*='/main/html/rd/p/'] を広めに拾う。
    """
    soup = BeautifulSoup(html, "lxml")
    links = []
    for a in soup.select("a[href*='/main/html/rd/p/']"):
        href = a.get("href")
        if not href:
            continue
        abs_url = urljoin(BASE, href)
        # ノイズ排除（一覧は同じカードで企業リンク等も多い）
        if "/main/html/rd/p/" in urlparse(abs_url).path:
            links.append(abs_url)
    # 重複排除（同一カード内で同じ詳細へ複数aがあるため）
    links = list(dict.fromkeys(links))
    return links


def next_list_url(current_html: str) -> Optional[str]:
    """
    一覧下部の「もっと見る」リンクを辿る。
    """
    soup = BeautifulSoup(current_html, "lxml")
    more = None
    # ラベルの文言が「もっと見る」のaを探す
    for a in soup.select("a"):
        if a.get_text(strip=True) == "もっと見る":
            more = a
            break
    if more and more.get("href"):
        return urljoin(BASE, more["href"])
    return None


def text_or_none(el) -> Optional[str]:
    if not el:
        return None
    t = el.get_text(" ", strip=True)
    return t or None


def parse_detail(html: str, url: str) -> Dict[str, Optional[str]]:
    """
    詳細ページから主要フィールドを抽出。
    - タイトル: h1 要素
    - 公開日時: ページ上部の日時テキスト（明示的<time>がない場合があるため周辺テキストから抽出）
    - 企業名: タイトル付近や「会社概要」枠の企業リンク付近
    - カテゴリ/キーワード: ページ下部の「ビジネスカテゴリ」「キーワード」
    - 本文冒頭: 記事本文の先頭パラグラフ
    """
    soup = BeautifulSoup(html, "lxml")

    # タイトル
    h1 = soup.find("h1")
    title = text_or_none(h1)

    # 企業名（見出し付近に同名リンクがあるケースが多い）
    company = None
    # タイトル直上付近の企業リンク
    if h1:
        # 近傍の a を少し広めにスキャン
        for a in h1.find_all_previous("a", limit=10):
            text = a.get_text(strip=True)
            if text and len(text) <= 50:  # 企業名の経験的長さ
                company = text
                break
    # 会社概要セクションからの補完
    if not company:
        comp_block = soup.find(id=lambda x: x and "会社概要" in x) or soup.find(string=lambda s: s and "会社概要" in s)
        if comp_block:
            # 近傍のURL/企業リンク
            a = soup.select_one("a[href*='prtimes.jp']") or soup.select_one("a[href]")
            if a:
                company = a.get_text(strip=True) or company

    # 公開日時（ページ上部の日時っぽいテキスト行を拾う）
    pub_dt = None
    # h1の近辺で「年」「月」「日」「時」などが含まれるテキスト行
    if h1:
        for node in h1.next_siblings:
            if getattr(node, "get_text", None):
                text = node.get_text(" ", strip=True)
            else:
                text = str(node).strip()
            if not text:
                continue
            if any(x in text for x in ("年", "月", "日", "時", "分")) and any(ch.isdigit() for ch in text):
                pub_dt = text
                break

    # 本文先頭
    # 記事本文はプレーンな<p>が続くケースが多いので最初の長めテキストを採用
    first_para = None
    for p in soup.select("p"):
        t = p.get_text(" ", strip=True)
        if t and len(t) >= 30:
            first_para = t
            break

    # ビジネスカテゴリ・キーワードはページ下部に並列リンクで出る
    categories = " / ".join(a.get_text(strip=True) for a in soup.select("a[href*='business']")) or None
    keywords = " / ".join(a.get_text(strip=True) for a in soup.select("a[href*='keyword']")) or None

    return {
        "title": title,
        "published": pub_dt,
        "company": company,
        "categories": categories,
        "keywords": keywords,
        "lead": first_para,
        "url": url,
    }


def crawl(pages: int, delay: float) -> List[Dict[str, Optional[str]]]:
    out: List[Dict[str, Optional[str]]] = []

    list_url = LIST_URL
    for page_idx in range(pages + 1):  # 0ページ目が最初の一覧
        resp = fetch(list_url)
        if not resp:
            break

        links = parse_list_links(resp.text)
        print(f"[info] page {page_idx}: {len(links)} detail links", file=sys.stderr)

        for i, link in enumerate(links, 1):
            time.sleep(delay)
            r = fetch(link)
            if not r:
                continue
            item = parse_detail(r.text, link)
            out.append(item)

        # 次ページへ
        if page_idx < pages:
            nxt = next_list_url(resp.text)
            if not nxt:
                print("[info] no more pages", file=sys.stderr)
                break
            list_url = nxt
            time.sleep(delay)

    return out


def save_csv(items: List[Dict[str, Optional[str]]], path: str) -> None:
    fieldnames = ["title", "published", "company", "categories", "keywords", "lead", "url"]
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        for it in items:
            w.writerow({k: (it.get(k) or "") for k in fieldnames})


def main():
    parser = argparse.ArgumentParser(description="PR TIMES scraper")
    parser.add_argument("--pages", type=int, default=0, help="一覧の追加ページ数（0=現在のページのみ）")
    parser.add_argument("--delay", type=float, default=1.0, help="アクセス間ディレイ秒")
    parser.add_argument("--out", type=str, default="prtimes.csv", help="出力CSVパス")
    args = parser.parse_args()

    items = crawl(pages=args.pages, delay=args.delay)
    save_csv(items, args.out)
    print(f"[done] saved {len(items)} records to {args.out}")


if __name__ == "__main__":
    main()
