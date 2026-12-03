"""Build report.html from data/scores.csv and the latest raw answers."""
import csv
import html
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

import yaml

ROOT = Path(__file__).parent
DATA = ROOT / "data"
E = html.escape


def pct(n, d):
    return 100 * n / d if d else 0.0


def load():
    rows = [r for r in csv.DictReader((DATA / "scores.csv").open(encoding="utf-8")) if r["ok"] == "1"]
    dates = sorted({r["run_date"] for r in rows})
    return rows, dates


def mention_rate(rows):
    return pct(sum(int(r["ahooga_mentioned"]) for r in rows), len(rows))


def kpis(rows, brand):
    ranks = [int(r["ahooga_rank"]) for r in rows if r["ahooga_rank"]]
    sov = Counter(b for r in rows for b in filter(None, r["brands_in_order"].split("|")))
    order = [b for b, _ in sov.most_common()]
    return {
        "Mention rate": (mention_rate(rows), "%"),
        "Avg position when named": (sum(ranks) / len(ranks) if ranks else 0, ""),
        "ahooga.bike cited": (pct(sum(int(r["ahooga_cited"]) for r in rows), len(rows)), "%"),
        "Share-of-voice rank": (order.index(brand) + 1 if brand in order else 0, ""),
    }


def tile(label, cur, prev):
    val, unit = cur
    lower_is_better = label in ("Avg position when named", "Share-of-voice rank")
    fmt = (lambda v: f"{v:.0f}%") if unit == "%" else (lambda v: f"{v:.1f}" if v % 1 else f"{v:.0f}")
    shown = fmt(val) if val else "n/a"
    delta = ""
    if prev and prev[0] and val:
        d = val - prev[0]
        good = (d < 0) if lower_is_better else (d > 0)
        if abs(d) >= 0.05:
            delta = f'<span class="{"up" if good else "down"}">{"+" if d > 0 else ""}{d:.1f}{"pt" if unit == "%" else ""}</span>'
    return f'<div class="tile"><div class="lbl">{E(label)}</div><div class="val">{shown}</div>{delta}</div>'


def bar(v, maxv=100, hl=False):
    w = 0 if not maxv else 100 * v / maxv
    return f'<div class="bar"><span style="width:{w:.1f}%" class="{"hl" if hl else ""}"></span><em>{v:.0f}%</em></div>'


def heat(v):
    a = min(v / 60, 1)  # 60%+ = full colour
    return f'<td class="num" style="background:rgba(214,64,46,{0.08 + 0.6 * a:.2f})">{v:.0f}%</td>'


def trend_svg(series, dates):
    if len(dates) < 2:
        return "<p class='muted'>Trend appears after the second run.</p>"
    W, H, P = 820, 240, 34
    colors = ["#d6402e", "#1f6feb", "#2da44e", "#8250df", "#bf8700"]
    maxv = max([max(v) for v in series.values()] + [10])
    x = lambda i: P + i * (W - 2 * P) / (len(dates) - 1)  # noqa: E731
    y = lambda v: H - P - v * (H - 2 * P) / maxv  # noqa: E731
    parts = [f'<svg viewBox="0 0 {W} {H}" class="chart">']
    for g in range(0, int(maxv) + 1, max(10, int(maxv / 4) // 10 * 10 or 10)):
        parts.append(f'<line x1="{P}" x2="{W-P}" y1="{y(g)}" y2="{y(g)}" class="grid"/><text x="4" y="{y(g)+4}">{g}%</text>')
    for i, d in enumerate(dates):
        parts.append(f'<text x="{x(i)}" y="{H-8}" text-anchor="middle">{d[5:]}</text>')
    labels = []
    for ci, (name, vals) in enumerate(series.items()):
        c = colors[ci % len(colors)]
        pts = " ".join(f"{x(i):.1f},{y(v):.1f}" for i, v in enumerate(vals))
        width = 3 if name == "All" else 1.5
        parts.append(f'<polyline points="{pts}" fill="none" stroke="{c}" stroke-width="{width}"/>')
        labels.append([y(vals[-1]) + 4, name, c, vals[-1]])
    labels.sort()
    for i in range(1, len(labels)):  # keep end labels 13px apart
        labels[i][0] = max(labels[i][0], labels[i - 1][0] + 13)
    for ly, name, c, v in labels:
        parts.append(f'<text x="{W-P+4}" y="{ly:.1f}" fill="{c}">{E(name)} {v:.0f}%</text>')
    parts.append("</svg>")
    return "".join(parts)


def ahooga_sentences(date, brand_aliases):
    path = DATA / f"raw_{date}.jsonl"
    if not path.exists():
        return []
    rx = re.compile("|".join(re.escape(a) for a in brand_aliases), re.IGNORECASE)
    seen, out = set(), []
    for line in path.open(encoding="utf-8"):
        rec = json.loads(line)
        for s in re.split(r"(?<=[.!?])\s+|\n+", rec.get("answer") or ""):
            s = s.strip(" -*#")
            key = re.sub(r"\W+", " ", s.lower())
            if rx.search(s) and len(s) > 25 and key not in seen:
                seen.add(key)
                out.append((rec["engine"], rec["lang"], s))
    return out


def main():
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    brand = cfg["brand"]["name"]
    prompts = {p["id"]: p for p in csv.DictReader((ROOT / "prompts.csv").open(encoding="utf-8"))}
    rows, dates = load()
    if not rows:
        raise SystemExit("No successful results yet.")
    latest, prev_date = dates[-1], (dates[-2] if len(dates) > 1 else None)
    cur = [r for r in rows if r["run_date"] == latest]
    prev = [r for r in rows if r["run_date"] == prev_date] if prev_date else []
    engines = sorted({r["engine"] for r in cur})
    langs = [l for l in ("en", "fr", "nl", "de") if any(r["lang"] == l for r in cur)] + \
        sorted({r["lang"] for r in cur} - {"en", "fr", "nl", "de"})

    k_cur, k_prev = kpis(cur, brand), (kpis(prev, brand) if prev else {})
    tiles = "".join(tile(lbl, v, k_prev.get(lbl)) for lbl, v in k_cur.items())

    # Engine x language
    head = "".join(f"<th>{l.upper()}</th>" for l in langs)
    mat = []
    for eng in engines + ["All"]:
        sub = cur if eng == "All" else [r for r in cur if r["engine"] == eng]
        cells = "".join(heat(mention_rate([r for r in sub if r["lang"] == l])) for l in langs)
        mat.append(f"<tr><th>{E(eng)}</th>{cells}{heat(mention_rate(sub))}</tr>")
    matrix = f"<table><tr><th></th>{head}<th>All</th></tr>{''.join(mat)}</table>"

    # Intent breakdown
    intents = sorted({r["intent"] for r in cur})
    intent_rows = "".join(
        f"<tr><td>{E(i)}</td><td>{bar(mention_rate([r for r in cur if r['intent'] == i]))}</td></tr>"
        for i in intents)

    # Trend per engine
    series = {eng: [mention_rate([r for r in rows if r["run_date"] == d and r["engine"] == eng]) for d in dates]
              for eng in sorted({r["engine"] for r in rows})}
    series["All"] = [mention_rate([r for r in rows if r["run_date"] == d]) for d in dates]
    trend = trend_svg(series, dates[-12:]) if len(dates) <= 12 else \
        trend_svg({k: v[-12:] for k, v in series.items()}, dates[-12:])

    # Share of voice
    sov = Counter(b for r in cur for b in set(filter(None, r["brands_in_order"].split("|"))))
    top = sov.most_common(12)
    maxsov = pct(top[0][1], len(cur)) if top else 100
    sov_rows = "".join(f"<tr><td>{'<b>' + E(b) + '</b>' if b == brand else E(b)}</td>"
                       f"<td>{bar(pct(n, len(cur)), maxsov, b == brand)}</td></tr>" for b, n in top)

    # Prompt gaps: Ahooga never named, competitors named
    by_prompt = defaultdict(list)
    for r in cur:
        by_prompt[r["prompt_id"]].append(r)
    gaps = []
    for pid, rs in by_prompt.items():
        if prompts.get(pid, {}).get("intent") == "brand":
            continue
        rate = mention_rate(rs)
        comp = Counter(b for r in rs for b in set(filter(None, r["brands_in_order"].split("|"))) if b != brand)
        gaps.append((rate, pid, rs[0]["lang"], prompts.get(pid, {}).get("prompt", pid),
                     ", ".join(b for b, _ in comp.most_common(3))))
    gaps.sort()
    gap_rows = "".join(f"<tr><td class='num'>{rate:.0f}%</td><td>{E(lang)}</td><td>{E(p)}</td><td>{E(c)}</td></tr>"
                       for rate, _, lang, p, c in gaps[:15])

    # Sources
    all_dom = Counter(d for r in cur for d in set(filter(None, r["cited_domains"].split("|"))))
    gap_dom = Counter(d for r in cur if r["ahooga_mentioned"] == "0" and r["brands_in_order"]
                      for d in set(filter(None, r["cited_domains"].split("|"))))
    win_dom = Counter(d for r in cur if r["ahooga_mentioned"] == "1"
                      for d in set(filter(None, r["cited_domains"].split("|"))))
    dom_rows = "".join(f"<tr><td>{E(d)}</td><td class='num'>{n}</td></tr>" for d, n in all_dom.most_common(15))
    gap_dom_rows = "".join(f"<tr><td>{E(d)}</td><td class='num'>{n}</td></tr>"
                           for d, n in gap_dom.most_common(15) if "ahooga" not in d)
    win_dom_rows = "".join(f"<tr><td>{E(d)}</td><td class='num'>{n}</td></tr>" for d, n in win_dom.most_common(10))

    # Accuracy review
    sents = ahooga_sentences(latest, cfg["brand"]["aliases"])
    sent_rows = "".join(f"<tr><td>{E(e)}</td><td>{E(l)}</td><td>{E(s)}</td></tr>" for e, l, s in sents[:80])

    n_calls = len([r for r in rows if r["run_date"] == latest])
    out = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Ahooga LLM visibility, {latest}</title>
<style>
body{{font:14px/1.45 -apple-system,Segoe UI,Inter,sans-serif;color:#1d1d1f;max-width:1080px;margin:32px auto;padding:0 20px}}
h1{{font-size:24px;margin:0}} h2{{font-size:16px;margin:36px 0 8px;border-bottom:1px solid #e5e5e5;padding-bottom:6px}}
.muted{{color:#777}} .tiles{{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin-top:20px}}
.tile{{border:1px solid #e5e5e5;border-radius:10px;padding:14px}} .lbl{{color:#666;font-size:12px}}
.val{{font-size:28px;font-weight:600}} .up{{color:#2da44e}} .down{{color:#cf222e}}
table{{border-collapse:collapse;width:100%}} td,th{{padding:6px 8px;border-bottom:1px solid #f0f0f0;text-align:left;vertical-align:top}}
th{{font-weight:600;color:#444}} .num{{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}}
.bar{{position:relative;background:#f3f3f3;height:18px;border-radius:4px;min-width:160px}}
.bar span{{position:absolute;left:0;top:0;bottom:0;background:#bbb;border-radius:4px}} .bar span.hl{{background:#d6402e}}
.bar em{{position:absolute;right:6px;top:0;font-style:normal;font-size:12px}}
.two{{display:grid;grid-template-columns:1fr 1fr;gap:24px}} .three{{display:grid;grid-template-columns:1fr 1fr 1fr;gap:20px}}
.chart{{width:100%;height:auto}} .chart text{{font-size:11px;fill:#666}} .chart .grid{{stroke:#eee}}
@media(max-width:800px){{.tiles,.two,.three{{grid-template-columns:1fr 1fr}}}}
</style></head><body>
<h1>Ahooga visibility in AI search</h1>
<div class="muted">Run {latest}{f" vs {prev_date}" if prev_date else ""} · {n_calls} answers · engines: {", ".join(engines)}</div>
<div class="tiles">{tiles}</div>

<h2>Mention rate by engine and language</h2>
<p class="muted">Share of answers that name {E(brand)}. Brand-name prompts included.</p>{matrix}

<div class="two"><div><h2>Mention rate by intent</h2><table>{intent_rows}</table></div>
<div><h2>Share of voice</h2><p class="muted">% of answers naming each brand</p><table>{sov_rows}</table></div></div>

<h2>Trend</h2>{trend}

<h2>Biggest gaps</h2><p class="muted">Non-brand prompts where {E(brand)} is named least, with the brands named instead.</p>
<table><tr><th class="num">Named</th><th>Lang</th><th>Prompt</th><th>Named instead</th></tr>{gap_rows}</table>

<h2>Sources the engines cite</h2>
<div class="three"><div><h3>All answers</h3><table>{dom_rows}</table></div>
<div><h3>Cited when competitors win</h3><p class="muted">Outreach and PR targets</p><table>{gap_dom_rows}</table></div>
<div><h3>Cited when {E(brand)} is named</h3><table>{win_dom_rows}</table></div></div>

<h2>Accuracy review</h2><p class="muted">Every distinct sentence about {E(brand)} this run. Check prices, models, specs, dealers.</p>
<table><tr><th>Engine</th><th>Lang</th><th>Sentence</th></tr>{sent_rows or "<tr><td colspan=3>None</td></tr>"}</table>
</body></html>"""
    (ROOT / "report.html").write_text(out, encoding="utf-8")
    print(f"report.html written for {latest}")


if __name__ == "__main__":
    main()
