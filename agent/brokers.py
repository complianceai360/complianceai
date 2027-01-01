"""Keeps the broker records (floorsheets) of the last 20 sessions complete.

The desk takes them from two public copies. When neither holds a day in full, this collects that day from Merolagani's
floorsheet, page by page, and saves it as floorsheet/YYYY-MM-DD.csv in the form of the second public copy.
A day is saved only when its trades agree with the volumes in prices/.   python3 agent/brokers.py [YYYY-MM-DD ...]
"""
import collections, csv, datetime as dt, html, io, json, re, sys, time
import urllib.error, urllib.parse, urllib.request
from fetch import AGENT, NEPAL, ROOT, Problem, allowed

RAW = "https://raw.githubusercontent.com/"
FIRST = RAW + "shubhamnpk/yonepse/HEAD/data/floor_sheet/daily/{}.json"
SECOND = RAW + "socrateai-official/nepse-open-data/HEAD/floorsheet/floorsheet_{}.csv"
PAGE = "https://merolagani.com/Floorsheet.aspx"
AT = "ctl00$ContentPlaceHolder1$"
SESSIONS, MOST, PAUSE, ENOUGH = 20, 2, 2, 0.97  # days looked at, days collected in one run, seconds between pages, part of the trades a day needs
COLUMNS = ["transaction", "symbol", "buyer", "seller", "quantity", "rate", "amount", "date"]


def ask(url, form=None):
    """The page, or None when there is none."""
    data = urllib.parse.urlencode(form).encode() if form else None
    for i in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data, {"User-Agent": AGENT}), timeout=60) as r:
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if e.code in (401, 403, 429):  # the site said no, so do not insist
                raise Problem(f"{url} answered {e.code}")
            err = e
        except OSError as e:
            err = e
        time.sleep(5 * (i + 1))
    raise Problem(f"{url} could not be reached: {err}")


def official(day):
    with (ROOT / "prices" / day[:4] / f"{day}.csv").open() as f:
        rows = list(csv.DictReader(f))
    return {r["symbol"]: float(r["volume"]) for r in rows}, sum(float(r["trades"]) for r in rows)


def public(day, trades, files):
    """Which public copy holds the day in full. A file can stand under the name of a holiday that followed, so four more days are looked at."""
    mark, d0 = day.replace("-", ""), dt.date.fromisoformat(day)
    for k in range(5):
        d = (d0 + dt.timedelta(k)).isoformat()
        if d > dt.datetime.now(NEPAL).date().isoformat():
            break
        if d not in files:
            try:
                files[d] = collections.Counter(str(t[0])[:8] for t in json.loads(ask(FIRST.format(d)) or "{}").get("transactions", []))
            except ValueError:
                files[d] = {}
        if files[d].get(mark, 0) >= ENOUGH * trades:
            return "first public copy" + (f", under {d}" if k else "")
    lines = (ask(SECOND.format(day)) or "").splitlines()[1:]
    if sum(x.startswith(mark) for x in lines) >= ENOUGH * trades:
        return "second public copy"
    return None


def cells(row):
    return [html.unescape(re.sub(r"<[^>]+>", "", c.split("</td>")[0].split(">", 1)[-1])).strip() for c in row.split("<td")[1:]]


def rows_of(page):
    return [c for r in page.split("<tr") if "td-icon" in r for c in [cells(r)[:8]] if len(c) == 8 and re.fullmatch(r"\d{12,20}", c[1])]


def collect(day):
    hidden = lambda t, n: html.unescape((re.search(rf'id="{n}" value="([^"]*)"', t) or [0, ""])[1])
    start = ask(PAGE) or ""
    form = {n: hidden(start, n) for n in ("__VIEWSTATE", "__VIEWSTATEGENERATOR", "__EVENTVALIDATION")}
    form[AT + "txtFloorsheetDateFilter"] = f"{day[5:7]}/{day[8:]}/{day[:4]}"
    form[AT + "PagerControl1$btnPaging"] = ""
    found, pages, n, total = {}, 1, 0, None
    while n < pages:
        n += 1
        time.sleep(PAUSE)
        t = ask(PAGE, {**form, AT + "PagerControl1$hdnCurrentPage": str(n)}) or ""
        m = re.search(r"of ([\d,]+) records\. \[Total pages: (\d+)\]", t)
        if not m:
            raise Problem(f"Merolagani shows no floorsheet for {day}, or has changed its page (page {n})")
        if total not in (None, m[1]):
            raise Problem(f"Merolagani's floorsheet of {day} changed while it was read")
        total, pages = m[1], int(m[2])
        R = rows_of(t)
        if any(not r[1].startswith(day.replace("-", "")) for r in R):
            raise Problem(f"Merolagani answered with trades of another day than {day}")
        if n < pages and len(R) < 450:
            raise Problem(f"page {n} of {day} has only {len(R)} trades")
        for _, id_, s, b, z, q, r, a in R:
            found[id_] = [id_, s, b, z, *(x.replace(",", "") for x in (q, r, a)), day]
        if n % 20 == 0:
            print(f"{day}: page {n} of {pages}", flush=True)
    return list(found.values())


def check(day, rows, volume, trades):
    sums = collections.Counter()
    for r in rows:
        sums[r[1]] += float(r[4])
    off = [s for s, v in volume.items() if abs(sums[s] - v) > max(1, 0.001 * v)]
    if len(rows) < ENOUGH * trades or len(off) > 0.02 * len(volume):
        raise Problem(f"{day}: {len(rows)} of {trades:.0f} trades, and {len(off)} of {len(volume)} volumes differ, such as {off[:5]}")
    return off


def main(only):
    clock = dt.datetime.now(NEPAL)
    today, now = clock.date().isoformat(), clock.isoformat(timespec="seconds")
    days = only or sorted(f.stem for f in (ROOT / "prices").glob("*/*.csv"))[-SESSIONS:]
    out, files, got, faults = {}, {}, 0, []
    for day in days:
        f = ROOT / "floorsheet" / f"{day}.csv"
        volume, trades = official(day)
        if f.exists():
            out[day] = "collected from Merolagani"
            continue
        where = public(day, trades, files)
        if where:
            out[day] = where
            continue
        out[day] = "missing"
        # The public copies come a little after 5 pm, so today's is given until the evening run
        if (day == today and clock.hour < 19) or got == MOST:
            continue
        got += 1
        try:
            if not allowed(PAGE):
                raise Problem("Merolagani's rules no longer allow agents")
            rows = collect(day)
            off = check(day, rows, volume, trades)
        except Problem as e:
            faults.append(str(e))
            continue
        b = io.StringIO()
        w = csv.writer(b, lineterminator="\n")
        w.writerow(COLUMNS)
        w.writerows(sorted(rows))
        f.parent.mkdir(exist_ok=True)
        f.write_text(b.getvalue())
        out[day] = "collected from Merolagani"
        print(f"Saved the floorsheet of {day}: {len(rows)} of {trades:.0f} trades. Volumes differ for {off or 'no share'}.")
    missing = [d for d in out if out[d] == "missing"]
    f = ROOT / "status" / "brokers.json"
    f.parent.mkdir(exist_ok=True)
    if not f.exists() or json.loads(f.read_text()).get("days") != out:
        f.write_text(json.dumps({"checked": now, "missing": missing, "days": out}, indent=1) + "\n")
    print("Broker records missing:", ", ".join(missing) or "none")
    if faults:
        raise Problem(" | ".join(faults))


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except Problem as e:
        print(f"::error::Broker records are not complete. {e}")
        sys.exit(1)
