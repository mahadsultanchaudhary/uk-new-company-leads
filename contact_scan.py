"""Scan a company website's public pages for contact details.

Usage: python3 contact_scan.py https://example.com [https://other.com ...]

Collects only what the site itself publishes (emails, phone numbers, street
addresses) from the home page and common contact/about paths. Use the output
to fill in the prospect sheet, and always record the page you took it from.
"""
import html
import re
import sys
import urllib.request

PATHS = ("", "/contact", "/contact-us", "/contact/", "/contact-us/", "/about", "/about-us", "/contact.html")
JUNK_EMAIL = re.compile(r"sentry|example|wixpress|\.(png|jpg|svg|webp)|@\d+px|company\.com|domain\.com", re.I)
STREET = re.compile(
    r"\d{2,5}\s+[A-Z][A-Za-z0-9.\s]{3,30}"
    r"(?:St|Street|Ave|Avenue|Blvd|Boulevard|Rd|Road|Dr|Drive|Pkwy|Parkway|Way|Ln|Lane|Ct|Court|Hwy|Highway)\b"
    r"[^.]{0,40}(?:FL|TX|Florida|Texas)\b[^.]{0,12}\d{5}"
)


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        return urllib.request.urlopen(req, timeout=12).read().decode("utf8", "ignore")
    except Exception:
        return ""


def scan(base):
    emails, phones, addrs, sources = set(), set(), set(), {}
    title, first_text = "", ""
    for path in PATHS:
        url = base.rstrip("/") + path
        raw = fetch(url)
        if not raw:
            continue
        if not title:
            m = re.search(r"<title[^>]*>(.*?)</title>", raw, re.S | re.I)
            title = html.unescape(m.group(1).strip()) if m else ""
        body = re.sub(r"<(script|style).*?</\1>", "", raw, flags=re.S | re.I)
        text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", body)))
        first_text = first_text or text
        for e in re.findall(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", raw):
            if not JUNK_EMAIL.search(e):
                emails.add(e)
                sources.setdefault(e, url)
        phones.update(re.findall(r"\(?\b\d{3}\)?[-.\s]\d{3}[-.]\d{4}\b", text))
        addrs.update(a.strip() for a in STREET.findall(text))
    return title, sorted(emails), sorted(phones), sorted(addrs), sources, first_text


if __name__ == "__main__":
    for site in sys.argv[1:]:
        title, emails, phones, addrs, sources, text = scan(site)
        print("===", site)
        print("TITLE:", title[:100])
        print("EMAILS:", [(e, sources[e]) for e in emails[:5]])
        print("PHONES:", phones[:3])
        print("ADDR:", addrs[:2])
        print("TEXT:", text[:300])
        print()
