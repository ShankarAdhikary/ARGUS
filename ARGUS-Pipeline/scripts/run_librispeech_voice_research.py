"""Offline, non-operational ECAPA pilot on LibriSpeech dev-clean.

The official archive must be supplied/extracted by the researcher. No service
threshold or calibration file is written. Speakers are disjoint across the
calibration and test partitions; genuine trials cross audiobook chapters.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from collections import defaultdict
from itertools import combinations
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OFFICIAL_DEV_CLEAN_MD5 = "42e2234ba48799c1f50f24a7926300a1"

import voiceprint  # noqa: E402
from evalstats import eer_of  # noqa: E402
from scripts import evaluate_biometric_scores as score_audit  # noqa: E402
from scripts.evaluate_voiceprint import bootstrap_ci  # noqa: E402


def select_files(root: Path, clips_per_chapter: int) -> list[dict]:
    chapters: dict[str, dict[str, list[Path]]] = defaultdict(lambda: defaultdict(list))
    for path in sorted(root.glob("*/*/*.flac")):
        speaker, chapter = path.parts[-3:-1]
        chapters[speaker][chapter].append(path)
    selected = []
    for speaker, groups in sorted(chapters.items()):
        if len(groups) < 2:
            continue
        # A stable split avoids the exact same speaker appearing in threshold
        # selection and its held-out test, even on repeated runs.
        split = "calibration" if int(hashlib.sha256(speaker.encode()).hexdigest()[:8], 16) % 2 == 0 else "test"
        for chapter in sorted(groups)[:2]:
            for path in groups[chapter][:clips_per_chapter]:
                selected.append({"path": path, "speaker": speaker, "chapter": chapter, "split": split})
    return selected


def score_rows(embedded: list[dict]) -> list[dict]:
    rows = []
    for split in ("calibration", "test"):
        items = [row for row in embedded if row["split"] == split]
        for probe, gallery in combinations(items, 2):
            if probe["speaker"] == gallery["speaker"] and probe["chapter"] == gallery["chapter"]:
                continue
            rows.append({"modality": "voice", "split": split,
                         "probe_id": probe["id"], "gallery_id": gallery["id"],
                         "probe_subject_id": probe["speaker"], "gallery_subject_id": gallery["speaker"],
                         "score": float(np.dot(probe["embedding"], gallery["embedding"]))})
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path, help="Extracted LibriSpeech/dev-clean directory")
    parser.add_argument("--archive", required=True, type=Path, help="Official dev-clean.tar.gz, verified before evaluation")
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--clips-per-chapter", type=int, default=3)
    parser.add_argument("--bootstrap", type=int, default=100, help="Speaker-level EER bootstrap replicates")
    args = parser.parse_args()
    if not 1 <= args.clips_per_chapter <= 20:
        parser.error("--clips-per-chapter must be 1..20")
    if args.bootstrap < 0 or args.bootstrap > 1000:
        parser.error("--bootstrap must be 0..1000")
    with args.archive.open("rb") as stream:
        archive_md5 = hashlib.file_digest(stream, "md5").hexdigest()
    if archive_md5 != OFFICIAL_DEV_CLEAN_MD5:
        parser.error("LibriSpeech dev-clean archive MD5 does not match the official OpenSLR checksum")
    selected = select_files(args.root, args.clips_per_chapter)
    if not selected:
        parser.error("No speakers with two chapters were found under --root")
    engine = voiceprint.SpeechBrainEngine()
    embedded, rejected = [], []
    for index, item in enumerate(selected, 1):
        try:
            wave = voiceprint.decode_audio(item["path"].read_bytes(), ".flac")
            quality = voiceprint.channel_quality(wave)
            if not quality["passed"]:
                rejected.append({"id": item["path"].stem, "reason": quality["reason"]})
                continue
            embedded.append({**item, "id": item["path"].stem, "embedding": engine.embed(wave)})
        except (OSError, voiceprint.UnreadableAudioError, NotImplementedError) as exc:
            rejected.append({"id": item["path"].stem, "reason": str(exc)[:160]})
        if index % 25 == 0:
            print(f"embedded {len(embedded)}/{index} clips", flush=True)
    if len(embedded) < 4:
        raise SystemExit("Too few usable clips for a pilot")
    rows = score_rows(embedded)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    csv_path = args.output_dir / "librispeech_voice_scores.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=["modality", "split", "probe_id", "gallery_id",
                                                    "probe_subject_id", "gallery_subject_id", "score"])
        writer.writeheader()
        writer.writerows(rows)
    parsed, checksum = score_audit.load_scores(csv_path)
    audited = score_audit.analyse(parsed)["voice"]
    split_stats = {}
    for split in ("calibration", "test"):
        group = [r for r in rows if r["split"] == split]
        genuine = np.asarray([r["score"] for r in group if r["probe_subject_id"] == r["gallery_subject_id"]])
        impostor = np.asarray([r["score"] for r in group if r["probe_subject_id"] != r["gallery_subject_id"]])
        eer, _ = eer_of(genuine, impostor)
        split_stats[split] = {"speakers": len({r["speaker"] for r in embedded if r["split"] == split}),
                              "clips": sum(r["split"] == split for r in embedded),
                              "genuine_pairs": len(genuine), "impostor_pairs": len(impostor),
                              "exploratory_eer": None if np.isnan(eer) else round(float(eer), 5)}
        subset = [r for r in embedded if r["split"] == split]
        if args.bootstrap and len(subset) >= 4:
            split_stats[split]["speaker_bootstrap"] = bootstrap_ci(
                np.vstack([r["embedding"] for r in subset]),
                [{"speaker_id": r["speaker"], "session": r["chapter"]} for r in subset],
                args.bootstrap)
    report = {"dataset": "LibriSpeech dev-clean", "dataset_url": "https://www.openslr.org/12",
              "dataset_license": "CC BY 4.0", "archive_md5": archive_md5,
              "model_id": engine.model_id, "clips_per_chapter": args.clips_per_chapter,
              "selected_clips": len(selected), "usable_clips": len(embedded), "rejected_clips": len(rejected),
              "splits": split_stats, "score_csv_sha256": checksum, "target_1_in_10000_audit": audited,
              "limitations": ["Read English audiobook speech only; no Hindi, regional language, telephone channel, or crime-scene audio.",
                              "Repeated pairs share speakers and are statistically dependent.",
                              "No threshold is deployed from this pilot; the 1-in-10,000 target requires more independent data."]}
    (args.output_dir / "librispeech_voice_report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    lines = ["# LibriSpeech voice research pilot", "", "Source: https://www.openslr.org/12 (CC BY 4.0)",
             f"Archive MD5: `{archive_md5}`", f"Model: `{engine.model_id}`", "",
             "| Split | Speakers | Clips | Genuine pairs | Impostor pairs | Exploratory EER | Speaker-bootstrap 95% CI |",
             "|---|---:|---:|---:|---:|---:|---:|"]
    for split, values in split_stats.items():
        interval = values.get("speaker_bootstrap", {}).get("eer_95ci")
        lines.append(f"| {split} | {values['speakers']} | {values['clips']} | {values['genuine_pairs']} | "
                     f"{values['impostor_pairs']} | {values['exploratory_eer'] if values['exploratory_eer'] is not None else '—'} | "
                     f"{interval if interval is not None else '—'} |")
    lines += ["", f"**1-in-10,000 audit:** {audited['status']}. {audited.get('reason', '')}", "",
              "This is read English audiobook speech on a direct channel. It does not validate Hindi, regional languages,",
              "telephone intercepts, forensic audio, or a police gallery. Pairs sharing speakers are dependent.",
              "No live matching threshold was written or enabled.", ""]
    (args.output_dir / "librispeech_voice_report.md").write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps({"usable_clips": report["usable_clips"], "splits": split_stats,
                      "target_status": audited["status"], "report": str(args.output_dir / 'librispeech_voice_report.json')}, indent=2))


if __name__ == "__main__":
    main()
