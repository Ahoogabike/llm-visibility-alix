"""Ask every prompt to every enabled engine, score the answers, store results.

Usage:
  python run.py                       # full run
  python run.py --engines chatgpt     # one engine
  python run.py --limit 5 --runs 1    # quick test
  python run.py --dry-run             # fake answers, no API calls (for testing)
"""
import argparse
import csv
import datetime as dt
import json
import os
import random
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import urlparse

import yaml

from engines import PROVIDERS

ROOT = Path(__file__).parent
DATA = ROOT / "data"
SCORES = DATA / "scores.csv"
SCORE_FIELDS = ["run_date", "engine", "model", "prompt_id", "lang", "market", "intent",
                "rep", "ok", "ahooga_mentioned", "ahooga_rank", "brands_in_order",
                "ahooga_cited", "cited_domains", "n_citations"]


def compile_brands(cfg):
    brands = {cfg["brand"]["name"]: cfg["brand"]["aliases"]}
    brands.update(cfg.get("competitors") or {})
    return {name: re.compile(r"(?<!\w)(" + "|".join(re.escape(a) for a in aliases) + r")(?!\w)",
                             re.IGNORECASE)
            for name, aliases in brands.items()}


def domain(url):
    d = urlparse(url).netloc.lower() if "//" in url else url.lower()
    return d[4:] if d.startswith("www.") else d


def score(answer, urls, brand_res, brand_name, brand_domain):
    first_pos = {}
    for name, rx in brand_res.items():
        m = rx.search(answer or "")
        if m:
            first_pos[name] = m.start()
    order = sorted(first_pos, key=first_pos.get)
    domains = [domain(u) for u in urls]
    return {
        "ahooga_mentioned": int(brand_name in first_pos),
        "ahooga_rank": order.index(brand_name) + 1 if brand_name in first_pos else "",
        "brands_in_order": "|".join(order),
        "ahooga_cited": int(any(brand_domain in d for d in domains)),
        "cited_domains": "|".join(dict.fromkeys(domains)),
        "n_citations": len(urls),
    }


def fake_answer(prompt):
    pool = ["Brompton", "Tern", "Vello", "Gocycle", "Ahooga", "Fiido", "Dahon"]
    picks = random.sample(pool, k=random.randint(2, 5))
    text = "Good options: " + ", ".join(picks) + ". The Ahooga Max starts around €2,999." \
        if "Ahooga" in picks else "Good options: " + ", ".join(picks) + "."
    urls = random.sample(["https://www.brompton.com/x", "https://ahooga.bike/products/max",
                          "https://www.reddit.com/r/foldingbikes/x", "https://www.bikeradar.com/x",
                          "https://www.electricbikereview.com/x", "https://fietsen.nl/x"], k=3)
    return text, urls


def call_with_retry(fn, *args, tries=3):
    for i in range(tries):
        try:
            return fn(*args)
        except Exception:  # noqa: BLE001
            if i == tries - 1:
                raise
            time.sleep(5 * (i + 1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--engines", help="comma list, default all enabled")
    ap.add_argument("--limit", type=int, help="only first N prompts")
    ap.add_argument("--runs", type=int, help="override runs_per_prompt")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--date", help="override run date YYYY-MM-DD (testing)")
    args = ap.parse_args()

    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    prompts = list(csv.DictReader((ROOT / "prompts.csv").open(encoding="utf-8")))
    if args.limit:
        prompts = prompts[:args.limit]
    runs = args.runs or cfg.get("runs_per_prompt", 3)
    wanted = set(args.engines.split(",")) if args.engines else None
    brand_res = compile_brands(cfg)
    bname, bdomain = cfg["brand"]["name"], cfg["brand"]["domain"]
    run_date = args.date or dt.date.today().isoformat()

    engines = []
    for name, e in cfg["engines"].items():
        if not e.get("enabled") or (wanted and name not in wanted):
            continue
        key = os.environ.get(e["key_env"])
        if not key and not args.dry_run:
            print(f"skip {name}: {e['key_env']} not set")
            continue
        engines.append((name, e, key))
    if not engines:
        raise SystemExit("No engines to run. Set API keys or use --dry-run.")

    jobs = [(n, e, k, p, r) for n, e, k in engines for p in prompts for r in range(1, runs + 1)]
    print(f"{len(jobs)} calls: {len(prompts)} prompts x {runs} runs x {[n for n, _, _ in engines]}")

    def work(job):
        name, e, key, p, rep = job
        try:
            if args.dry_run:
                answer, urls = fake_answer(p["prompt"])
            else:
                answer, urls = call_with_retry(PROVIDERS[e["provider"]], p["prompt"],
                                               e["model"], key, p["market"])
            err = ""
        except Exception as ex:  # noqa: BLE001
            answer, urls, err = "", [], str(ex)[:500]
        return name, e, p, rep, answer, urls, err

    DATA.mkdir(exist_ok=True)
    raw_path = DATA / f"raw_{run_date}.jsonl"
    new_file = not SCORES.exists()
    errors = 0
    with ThreadPoolExecutor(max_workers=cfg.get("max_workers", 6)) as pool, \
            raw_path.open("a", encoding="utf-8") as raw, \
            SCORES.open("a", newline="", encoding="utf-8") as sf:
        w = csv.DictWriter(sf, fieldnames=SCORE_FIELDS)
        if new_file:
            w.writeheader()
        for i, fut in enumerate(as_completed([pool.submit(work, j) for j in jobs]), 1):
            name, e, p, rep, answer, urls, err = fut.result()
            s = score(answer, urls, brand_res, bname, bdomain) if not err else {}
            errors += bool(err)
            raw.write(json.dumps({"run_date": run_date, "engine": name, "model": e["model"],
                                  "prompt_id": p["id"], "lang": p["lang"], "market": p["market"],
                                  "prompt": p["prompt"], "rep": rep, "answer": answer,
                                  "citations": urls, "error": err}, ensure_ascii=False) + "\n")
            w.writerow({"run_date": run_date, "engine": name, "model": e["model"],
                        "prompt_id": p["id"], "lang": p["lang"], "market": p["market"],
                        "intent": p["intent"], "rep": rep, "ok": int(not err), **s})
            if i % 25 == 0 or i == len(jobs):
                print(f"  {i}/{len(jobs)} done, {errors} errors")
    if errors:
        print(f"WARNING: {errors} failed calls. See 'error' in {raw_path.name}")


if __name__ == "__main__":
    main()
