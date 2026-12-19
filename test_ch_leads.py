"""Offline tests. They use fake API responses, so no key or network is needed.

Run:  python3 -m unittest -v
"""
import contextlib
import datetime as dt
import io
import os
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

import ch_leads


def fake_item(n, **overrides):
    item = {
        "company_name": f"EXAMPLE {n} LTD",
        "company_number": f"{n:08d}",
        "company_status": "active",
        "company_type": "ltd",
        "date_of_creation": f"2026-01-{n:02d}",
        "sic_codes": ["62012"],
        "registered_office_address": {
            "address_line_1": f"{n} Private Street",
            "locality": "Manchester",
            "postal_code": "M4 1AB",
        },
    }
    item.update(overrides)
    return item


class PureFunctionTests(unittest.TestCase):
    def test_postcode_district(self):
        self.assertEqual(ch_leads.postcode_district("M4 1AB"), "M4")
        self.assertEqual(ch_leads.postcode_district("sw1a 1aa"), "SW1A")
        self.assertEqual(ch_leads.postcode_district("M41AB"), "M4")
        self.assertEqual(ch_leads.postcode_district(None), "")

    def test_shape_drops_street_address(self):
        row = ch_leads.shape(fake_item(5))
        self.assertEqual(row["town"], "Manchester")
        self.assertEqual(row["postcode_district"], "M4")
        self.assertNotIn("Private Street", " ".join(row.values()))
        self.assertNotIn("1AB", " ".join(row.values()))
        self.assertTrue(row["companies_house_url"].endswith("00000005"))

    def test_shape_handles_missing_fields(self):
        row = ch_leads.shape({"company_name": "X LTD", "company_number": "1"})
        self.assertEqual(row["town"], "")
        self.assertEqual(row["sic_codes"], "")

    def test_sample_text_has_no_links(self):
        rows = [ch_leads.shape(fake_item(n)) for n in (1, 2, 3)]
        text = ch_leads.sample_text(rows, 2)
        self.assertEqual(len(text.splitlines()), 2)
        self.assertNotIn("http", text)
        self.assertIn("EXAMPLE 1 LTD (company no. 00000001)", text)


class RealWorldRegressionTests(unittest.TestCase):
    """Problems seen in the first live run."""

    def test_street_names_are_not_towns(self):
        for bad in ("Aldow Enterprise Park Blackett Street", "Unit 4", "Trading Estate",
                    "10 Oxford Road", "A" * 40):
            self.assertEqual(ch_leads.clean_town(bad), "", bad)
        for good in ("Manchester", "Newcastle upon Tyne", "St. Helens", "Milton Keynes"):
            self.assertEqual(ch_leads.clean_town(good), good)

    def test_street_in_locality_never_reaches_output(self):
        item = fake_item(1)
        item["registered_office_address"]["locality"] = "Aldow Enterprise Park Blackett Street"
        row = ch_leads.shape(item)
        self.assertEqual(row["town"], "")
        self.assertNotIn("Blackett", ch_leads.sample_text([row], 1))
        self.assertIn("M4", ch_leads.sample_text([row], 1))

    def test_postcode_area_filter(self):
        self.assertTrue(ch_leads.in_postcode_areas("M40", ["M"]))
        self.assertTrue(ch_leads.in_postcode_areas("M1", ["M", "SK"]))
        self.assertFalse(ch_leads.in_postcode_areas("ME4", ["M"]))   # Medway is not Manchester
        self.assertFalse(ch_leads.in_postcode_areas("BL1", ["M"]))
        self.assertTrue(ch_leads.in_postcode_areas("BL1", None))
        self.assertFalse(ch_leads.in_postcode_areas("", ["M"]))

    def test_oldest_first_api_still_yields_newest_leads(self):
        # The live API returned the oldest matches first. 30 companies, oldest first.
        items = [fake_item(n) for n in range(1, 31)]
        api = mock.Mock(return_value={"items": items})
        with tempfile.TemporaryDirectory() as tmp:
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rows = ch_leads.main(
                    ["leads", "--city", "Manchester", "--limit", "5", "--out", f"{tmp}/a.csv"],
                    api=api, key_loader=lambda: "k")
        self.assertEqual([r["incorporated"] for r in rows],
                         ["2026-01-30", "2026-01-29", "2026-01-28", "2026-01-27", "2026-01-26"])
        self.assertIn("Scanned 30 companies (registered 2026-01-01 to 2026-01-30)", err.getvalue())
        self.assertIn("Kept the newest 5", err.getvalue())

    def test_leads_fetches_more_than_limit_before_sorting(self):
        api = mock.Mock(return_value={"items": []})
        with tempfile.TemporaryDirectory() as tmp, \
             contextlib.redirect_stderr(io.StringIO()):
            ch_leads.main(["leads", "--city", "Leeds", "--limit", "5", "--out", f"{tmp}/a.csv"],
                          api=api, key_loader=lambda: "k")
        self.assertEqual(api.call_args[0][1]["size"], 100)  # a full page, not just 5

    def test_postcode_area_applies_to_leads(self):
        bolton = fake_item(2)
        bolton["registered_office_address"]["postal_code"] = "BL1 2AB"
        api = mock.Mock(return_value={"items": [fake_item(1), bolton]})
        with tempfile.TemporaryDirectory() as tmp, \
             contextlib.redirect_stderr(io.StringIO()):
            rows = ch_leads.main(
                ["leads", "--city", "Manchester", "--postcode-area", "M", "--out", f"{tmp}/a.csv"],
                api=api, key_loader=lambda: "k")
        self.assertEqual([r["company_number"] for r in rows], ["00000001"])


class SharedAddressTests(unittest.TestCase):
    def crowded(self, count, **extra):
        items = []
        for n in range(1, count + 1):
            item = fake_item(n)
            item["registered_office_address"].update(
                {"address_line_1": "Unit 9 Formation House", "postal_code": "M40 2XX"})
            item.update(extra)
            items.append(item)
        return items

    def test_drops_addresses_shared_by_more_than_limit(self):
        items = self.crowded(5) + [fake_item(20), fake_item(21)]
        kept, dropped = ch_leads.drop_crowded_addresses(items, 3)
        self.assertEqual(dropped, 5)
        self.assertEqual([i["company_number"] for i in kept], ["00000020", "00000021"])

    def test_keeps_addresses_at_the_limit(self):
        kept, dropped = ch_leads.drop_crowded_addresses(self.crowded(3), 3)
        self.assertEqual((len(kept), dropped), (3, 0))

    def test_zero_turns_it_off(self):
        kept, dropped = ch_leads.drop_crowded_addresses(self.crowded(10), 0)
        self.assertEqual((len(kept), dropped), (10, 0))

    def test_address_key_ignores_case_and_postcode_spacing(self):
        a = {"registered_office_address": {"address_line_1": "1 High St", "postal_code": "m4 1ab"}}
        b = {"registered_office_address": {"address_line_1": " 1 HIGH ST ", "postal_code": "M41AB"}}
        self.assertEqual(ch_leads.address_key(a), ch_leads.address_key(b))
        self.assertIsNone(ch_leads.address_key({}))

    def test_missing_addresses_are_never_treated_as_shared(self):
        items = [{"company_number": str(n), "company_name": "X"} for n in range(10)]
        kept, dropped = ch_leads.drop_crowded_addresses(items, 3)
        self.assertEqual((len(kept), dropped), (10, 0))

    def test_cli_reports_dropped_companies(self):
        items = self.crowded(5) + [fake_item(20)]
        api = mock.Mock(return_value={"items": items})
        with tempfile.TemporaryDirectory() as tmp:
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                rows = ch_leads.main(["leads", "--city", "Manchester", "--out", f"{tmp}/a.csv"],
                                     api=api, key_loader=lambda: "k")
        self.assertEqual(len(rows), 1)
        self.assertIn("Dropped 5 at registered addresses shared by more than 3", err.getvalue())

    def test_cli_option_disables_filter(self):
        api = mock.Mock(return_value={"items": self.crowded(5)})
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
            rows = ch_leads.main(["leads", "--city", "Manchester", "--max-per-address", "0",
                                  "--out", f"{tmp}/a.csv"], api=api, key_loader=lambda: "k")
        self.assertEqual(len(rows), 5)


class SearchTests(unittest.TestCase):
    def test_paginates_until_limit(self):
        calls = []

        def api(key, params):
            calls.append(dict(params))
            start, size = params["start_index"], params["size"]
            return {"items": [fake_item(i + 1) for i in range(start, start + size)]}

        with mock.patch("ch_leads.time.sleep"):
            result = ch_leads.search("k", location="Manchester", limit=250, api=api)
        self.assertEqual(len(result), 250)
        self.assertEqual([c["start_index"] for c in calls], [0, 100, 200])
        self.assertEqual(calls[2]["size"], 50)
        self.assertEqual(calls[0]["company_type"], ["ltd"])
        self.assertEqual(calls[0]["company_status"], ["active"])

    def test_stops_on_short_page(self):
        api = mock.Mock(return_value={"items": [fake_item(1), fake_item(2)]})
        result = ch_leads.search("k", limit=100, api=api)
        self.assertEqual(len(result), 2)
        self.assertEqual(api.call_count, 1)

    def test_empty_results(self):
        self.assertEqual(ch_leads.search("k", api=lambda k, p: {"items": []}), [])

    def test_filters_are_sent(self):
        api = mock.Mock(return_value={"items": []})
        ch_leads.search("k", location="Leeds", sic_codes=["69201", "69202"],
                        incorporated_from=dt.date(2026, 1, 1),
                        incorporated_to=dt.date(2026, 1, 31), api=api)
        params = api.call_args[0][1]
        self.assertEqual(params["location"], "Leeds")
        self.assertEqual(params["sic_codes"], ["69201", "69202"])
        self.assertEqual(params["incorporated_from"], "2026-01-01")
        self.assertEqual(params["incorporated_to"], "2026-01-31")


class ApiGetTests(unittest.TestCase):
    def http_error(self, code):
        return urllib.error.HTTPError("u", code, "msg", {}, io.BytesIO(b"{}"))

    def test_404_means_no_results(self):
        opener = mock.Mock(side_effect=self.http_error(404))
        self.assertEqual(ch_leads.api_get("k", {}, opener=opener)["items"], [])

    def test_401_message_never_contains_key(self):
        opener = mock.Mock(side_effect=self.http_error(401))
        with self.assertRaises(ch_leads.ApiError) as ctx:
            ch_leads.api_get("SECRET-KEY-123", {}, opener=opener)
        self.assertNotIn("SECRET-KEY-123", str(ctx.exception))

    def test_429_retries_then_succeeds(self):
        ok = mock.MagicMock()
        ok.__enter__.return_value = io.BytesIO(b'{"items": [], "hits": "0"}')
        opener = mock.Mock(side_effect=[self.http_error(429), ok])
        sleep = mock.Mock()
        result = ch_leads.api_get("k", {}, opener=opener, sleep=sleep)
        self.assertEqual(result["hits"], "0")
        sleep.assert_called_once_with(60)

    def test_auth_header_is_basic_with_blank_password(self):
        seen = {}

        def opener(request, timeout):
            seen["auth"] = request.get_header("Authorization")
            seen["url"] = request.full_url
            return io.BytesIO(b'{"items": []}')

        ch_leads.api_get("abc", {"company_type": ["ltd"], "size": 5}, opener=opener)
        self.assertEqual(seen["auth"], "Basic YWJjOg==")  # base64("abc:")
        self.assertIn("company_type=ltd", seen["url"])


class KeyLoadingTests(unittest.TestCase):
    def test_reads_env_var(self):
        with mock.patch.dict(os.environ, {"COMPANIES_HOUSE_API_KEY": " abc "}):
            self.assertEqual(ch_leads.load_key(), "abc")

    def test_reads_dotenv_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, ".env").write_text('COMPANIES_HOUSE_API_KEY="from-file"\n')
            with mock.patch.dict(os.environ, {}, clear=True), \
                 mock.patch("ch_leads.Path.cwd", return_value=Path(tmp)), \
                 mock.patch("ch_leads.__file__", str(Path(tmp, "x.py"))):
                self.assertEqual(ch_leads.load_key(), "from-file")

    def test_missing_key_exits_with_help(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {}, clear=True), \
                 mock.patch("ch_leads.Path.cwd", return_value=Path(tmp)), \
                 mock.patch("ch_leads.__file__", str(Path(tmp, "x.py"))):
                with self.assertRaises(SystemExit) as ctx:
                    ch_leads.load_key()
        self.assertIn(".env", str(ctx.exception))


class CliTests(unittest.TestCase):
    def run_cli(self, argv, items):
        api = mock.Mock(return_value={"items": items})
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rows = ch_leads.main(argv, api=api, key_loader=lambda: "k")
        return rows, out.getvalue(), err.getvalue(), api

    def test_leads_writes_csv_sorted_newest_first_and_prints_sample(self):
        items = [fake_item(3), fake_item(9), fake_item(5)]
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp, "sub", "leads.csv")
            rows, out, err, api = self.run_cli(
                ["leads", "--city", "Manchester", "--sample", "2", "--out", str(target)], items)
            self.assertTrue(target.is_file())
            text = target.read_text()
        self.assertEqual([r["company_number"] for r in rows], ["00000009", "00000005", "00000003"])
        self.assertEqual(len(out.strip().splitlines()), 2)
        self.assertIn("Scanned 3 companies", err)
        self.assertIn("Kept the newest 3", err)
        self.assertEqual(api.call_args[0][1]["location"], "Manchester")
        self.assertNotIn("Private Street", text)

    def test_exclude_dormant(self):
        items = [fake_item(1, sic_codes=["99999"]), fake_item(2)]
        with tempfile.TemporaryDirectory() as tmp:
            rows, *_ = self.run_cli(
                ["leads", "--city", "Leeds", "--exclude-dormant", "--out", f"{tmp}/a.csv"], items)
        self.assertEqual(len(rows), 1)

    def test_recipients_uses_kind_and_min_age(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows, out, err, api = self.run_cli(
                ["recipients", "--city", "Leeds", "--kind", "accountants",
                 "--out", f"{tmp}/r.csv"], [fake_item(1)])
        params = api.call_args[0][1]
        self.assertEqual(params["sic_codes"], ["69201", "69202", "69203"])
        self.assertLess(dt.date.fromisoformat(params["incorporated_to"]),
                        dt.date.today() - dt.timedelta(days=700))
        self.assertIn("contact_scan.py", err)

    def test_api_error_becomes_clean_exit(self):
        def boom(key, params):
            raise ch_leads.ApiError("HTTP 500 from Companies House.")
        with self.assertRaises(SystemExit) as ctx:
            with contextlib.redirect_stderr(io.StringIO()):
                ch_leads.main(["leads", "--city", "X"], api=boom, key_loader=lambda: "k")
        self.assertIn("HTTP 500", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
