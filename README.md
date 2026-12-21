# UK new-company leads

Sell a CSV of newly registered UK limited companies (one city, optional industry codes) to small UK firms that want new customers: accountants, bookkeepers, web designers, insurance brokers.

The data comes from the official Companies House API. It is public, and the register is free to search, so you are selling convenience: filtered, cleaned and delivered on a schedule.

## Install on your laptop (Windows, macOS or Linux)

You need two free programs. The scripts use only Python's standard library, so there is nothing else to install.

1. **Python 3.9 or newer**: https://www.python.org/downloads/ . On Windows, tick "Add python.exe to PATH" in the installer. Check it with `python --version` (Windows) or `python3 --version` (macOS/Linux).
2. **Git**: https://git-scm.com/downloads . Check it with `git --version`.

Then, in a terminal (Windows: Git Bash or PowerShell):

```
git clone https://github.com/mahadsultanchaudhary/uk-new-company-leads.git
cd uk-new-company-leads
```

The repo is private, so the first clone opens a browser window to sign in to GitHub. Sign in with your own account. GitHub no longer accepts your account password in the terminal. If no window opens, install the GitHub CLI (https://cli.github.com), run `gh auth login`, then clone again.

Create your key file:

```
cp .env.example .env          # macOS/Linux
copy .env.example .env        # Windows
```

Open `.env` in a text editor and replace `paste-your-key-here` with your REST key. Save it as exactly `.env`. In Windows Notepad, set "Save as type" to "All files", or it becomes `.env.txt` and the script won't find it. `.env` is in `.gitignore`, so git will never upload it.

Check everything works:

```
python3 -m unittest -v        # all 19 tests should pass (use `python` on Windows)
python3 ch_leads.py leads --city Manchester --limit 5 --sample 5
```

If the second command prints 5 companies, the key works. If `python3` isn't found on Windows, use `python` or `py`.

Get later updates with `git pull`.

## Two commands

```
# Companies registered in the last 30 days in a city (CSV + 10 lines for an email)
python3 ch_leads.py leads --city Manchester --postcode-area M --days 30 --limit 100 --sample 10 --exclude-dormant

# Firms to email: Ltd, active, registered at least 2 years ago
python3 ch_leads.py recipients --city Manchester --postcode-area M --kind accountants --limit 100
```

The API returns the oldest matches first, so `leads` fetches up to `--scan` matches (default 1000), sorts them newest first, and keeps the newest `--limit`. If it prints a note that the scan limit was reached, raise `--scan` or shorten `--days`.

`--city` is a text match on the registered address, so "Manchester" can also match something like "Manchester Road, Bolton". `--postcode-area` keeps only the right postcodes. Common areas: Manchester `M`, Birmingham `B`, Leeds `LS`, Liverpool `L`, Sheffield `S`, Bristol `BS`, Glasgow `G`, Edinburgh `EH`, Newcastle `NE`, Nottingham `NG`. Use a comma for more than one, e.g. `M,SK`.

**Coverage:** the tool prints the date range it scanned. If it says the scan limit was reached, use a shorter window, for example `--days 7`, so you see every match.

**Lead quality:** some registered addresses are shared by many brand-new companies, for example formation-agent addresses and batches of online shops. `--max-per-address` (default 3) drops any address used by more than that many new companies in the scan. Set it to `0` to keep everything. This is a quality filter, not an accusation: never call any company in your emails a shell or suspicious.

If a company's "town" field holds a street or estate name, the tool leaves the town blank and the output shows only the postcode district.

`--kind` can be `accountants`, `insurance` or `webdesign`. The SIC codes behind each are approximate, so check a few results by eye.

CSV columns: company name, company number, registered date, SIC codes, town, postcode district, Companies House link. Street addresses are left out on purpose. Many new companies use a director's home as the registered office, and the buyer can open the Companies House link to see the rest.

## Workflow

1. Run `recipients` for one city and one kind of firm.
2. For each firm, search for its website and read its contact page (`python3 contact_scan.py https://their-site.co.uk`). Use only generic addresses such as info@ or hello@.
3. Run `leads` for the same city and paste the `--sample` lines into the email below.
4. Send 5–10 a day, plain text, no links or attachments. Answer replies fast.
5. When someone says yes: run `leads` with their city and codes, send the CSV after payment, and offer a weekly refresh.

## Rules to keep (UK)

- Email limited companies only. This tool already filters to `ltd`, but still look at the firm's own site before you send.
- Use generic business addresses, not named people.
- Say who you are in every email, and honour "no" at once (keep a list).
- Never invent a UK address or claim to be UK-based.
- If you start using named individuals or sending in volume, ask a UK data-protection adviser first. Nobody has confirmed whether a non-UK sender must appoint a UK representative.

## Email template (plain text, no links)

Subject: 10 new [City] limited companies registered this week

```
Hi,

I look at newly registered UK limited companies on Companies House. These 10 were registered in [City] in the last 7 days:

[paste the --sample output here]

If [Firm name] takes on new startups, I can send you every one I find registered in [City] over the last month (about [N] companies, which I can filter to the industries you choose) as a spreadsheet for £50. I can refresh it weekly after that.

Would that be useful?

Mahad Sultan Chaudhary
Freelance developer. I'm on LinkedIn and GitHub under the same name.

I found this address on your website. If you'd rather not hear from me, reply "no" and I won't write again.
```

Before you send, get the real count for [N] with a 30-day run:

```
python3 ch_leads.py leads --city Manchester --postcode-area M --days 30 --scan 3000 --limit 5000 --exclude-dormant
```

Use the "Kept the newest N" number it prints. Volumes are large (about 450 new Manchester companies a week before filtering), so the value is in the filter, not the count: offer to cut the list to the industries the buyer sells to, using `--sic`.

## Price ladder

- First month: £50 for the full month's list, filtered to their industries.
- Weekly refresh: about £35 a month.
- If they say it is too much: £30 for one week's list.
