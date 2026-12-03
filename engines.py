"""One function per provider. Each returns (answer_text, [cited_urls]).

All calls use plain HTTPS so there are no SDK versions to keep in sync.
Web search is switched on everywhere, so answers reflect what a user
of the consumer apps would roughly see.
"""
import requests

TIMEOUT = 180


def _post(url, headers, body):
    r = requests.post(url, headers=headers, json=body, timeout=TIMEOUT)
    if r.status_code >= 400:
        raise RuntimeError(f"HTTP {r.status_code}: {r.text[:300]}")
    return r.json()


def _dedupe(urls):
    seen, out = set(), []
    for u in urls:
        if u and u not in seen:
            seen.add(u)
            out.append(u)
    return out


def ask_openai(prompt, model, key, country):
    data = _post(
        "https://api.openai.com/v1/responses",
        {"Authorization": f"Bearer {key}"},
        {
            "model": model,
            "input": prompt,
            "tools": [{"type": "web_search",
                       "user_location": {"type": "approximate", "country": country}}],
        },
    )
    text, urls = [], []
    for item in data.get("output", []):
        if item.get("type") != "message":
            continue
        for c in item.get("content", []):
            if c.get("type") == "output_text":
                text.append(c.get("text", ""))
                for a in c.get("annotations", []) or []:
                    if a.get("type") == "url_citation":
                        urls.append(a.get("url"))
    return "\n".join(text), _dedupe(urls)


def ask_perplexity(prompt, model, key, country):
    data = _post(
        "https://api.perplexity.ai/chat/completions",
        {"Authorization": f"Bearer {key}"},
        {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "web_search_options": {"user_location": {"country": country}},
        },
    )
    text = data["choices"][0]["message"]["content"]
    urls = list(data.get("citations") or [])
    urls += [s.get("url") for s in data.get("search_results") or []]
    return text, _dedupe(urls)


def ask_gemini(prompt, model, key, country):
    # Gemini grounding has no location parameter; the prompt language does the work.
    data = _post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        {"x-goog-api-key": key},
        {"contents": [{"parts": [{"text": prompt}]}],
         "tools": [{"google_search": {}}]},
    )
    cand = (data.get("candidates") or [{}])[0]
    text = "".join(p.get("text", "") for p in cand.get("content", {}).get("parts", []))
    gm = cand.get("groundingMetadata") or {}
    urls = []
    for ch in gm.get("groundingChunks") or []:
        web = ch.get("web") or {}
        # Gemini returns redirect URLs; the title usually holds the real domain
        title = (web.get("title") or "").strip()
        if "." in title and " " not in title:
            urls.append(f"https://{title}")
        else:
            urls.append(web.get("uri"))
    return text, _dedupe(urls)


def ask_anthropic(prompt, model, key, country):
    data = _post(
        "https://api.anthropic.com/v1/messages",
        {"x-api-key": key, "anthropic-version": "2023-06-01"},
        {
            "model": model,
            "max_tokens": 2000,
            "messages": [{"role": "user", "content": prompt}],
            "tools": [{"type": "web_search_20250305", "name": "web_search", "max_uses": 5,
                       "user_location": {"type": "approximate", "country": country}}],
        },
    )
    text, urls = [], []
    for block in data.get("content", []):
        if block.get("type") == "text":
            text.append(block.get("text", ""))
            for c in block.get("citations") or []:
                urls.append(c.get("url"))
    return "".join(text), _dedupe(urls)


PROVIDERS = {
    "openai": ask_openai,
    "perplexity": ask_perplexity,
    "gemini": ask_gemini,
    "anthropic": ask_anthropic,
}
