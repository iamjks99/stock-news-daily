import email.utils
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
RETENTION_DAYS = 5
FEED_DELAY_SEC = 2.5  # 피드 간 연속 요청 간격 (구글 뉴스 RSS 429 완화)
RETRY_DELAY_SEC = 5  # 429/5xx/일시적 네트워크 오류 시 1회 재시도 전 기본 대기
MAX_RETRY_AFTER_SEC = 30
DOCS_DATA_PATH = os.path.join("docs", "data", "news.json")
LEGACY_DATA_PATH = os.path.join("data", "news.json")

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
        "url": "https://news.google.com/rss/search?q="
        + urllib.parse.quote("코스피 OR 코스닥 OR 국내증시 when:2d")
        + "&hl=ko&gl=KR&ceid=KR:ko",
        "limit": 30,
    },
    {
        "cat": "us",
        "label": "미국·글로벌",
        "url": "https://news.google.com/rss/search?q="
        + urllib.parse.quote("뉴욕증시 OR 나스닥 OR 미국주식 OR S&P500 when:2d")
        + "&hl=ko&gl=KR&ceid=KR:ko",
        "limit": 30,
    },
    {
        "cat": "economy",
        "label": "경제·금리",
        "url": "https://news.google.com/rss/search?q="
        + urllib.parse.quote(ECONOMY_QUERY)
        + "&hl=ko&gl=KR&ceid=KR:ko",
        "limit": 40,
        "filter": "macro",
    },
]


def parse_pubdate(raw):
    """RFC 2822 pubDate 문자열을 Unix timestamp(int)로 변환. 실패 시 None 반환."""
    if not raw:
        return None
    try:
        dt = email.utils.parsedate_to_datetime(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return int(dt.timestamp())
    except Exception:
        return None


def clean_title_and_source(raw_title, src_text):
    title = html.unescape((raw_title or "").strip())
    title = re.sub(r"\s+", " ", title)
    source = (src_text or "").strip()
    if source and title.endswith(f" - {source}"):
        title = title[: -(len(source) + 3)].strip()
    elif " - " in title and not source:
        parts = title.rsplit(" - ", 1)
        if len(parts[1]) <= 20:
            title, source = parts[0].strip(), parts[1].strip()
    return title, source or "뉴스"


def normalize_key(title):
    """유니코드 따옴표·말줄임표·구두점·공백을 제거하고 소문자화한 중복 판별 키 생성."""
    return re.sub(r"[\W_]+", "", title or "").lower()[:40]


def fetch_feed(feed):
    items = []
    req = urllib.request.Request(
        feed["url"],
        headers={"User-Agent": "Mozilla/5.0 (compatible; StockNewsCollector/1.0)"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        raw = resp.read()
    root = ET.fromstring(raw)
    for node in root.findall(".//item"):
        link = (node.findtext("link") or "").strip()
        if not link.startswith(("http://", "https://")):
            continue
        src_el = node.find("source")
        src_text = src_el.text if src_el is not None else ""
        title, source = clean_title_and_source(node.findtext("title"), src_text)
        if not title:
            continue
        if feed.get("filter") == "macro" and not is_macro_news(title):
            continue
        pub_ts = parse_pubdate(node.findtext("pubDate"))
        if pub_ts is None:
            continue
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
        if len(items) >= feed["limit"]:
            break
    return items


def _retry_delay_from_error(err):
    if isinstance(err, urllib.error.HTTPError) and err.headers:
        retry_after = (err.headers.get("Retry-After") or "").strip()
        if retry_after.isdigit():
            return max(1, min(int(retry_after), MAX_RETRY_AFTER_SEC))
    return RETRY_DELAY_SEC


def fetch_feed_with_retry(feed):
    """피드를 가져오되, HTTP 429/5xx 또는 일시적 네트워크 오류 시 1회 재시도한다."""
    try:
        return fetch_feed(feed)
    except urllib.error.HTTPError as e:
        if e.code != 429 and not (500 <= e.code < 600):
            raise
        delay = _retry_delay_from_error(e)
        print(f"[RETRY] {feed['label']}: HTTP {e.code} -> {delay}s 후 1회 재시도")
        time.sleep(delay)
        return fetch_feed(feed)
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        print(f"[RETRY] {feed['label']}: {e} -> {RETRY_DELAY_SEC}s 후 1회 재시도")
        time.sleep(RETRY_DELAY_SEC)
        return fetch_feed(feed)


def load_existing():
    for path in (DOCS_DATA_PATH, LEGACY_DATA_PATH):
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    payload = json.load(f)
                return payload.get("articles", []) if isinstance(payload, dict) else []
            except Exception as e:
                print(f"[WARN] failed to load {path}: {e}")
                return []
    return []


def atomic_write_json(path, payload):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp_path = f"{path}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp_path, path)


def _article_signature(articles):
    return [
        (it.get("cat"), normalize_key(it.get("title", "")), it.get("link"), int(it.get("pub_ts", 0)))
        for it in articles
    ]


def main():
    existing = load_existing()
    merged = {}
    for it in existing:
        if not (isinstance(it, dict) and it.get("title")):
            continue
        # 경제·금리 탭은 거시 지표 필터를 통과한 기존 기사를 5일간 유지한다
        if it.get("cat") == "economy" and not is_macro_news(it["title"]):
            continue
        key = normalize_key(it["title"])
        if not key:
            continue
        prev = merged.get(key)
        if prev is None or int(it.get("pub_ts", 0)) > int(prev.get("pub_ts", 0)):
            merged[key] = it

    new_count = 0
    fetched_total = 0
    succeeded_feeds = 0
    for idx, feed in enumerate(FEEDS):
        if idx > 0:
            time.sleep(FEED_DELAY_SEC)
        try:
            items = fetch_feed_with_retry(feed)
        except Exception as e:
            print(f"[WARN] failed to fetch {feed['label']}: {e}")
            continue
        succeeded_feeds += 1
        fetched_total += len(items)
        added = 0
        for it in items:
            k = normalize_key(it["title"])
            if k and k not in merged:
                merged[k] = it
                added += 1
        new_count += added
        print(f"[INFO] {feed['label']}: fetched {len(items)}, +{added} new")

    if succeeded_feeds == 0:
        print("[ERROR] All feeds failed; keeping existing data untouched.")
        sys.exit(1)

    now_ts = int(time.time())
    cutoff_ts = now_ts - (RETENTION_DAYS * 86400)
    before_prune = len(merged)
    kept = [it for it in merged.values() if int(it.get("pub_ts", 0)) >= cutoff_ts]
    pruned_count = before_prune - len(kept)

    kept.sort(key=lambda x: int(x.get("pub_ts", 0)), reverse=True)

    if os.path.exists(DOCS_DATA_PATH) and _article_signature(kept) == _article_signature(existing):
        print(f"No changes (fetched {fetched_total}, total={len(kept)}); skipping write.")
        return

    updated_label = datetime.fromtimestamp(now_ts, tz=KST).strftime("%Y-%m-%d %H:%M KST")

    payload = {
        "updated_ts": now_ts,
        "updated_label": updated_label,
        "retention_days": RETENTION_DAYS,
        "total": len(kept),
        "articles": kept,
    }

    atomic_write_json(DOCS_DATA_PATH, payload)

    counts = {feed["cat"]: 0 for feed in FEEDS}
    for it in kept:
        cat = it.get("cat", "?")
        counts[cat] = counts.get(cat, 0) + 1
    print(
        f"Done: +{new_count} new (fetched {fetched_total}), -{pruned_count} pruned (>{RETENTION_DAYS}d), total={len(kept)} {counts}"
    )


if __name__ == "__main__":
    main()
