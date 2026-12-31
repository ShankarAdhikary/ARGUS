# ARGUS model and scoring test report — 30 December 2026

Workspace revision: `0ffedc5` plus uncommitted local changes. This is a local test report, not a production validation or a claim of accuracy on real police records.

## Test execution

| Check | Result | Scope |
|---|---:|---|
| Backend unit suite: `ARGUS_ENV=local python3 -m pytest tests/unit -q` | 579 passed, 3 skipped | Mostly synthetic fixtures and mocked services; exercises model adapters, scoring, quality and calibration rules |
| Synthetic FIR evaluator, full fixture | 150 FIRs, 300 name pairs | English, Hindi and mixed templates; [raw metrics](fir-synthetic-all.json) |
| Synthetic FIR evaluator, identity-disjoint holdout | 30 FIRs, 60 name pairs | 10 unseen fictional identities; [raw metrics](fir-synthetic-holdout.json) |
| FIR field classifier, document-disjoint holdout | 504 labelled field strings from 115 scans | Refit locally from available annotations; [raw metrics](fir-field-classifier.json) |
| HiNER CRF | Previous saved evaluation only | Source dataset is not present locally for rerun; [saved metrics](hiner-crf-existing-evaluation.json) |

The first unit-suite attempt without local development configuration stopped during collection because required service secrets were unset. The suite passed after setting `ARGUS_ENV=local`, which enables documented development defaults. No external model weights or biometric research corpus were downloaded for this report.

## Measured extraction and matching

Precision, recall and F1 below are from the **fresh synthetic holdout**. The extractor ran with cloud AI and IndicNER disabled and reported `regex_fallback` for all 30 FIRs. These scores therefore describe the rule-based fallback and matching logic, not a pretrained NLP model.

| Task | Precision | Recall | F1 | Counts and concern |
|---|---:|---:|---:|---|
| Person extraction | 1.000 | 0.625 | 0.769 | 20 true positives, 12 misses; all 10 Hindi person values missed |
| Phone extraction | 1.000 | 1.000 | 1.000 | 30 true positives on clean templates |
| Account extraction | 0 | 0 | 0 | All 30 account values missed; unsupported entity type in this ingestion path |
| Legal section extraction | 1.000 | 1.000 | 1.000 | 30 true positives from a few repeated section forms |
| Name resolution suggestion | 0.732 | 1.000 | 0.845 | 30 correct matches and **11 false merge suggestions** among 30 different-person pairs |

The [full fixture metrics](fir-synthetic-all.json) give name-resolution F1 0.838, with 44 false merge suggestions and 10 missed matches across 300 pairs. These synthetic templates do not measure OCR, real FIR language variation, identity verification, or downstream graph accuracy. A merge suggestion requires officer review.

**Documentation drift:** the previously committed [holdout baseline](../../../ARGUS-Pipeline/data/evaluation/results_holdout.json) records Hindi phone recall as 0 and overall phone F1 as 0.800. The fresh run found Hindi phone recall 1.000 and overall phone F1 1.000. Current code/results differ from that saved baseline; use the raw files alongside this report when presenting results.

## Trained NLP and FIR field models

| Model | Test result | Boundary |
|---|---|---|
| Public FIR four-field classifier | Macro F1 **1.000** on 504 held-out field strings; each of police station, year, statutes and complainant F1 1.000 | 329 of 504 holdout strings appeared verbatim in training. Input is already transcribed field text; no `other` class, OCR, field localization or whole-scan false-positive test. |
| HiNER CRF experiment | Saved test span precision **0.8946**, recall **0.8438**, F1 **0.8685** on 1,995 Hindi government-text sentences | Saved artifact, not rerun today. Not an FIR dataset; extracts person/location/organization spans, not roles, phones or legal sections. Not enabled in the API by default. |
| Optional IndicNER | Adapter/fallback unit tests passed as part of suite | Pretrained weights and `transformers` are absent in this local Python environment; no real inference or FIR accuracy benchmark today. |
| Optional hosted Groq/Gemini extraction | Provider selection/fallback paths have unit coverage | No authorized, labelled FIR holdout was evaluated through either service. No accuracy figure. |
| Tesseract FIR OCR | Error/review-path unit coverage only | `tesseract` is absent from this host; no end-to-end scan accuracy measured today. |

The field classifier's 1.000 score must not be presented as scanned-FIR extraction accuracy. The original annotation reuse rights for FIR images also need confirmation before operational reuse; see [FIR field learning](../../FIR_FIELD_LEARNING.md).

## Biometrics and other scoring systems

| System | What was checked | Accuracy/validation status |
|---|---|---|
| Fingerprint / SourceAFIS | Synthetic matcher, quality, trial, threshold and calibration unit tests | No real rolled or latent print corpus or approved calibration file in this workspace. Real false-match and false-nonmatch rates unmeasured. |
| Face / ArcFace and RetinaFace | Face API/audit unit tests | `deepface` and held-out face score data absent. The similarity cutoff has no measured operating-point report. |
| Voice identification / SpeechBrain ECAPA | Synthetic index, quality, calibration and score-report unit tests | `speechbrain`, speech dataset and approved calibration absent. Endpoint should remain disabled pending calibration. |
| Voice transcription / Whisper | Unit tests for disabled/error behavior | `whisper` weights/package absent. No word-error-rate benchmark. |
| Iris | No implementation | No model or tests of recognition accuracy. |
| WSRS | Deterministic factor/ranking unit tests | Investigative score; no outcome-labelled validation, calibration or fairness report. |
| Geographic risk/hotspots | Geography and KDE/diffusion unit tests | No held-out forecast accuracy or real-world risk calibration report. |
| Pattern/alert analytics | Rules and timeline unit tests | No independent labelled precision/recall benchmark for alert quality. |

The requested biometric operating target of false-match rate at most 1 in 10,000 has **not** been demonstrated for any modality. See [biometric validation](../../BIOMETRIC_VALIDATION.md) for required trial design and confidence bounds. Unit passes establish software behavior, not field accuracy.

## Priority before a pilot claim

1. Fix or explain the 11 false name-merge suggestions in the synthetic holdout, and add a reviewed, case-disjoint FIR identity holdout.
2. Evaluate Hindi person extraction and account extraction on independently labelled real or approved representative FIRs; both currently miss all holdout labels in the fallback path.
3. Evaluate the scanned-FIR chain end to end, including OCR and `other` lines, rather than only provided field transcripts.
4. Obtain authorized biometric datasets and run subject-disjoint calibration/test splits; report false-match bounds, false nonmatches and quality refusals per modality.
5. Measure WSRS, geographic risk and alert utility against reviewed outcomes before treating their scores as predictive.

## Reproduce local measured runs

From `ARGUS-Pipeline/`:

```bash
ARGUS_ENV=local python3 -m pytest tests/unit -q
python3 scripts/evaluate_fir_accuracy.py --split holdout --output /tmp/argus-model-holdout.json
python3 scripts/evaluate_fir_accuracy.py --split all --output /tmp/argus-model-all.json
```

The FIR field run imported `fir_field_model`, set `MODEL_DIR` to a temporary directory, and called `train_public()` on the locally available `uploads/models/fir_fields/FIR_details.json`, so existing production artifacts were not overwritten. HiNER metrics were copied from the saved local JSON artifact without rerunning training or evaluation.
