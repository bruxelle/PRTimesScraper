# prtimes_scraper.py
# -*- coding: utf-8 -*-
import argparse
import csv
import json
import re
import sys
import time
from typing import List, Dict, Optional
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

BASE = "https://prtimes.jp"
LIST_URL = "https://prtimes.jp/main/html/newarrival"

HEADERS = {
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

# ---------- HTTP ----------
def fetch(url: str) -> Optional[requests.Response]:
    try:
        resp = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
        if resp.status_code == 200 and "text/html" in resp.headers.get("Content-Type", ""):
            return resp
        print(f"[warn] non-200 or non-html: {url} -> {getattr(resp, 'status_code', 'NA')}", file=sys.stderr)
        return None
    except requests.RequestException as e:
        print(f"[warn] request error: {url} -> {e}", file=sys.stderr)
        return None

# ---------- Utils ----------
def pick_text(el):
    return el.get_text(" ", strip=True) if el else None

def normalize(s: Optional[str]) -> Optional[str]:
    if not s:
        return None
    t = s.replace("\u3000", " ").replace("\xa0", " ")
    t = re.sub(r"[\r\n\t]+", " ", t)
    t = re.sub(r"\s{2,}", " ", t).strip()
    return t or None

# ---------- List page ----------
def parse_list_links(html: str) -> List[str]:
    """
    新着一覧から詳細ページURLを抽出（/main/html/rd/p/）
    """
    soup = BeautifulSoup(html, "lxml")
    links = []
    for a in soup.select("a[href*='/main/html/rd/p/']"):
        href = a.get("href")
        if not href:
            continue
        abs_url = urljoin(BASE, href)
        if "/main/html/rd/p/" in urlparse(abs_url).path:
            links.append(abs_url)
    return list(dict.fromkeys(links))  # 重複排除

def next_list_url(current_html: str) -> Optional[str]:
    """
    一覧下部の「もっと見る」を辿る
    """
    soup = BeautifulSoup(current_html, "lxml")
    for a in soup.select("a"):
        if a.get_text(strip=True) == "もっと見る":
            if a.get("href"):
                return urljoin(BASE, a["href"])
            break
    return None

# ---------- Company extraction (core) ----------
def extract_company(soup: BeautifulSoup) -> Optional[str]:
    """
    company（配信元企業名）抽出。優先順：
    1) 会社名ブロック <p class="company-name_companyName__...">
    2) JSON-LD publisher / sourceOrganization / author / creator
    3) <meta property="og:site_name">
    4) /company_id/ リンクのテキスト or ロゴ<img alt>
    5) 会社ページへ1回だけフォローして <h1> 等から取得
    6) パンくず
    7) タイトル近傍リンク
    8) 本文先頭の「（所在地：…」パターン
    """
    from urllib.parse import urljoin

    NG_EXACT = {"会社概要", "フォロー", "RSS", "トップ", "プレスリリース"}
    NG_SUBSTR = ("PR TIMES", "会社概要", "カテゴリ", "キーワード")

    def is_ng(t: str) -> bool:
        z = normalize(t) or ""
        if z in NG_EXACT:
            return True
        # 「会社 概要」「会社　概要」など空白のバリエーションも除外
        if "会社概要" in re.sub(r"\s+", "", z):
            return True
        if any(x in z for x in NG_SUBSTR):
            return True
        return False

    COMPANY_LIKE = ("株式会社", "有限会社", "合同会社", "Inc", "Co.", "Ltd", "LLC")

    def looks_like_company(t: str) -> bool:
        z = normalize(t) or ""
        if not z or len(z) > 80 or is_ng(z):
            return False
        return any(k in z for k in COMPANY_LIKE) or (2 <= len(z) <= 60)

    # 1) 会社名ブロック（CSS Modules対策で部分一致）
    name_el = soup.select_one(
        "[class*='company-name_companyName'], [class*='companyName'], [class*='company-name']"
    )
    if name_el:
        t = normalize(pick_text(name_el))
        if t and looks_like_company(t):
            return t

    # 2) JSON-LD
    for s in soup.select('script[type="application/ld+json"]'):
        try:
            data = json.loads(s.string or "")
        except Exception:
            continue
        objs = data if isinstance(data, list) else [data]
        for obj in objs:
            if isinstance(obj, dict):
                for key in ("publisher", "sourceOrganization", "author", "creator"):
                    org = obj.get(key)
                    if isinstance(org, dict):
                        t = normalize(org.get("name") or org.get("legalName"))
                        if t and looks_like_company(t) and t.lower() != "pr times":
                            return t
                    elif isinstance(org, list):
                        for o in org:
                            if isinstance(o, dict):
                                t = normalize(o.get("name") or o.get("legalName"))
                                if t and looks_like_company(t) and t.lower() != "pr times":
                                    return t

    # 3) OG site_name
    og = soup.find("meta", {"property": "og:site_name"})
    if og and og.get("content"):
        t = normalize(og["content"])
        if t and looks_like_company(t):
            return t

    # 4) /company_id/ リンク総当り（テキスト＋img alt）
    cand, company_page_urls = [], []
    for a in soup.select("a[href*='/main/html/searchrlp/company_id/']"):
        href = a.get("href") or ""
        company_page_urls.append(urljoin(BASE, href))
        for src in (a.get_text(strip=True), a.get("title"), a.get("aria-label")):
            t = normalize(src)
            if t and looks_like_company(t):
                cand.append(t)
        img = a.find("img")
        if img and img.get("alt"):
            t = normalize(img.get("alt"))
            if t and looks_like_company(t):
                cand.append(t)
    cand = list(dict.fromkeys(cand))
    if cand:
        cand.sort(key=len, reverse=True)
        return cand[0]

    # 5) 会社ページへ1回だけフォロー
    if company_page_urls:
        try:
            r = fetch(company_page_urls[0])
            if r:
                csoup = BeautifulSoup(r.text, "lxml")
                t = (normalize(pick_text(csoup.find("h1"))) or
                     normalize(pick_text(csoup.select_one("h1, .company-name, .profile-title"))) or
                     normalize(csoup.title.get_text(strip=True) if csoup.title else None))
                if t and looks_like_company(t):
                    return t
        except Exception:
            pass

    # 6) パンくず
    for a in reversed(soup.select("nav a, .breadcrumb a, .p-breadcrumb a, .c-breadcrumb a, ol.breadcrumb li a")):
        t = normalize(a.get_text(strip=True))
        if t and looks_like_company(t):
            return t

    # 7) タイトル近傍リンク
    h1 = soup.find("h1")
    if h1:
        vicinity = list(h1.find_all_previous("a", limit=16)) + list(h1.find_all_next("a", limit=16))
        for a in vicinity:
            href = a.get("href") or ""
            t = normalize(a.get_text(strip=True))
            if t and "/main/html/searchrlp/company_id/" in href and looks_like_company(t):
                return t
            if not t and a.find("img") and a.find("img").get("alt"):
                t2 = normalize(a.find("img").get("alt"))
                if t2 and looks_like_company(t2):
                    return t2
            if t and looks_like_company(t):
                return t

    # 8) 本文の「（所在地：…」パターン
    body_txt = " ".join(p.get_text(" ", strip=True) for p in soup.select("article p, .article p, .content p, p")[:3])
    m = re.search(r"^([^（(]{2,60})[（(]\s*所在地", body_txt)
    if m:
        t = normalize(m.group(1))
        if t and looks_like_company(t):
            return t

    return None

# ---------- Detail parsing ----------
def parse_detail(html: str, url: str) -> Dict[str, Optional[str]]:
    soup = BeautifulSoup(html, "lxml")

    title = pick_text(soup.find("h1")) or pick_text(soup.select_one("h1, h1.title, .article_title"))
    company = extract_company(soup)

    # 本文冒頭（長めのpを1つ）
    lead = None
    for p in soup.select("article p, .article p, .content p, p"):
        t = pick_text(p)
        if t and len(t) >= 30:
            lead = t
            break

    # カテゴリ・キーワード
    categories = " / ".join(a.get_text(strip=True) for a in soup.select("a[href*='business'], .business-category a, .category a")) or None
    keywords = " / ".join(a.get_text(strip=True) for a in soup.select("a[href*='keyword'], .keyword a, .tags a")) or None

    return {
        "title": title,
        "company": company,
        "categories": categories,
        "keywords": keywords,
        "lead": lead,
        "url": url,
    }

# ---------- Crawl & Save ----------
def crawl(pages: int, delay: float, max_items: Optional[int]) -> List[Dict[str, Optional[str]]]:
    out: List[Dict[str, Optional[str]]] = []
    list_url = LIST_URL

    for page_idx in range(pages + 1):
        resp = fetch(list_url)
        if not resp:
            break

        links = parse_list_links(resp.text)
        print(f"[info] page {page_idx}: {len(links)} detail links", file=sys.stderr)

        for link in links:
            if max_items is not None and len(out) >= max_items:
                return out
            time.sleep(delay)
            r = fetch(link)
            if not r:
                continue
            item = parse_detail(r.text, link)
            out.append(item)

        if page_idx < pages:
            nxt = next_list_url(resp.text)
            if not nxt:
                print("[info] no more pages", file=sys.stderr)
                break
            list_url = nxt
            time.sleep(delay)

    return out

def save_csv(items: List[Dict[str, Optional[str]]], path: str) -> None:
    fieldnames = ["title", "company", "categories", "keywords", "lead", "url"]
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        for it in items:
            w.writerow({k: (it.get(k) or "") for k in fieldnames})

# ---------- CLI ----------
def main():
    parser = argparse.ArgumentParser(description="PR TIMES scraper (company only)")
    parser.add_argument("--pages", type=int, default=0, help="一覧の追加ページ数（0=現在のページのみ）")
    parser.add_argument("--delay", type=float, default=1.0, help="アクセス間ディレイ秒（>=0）")
    parser.add_argument("--out", type=str, default="prtimes.csv", help="出力CSVパス")
    parser.add_argument("--max-items", type=int, default=None, help="処理する詳細記事数の上限（テスト用）")
    parser.add_argument("--one", type=str, help="詳細ページURLを1件だけ解析して標準出力へ表示（テスト用）")
    args = parser.parse_args()

    if args.pages < 0:
        print("[error] --pages は 0 以上にしてください", file=sys.stderr)
        sys.exit(2)
    if args.delay < 0:
        print("[error] --delay は 0 以上にしてください", file=sys.stderr)
        sys.exit(2)

    try:
        # 単体テストモード（1記事だけ）
        if args.one:
            r = fetch(args.one)
            if not r:
                print("[error] fetch failed", file=sys.stderr)
                sys.exit(1)
            item = parse_detail(r.text, args.one)
            import pprint; pprint.pprint(item, width=120, compact=True)
            return

        # 通常クロール
        items = crawl(pages=args.pages, delay=args.delay, max_items=args.max_items)
        save_csv(items, args.out)
        print(f"[done] saved {len(items)} records to {args.out}")

    except KeyboardInterrupt:
        print("\n[info] canceled by user (Ctrl+C)", file=sys.stderr)
        sys.exit(130)
    except Exception as e:
        print(f"[error] unexpected: {e}", file=sys.stderr)
        sys.exit(1)

if __name__ == "__main__":
    main()
