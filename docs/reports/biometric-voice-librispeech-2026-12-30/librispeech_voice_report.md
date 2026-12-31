# LibriSpeech voice research pilot

Source: https://www.openslr.org/12 (CC BY 4.0)
Archive MD5: `42e2234ba48799c1f50f24a7926300a1`
Model: `speechbrain/spkrec-ecapa-voxceleb`

| Split | Speakers | Clips | Genuine pairs | Impostor pairs | Exploratory EER | Speaker-bootstrap 95% CI |
|---|---:|---:|---:|---:|---:|---:|
| calibration | 18 | 82 | 98 | 3160 | 0.02844 | [0.0359, 0.1146] |
| test | 13 | 65 | 84 | 1940 | 0.05708 | [0.0455, 0.1683] |

**1-in-10,000 audit:** insufficient_data. Need at least 100000 calibration impostor scores, calibration genuine scores, and both test classes.

This is read English audiobook speech on a direct channel. It does not validate Hindi, regional languages,
telephone intercepts, forensic audio, or a police gallery. Pairs sharing speakers are dependent.
No live matching threshold was written or enabled.
