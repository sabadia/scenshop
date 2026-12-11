# Job report

Every finished job writes `<name>.report.json` next to its outputs (artifact kind `report`). It is
metadata only: no transcript, no translated text and no audio ever appear in it.

```json
{
  "job_id": "e419181d-ae85-4b44-a982-fda87a074701",
  "content_rating": "general",
  "source_lang": "en",
  "target_lang": "fr",
  "detection_confidence": 0.9528,
  "stage_seconds": {"probe": 0.04, "detect_language": 0.97, "transcribe": 0.78, "translate": 7.24,
                    "synthesize": 6.64, "fit": 0.05, "mix": 0.92},
  "resumed_stages": [],
  "units": 3,
  "refused_unit_ids": [],
  "fit_strategies": {"none": 1, "stretch": 1, "borrow_gap": 1},
  "max_drift_s": 0.0,
  "loudness_input_lufs": -11.13,
  "transcript_filter": {"kept": 3, "dropped": 0},
  "translation": {"provider": "openai-mini", "units": 3, "refused_units": 0,
                  "usage": [{"provider": "openai-mini", "model": "…", "requests": 3,
                             "input_tokens": 991, "output_tokens": 1220, "cost_usd": null}]},
  "synthesis": {"provider": "elevenlabs-tts", "clips": 3, "characters": 238,
                "cost_usd": 0.00952, "cost_is_estimate": true},
  "cloning": {"provider": "elevenlabs-tts", "speakers_cloned": 1, "speakers_stock": 0,
              "short_references": 0},
  "estimated_cost_usd": 0.0073,
  "unpriced_providers": ["openai-mini"],
  "cost_usd": 0,
  "artifacts": ["talk.fr.dub.m4a"]
}
```

| Field | Meaning |
|---|---|
| `stage_seconds` | wall-clock seconds per stage that ran |
| `resumed_stages` | stages whose checkpoints were reused after a resume or re-render |
| `units`, `refused_unit_ids` | number of dub units; ids of lines no permitted provider would translate (they keep the original audio) |
| `fit_strategies` | how many clips needed each fit strategy: `none`, `borrow_gap`, `stretch`, `retranslate`, `keep_original` |
| `max_drift_s` | the largest amount a clip still runs past its slot (the target is 0; the limit is 0.6 s) |
| `loudness_input_lufs` | loudness of the mix before normalisation to -16 LUFS |
| `transcript_filter` | segments kept and dropped by the hallucination and non-speech filters |
| `translation`, `synthesis`, `cloning` | what each provider did, with token or character counts, cost, and cloning counters |
| `estimated_cost_usd`, `cost_usd` | the preflight estimate; `cost_usd` is currently always 0, so read the real figures from `translation.cost_usd` and `synthesis.cost_usd` |
| `unpriced_providers` | providers with no known list price, so their cost is not in the totals |
| `cloning_reference_unseparated` | cloning references were cut from the mix because no vocal stem was available |
| `artifacts` | file names written for this job |

Costs are estimates from public list prices, not invoices. Fields appear only when the stage ran, so a
subtitles-only job has no `synthesis` or `fit_strategies`.
