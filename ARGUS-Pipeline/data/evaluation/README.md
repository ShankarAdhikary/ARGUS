# Synthetic FIR accuracy baseline (Phase 1)

**Historical baseline:** The saved result JSON files below predate the 31 December 2026 fallback and name-suggestion changes. They are preserved for comparison and must not be presented as scores for the current code. See the [current local verification](../../../docs/reports/local-verification-2026-12-31.md).

This folder contains **fictional, authored test cases only**. The names, FIR IDs, phones and accounts are generated fixtures; no case record or personal data was copied from a source. The 150 FIRs are in [`firs.jsonl`](firs.jsonl), and the 300 explicit same-person/different-person labels are in [`name_pairs.jsonl`](name_pairs.jsonl). Each FIR has a language label, identity ID, split, text and gold person, phone, account and legal section values. Please review these labels before treating the numbers as a baseline.

There are 50 fictional identities, each with an English, Hindi and mixed-script FIR. English and mixed FIRs include spelling variants or aliases; Hindi FIRs use the Hindi spelling. Each identity also has one deliberately similar, different-person comparator. The first 40 identities (120 FIRs) are the development split; the last 10 (30 FIRs) are the **holdout**, with no identity shared across splits. The holdout was not used to change extraction or resolution thresholds. The templates are repetitive and the holdout is only a check on these templates, not an independent real-world sample.

## Reproduce

From `ARGUS-Pipeline/`, with `pydantic`, `rapidfuzz` and `indic-transliteration` installed:

```bash
python scripts/evaluate_fir_accuracy.py --split all --output data/evaluation/results_all.json
python scripts/evaluate_fir_accuracy.py --split development --output data/evaluation/results_development.json
python scripts/evaluate_fir_accuracy.py --split holdout --output data/evaluation/results_holdout.json
```

[`generate_synthetic_fir_eval.py`](../../scripts/generate_synthetic_fir_eval.py) reproduces the labelled JSONL files. It is not called by evaluation. For the baseline, cloud AI is forced off even if keys are configured, and Indic NER is off to avoid a model download. Every extraction must report `regex_fallback`. Legal sections use `extract_legal_sections`; name comparisons use the same `score_name_candidate` function as `/resolve/check`, with a predicted match defined as a **merge suggestion** (score at least 0.92). Such suggestions still require human review in the product. Account extraction is scored as unsupported because `/ingest/text` has no account entity type.

Each FIR contributes a set of unique normalized values per field. Person names use `canonical_name`; phones and accounts use ASCII digits; legal sections use Act plus section. TP, FP and FN are summed across FIRs, with precision = TP/(TP+FP), recall = TP/(TP+FN), F1 = harmonic mean. A field with no predictions receives precision 0. Name pairs use the labelled same-person boolean and the merge-suggestion decision. Results are micro-averaged within each language. They do not measure OCR, graph ingestion, jurisdiction access or the ability to identify an unlisted candidate. The evaluator ranks errors by false merge suggestions first (highest score), then missed name matches, then extraction errors; ties use ID order.

## Measured offline baseline

These are historical measurements from the committed fixtures and the earlier offline code, not target values. Full counts, per-language metrics and the 20 highest-ranked errors are in [`results_all.json`](results_all.json); separate split results are in [`results_development.json`](results_development.json) and [`results_holdout.json`](results_holdout.json).

| Task | All: precision / recall / F1 | Holdout: precision / recall / F1 |
|---|---:|---:|
| Person | 1.000 / 0.625 / 0.769 | 1.000 / 0.625 / 0.769 |
| Phone | 1.000 / 0.667 / 0.800 | 1.000 / 0.667 / 0.800 |
| Account | 0 / 0 / 0 | 0 / 0 / 0 |
| Legal section | 1.000 / 1.000 / 1.000 | 1.000 / 1.000 / 1.000 |
| Name resolution | 0.761 / 0.933 / 0.838 | 0.732 / 1.000 / 0.845 |

| Task | English P / R / F1 | Hindi P / R / F1 | Mixed P / R / F1 |
|---|---:|---:|---:|
| Person | 1.000 / 0.909 / 0.952 | 0 / 0 / 0 | 1.000 / 0.909 / 0.952 |
| Phone | 1.000 / 1.000 / 1.000 | 0 / 0 / 0 | 1.000 / 1.000 / 1.000 |
| Account | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 |
| Legal section | 1.000 / 1.000 / 1.000 | 1.000 / 1.000 / 1.000 | 1.000 / 1.000 / 1.000 |
| Name resolution | 0.735 / 1.000 / 0.848 | 0.800 / 0.800 / 0.800 | 0.758 / 1.000 / 0.862 |

The 20 highest-ranked errors are all false merge suggestions, mostly `Amit` versus `Amita` across scripts and surnames. Across all 300 name pairs there were 44 false merge suggestions and 10 missed matches. Hindi-script person and phone extraction each missed all 50 labelled values, and all 150 account values were missed. The legal section score reflects four repeated, regular section forms in the fixture and should not be read as broad legal-text coverage.

| Rank | Label ID | Query → different person | Similarity |
|---:|---|---|---:|
| 1 | PAIR-004-english-different | Amit Kumar → Amita Kumar | 0.95 |
| 2 | PAIR-004-hindi-different | अमित कुमार → Amita Kumar | 0.95 |
| 3 | PAIR-004-mixed-different | Amitt Kumar → Amita Kumar | 0.95 |
| 4 | PAIR-005-english-different | Amita Kumar → Amit Kumar | 0.95 |
| 5 | PAIR-005-hindi-different | अमिता कुमार → Amit Kumar | 0.95 |
| 6 | PAIR-005-mixed-different | Amitaa Kumar → Amit Kumar | 0.95 |
| 7 | PAIR-044-english-different | Amit Singh → Amita Singh | 0.95 |
| 8 | PAIR-044-mixed-different | Amitt Singh → Amita Singh | 0.95 |
| 9 | PAIR-045-english-different | Amita Singh → Amit Singh | 0.95 |
| 10 | PAIR-045-mixed-different | Amitaa Singh → Amit Singh | 0.95 |
| 11 | PAIR-014-english-different | Amit Das → Amita Das | 0.94 |
| 12 | PAIR-014-hindi-different | अमित दास → Amita Das | 0.94 |
| 13 | PAIR-014-mixed-different | Amitt Das → Amita Das | 0.94 |
| 14 | PAIR-015-english-different | Amita Das → Amit Das | 0.94 |
| 15 | PAIR-015-hindi-different | अमिता दास → Amit Das | 0.94 |
| 16 | PAIR-015-mixed-different | Amitaa Das → Amit Das | 0.94 |
| 17 | PAIR-024-english-different | Amit Sen → Amita Sen | 0.94 |
| 18 | PAIR-024-hindi-different | अमित सेन → Amita Sen | 0.94 |
| 19 | PAIR-024-mixed-different | Amitt Sen → Amita Sen | 0.94 |
| 20 | PAIR-025-english-different | Amita Sen → Amit Sen | 0.94 |

**Synthetic results do not prove accuracy on real FIRs.** These fixtures are unusually clean, templated text; real FIRs can be handwritten, scanned, incomplete, multilingual, or contain ambiguous names. In particular, the observed false merge suggestions and absent account extraction preclude treating this baseline as pilot readiness.
