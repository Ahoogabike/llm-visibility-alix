# Ahooga LLM visibility tracker

Every Monday this tool asks ChatGPT, Perplexity, Gemini and Claude the 48 buyer questions in `prompts.csv`, with web search turned on. The questions are in EN, FR, NL and DE, each set to its market's country. Each question is asked 3 times per engine, because answers change from run to run. The tool then scores every answer and builds `report.html`.

## What the report shows
- **Mention rate:** % of answers naming Ahooga, split by engine × language and by intent.
- **Avg position:** where Ahooga ranks among the brands an answer names.
- **ahooga.bike cited:** % of answers that link to the site.
- **Share of voice:** Ahooga vs. Brompton, Tern, Vello, Gocycle, etc.
- **Trend:** the last 12 runs.
- **Biggest gaps:** buyer questions where competitors are named and Ahooga isn't.
- **Sources cited when competitors win:** your PR, review and Reddit targets.
- **Accuracy review:** every distinct sentence about Ahooga, so you can catch wrong prices and specs.

## Setup (GitHub, about 10 minutes)
1. Create a private repo and push this folder to it.
2. Go to Settings → Secrets and variables → Actions and add `OPENAI_API_KEY`, `PERPLEXITY_API_KEY`, `GEMINI_API_KEY` and `ANTHROPIC_API_KEY`. An engine with no key is skipped.
3. Go to Actions → Weekly LLM visibility → Run workflow to get a first baseline. After that it runs every Monday. Results go to `data/scores.csv` and `data/raw_<date>.jsonl`, and the report goes to `report.html`.

## Hosting the report on Cloudflare
`wrangler.jsonc` serves the `site/` folder as static assets. The weekly workflow copies the new report to `site/index.html` and pushes it, which triggers a Cloudflare redeploy.
In the Cloudflare project's build settings, leave the build command empty and set the deploy command to `npx wrangler deploy`.
The report contains competitive data, so put the worker behind Cloudflare Access (Zero Trust → Access → Applications) and restrict it to @ahooga.bike emails.

## Run locally
```
pip install requests pyyaml
export OPENAI_API_KEY=...            # etc.
python run.py --limit 3 --runs 1     # cheap smoke test
python run.py && python report.py
python run.py --dry-run              # fake answers, no API cost
```
Don't commit dry-run data. Delete `data/` after testing.

## Editing
- **Questions:** edit `prompts.csv` (id, lang, market, intent, prompt). Keep the ids stable so trends stay comparable. Add new prompts with new ids instead of rewording old ones.
- **Competitors, runs per prompt, models:** edit `config.yaml`. Model names change often, so check them before the first run.

## Cost and limits
- **Volume:** 48 prompts × 3 runs × 4 engines = 576 calls a week. Most of the cost is web-search fees and output tokens. Expect roughly €10 to €30 a week; check the first run's bill. To halve it, set `runs_per_prompt: 2` or use cheaper models.
- **API vs. app answers:** API answers are close to the consumer apps but not identical. The apps add personalisation and memory, and Google AI Overviews can't be reached by API. Read the numbers as trends, not exact figures.
- **Gemini locale:** Gemini has no country setting, so its market comes from the prompt language only.
