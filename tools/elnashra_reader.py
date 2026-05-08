#!/usr/bin/env python3
"""Text-console reader for Elnashra headlines and articles."""

from __future__ import annotations

import argparse
import locale
import re
import sys
import textwrap
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Iterable

ELNASHRA_HOME = "https://www.elnashra.com/"
JINA_PREFIX = "https://r.jina.ai/http://"


@dataclass
class Headline:
    title: str
    url: str


@dataclass
class Article:
    title: str
    url: str
    date_line: str
    paragraphs: list[str]

RLM = "\u200f"


def _proxy_url(url: str) -> str:
    return JINA_PREFIX + url.removeprefix("https://").removeprefix("http://")


def fetch_text(url: str, timeout: int = 40, retries: int = 3) -> str:
    last_error: Exception | None = None
    for attempt in range(1, retries + 1):
        req = urllib.request.Request(
            _proxy_url(url),
            headers={
                "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) ElnashraTextReader/1.0",
                "Accept": "text/plain, text/markdown, */*",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
            return raw.decode("utf-8", errors="replace")
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_error = exc
            if attempt < retries:
                time.sleep(1.2 * attempt)
    raise RuntimeError(f"fetch failed for {url}: {last_error}") from last_error


def extract_headlines(markdown_text: str, limit: int) -> list[Headline]:
    pattern = re.compile(
        r"\[([^\]]+?)\]\((https?://www\.elnashra\.com/news/show/\d+[^)\s]*)[^)]*\)"
    )
    seen: set[str] = set()
    results: list[Headline] = []
    for match in pattern.finditer(markdown_text):
        title = _normalize_space(match.group(1))
        url = match.group(2)
        if not title or title.startswith("Image "):
            continue
        if url in seen:
            continue
        seen.add(url)
        results.append(Headline(title=title, url=url))
        if len(results) >= limit:
            break
    return results


def extract_article(markdown_text: str, article_url: str) -> Article:
    lines = [_normalize_space(line) for line in markdown_text.splitlines()]

    title = ""
    for line in lines:
        if line.startswith("Title: "):
            title = line.replace("Title: ", "", 1).strip()
            break

    if not title:
        for line in lines:
            if line and "http" not in line and "[" not in line and "]" not in line:
                title = line
                break
    if not title:
        title = article_url

    anchor = 0
    title_positions = [i for i, line in enumerate(lines) if line == title]
    if title_positions:
        anchor = title_positions[-1]

    date_line = ""
    date_pattern = re.compile(r"\*\*(.*?)\*\*")
    for idx in range(anchor, min(anchor + 35, len(lines))):
        line = lines[idx]
        match = date_pattern.search(line)
        if match:
            date_line = _normalize_space(match.group(1))
            break

    paragraphs: list[str] = []
    started = False
    for line in lines[anchor + 1 :]:
        if not line:
            continue
        if _is_stop_marker(line) and started:
            break
        cleaned = _strip_markdown(line)
        if _looks_like_body_paragraph(cleaned):
            paragraphs.append(cleaned)
            started = True

    return Article(title=title, url=article_url, date_line=date_line, paragraphs=paragraphs)


def _normalize_space(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def _strip_markdown(s: str) -> str:
    text = s
    text = re.sub(r"!\[[^\]]*\]\([^)]+\)", "", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = text.replace("*", "")
    text = text.replace("#", "")
    return _normalize_space(text)


def _is_stop_marker(line: str) -> bool:
    if line.startswith("#### "):
        return True
    if line.startswith("*   ["):
        return True
    if any(key in line for key in ("أخبار مرتبطة", "المزيد", "عرض أقل")):
        return True
    if "category/show" in line or "news/tag/" in line:
        return True
    return False


def _looks_like_body_paragraph(line: str) -> bool:
    if len(line) < 35:
        return False
    if "http://" in line or "https://" in line:
        return False
    if any(token in line for token in ("Notification", "Image ", "settings panel")):
        return False
    if "[" in line or "]" in line:
        return False
    arabic_chars = sum(1 for ch in line if "\u0600" <= ch <= "\u06FF")
    if arabic_chars >= 8:
        return True
    return sum(ch.isalpha() for ch in line) >= 25


def print_wrapped(lines: Iterable[str], width: int, rtl_mark: bool = False) -> None:
    for line in lines:
        if not line:
            print()
            continue
        for part in textwrap.wrap(line, width=width, break_long_words=False):
            if rtl_mark:
                part = RLM + part
            print(part)


def show_headlines(headlines: list[Headline], width: int, rtl_mark: bool) -> None:
    print("\nElnashra Headlines")
    print("=" * min(width, 80))
    for idx, item in enumerate(headlines, start=1):
        title = textwrap.shorten(item.title, width=max(30, width - 8), placeholder="...")
        if rtl_mark:
            title = RLM + title
        print(f"{idx:>2}. {title}")
    print("-" * min(width, 80))
    print("Type a number to open article, 'r' to refresh, 'q' to quit.")


def show_article(article: Article, width: int, rtl_mark: bool) -> None:
    print("\n" + "=" * min(width, 80))
    print_wrapped([article.title], width, rtl_mark=rtl_mark)
    if article.date_line:
        print_wrapped([article.date_line], width, rtl_mark=rtl_mark)
    print_wrapped([article.url], width)
    print("-" * min(width, 80))
    if article.paragraphs:
        print_wrapped(article.paragraphs, width, rtl_mark=rtl_mark)
    else:
        print("No article body was extracted from this page.")
    print("=" * min(width, 80))
    input("Press Enter to return to headlines...")


def configure_stdout_for_utf8() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def utf8_ready() -> bool:
    enc = (sys.stdout.encoding or "").lower()
    preferred = (locale.getpreferredencoding(False) or "").lower()
    return "utf" in enc and "utf" in preferred


def terminal_width(default_width: int) -> int:
    try:
        import shutil

        width = shutil.get_terminal_size((default_width, 24)).columns
        return max(50, width - 2)
    except Exception:
        return default_width


def run(limit: int, timeout: int, width: int, rtl_mark: bool) -> int:
    width = terminal_width(width)
    if not utf8_ready():
        print(
            "Warning: UTF-8 locale/encoding not detected. Arabic may render incorrectly.",
            file=sys.stderr,
        )
        print(
            "Hint: export LANG=en_US.UTF-8; export LC_ALL=en_US.UTF-8",
            file=sys.stderr,
        )
    while True:
        try:
            home_text = fetch_text(ELNASHRA_HOME, timeout=timeout)
            headlines = extract_headlines(home_text, limit=limit)
        except Exception as exc:
            print(f"Failed to fetch headlines: {exc}", file=sys.stderr)
            return 1

        if not headlines:
            print("No headlines found. Try again later.", file=sys.stderr)
            return 1

        show_headlines(headlines, width, rtl_mark=rtl_mark)
        cmd = input("> ").strip().lower()
        if cmd == "q":
            return 0
        if cmd == "r":
            continue
        if not cmd.isdigit():
            print("Invalid input.")
            continue

        idx = int(cmd)
        if idx < 1 or idx > len(headlines):
            print("Number out of range.")
            continue

        picked = headlines[idx - 1]
        try:
            article_text = fetch_text(picked.url, timeout=timeout)
            article = extract_article(article_text, picked.url)
            show_article(article, width, rtl_mark=rtl_mark)
        except Exception as exc:
            print(f"Failed to fetch article: {exc}", file=sys.stderr)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Text console reader for Elnashra headlines/articles."
    )
    parser.add_argument("--limit", type=int, default=20, help="headline count (default: 20)")
    parser.add_argument(
        "--timeout",
        type=int,
        default=40,
        help="network timeout seconds (default: 40)",
    )
    parser.add_argument(
        "--width",
        type=int,
        default=100,
        help="fallback wrapping width if terminal size is unavailable",
    )
    parser.add_argument(
        "--rtl-mark",
        action="store_true",
        help="prepend RTL mark on Arabic lines for better bidi handling in some consoles",
    )
    return parser.parse_args()


def main() -> int:
    configure_stdout_for_utf8()
    args = parse_args()
    return run(
        limit=max(1, args.limit),
        timeout=max(10, args.timeout),
        width=max(50, args.width),
        rtl_mark=args.rtl_mark,
    )


if __name__ == "__main__":
    raise SystemExit(main())
