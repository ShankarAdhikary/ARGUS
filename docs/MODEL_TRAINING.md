# Public data model experiment

ARGUS can train a Hindi person, location and organization tagger from [HiNER](https://github.com/cfiltnlp/HiNER). HiNER is manually annotated text collected from Indian government pages and released under CC BY-SA 4.0. It is **not** a corpus of FIRs. This experiment measures general Hindi entity recognition; it does not establish accuracy on FIRs. Credit: Murthy et al., *HiNER: A Large Hindi Named Entity Recognition Dataset*, LREC 2022.

The existing production path uses a pretrained IndicNER model for Hindi, a validated phone number rule, and an optional hosted LLM for candidate extraction. This trained CRF is an offline experiment and is not automatically enabled in the API. Do not replace the current extractor until it beats the existing path on an independently labelled FIR holdout.

## Reproduce

```bash
git clone --depth 1 https://github.com/cfiltnlp/HiNER.git /tmp/argus-hiner-public
python -m venv --system-site-packages /tmp/argus-train-venv
/tmp/argus-train-venv/bin/pip install -r ARGUS-Pipeline/requirements-training.txt
/tmp/argus-train-venv/bin/python ARGUS-Pipeline/scripts/train_hiner_crf.py \
  --dataset /tmp/argus-hiner-public/data/collapsed
```

The script uses the source train, validation and test splits. By default it trains on 10,000 train sentences and evaluates 1,000 validation plus 2,000 test sentences. `--max-train`, `--max-validation`, `--max-test` and `--iterations` control these limits. The model and JSON metrics are written to ignored `ARGUS-Pipeline/uploads/models/`. Source SHA-256 hashes, counts, license, scope and limitations are recorded in the metrics file. No raw training sentence is added to this repository.

The local run trained on 10,000 sentences. After excluding five test sentences that exactly overlapped earlier splits, the 1,995 sentence test set gave entity span precision **0.8946**, recall **0.8438**, and F1 **0.8685**. These figures measure HiNER only. The exact report is in `ARGUS-Pipeline/uploads/models/hiner-crf.json` on this machine.

To inspect a text prediction without changing the API:

```bash
/tmp/argus-train-venv/bin/python - <<'PY'
import sys
sys.path.insert(0, 'ARGUS-Pipeline')
from hiner_crf import load_model, predict_entities
model = load_model('ARGUS-Pipeline/uploads/models/hiner-crf.pkl')
print(predict_entities('राहुल शर्मा दिल्ली में रहते हैं।', model))
PY
```

Only load a model artifact from a trusted local training run; Python pickle can execute code when loading. The model identifies entity spans, not whether a person is an accused, victim or witness. Phone numbers, legal sections, dates, FIR identifiers, relationships, English text, scanned document OCR and role assignment remain outside this model's scope.

## Before FIR deployment

Build a separate, reviewed FIR dataset with source text, language, document ID and exact character offsets for each expected entity. Labels should distinguish person roles only if annotators can determine them from explicit text. Split by case or source document, never by sentence from the same case. Keep raw FIRs and model outputs in access controlled storage, not Git. Measure person, phone, place and legal section precision and recall by language, document type and OCR quality. Review false positives, especially person identity links. An independent FIR holdout is required before deployment.
