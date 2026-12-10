# Product Data to Clean JSON

Turns messy product info (supplier notes, OCR text, spreadsheet rows) into strict JSON for a website catalogue.

Output: `name`, `price {amount, currency}`, `sizes`, `features`, `description`.

## How it works
1. A strict system prompt tells the model to return one JSON object only (never invent a price; unknown price = `null`).
2. The reply is parsed and checked against a schema (types, required keys, no extra keys, description <= 300 chars).
3. If it fails, the exact errors are sent back to the model and it tries again (up to 3 retries).
4. If it still fails, the item is flagged for manual review.

See `FAILURE_CASES.md` for every failure case and how it is handled.

## Run
```bash
python extractor.py --model mock                  # offline demo, no key needed
export ANTHROPIC_API_KEY=...                      # or OPENAI_API_KEY
python extractor.py --model anthropic
python extractor.py --model openai --text "Red mug, Rs 199, 350ml, dishwasher safe"
```
Python 3.8+, no dependencies. Edit `samples.json` to add your own messy inputs.
