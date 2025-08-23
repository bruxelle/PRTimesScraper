# app.py
# -*- coding: utf-8 -*-
import re
import time
import json
import csv
import sys
from typing import Optional, List, Dict
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
import pandas as pd
import streamlit as st

# ------------------------
# Settings
# ------------------------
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


# ------------------------
# HTTP
# ------------------------
def fetch(url: str) -> Optional[requests.Response]:
    try:
        resp = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
        if resp.status_code == 200 and "text/html" in resp.headers.get("Content-Type", ""):
            return resp
        st.warning(f"non-200 or non-html: {url} -> {getattr(resp, 'status_code', 'NA')}")
        return None
    except requests.RequestException as e:
        st.warning(f"request error: {url} -> {e}")
        return None


# ------------------------
# Utils
# ------------------------
def pick_text(el):
    return el.get_text(" ", strip=True) if el else None


def normalize(s: Optional[str]) -> Optional[str]:
    if not s:
        return None
    t = s.replace("\u3000", " ").replace("\xa0", " ")
    t = re.sub(r"[\r\n\t]+", " ", t)
    t = re.sub(r"\s{2,}", " ", t).strip()
    return t or None


# ------------------------
# List page parsing
# ------------------------
def parse_list_links(html: str) -> List[str]:
    """新着一覧ページから詳細ページURLを抽出（/main/html/rd/p/）。"""
    soup = BeautifulSoup(html, "lxml")
    links = []
    for a in soup.select("a[href*='/main/html/rd/p/']"):
        href = a.get("href")
        if not href:
            continue
        abs_url = urljoin(BASE, href)
        if "/main/html/rd/p/" in urlparse(abs_url).path:
            links.append(abs_url)
    return list(dict.fromkeys(links))


def next_list_url(current_html: str) -> Optional[str]:
    """一覧下部の「もっと見る」を辿る。"""
    soup = BeautifulSoup(current_html, "lxml")
    for a in soup.select("a"):
        if a.get_text(strip=True) == "もっと見る" and a.get("href"):
            return urljoin(BASE, a["href"])
    return None


# ------------------------
# Company extraction (robust)
# ------------------------
def extract_company(soup: BeautifulSoup) -> Optional[str]:
    """
    配信元の会社名を抽出。
    優先順：
      1) 会社名ブロック <p class="company-name_companyName__...">
      2) JSON-LD publisher / sourceOrganization / author / creator
      3) <meta property="og:site_name">
      4) /company_id/ リンク群のテキスト or ロゴ<img alt>
      5) 会社ページへ1回だけフォローして <h1> 等から取得
      6) パンくず / タイトル近傍 / 本文「（所在地：…」パターン
    """
    NG_EXACT = {"会社概要", "フォロー", "RSS", "トップ", "プレスリリース"}
    NG_SUBSTR = ("PR TIMES", "会社概要", "カテゴリ", "キーワード")

    def is_ng(t: str) -> bool:
        z = normalize(t) or ""
        if z in NG_EXACT:
            return True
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

    # 1) 会社名ブロック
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

    # 4) /company_id/ リンク（テキスト＋img alt）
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

    # 5) 会社ページ1回フォロー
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

    # 6) パンくず / タイトル近傍 / 本文パターン
    for a in reversed(soup.select("nav a, .breadcrumb a, .p-breadcrumb a, .c-breadcrumb a, ol.breadcrumb li a")):
        t = normalize(a.get_text(strip=True))
        if t and looks_like_company(t):
            return t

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

    body_txt = " ".join(p.get_text(" ", strip=True) for p in soup.select("article p, .article p, .content p, p")[:3])
    m = re.search(r"^([^（(]{2,60})[（(]\s*所在地", body_txt)
    if m:
        t = normalize(m.group(1))
        if t and looks_like_company(t):
            return t

    return None


# ------------------------
# Detail parsing
# ------------------------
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


# ------------------------
# Crawl
# ------------------------
def crawl(pages: int, delay: float, max_items: Optional[int]) -> List[Dict[str, Optional[str]]]:
    out: List[Dict[str, Optional[str]]] = []
    list_url = LIST_URL

    for page_idx in range(pages + 1):
        resp = fetch(list_url)
        if not resp:
            break

        links = parse_list_links(resp.text)
        st.write(f"[info] page {page_idx}: {len(links)} detail links")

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
                st.write("[info] no more pages")
                break
            list_url = nxt
            time.sleep(delay)

    return out


# ------------------------
# Keyword filtering (AND/OR)
# ------------------------
def keyword_filter(items: List[Dict], keywords: str, mode: str = "AND") -> List[Dict]:
    """タイトル、カテゴリ、キーワード、本文冒頭、URLのどこかに含まれるかで絞り込み。"""
    if not keywords.strip():
        return items
    terms = [t.strip() for t in re.split(r"[,\s]+", keywords) if t.strip()]
    if not terms:
        return items

    def haystack(it: Dict) -> str:
        s = " ".join([
            it.get("title") or "",
            it.get("company") or "",
            it.get("categories") or "",
            it.get("keywords") or "",
            it.get("lead") or "",
            it.get("url") or "",
        ])
        return s.lower()

    out = []
    for it in items:
        h = haystack(it)
        if mode == "AND":
            ok = all(t.lower() in h for t in terms)
        else:
            ok = any(t.lower() in h for t in terms)
        if ok:
            out.append(it)
    return out


# ------------------------
# Streamlit UI
# ------------------------
st.set_page_config(page_title="PR TIMES Scraper", page_icon="📰", layout="wide")
st.title("PR TIMES スクレイパー（会社名抽出）📰")

with st.sidebar:
    st.header("スクレイプ設定")
    pages = st.number_input("抽出したいページ数（“もっと見る”の回数）", min_value=0, max_value=50, value=0, step=1)
    delay = st.number_input("アクセス間ディレイ秒", min_value=0.0, max_value=10.0, value=1.0, step=0.5)
    max_items = st.number_input("取得件数の上限（テスト用）", min_value=1, max_value=2000, value=40, step=1)
    st.caption("※ 1ページ ≒ 約20件。`max_items` で早めに止められます。")

    st.header("キーワード検索（擬似）")
    kw = st.text_input("キーワード（空白/カンマ区切り）", value="")
    mode = st.radio("検索モード", options=["AND", "OR"], horizontal=True)

    st.header("単体URLテスト")
    one_url = st.text_input("詳細ページURLを1件だけ解析（優先実行）", value="")

    run_btn = st.button("実行")

tab1, tab2 = st.tabs(["結果", "ヘルプ"])

with tab2:
    st.markdown("""
- **キーワード検索について**  
  公式検索と同一のスコアリングは不明なため、**タイトル/カテゴリ/キーワード/本文冒頭/URL** に対する **部分一致** のAND/ORで再現しています。
- **1記事だけテスト**  
  サイドバーの「単体URLテスト」に記事URLを入れて実行すると、その1件だけを解析して結果を表示します。
- **CSV出力**  
  結果タブの下部にダウンロードボタンが出ます。
    """)

if run_btn:
    records: List[Dict[str, Optional[str]]] = []

    if one_url.strip():
        st.info("単体URLテストを実行します。")
        r = fetch(one_url.strip())
        if r:
            item = parse_detail(r.text, one_url.strip())
            records = [item]
        else:
            st.error("取得に失敗しました。URLやネットワークをご確認ください。")
    else:
        progress = st.progress(0, text="一覧をクロール中…")
        # crawl（max_itemsは上限として利用）
        recs = crawl(pages=int(pages), delay=float(delay), max_items=int(max_items))
        progress.progress(100, text="完了")
        # キーワードフィルタ
        records = keyword_filter(recs, kw, mode)

    if not records:
        st.warning("該当なし / 取得できませんでした。設定を見直してください。")
    else:
        df = pd.DataFrame(records, columns=["title", "company", "categories", "keywords", "lead", "url"])
        st.dataframe(df, use_container_width=True, height=500)
        csv_bytes = df.to_csv(index=False, encoding="utf-8-sig").encode("utf-8-sig")
        st.download_button("CSVをダウンロード", data=csv_bytes, file_name="prtimes_result.csv", mime="text/csv")
