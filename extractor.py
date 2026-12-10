#!/usr/bin/env python3
"""Product data -> clean JSON.

Turns messy product info (supplier notes, OCR text, spreadsheet rows) into strict JSON
for a website catalogue: name, price, sizes, features, description.

Pipeline: prompt -> model -> parse JSON -> validate against schema -> on failure,
send the exact errors back to the model and retry (up to MAX_RETRIES).

Usage:
  python extractor.py --model mock                # offline demo, no API key
  python extractor.py --model anthropic           # needs ANTHROPIC_API_KEY
  python extractor.py --model openai              # needs OPENAI_API_KEY
  python extractor.py --model mock --text "Red mug, Rs 199, 350ml, dishwasher safe"
"""
import argparse, json, os, re, sys, urllib.request
from pathlib import Path

MAX_RETRIES = 3  # total attempts = 1 + retries

SYSTEM_PROMPT = """You convert messy product information into JSON for a website catalogue.

Return ONLY one JSON object. No markdown, no code fences, no explanation.

Schema (all keys required, no extra keys):
{
  "name": string, the product name only (no price, no colour words unless part of the name),
  "price": {"amount": number or null, "currency": 3-letter ISO code or null},
  "sizes": array of strings (empty array if none or "one size" -> ["One Size"]),
  "features": array of short strings, one feature each (empty array if none),
  "description": string, 1-2 sentences, max 300 characters
}

Rules:
- Never invent facts. If the price is not stated, use {"amount": null, "currency": null}.
- price.amount must be a plain number (799, 24.5), never a string and never with symbols.
- Rs / INR / MRP in India -> "INR". $ -> "USD".
- If the text is not about a product at all, return exactly: {"error": "not_a_product"}"""

# ---------------- schema validation (no dependencies) ----------------
KEYS = {"name", "price", "sizes", "features", "description"}


def validate(obj):
    """Return a list of human-readable errors (empty list = valid)."""
    if not isinstance(obj, dict):
        return ["top level must be a JSON object"]
    if obj.get("error") == "not_a_product":
        return []
    errs = []
    missing, extra = KEYS - obj.keys(), obj.keys() - KEYS
    if missing:
        errs.append(f"missing keys: {sorted(missing)}")
    if extra:
        errs.append(f"unexpected keys: {sorted(extra)}")
    if "name" in obj and not (isinstance(obj["name"], str) and obj["name"].strip()):
        errs.append("name must be a non-empty string")
    p = obj.get("price")
    if "price" in obj:
        if not isinstance(p, dict) or set(p) != {"amount", "currency"}:
            errs.append('price must be {"amount": number|null, "currency": string|null}')
        else:
            a, c = p["amount"], p["currency"]
            if a is not None and (isinstance(a, bool) or not isinstance(a, (int, float)) or a < 0):
                errs.append("price.amount must be a non-negative number (not a string)")
            if c is not None and not (isinstance(c, str) and re.fullmatch(r"[A-Z]{3}", c)):
                errs.append("price.currency must be a 3-letter uppercase code or null")
            if (a is None) != (c is None):
                errs.append("price.amount and price.currency must both be null or both be set")
    for k in ("sizes", "features"):
        if k in obj and not (isinstance(obj[k], list) and all(isinstance(x, str) and x.strip() for x in obj[k])):
            errs.append(f"{k} must be an array of non-empty strings")
    if "description" in obj:
        d = obj["description"]
        if not isinstance(d, str) or not d.strip():
            errs.append("description must be a non-empty string")
        elif len(d) > 300:
            errs.append(f"description is {len(d)} chars, max is 300")
    return errs


def parse_json(text):
    """Strict-ish parse: accept one JSON object, tolerate code fences / chatter around it."""
    text = text.strip()
    try:
        return json.loads(text), None
    except json.JSONDecodeError:
        pass
    m = re.search(r"\{.*\}", text, re.S)
    if m:
        try:
            return json.loads(m.group(0)), None
        except json.JSONDecodeError as e:
            return None, f"invalid JSON: {e.msg} at position {e.pos}"
    return None, "no JSON object found in reply"


# ---------------- model providers ----------------
def _post(url, headers, body):
    req = urllib.request.Request(url, json.dumps(body).encode(), headers, method="POST")
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def call_anthropic(messages):
    d = _post("https://api.anthropic.com/v1/messages",
              {"x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01",
               "content-type": "application/json"},
              {"model": os.getenv("ANTHROPIC_MODEL", "claude-sonnet-4-5"), "max_tokens": 600,
               "system": SYSTEM_PROMPT, "messages": messages})
    return "".join(b.get("text", "") for b in d["content"])


def call_openai(messages):
    d = _post("https://api.openai.com/v1/chat/completions",
              {"Authorization": "Bearer " + os.environ["OPENAI_API_KEY"], "content-type": "application/json"},
              {"model": os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
               "messages": [{"role": "system", "content": SYSTEM_PROMPT}] + messages})
    return d["choices"][0]["message"]["content"]


def call_mock(messages):
    """Offline stand-in that behaves like a flaky model: first reply is sloppy,
    the retry (which contains the validation errors) is correct. Lets you see the retry loop work."""
    first = messages[0]["content"]
    retry = len(messages) > 1
    if "meeting" in first.lower():
        return '{"error": "not_a_product"}'
    if "###" in first:  # garbled input: this mock never returns JSON -> shows a retry-exhausted failure
        return "Sorry, I could not understand this."
    if "bottle" in first.lower():  # price missing -> must be null, not invented
        return json.dumps({"name": "Steel Water Bottle 750ml", "price": {"amount": None, "currency": None},
                           "sizes": ["750ml"], "features": ["Keeps drinks cold 24h", "Leak proof lid"],
                           "description": "Steel water bottle that keeps drinks cold for 24 hours. Available in black and silver."})
    good = {
        "Cotton Kurta": {"name": "Cotton Kurta - Blue", "price": {"amount": 799, "currency": "INR"},
                         "sizes": ["S", "M", "L", "XL"],
                         "features": ["100% cotton", "Machine washable", "Full sleeves"],
                         "description": "Soft, comfortable cotton kurta for daily wear."},
        "URBAN RUNNER": {"name": "Urban Runner Shoes", "price": {"amount": 2499, "currency": "INR"},
                         "sizes": ["UK 6", "UK 7", "UK 8", "UK 9", "UK 10"],
                         "features": ["Lightweight mesh", "Cushioned sole", "Anti-slip grip"],
                         "description": "Running shoes built for long daily runs."},
        "Leather Wallet": {"name": "Leather Wallet", "price": {"amount": 24.5, "currency": "USD"},
                           "sizes": ["One Size"],
                           "features": ["RFID blocking", "6 card slots", "Genuine leather"],
                           "description": "Slim wallet that fits in any pocket."},
    }
    for key, val in good.items():
        if key.lower() in first.lower():
            if retry:
                return json.dumps(val)
            bad = json.loads(json.dumps(val))
            bad["price"] = f"Rs {val['price']['amount']}"  # string price -> schema error
            return "```json\n" + json.dumps(bad) + "\n```"
    return "{}"


PROVIDERS = {"anthropic": call_anthropic, "openai": call_openai, "mock": call_mock}


# ---------------- the retry loop ----------------
def extract(text, call, max_retries=MAX_RETRIES):
    messages = [{"role": "user", "content": f"Product information:\n{text}"}]
    log = []
    for attempt in range(1, max_retries + 2):
        try:
            raw = call(messages)
        except Exception as e:
            log.append({"attempt": attempt, "errors": [f"API error: {e}"]})
            continue
        obj, perr = parse_json(raw)
        errors = [perr] if perr else validate(obj)
        log.append({"attempt": attempt, "errors": errors})
        if not errors:
            return {"ok": True, "data": obj, "attempts": attempt, "log": log}
        messages += [{"role": "assistant", "content": raw},
                     {"role": "user", "content":
                      "Your reply failed validation:\n- " + "\n- ".join(errors) +
                      "\nReturn ONLY the corrected JSON object, nothing else."}]
    return {"ok": False, "data": None, "attempts": len(log), "log": log}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", choices=PROVIDERS, default="mock")
    ap.add_argument("--text", help="one product text instead of samples.json")
    a = ap.parse_args()
    call = PROVIDERS[a.model]
    samples = [{"id": "cli", "text": a.text}] if a.text else json.loads((Path(__file__).parent / "samples.json").read_text())
    failed = 0
    for s in samples:
        r = extract(s["text"], call)
        status = "OK" if r["ok"] else "FAILED"
        print(f"\n[{s['id']}] {status} after {r['attempts']} attempt(s)")
        for entry in r["log"]:
            if entry["errors"]:
                print(f"  attempt {entry['attempt']} errors: {entry['errors']}")
        print(json.dumps(r["data"], indent=2, ensure_ascii=False) if r["ok"] else "  -> flagged for manual review")
        failed += not r["ok"]
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
