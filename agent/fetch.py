"""Collects one day's NEPSE closing prices, checks them against a second site, and saves them as CSV.

ShareSansar gives the prices and the indices. Merolagani is the check. A day is only passed on to the desk
(app/YYYY-MM.json) when both sites show the same day and agree on the closing prices.
Uses nothing outside Python itself.   python3 agent/fetch.py [folder of saved pages]
"""
import csv, datetime as dt, gzip, html, json, pathlib, re, sys, time
import urllib.error, urllib.request, urllib.robotparser

ROOT = pathlib.Path(__file__).resolve().parent.parent
AGENT = "nepse-daily-data/1.0 (twice a day)"
PAGES = {
    "sharesansar-prices": "https://www.sharesansar.com/today-share-price",
    "sharesansar-market": "https://www.sharesansar.com/live-trading",
    "merolagani-prices": "https://merolagani.com/LatestMarket.aspx",
    "merolagani-index": "https://merolagani.com/Indices.aspx",
}
INDEX = {
    "Banking SubIndex": "BANKSUBIND", "Development Bank Ind.": "DEVBANKIND", "Finance Index": "FININD", "Float Index": "FLOATIND",
    "Hotels And Tourism": "HOTELIND", "HydroPower Index": "HYDPOWIND", "Investment": "INVIDX", "Life Insurance": "LIFINSIND",
    "Manufacturing And Pr.": "MANPROCIND", "Microfinance Index": "MICRFININD", "Mutual Fund": "MUTUALIND", "NEPSE Index": "NEPSE",
    "Non Life Insurance": "NONLIFIND", "Others Index": "OTHERSIND", "Sensitive Float Inde.": "SENSFLTIND", "Sensitive Index": "SENSIND",
    "Trading Index": "TRDIND",
}
FIELDS = ["symbol", "open", "high", "low", "close", "previous_close", "volume", "turnover", "trades"]
NEPAL = dt.timezone(dt.timedelta(hours=5, minutes=45))


class Problem(Exception):
    pass


def ask(url):
    for i in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": AGENT}), timeout=40) as r:
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 404, 429):  # the site said no, so do not insist
                raise Problem(f"{url} answered {e.code}")
            err = e
        except OSError as e:
            err = e
        time.sleep(5 * (i + 1))
    raise Problem(f"{url} could not be reached: {err}")


def allowed(url):
    """A site's robots rules can change, so they are read on every run."""
    host = "/".join(url.split("/")[:3])
    try:
        text = ask(host + "/robots.txt")
    except Problem as e:
        if "answered 404" in str(e):
            return True
        raise
    if "<html" in text.lower():  # a "page not found" page, not rules
        return True
    r = urllib.robotparser.RobotFileParser()
    r.parse(text.splitlines())
    return r.can_fetch(AGENT, url)


def page(name, saved):
    if saved:
        return gzip.open(pathlib.Path(saved) / (name + ".html.gz")).read().decode("utf-8", "replace")
    url = PAGES[name]
    if not allowed(url):
        raise Problem(f"{url}: the site's rules no longer allow agents")
    time.sleep(2)
    return ask(url)


def text(h):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", h))).strip()


def num(t):
    try:
        return float(t.replace(",", "").replace("%", ""))
    except ValueError:
        return 0.0


def table(h, *need, whole=True):
    """Rows of the first table whose headings include all of need, as dictionaries. Columns are found by name, not by place.
    whole=False accepts rows shorter than the headings: Merolagani leaves two cells out at the end."""
    for t in re.findall(r"<table.*?</table>", h, re.S):
        head = re.search(r"<tr.*?</tr>", t, re.S)
        cols = [text(c) for c in re.findall(r"<th[^>]*>(.*?)</th>", head.group(0) if head else "", re.S)]
        if all(n in cols for n in need):
            rows = []
            for r in re.findall(r"<tr.*?</tr>", t, re.S)[1:]:
                c = [text(x) for x in re.findall(r"<td[^>]*>(.*?)</td>", r, re.S)]
                if len(c) == len(cols) or (not whole and len(c) > max(cols.index(n) for n in need)):
                    rows.append(dict(reversed(list(zip(cols, c)))))
            return rows
    raise Problem("the price table was not found, so the site may have changed its page (looked for " + ", ".join(need) + ")")


def as_of(h, what):
    m = re.search(r"As of\s*:?\s*(\d{4})[-/](\d\d)[-/](\d\d)(?:\s+(\d\d):(\d\d))?", text(h))
    if not m:
        raise Problem(f"{what} shows no date")
    return "-".join(m.group(1, 2, 3)), (m.group(4) or "") + ":" + (m.group(5) or "")


def main_prices(h):
    day, _ = as_of(h, "ShareSansar's price page")
    out = {}
    for r in table(h, "Symbol", "Open", "High", "Low", "Close", "Vol", "Prev. Close", "Turnover", "Trans."):
        if num(r["Close"]) > 0 and re.fullmatch(r"[A-Z0-9/]+", r["Symbol"]):
            out[r["Symbol"]] = [num(r[k]) for k in ("Open", "High", "Low", "Close", "Prev. Close", "Vol", "Turnover", "Trans.")]
    return day, out


def main_indices(h):
    day, clock = as_of(h, "ShareSansar's market page")
    out = {}
    for name, turnover, value, change in re.findall(
        r"<h4>(.*?)</h4>\s*<p class=\"mu-price\">(.*?)</p>\s*<p><span[^>]*mu-value[^>]*>(.*?)</span>\s*<span[^>]*mu-percent[^>]*>(.*?)</span>", h, re.S
    ):
        if text(name) in INDEX and num(text(value)) > 0:
            out[INDEX[text(name)]] = [num(text(value)), num(text(change)), num(text(turnover))]
    if "NEPSE" not in out:
        raise Problem("the NEPSE index was not found on ShareSansar's market page")
    return day, clock, out


def check_prices(h):
    day, _ = as_of(h, "Merolagani's price page")
    # Its Open, High and Low headings sit over the wrong columns, so only these three are used
    return day, {r["Symbol"]: (num(r["LTP"]), num(r["Qty."])) for r in table(h, "Symbol", "LTP", "Qty.", whole=False) if num(r["LTP"]) > 0}


def check_index(h):
    for r in table(h, "Date (AD)", "Index Value"):
        return r["Date (AD)"].replace("/", "-"), num(r["Index Value"])
    raise Problem("Merolagani's index table is empty")


def tidy(x):
    return int(x) if x == int(x) else round(x, 2)


def compare(day, px, ix, second, second_index):
    """What the second site says about the same day. Raises when the two cannot both be right."""
    day2, px2 = second
    if day2 != day:
        raise Problem(f"ShareSansar shows {day} but Merolagani shows {day2}")
    both = [s for s in px if s in px2]
    if len(px) < 150 or len(both) < 0.9 * len(px):
        raise Problem(f"only {len(px)} shares on ShareSansar, {len(both)} of them on Merolagani")
    # The last trade can be below ten shares, which moves one site's figure by a hair. Half a percent is a real difference
    off = [[s, px[s][3], px2[s][0]] for s in both if abs(px2[s][0] / px[s][3] - 1) > 0.005]
    volume = [s for s in both if abs(px2[s][1] - px[s][5]) > 0.01 * px[s][5]]
    broken = [s for s, (o, h, l, c, *_) in px.items() if not (l - 0.01 <= c <= h + 0.01 and l - 0.01 <= o <= h + 0.01)]
    if len(off) > 0.02 * len(both):
        raise Problem(f"{len(off)} of {len(both)} closing prices differ between the two sites, such as {off[:3]}")
    if second_index[0] == day and abs(second_index[1] / ix["NEPSE"][0] - 1) > 0.001:
        raise Problem(f"NEPSE is {ix['NEPSE'][0]} on ShareSansar but {second_index[1]} on Merolagani")
    return {
        "shares": len(px), "compared": len(both), "close_differs": off, "volume_differs": volume,
        "close_outside_range": broken, "nepse": ix["NEPSE"][0],
        "nepse_checked": second_index[0] == day,
    }


def save(day, px, ix, now):
    f = ROOT / "prices" / day[:4] / f"{day}.csv"
    f.parent.mkdir(parents=True, exist_ok=True)
    with f.open("w", newline="") as o:
        w = csv.writer(o, lineterminator="\n")
        w.writerow(FIELDS)
        for s in sorted(px):
            w.writerow([s, *map(tidy, px[s])])
    f = ROOT / "indices" / f"{day[:4]}.csv"
    f.parent.mkdir(parents=True, exist_ok=True)
    old = [r for r in csv.reader(f.open())][1:] if f.exists() else []
    rows = [r for r in old if r[0] != day] + [[day, k, *map(tidy, ix[k])] for k in sorted(ix)]
    with f.open("w", newline="") as o:
        w = csv.writer(o, lineterminator="\n")
        w.writerow(["date", "index", "close", "change_percent", "turnover"])
        w.writerows(sorted(rows, key=lambda r: (r[0], r[1])))


def for_desk(month, now):
    """The same days in one file a month, in the form the desk reads. Built from the CSV files, so they are the only record."""
    files = sorted((ROOT / "prices" / month[:4]).glob(month + "-*.csv"))
    out = {"month": month, "updatedAt": now, "dates": [f.stem for f in files], "prices": {}, "indices": {}}
    for i, f in enumerate(files):
        for r in csv.DictReader(f.open()):
            out["prices"].setdefault(r["symbol"], []).append([i] + [tidy(float(r[k])) for k in FIELDS[1:]])
    for r in csv.DictReader((ROOT / "indices" / f"{month[:4]}.csv").open()):
        if r["date"] in out["dates"]:
            out["indices"].setdefault(r["index"], []).append([out["dates"].index(r["date"]), float(r["close"]), float(r["turnover"])])
    f = ROOT / "app" / f"{month}.json"
    f.parent.mkdir(exist_ok=True)
    f.write_text(json.dumps(out, separators=(",", ":")))


def main(saved=None):
    clock = dt.datetime.now(NEPAL)
    now = clock.isoformat(timespec="seconds")
    day, px = main_prices(page("sharesansar-prices", saved))
    day_i, time_i, ix = main_indices(page("sharesansar-market", saved))
    if day_i == clock.date().isoformat() and time_i < "15:00":
        print(f"The market is still open ({time_i}), so there is no closing price yet.")
        return
    if day_i != day:
        raise Problem(f"ShareSansar's prices are for {day} but its indices are for {day_i}")
    report = compare(day, px, ix, check_prices(page("merolagani-prices", saved)), check_index(page("merolagani-index", saved)))
    f = ROOT / "prices" / day[:4] / f"{day}.csv"
    was = f.read_text() if f.exists() else None
    save(day, px, ix, now)
    if was == f.read_text():
        print(f"Nothing new: {day} is already saved.")
        return
    for_desk(day[:7], now)
    (ROOT / "status").mkdir(exist_ok=True)
    (ROOT / "status" / "latest.json").write_text(json.dumps({"day": day, "saved": now, **report}, indent=1) + "\n")
    print(f"Saved {day}: {report['shares']} shares, NEPSE {report['nepse']}. Merolagani agrees on "
          f"{report['compared'] - len(report['close_differs'])} of {report['compared']} closing prices.")


if __name__ == "__main__":
    try:
        main(*sys.argv[1:2])
    except Problem as e:
        print(f"::error::Nothing was saved. {e}")
        sys.exit(1)
