# Documented Failure Cases

How the pipeline behaves when things go wrong. Retries re-send the exact validation errors to the model (max 3 retries, 4 attempts total). If all attempts fail, the item is flagged for manual review and **never published**.

| # | Failure case | Example | How it is detected | What happens |
|---|---|---|---|---|
| 1 | Model wraps JSON in markdown fences or chatter | ```` ```json {...} ``` ```` | `parse_json` extracts the `{...}` block | Accepted if the extracted JSON validates; otherwise retried |
| 2 | Price returned as a string | `"price": "Rs 799"` | Schema: `price` must be `{amount: number, currency: ...}` | Retry with the error message. Tested in the mock run: fixed on attempt 2 |
| 3 | Missing or extra keys | no `features`, or added `colour` | Schema: all 5 keys required, no extras | Retry |
| 4 | Invalid JSON (trailing comma, truncated) | `{"name": "X",}` | `json.loads` error with position | Retry |
| 5 | Price not in the source text | "Price to be confirmed" | Rule in prompt: amount and currency must both be `null` | Accepted as valid; the website shows "Price on request". Model must not guess |
| 6 | Input is not a product | "Meeting moved to 4pm" | Model returns `{"error": "not_a_product"}` | Accepted as a valid result; item is skipped, not published |
| 7 | Garbled input / OCR noise | `##### ??? xx ###` | Model cannot produce JSON, or returns `{}` | All retries fail -> `FAILED`, flagged for manual review |
| 8 | Wrong currency | `₹` read as USD | Format check only (3 capital letters); **not caught if the code is well-formed but wrong** | Known gap. Prompt maps Rs/INR/MRP -> INR and $ -> USD; spot-check prices in review |
| 9 | Hallucinated features | Model adds "waterproof" when not stated | **Not detectable by schema** | Known gap. Prompt says "never invent facts"; mitigate with a human review sample or a second model checking the output against the source |
| 10 | API error / timeout | network down, rate limit | Exception is caught and counted as a failed attempt | Retried; flagged if still failing |
| 11 | Description too long | 400 characters | Schema: max 300 characters | Retry with the length error |

## Limits of validation
Schema validation guarantees the **shape** of the data, not that it is **true**. Cases 8 and 9 need either human review or an extra verification step.
