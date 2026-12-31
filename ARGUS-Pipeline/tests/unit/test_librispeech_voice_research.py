"""A voice pilot must not leak speakers between calibration and test."""

from pathlib import Path

from scripts import run_librispeech_voice_research as pilot


def test_selection_and_pairs_are_identity_disjoint(tmp_path: Path, monkeypatch):
    for speaker in range(10):
        for chapter in ("chapter-a", "chapter-b"):
            folder = tmp_path / f"speaker-{speaker}" / chapter
            folder.mkdir(parents=True)
            for clip in range(3):
                (folder / f"{speaker}-{chapter}-{clip}.flac").touch()
    selected = pilot.select_files(tmp_path, 2)
    assert len(selected) == 40
    calibration = {row["speaker"] for row in selected if row["split"] == "calibration"}
    test = {row["speaker"] for row in selected if row["split"] == "test"}
    assert calibration and test and not calibration & test
    monkeypatch.setattr(pilot.np, "dot", lambda a, b: sum(x * y for x, y in zip(a, b)), raising=False)
    embedded = [{**row, "id": row["path"].stem, "embedding": (1.0, 0.0)}
                for row in selected]
    pairs = pilot.score_rows(embedded)
    assert pairs
    assert all(row["probe_subject_id"] in calibration and row["gallery_subject_id"] in calibration
               if row["split"] == "calibration" else
               row["probe_subject_id"] in test and row["gallery_subject_id"] in test for row in pairs)
    # Each speaker has two clips in each of two chapters: exactly four
    # cross-chapter genuine comparisons, never the same-chapter pairs.
    genuine = [row for row in pairs if row["probe_subject_id"] == row["gallery_subject_id"]]
    assert len(genuine) == 4 * 10
