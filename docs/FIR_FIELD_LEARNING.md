# FIR field learning

The [ICDAR 2023 FIR dataset](https://github.com/LegalDocumentProcessing/FIR_Dataset_ICDAR2023) contains 544 scanned FIRs and 2,447 annotations for four fields: police station, year, statutes, and complainant name. Its repository README includes an MIT-style notice for the “Software”; it does not explicitly clarify reuse rights for underlying FIR images. Confirm that scope before operational use. The public annotation file is used here only to train a **four-way classifier of already transcribed field text**. It is not an OCR, field-location, accused-identification, or whole-FIR model.

The source annotations are downloaded to the ignored `ARGUS-Pipeline/uploads/models/fir_fields/FIR_details.json`. Reproduce baseline training with:

```bash
python ARGUS-Pipeline/scripts/train_fir_fields.py --annotations ARGUS-Pipeline/uploads/models/fir_fields/FIR_details.json
```

The baseline artifact and JSON report stay in the ignored uploads volume. On the local run, 429 source scans (1,943 labelled fields) trained the model; 115 other scans (504 labelled fields) formed a document-disjoint holdout. Four-way macro F1 was **1.000**, but **329 of 504 holdout field strings occurred verbatim in training**. The dataset has no `other` line class and no OCR evaluation. This score must not be presented as FIR extraction accuracy or as evidence that false positives are low. It says nothing about new stations, layouts, languages, poor scans, or allegation accuracy.

As a small end-to-end check, Tesseract OCR on one public scan (`Airport PSAIRPORT-0004-2017-2711__1.jpg`) returned 36 lines with the default English/Hindi/Bangla setting, but neither of its two annotated field strings appeared verbatim in those lines after case folding and punctuation removal. One scan is not an aggregate benchmark; it demonstrates why the OCR review step cannot be skipped.

## New FIR flow

1. Upload a case-attached scan through **Ingestion → Read a scanned FIR**. The API stores the source and OCR line record. If a model is available, it returns cautious, unverified four-field suggestions.
2. Compare every line with the original scan, correct OCR, and explicitly mark each of the four fields or `Other`. Submit the review. Revisions are append-only; retraining uses the latest review of each scan.
3. The API automatically fits a jurisdiction-specific candidate from the public training split plus that jurisdiction's reviewed lines. It compares the candidate against the frozen public holdout. Promotion requires no drop in macro F1 or per-field recall; rejected candidates leave the current model in place. The response reports `promoted`, `rejected`, `waiting_for_public_annotations`, or `training_failed`.
4. The model only supplies suggestions. It never writes an inferred FIR field, suspect identity, or relationship to the case graph. A model update is not a police deployment approval.

Access to the scan and review follows case authorization; reviews are under case row-level security. Training uses only reviews from the same jurisdiction. The public model and each jurisdiction model are stored under the ignored, mounted uploads directory. Dataset source hash and local metrics are recorded. The current public holdout does **not** measure false positives on unrelated lines. A separately labelled collection of complete FIR scans, including non-field lines and poor OCR, is required before claiming usable extraction precision or enabling automatic filing.
