import email.utils
import html
import json
import os
import re
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
RETENTION_DAYS = 5
DATA_PATH = os.path.join("data", "news.json")
DOCS_DATA_PATH = os.path.join("docs", "data", "news.json")

# 경제·금리 탭: 환율·금리·물가지수 등 거시 지표 뉴스만 수집
ECONOMY_QUERY = (
    "환율 OR 기준금리 OR 금리 OR 물가지수 OR 소비자물가 OR CPI OR PPI "
    "OR 연준 OR FOMC OR 국채금리 OR 인플레이션 when:2d"
)
MACRO_KEYWORDS = [
    "환율", "금리", "기준금리", "물가", "CPI", "PPI", "PCE", "인플레이션",
    "디플레이션", "연준", "Fed", "FOMC", "한은", "한국은행", "국채", "달러",
    "엔화", "유로", "원·달러", "원/달러", "통화정책", "스태그플레이션", "고물가",
    "금통위", "금리인하", "금리인상", "수익률", "기준물가",
]
_KO_KEYWORDS = [k for k in MACRO_KEYWORDS if not k.isascii()]
_ASCII_PAT = re.compile(
    r"(?<![A-Za-z])("
    + "|".join(re.escape(k) for k in MACRO_KEYWORDS if k.isascii())
    + r")(?![A-Za-z])",
    re.IGNORECASE,
)


def is_macro_news(title):
    """경제·금리 탭에 넣어도 되는 거시 지표(환율·금리·물가) 기사인지 확인."""
    t = title or ""
    if any(k in t for k in _KO_KEYWORDS):
        return True
    return bool(_ASCII_PAT.search(t))


FEEDS = [
    {
        "cat": "kr",
        "label": "국내증시",
        "type": "google",
        "url": "https://news.google.com/rss/search?q="
        + urllib.parse.quote("코스피 OR 코스닥 OR 국내증시 when:2d")
        + "&hl=ko&gl=KR&ceid=KR:ko",
        "limit": 30,
    },
    {
        "cat": "us",
        "label": "미국·글로벌",
        "type": "google",
        "url": "https://news.google.com/rss/search?q="
        + urllib.parse.quote("뉴욕증시 OR 나스닥 OR 미국주식 OR S&P500 when:2d")
        + "&hl=ko&gl=KR&ceid=KR:ko",
        "limit": 30,
    },
    {
        "cat": "economy",
        "label": "경제·금리",
        "type": "google",
        "url": "https://news.google.com/rss/search?q="
        + urllib.parse.quote(ECONOMY_QUERY)
        + "&hl=ko&gl=KR&ceid=KR:ko",
        "limit": 40,
        "filter": "macro",
    },
]


def parse_pubdate(raw):
    if not raw:
        return int(time.time())
    try:
        dt = email.utils.parsedate_to_datetime(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return int(dt.timestamp())
    except Exception:
        return int(time.time())


def clean_title_and_source(raw_title, src_text, feed_type):
    title = html.unescape((raw_title or "").strip())
    title = re.sub(r"\s+", " ", title)
    source = (src_text or "").strip()
    if feed_type == "yna" and not source:
        source = "연합뉴스"
    if source and title.endswith(f" - {source}"):
        title = title[: -(len(source) + 3)].strip()
    elif " - " in title and not source:
        parts = title.rsplit(" - ", 1)
        if len(parts[1]) <= 20:
            title, source = parts[0].strip(), parts[1].strip()
    return title, source or "뉴스"


def normalize_key(title):
    return re.sub(r"[\s\[\]()·.,'\"…]+", "", title)[:40]


def fetch_feed(feed):
    items = []
    req = urllib.request.Request(
        feed["url"],
        headers={"User-Agent": "Mozilla/5.0 (compatible; StockNewsCollector/1.0)"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        raw = resp.read()
    root = ET.fromstring(raw)
    for node in root.findall(".//item")[: feed["limit"]]:
        link = (node.findtext("link") or "").strip()
        if not link.startswith("http"):
            continue
        src_el = node.find("source")
        src_text = src_el.text if src_el is not None else ""
        title, source = clean_title_and_source(
            node.findtext("title"), src_text, feed["type"]
        )
        if not title:
            continue
        if feed.get("filter") == "macro" and not is_macro_news(title):
            continue
        pub_ts = parse_pubdate(node.findtext("pubDate"))
        dt_kst = datetime.fromtimestamp(pub_ts, tz=KST)
        items.append(
            {
                "id": f"{feed['cat']}:{normalize_key(title)}",
                "cat": feed["cat"],
                "cat_label": feed["label"],
                "title": title,
                "source": source,
                "link": link,
                "pub_ts": pub_ts,
                "pub_date": dt_kst.strftime("%Y-%m-%d"),
                "pub_kst": dt_kst.strftime("%Y-%m-%d %H:%M"),
            }
        )
    return items


def load_existing():
    if not os.path.exists(DATA_PATH):
        return []
    try:
        with open(DATA_PATH, "r", encoding="utf-8") as f:
            payload = json.load(f)
        return payload.get("articles", []) if isinstance(payload, dict) else []
    except Exception:
        return []


def main():
    existing = load_existing()
    merged = {}
    for it in existing:
        if isinstance(it, dict) and it.get("title"):
            # 이전 연합뉴스 경제 섹션 등에서 들어온 경제·금리 기사는 새 거시 피드로 다시 채운다
            if it.get("cat") == "economy":
                continue
            merged[normalize_key(it["title"])] = it

    new_count = 0
    for feed in FEEDS:
        try:
            items = fetch_feed(feed)
            for it in items:
                k = normalize_key(it["title"])
                if k not in merged:
                    merged[k] = it
                    new_count += 1
        except Exception as e:
            print(f"[WARN] failed to fetch {feed['label']}: {e}")

    now_ts = int(time.time())
    cutoff_ts = now_ts - (RETENTION_DAYS * 86400)
    before_prune = len(merged)
    kept = [it for it in merged.values() if int(it.get("pub_ts", 0)) >= cutoff_ts]
    pruned_count = before_prune - len(kept)

    kept.sort(key=lambda x: int(x.get("pub_ts", 0)), reverse=True)
    updated_label = datetime.fromtimestamp(now_ts, tz=KST).strftime("%Y-%m-%d %H:%M KST")

    payload = {
        "updated_ts": now_ts,
        "updated_label": updated_label,
        "retention_days": RETENTION_DAYS,
        "total": len(kept),
        "articles": kept,
    }

    for path in (DATA_PATH, DOCS_DATA_PATH):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)

    counts = {}
    for it in kept:
        counts[it.get("cat", "?")] = counts.get(it.get("cat", "?"), 0) + 1
    print(
        f"Done: +{new_count} new, -{pruned_count} pruned (>{RETENTION_DAYS}d), total={len(kept)} {counts}"
    )


if __name__ == "__main__":
    main()
