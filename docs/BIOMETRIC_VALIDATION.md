# Four-modality biometric validation

**Requested operating target:** at most one false match in 10,000 pairwise impostor comparisons (FMR <= 0.0001). This is a target, not a measured result. A one-to-many search also needs its own false-positive identification rate (FPIR), which generally depends on gallery size. A returned candidate remains an investigative lead requiring human and forensic review.

## Current release gate

| Modality | Existing implementation | Current gate |
|---|---|---|
| Fingerprint | SourceAFIS JVM engine, rolled/latent upload, quality check, scoped enrolment/search | Engine available locally; no real-print calibration file; latent performance unvalidated |
| Face | ArcFace/RetinaFace embedding and FAISS gallery | Fixed legacy similarity cutoff is not calibrated; no held-out report; do not claim the 1-in-10,000 target |
| Voice | SpeechBrain ECAPA-TDNN index and evaluation script | Endpoints remain off until an approved calibration; telephone-channel and language testing required |
| Iris | No implementation | No API, model, gallery, quality gate, or evaluation exists |

No mode should be described as operationally validated merely because its package imports or a synthetic unit test passes.

## Source candidates and access

Use only data whose terms permit the specific research and deployment use. Keep originals outside Git (the local `ARGUS-Pipeline/data/biometric-evaluation/` directory is ignored) and record dataset version, download date, terms, hashes, collection device, and provenance.

- [NIST SD 301](https://www.nist.gov/itl/iad/btg/nist-special-database-301) includes linked face and iris images and fingerprints. [NIST SD 302](https://www.nist.gov/itl/iad/btg/nist-special-database-302) includes rolled, plain, and latent fingerprints. Both require a dataset request and acceptance of terms before download; an ARGUS maintainer cannot accept those terms for an agency.
- [LibriSpeech](https://www.openslr.org/12) provides downloadable speaker-labelled read English speech under CC BY 4.0. Its `train-clean-100`, `dev-other`, and `test-other` archives can support an initial voice research benchmark, subject to confirming speaker-disjoint splits. Read English speech does not validate Hindi or regional-language, telephone, noisy, or forensic voice searches.
- The smaller official `dev-clean` archive can be evaluated with [`run_librispeech_voice_research.py`](../ARGUS-Pipeline/scripts/run_librispeech_voice_research.py). It keeps speakers disjoint across calibration and test partitions, counts genuine trials only across chapters, writes score-level and EER reports, and never produces a live voice calibration file. This is an exploratory benchmark, not evidence for the 1-in-10,000 target.
- The 2026-12-30 [LibriSpeech voice pilot report](reports/biometric-voice-librispeech-2026-12-30/librispeech_voice_report.md) used the official `dev-clean` archive (MD5 `42e2234ba48799c1f50f24a7926300a1`) with SpeechBrain ECAPA. Of 186 selected clips, 147 passed the existing quality gate. The held-out split had 13 speakers, 65 clips, 84 genuine cross-chapter pairs, and 1,940 impostor pairs. Exploratory EER was 0.05708 (5.708%). The target audit returned `insufficient_data`: only 3,160 calibration impostor pairs were available against the minimum 100,000 required by the evaluation gate. This is a public research result, not operational accuracy; no threshold was changed.
- The [VoxCeleb1 official page](https://www.robots.ox.ac.uk/~vgg/data/voxceleb/vox1.html) states that its audio is no longer available there. Do not assume a current official download is available.
- [CASIA-IrisV4](https://hycasia.github.io/dataset/casia-irisv4/) is released for research and education with redistribution restrictions. Do not treat that availability as permission for police operational training or deployment.
- The CASIA page currently points to `biometrics.idealtest.org`; that host did not resolve from this workspace during the 2026-12-30 access check. Use an authorized copy from the publisher if the site becomes available; do not substitute an unverified redistributed archive.
- [Open IRIS](https://github.com/worldcoin/open-iris) is a published iris inference pipeline; its MIT code license is separate from the rights to any evaluation dataset and from validation of a local iris scanner.

## Evaluation procedure

1. Freeze each matcher, preprocessing, model weights, input format, and gallery size before scoring. Training data, threshold-calibration subjects, and final-test subjects must be disjoint. Separate recording/capture sessions where practical.
2. Score genuine and impostor comparisons from the permitted dataset. Run [`evaluate_biometric_scores.py`](../ARGUS-Pipeline/scripts/evaluate_biometric_scores.py) on a CSV with `modality,split,probe_id,gallery_id,probe_subject_id,gallery_subject_id,score`. It rejects overlapping subjects across calibration and test splits. It uses only calibration scores to choose a threshold and reports held-out FMR, a 95% upper bound, and FNMR. Add `--complete-gallery` to report open-set FPIR only when every test probe was compared with its entire gallery.
3. At the requested 0.0001 target, require at least 100,000 calibration impostor comparisons for threshold selection. Even **zero** false matches in the held-out set needs roughly 30,000 independent impostor comparisons for a simple 95% upper bound below 0.0001. Repeated pairs involving the same people are correlated, so also report subject-level uncertainty; a large pair count alone is not proof.
4. Report errors by input quality, device, capture mode, gallery size, language/channel for voice, and relevant demographic groups where the dataset supports reliable analysis. Publish false nonmatches and refusal rates alongside false matches. For fingerprints, report rolled and genuine crime-scene latent lifts separately.
5. Re-run the frozen threshold on an agency-approved test set from the actual devices and operational conditions before enabling identification decisions in a police environment. Have an independent examiner review errors and sign off.

The score report is an audit tool, **not model training**. Existing fingerprint and voice evaluation scripts can produce modality-specific research analyses. Face needs a calibrated evaluation pipeline, and iris requires a model integration, capture-quality controls, storage, API authorization, and tests before an operational release can be built.
