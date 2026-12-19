#!/usr/bin/env python3
"""Companies House helper: new-company leads and recipient research.

Needs a free REST API key from the Companies House Developer Hub. Put it in a
file named .env next to this script (never commit it, never paste it in chat):

    COMPANIES_HOUSE_API_KEY=your-key-here

Examples:
    # 100 limited companies registered in Manchester in the last 30 days,
    # saved to a CSV, plus a plain-text block of 10 to paste into an email
    python3 ch_leads.py leads --city Manchester --days 30 --limit 100 --sample 10

    # Find small accountancy limited companies in Manchester to email
    python3 ch_leads.py recipients --city Manchester --kind accountants --limit 100

Only company-level public data is written out. Full street addresses are left
out on purpose: many new companies use a director's home as the registered
office. The Companies House link lets a buyer look up the rest themselves.
"""
import argparse
import base64
import csv
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path

API_URL = "https://api.company-information.service.gov.uk/advanced-search/companies"
PROFILE_URL = "https://find-and-update.company-information.service.gov.uk/company/"
KEY_NAME = "COMPANIES_HOUSE_API_KEY"

# Approximate SIC 2007 codes for the kinds of firms you may want to email.
# Check them against the Companies House SIC list before relying on them.
KINDS = {
    "accountants": ["69201", "69202", "69203"],  # accounting, bookkeeping, tax
    "insurance": ["66220"],                      # insurance agents and brokers
    "webdesign": ["62012", "73110"],             # software dev, advertising agencies
}
DORMANT_SIC = "99999"

# Some companies type a street or estate name into the "town" field. Words like
# these mean the value is not a town, so it is dropped from the output.
STREETISH = {
    "road", "street", "lane", "avenue", "park", "estate", "centre", "center", "house",
    "unit", "business", "industrial", "enterprise", "building", "floor", "court", "close",
    "place", "square", "works", "mill", "yard", "way", "drive", "terrace", "wharf", "quay",
    "tower", "plaza", "suite", "trading",
}

CSV_FIELDS = [
    "company_name",
    "company_number",
    "incorporated",
    "sic_codes",
    "town",
    "postcode_district",
    "companies_house_url",
]


class ApiError(Exception):
    """Raised for any Companies House API problem. Never contains the API key."""


def load_key():
    key = os.environ.get(KEY_NAME, "").strip()
    if not key:
        for folder in (Path(__file__).resolve().parent, Path.cwd()):
            env_file = folder / ".env"
            if not env_file.is_file():
                continue
            for line in env_file.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line.startswith(KEY_NAME + "="):
                    key = line.split("=", 1)[1].strip().strip('"').strip("'")
                    break
            if key:
                break
    if not key:
        raise SystemExit(
            f"No API key found. Create a file named .env next to this script containing:\n"
            f"{KEY_NAME}=your-key-here"
        )
    return key


def api_get(key, params, opener=urllib.request.urlopen, sleep=time.sleep):
    """Call the advanced search endpoint. The key is sent as HTTP Basic auth."""
    query = urllib.parse.urlencode(params, doseq=True)
    token = base64.b64encode(f"{key}:".encode()).decode()
    request = urllib.request.Request(
        f"{API_URL}?{query}",
        headers={"Authorization": f"Basic {token}", "User-Agent": "ch-leads/1.0"},
    )
    for attempt in range(4):
        try:
            with opener(request, timeout=30) as response:
                return json.load(response)
        except urllib.error.HTTPError as err:
            if err.code == 404:  # "No companies found"
                return {"items": [], "hits": "0"}
            if err.code == 429 and attempt < 3:
                print("Rate limit reached, waiting 60 seconds...", file=sys.stderr)
                sleep(60)
                continue
            if err.code == 401:
                raise ApiError(
                    "401 Unauthorized: the key was rejected. Check the .env file and "
                    "that the key was created as a REST key."
                )
            raise ApiError(f"HTTP {err.code} from Companies House.")
        except urllib.error.URLError as err:
            raise ApiError(f"Network error: {err.reason}")
    raise ApiError("Gave up after repeated rate-limit responses.")


def search(key, *, location=None, sic_codes=None, incorporated_from=None,
           incorporated_to=None, limit=100, api=api_get):
    """Active private limited companies matching the filters, up to `limit`."""
    results, start = [], 0
    while len(results) < limit:
        size = min(100, limit - len(results))
        params = {
            "company_status": ["active"],
            "company_type": ["ltd"],
            "size": size,
            "start_index": start,
        }
        if location:
            params["location"] = location
        if sic_codes:
            params["sic_codes"] = list(sic_codes)
        if incorporated_from:
            params["incorporated_from"] = incorporated_from.isoformat()
        if incorporated_to:
            params["incorporated_to"] = incorporated_to.isoformat()
        data = api(key, params)
        items = data.get("items") or []
        if not items:
            break
        results.extend(items)
        start += len(items)
        if len(items) < size:
            break
        time.sleep(0.3)
    return results[:limit]


def postcode_district(postcode):
    """'M4 1AB' -> 'M4'. Keeps only the outward part of a UK postcode."""
    pc = (postcode or "").strip().upper()
    if not pc:
        return ""
    if " " in pc:
        return pc.split()[0]
    return pc[:-3] if len(pc) > 3 else pc


def clean_town(text):
    """Return the town only if it really looks like one, else an empty string."""
    value = (text or "").strip()
    if not value or len(value) > 30 or any(ch.isdigit() for ch in value):
        return ""
    if set(re.findall(r"[a-z]+", value.lower())) & STREETISH:
        return ""
    return value


def in_postcode_areas(district, areas):
    """True if a district like 'M40' belongs to one of the areas, e.g. ['M', 'SK']."""
    if not areas:
        return True
    return any(re.fullmatch(re.escape(a.upper()) + r"\d.*", district or "") for a in areas)


def shape(item):
    address = item.get("registered_office_address") or {}
    number = item.get("company_number", "")
    return {
        "company_name": item.get("company_name", ""),
        "company_number": number,
        "incorporated": item.get("date_of_creation", ""),
        "sic_codes": ";".join(item.get("sic_codes") or []),
        "town": clean_town(address.get("locality")),
        "postcode_district": postcode_district(address.get("postal_code")),
        "companies_house_url": PROFILE_URL + number if number else "",
    }


def write_csv(rows, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def sample_text(rows, count):
    """Plain-text lines for an email body. No links, no street addresses."""
    lines = []
    for index, row in enumerate(rows[:count], 1):
        place = " ".join(part for part in (row["town"], row["postcode_district"]) if part)
        sic = row["sic_codes"].replace(";", ", ")
        parts = [f"{index}. {row['company_name']} (company no. {row['company_number']})",
                 f"registered {row['incorporated']}"]
        if sic:
            parts.append(f"SIC {sic}")
        if place:
            parts.append(place)
        lines.append(" - ".join(parts))
    return "\n".join(lines)


def parse_sic(value):
    return [code.strip() for code in value.split(",") if code.strip()] if value else None


def parse_areas(value):
    return [a.strip() for a in value.split(",") if a.strip()] if value else None


def address_key(item):
    """Normalised registered-office key, used only to spot shared addresses."""
    address = item.get("registered_office_address") or {}
    line = (address.get("address_line_1") or "").strip().lower()
    postcode = (address.get("postal_code") or "").strip().upper().replace(" ", "")
    return (line, postcode) if (line or postcode) else None


def drop_crowded_addresses(items, max_per_address):
    """Drop companies whose registered office is shared by more than N new companies.

    Batch-registered shells and formation-agent addresses make poor leads.
    Returns (kept_items, dropped_count). max_per_address <= 0 disables the filter.
    """
    if max_per_address <= 0:
        return items, 0
    counts = Counter(k for k in map(address_key, items) if k)
    kept = [i for i in items if counts.get(address_key(i), 0) <= max_per_address]
    return kept, len(items) - len(kept)


def cmd_leads(args, key, api):
    today = dt.date.today()
    # The API does not return newest first, so fetch up to --scan matches,
    # sort here, and only then keep the newest --limit.
    items = search(
        key,
        location=args.city,
        sic_codes=parse_sic(args.sic),
        incorporated_from=today - dt.timedelta(days=args.days),
        incorporated_to=today,
        limit=max(args.scan, args.limit),
        api=api,
    )
    scanned = len(items)
    dates = sorted(i["date_of_creation"] for i in items if i.get("date_of_creation"))
    items, crowded = drop_crowded_addresses(items, args.max_per_address)
    rows = [shape(item) for item in items]
    areas = parse_areas(args.postcode_area)
    rows = [r for r in rows if in_postcode_areas(r["postcode_district"], areas)]
    if args.exclude_dormant:
        rows = [r for r in rows if r["sic_codes"] != DORMANT_SIC]
    rows.sort(key=lambda r: r["incorporated"], reverse=True)
    rows = rows[: args.limit]
    out = args.out or f"out/leads_{args.city.lower().replace(' ', '_')}_{today}.csv"
    write_csv(rows, out)
    span = f" (registered {dates[0]} to {dates[-1]})" if dates else ""
    print(f"Scanned {scanned} companies{span}.", file=sys.stderr)
    if crowded:
        print(f"Dropped {crowded} at registered addresses shared by more than "
              f"{args.max_per_address} new companies (use --max-per-address 0 to keep them).",
              file=sys.stderr)
    print(f"Kept the newest {len(rows)}. Saved to {out}", file=sys.stderr)
    if scanned >= max(args.scan, args.limit):
        print("Note: the scan limit was reached, so the list may be missing companies. "
              "Use a shorter --days (7 is a good start) or raise --scan.", file=sys.stderr)
    if args.sample and rows:
        print(sample_text(rows, args.sample))
    return rows


def cmd_recipients(args, key, api):
    today = dt.date.today()
    items = search(
        key,
        location=args.city,
        sic_codes=KINDS[args.kind],
        incorporated_to=today - dt.timedelta(days=int(args.min_years * 365)),
        limit=args.limit,
        api=api,
    )
    rows = [shape(item) for item in items]
    areas = parse_areas(args.postcode_area)
    rows = [r for r in rows if in_postcode_areas(r["postcode_district"], areas)]
    out = args.out or f"out/recipients_{args.kind}_{args.city.lower().replace(' ', '_')}_{today}.csv"
    write_csv(rows, out)
    print(
        f"Found {len(rows)} {args.kind} companies. Saved to {out}\n"
        "Next: find each firm's website, then use contact_scan.py to read "
        "its public contact page. Use info@/hello@ style addresses only.",
        file=sys.stderr,
    )
    return rows


def build_parser():
    parser = argparse.ArgumentParser(description="Companies House lead helper")
    sub = parser.add_subparsers(dest="command", required=True)

    leads = sub.add_parser("leads", help="newly registered companies in a city")
    leads.add_argument("--city", required=True)
    leads.add_argument("--days", type=int, default=30, help="how far back (default 30)")
    leads.add_argument("--sic", help="comma-separated SIC codes, e.g. 47910,56101")
    leads.add_argument("--limit", type=int, default=100, help="rows to keep (newest first)")
    leads.add_argument("--scan", type=int, default=1000,
                       help="how many matches to fetch before sorting (default 1000)")
    leads.add_argument("--postcode-area", help="keep only these areas, e.g. M or M,SK")
    leads.add_argument("--max-per-address", type=int, default=3,
                       help="drop addresses shared by more than N new companies "
                            "(default 3, 0 turns it off)")
    leads.add_argument("--sample", type=int, default=0, help="print N lines for an email")
    leads.add_argument("--exclude-dormant", action="store_true", help="drop SIC 99999")
    leads.add_argument("--out")

    recipients = sub.add_parser("recipients", help="firms to email, by type and city")
    recipients.add_argument("--city", required=True)
    recipients.add_argument("--kind", choices=sorted(KINDS), required=True)
    recipients.add_argument("--min-years", type=float, default=2.0,
                            help="only firms registered at least this long ago")
    recipients.add_argument("--limit", type=int, default=100)
    recipients.add_argument("--postcode-area", help="keep only these areas, e.g. M or M,SK")
    recipients.add_argument("--out")
    return parser


def main(argv=None, api=api_get, key_loader=load_key):
    args = build_parser().parse_args(argv)
    key = key_loader()
    try:
        if args.command == "leads":
            return cmd_leads(args, key, api)
        return cmd_recipients(args, key, api)
    except ApiError as err:
        raise SystemExit(f"Error: {err}")


if __name__ == "__main__":
    main()
