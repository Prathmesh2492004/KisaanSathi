"""
web_search.py

Fallback for questions the scheme documents can't answer: search Indian
government websites (*.gov.in, *.nic.in) and return short passages from the
pages, with their links.

- Search: DuckDuckGo through the free `ddgs` library (no API key). It is
  unofficial and can be blocked or return nothing; callers then carry on
  without web results.
- Only government sites are used. Other results are dropped, and redirects
  to other sites aren't followed.
- Only the lines of a page that match the question are kept (with the header
  row of a table), so the model gets about a thousand characters per page,
  not the whole page. That keeps within Groq's free token limits.
- Results are cached, and the number of searches per hour is capped.
"""

import html
import logging
import os
import re
import threading
import time
from collections import OrderedDict, deque
from concurrent.futures import ThreadPoolExecutor, wait
from urllib.parse import urljoin, urlparse

import httpx

log = logging.getLogger("kisaansathi")

SEARCHES_PER_HOUR = int(os.getenv("WEB_SEARCHES_PER_HOUR", "30"))
CACHE_HOURS = 6
PAGES_TO_READ = 5
RESULTS_KEPT = 4
CHARS_PER_PAGE = 1200
TIME_BUDGET = 10  # seconds for reading pages
_USER_AGENT = "Mozilla/5.0 (compatible; KisaanSathi/1.0; farmer help assistant)"
_GOV_HOST_RE = re.compile(r"(^|\.)(gov|nic)\.in$")

_cache = OrderedDict()   # query -> (time, results)
_searches = deque()      # times of recent searches
_lock = threading.Lock()


def is_government_url(url):
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    return parsed.scheme in ("http", "https") and bool(_GOV_HOST_RE.search(parsed.hostname or ""))


def _search_engine(query, max_results):
    """Raw search results as dicts with title, href and body."""
    from ddgs import DDGS  # imported here so the app starts even if it's missing
    return DDGS(timeout=10).text(query, region="in-en", max_results=max_results)


def search_government_sites(query, max_results=8):
    """Government-site results for the query: [{title, url, snippet}]."""
    results = []
    # The site: filter sometimes returns nothing, so also try without it.
    for q in (f"{query} site:gov.in", query):
        try:
            raw = _search_engine(q, 10)
        except Exception as e:  # no results, blocked, network error
            log.info("Web search %r: %s", q, e)
            continue
        for r in raw or []:
            url = r.get("href", "")
            if is_government_url(url) and url not in {x["url"] for x in results}:
                results.append({
                    "title": _clean(r.get("title", ""))[:150] or urlparse(url).hostname,
                    "url": url,
                    "snippet": _clean(r.get("body", ""))[:400],
                })
        if len(results) >= 3:
            break
    return results[:max_results]


# ---- Reading pages -----------------------------------------------------------

def _clean(fragment):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", fragment))).strip()


_NUMBER_CELL_RE = re.compile(r"[\d.,%()/ +\-₹]+")


def html_to_lines(page):
    """Page text as (line, column names) pairs. Table rows become
    "cell | cell | cell" lines and carry the table's column names."""
    page = re.sub(r"(?is)<(script|style|noscript|head|svg)\b.*?</\1\s*>", " ", page)
    lines = []

    def table(match):
        rows = []
        for row in re.findall(r"(?is)<tr\b.*?</tr\s*>", match.group(0)):
            cells = [_clean(c) for c in re.findall(r"(?is)<t[dh]\b[^>]*>(.*?)</t[dh]\s*>", row)]
            cells = [c for c in cells if c]
            if cells:
                rows.append(" | ".join(cells))
        if not rows:
            return "\n"
        key = f"\x00T{len(lines)}\x00"
        lines.append(rows)
        return f"\n{key}\n"

    page = re.sub(r"(?is)<table\b.*?</table\s*>", table, page)
    page = re.sub(r"(?i)<(br|/p|/div|/li|/h[1-6]|/section|/article)\b[^>]*>", "\n", page)
    out, header = [], None
    for raw in page.splitlines():
        tag = re.fullmatch(r"\s*\x00T(\d+)\x00\s*", raw)
        if tag:
            for row in lines[int(tag.group(1))]:
                cells = row.split(" | ")
                # Column names: 3+ cells, none of them just a number. Pages
                # often split one table into several, so the last such row
                # seen is used for the rows that follow.
                if len(cells) >= 3 and all(
                    len(c) < 80 and not _NUMBER_CELL_RE.fullmatch(c) for c in cells
                ):
                    header = row[:300]
                    out.append((row, None))
                else:
                    out.append((row, header))
            continue
        text = _clean(raw)
        if len(text) > 2 and not re.search(r"style=|href=|<", text):
            out.append((text, None))
    return out


_STOP = set("the and for with what how much many does from this that are was when which who "
            "will can per under india indian maharashtra government scheme farmer farmers".split())


def query_terms(query):
    return {t for t in re.findall(r"[a-z0-9][a-z0-9\-]{2,}", query.lower()) if t not in _STOP}


def relevant_passages(lines, query, limit=CHARS_PER_PAGE):
    """The lines that share the most words with the query, in page order;
    a table row comes with its column names."""
    terms = query_terms(query)
    if not terms:
        return ""
    words = [set(re.findall(r"[a-z0-9][a-z0-9\-]{2,}", text.lower())) & terms for text, _ in lines]
    # A word on few lines (a crop name) counts more than one on many ("msp").
    lines_with = {t: sum(1 for w in words if t in w) for t in terms}
    scored = []
    for i, found in enumerate(words):
        score = sum(1 / lines_with[t] for t in found)
        if score:
            scored.append((score, -len(lines[i][0]), i))
    scored.sort(reverse=True)
    chosen, used, seen = [], 0, set()
    for _, _, i in scored:
        text, header = lines[i]
        piece = text[:500]
        if piece in seen:
            continue
        seen.add(piece)
        if header and header not in seen:
            piece = f"(Table columns: {header})\n{piece}"
            seen.add(header)
        if used + len(piece) > limit:
            continue
        chosen.append((i, piece))
        used += len(piece)
    return "\n".join(p for _, p in sorted(chosen))


def fetch_page(url, max_bytes=3_000_000):
    """HTML of a government page, following redirects only to government sites."""
    with httpx.Client(timeout=7, headers={"User-Agent": _USER_AGENT}) as client:
        for _ in range(4):
            if not is_government_url(url):
                return ""
            with client.stream("GET", url) as r:
                if r.is_redirect:
                    url = urljoin(url, r.headers.get("location", ""))
                    continue
                if r.status_code != 200 or "html" not in r.headers.get("content-type", ""):
                    return ""
                body = b""
                for chunk in r.iter_bytes():
                    body += chunk
                    if len(body) > max_bytes:
                        break
                return body.decode(r.encoding or "utf-8", errors="replace")
    return ""


def _read(result, query):
    if urlparse(result["url"]).path.lower().endswith(".pdf"):
        return ""  # PDFs aren't read; their search summary is still used
    try:
        return relevant_passages(html_to_lines(fetch_page(result["url"])), query)
    except Exception as e:
        log.info("Reading %s failed: %s", result["url"], e)
        return ""


# ---- Main entry --------------------------------------------------------------

def web_results(query):
    """Search government sites and read the top pages. Returns a list of
    {title, url, snippet, text}, or [] when search is unavailable, finds
    nothing, or the hourly limit is reached."""
    key = query.strip().lower()
    now = time.time()
    with _lock:
        cached = _cache.get(key)
        if cached and now - cached[0] < CACHE_HOURS * 3600:
            return cached[1]
        while _searches and now - _searches[0] > 3600:
            _searches.popleft()
        if len(_searches) >= SEARCHES_PER_HOUR:
            log.warning("Web search limit reached (%s per hour)", SEARCHES_PER_HOUR)
            return []
        _searches.append(now)

    results = search_government_sites(query)
    if results:
        pool = ThreadPoolExecutor(max_workers=PAGES_TO_READ)
        futures = {pool.submit(_read, r, query): r for r in results[:PAGES_TO_READ]}
        done, _ = wait(futures, timeout=TIME_BUDGET)
        pool.shutdown(wait=False, cancel_futures=True)
        for future in done:
            futures[future]["text"] = future.result()
    results = [{**r, "text": r.get("text", "")} for r in results]
    # Pages with matching text first (in search order), then summaries only.
    results = [r for r in results if r["text"]] + [r for r in results if r["snippet"] and not r["text"]]
    results = results[:RESULTS_KEPT]

    with _lock:
        _cache[key] = (now, results)
        while len(_cache) > 200:
            _cache.popitem(last=False)
    log.info("Web search %r: %s", query[:80], [r["url"] for r in results])
    return results


def format_results(results):
    """Results as a text block for the model."""
    blocks = []
    for n, r in enumerate(results, 1):
        block = f"[Web result {n}: {r['title']} ({urlparse(r['url']).hostname})]\n"
        if r["snippet"]:
            block += f"Search summary: {r['snippet']}\n"
        if r["text"]:
            block += f"From the page:\n{r['text']}\n"
        blocks.append(block)
    return "\n---\n".join(blocks)
