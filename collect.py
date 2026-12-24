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
RETENTION_DAYS = 180
DATA_PATH = os.path.join("data", "news.json")
DOCS_DATA_PATH = os.path.join("docs", "data", "news.json")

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
        "type": "yna",
        "url": "https://www.yna.co.kr/rss/economy.xml",
        "limit": 30,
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

    print(
        f"Done: +{new_count} new, -{pruned_count} pruned (>{RETENTION_DAYS}d), total={len(kept)}"
    )


if __name__ == "__main__":
    main()
