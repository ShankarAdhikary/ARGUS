"""Build the fixed, synthetic Phase 1 label set. No service or model is used.

The lexicon and templates below are authored fixtures, not sampled case data.
Identity groups 40-49 are the reserved holdout; evaluation never tunes on them.
"""

from __future__ import annotations

import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1] / "data" / "evaluation"
GIVEN = [
    ("Ramesh", "रमेश", "Rameshh"), ("Rajesh", "राजेश", "Rajeshh"),
    ("Suresh", "सुरेश", "Sureshh"), ("Sunesh", "सुनेश", "Suneesh"),
    ("Amit", "अमित", "Amitt"), ("Amita", "अमिता", "Amitaa"),
    ("Ravi", "रवि", "Ravii"), ("Rani", "रानी", "Ranii"),
    ("Kiran", "किरण", "Kiraan"), ("Karan", "करण", "Karann"),
]
SURNAMES = [("Kumar", "कुमार"), ("Das", "दास"), ("Sen", "सेन"), ("Roy", "रॉय"), ("Singh", "सिंह")]
SECTIONS = [("IPC", "420", "IPC 420", "भा.द.वि. धारा ४२०"),
            ("IPC", "354D", "section 354D IPC", "धारा ३५४D भा.द.वि."),
            ("BNS", "78", "section 78 BNS", "भारतीय न्याय संहिता धारा ७८"),
            ("BNS", "303", "BNS 303", "धारा ३०३ बी.एन.एस.")]
DEV_DIGITS = str.maketrans("0123456789", "०१२३४५६७८९")


def make_records() -> tuple[list[dict], list[dict]]:
    firs, pairs = [], []
    for identity in range(50):
        given, hindi_given, alias = GIVEN[identity % 10]
        surname, hindi_surname = SURNAMES[identity // 10]
        full, hindi, alias_full = f"{given} {surname}", f"{hindi_given} {hindi_surname}", f"{alias} {surname}"
        section = SECTIONS[identity % len(SECTIONS)]
        phone = f"9{identity + 100000000:09d}"
        account = f"80{identity + 1000000000:010d}"
        split = "holdout" if identity >= 40 else "development"
        names = {"english": full, "hindi": hindi, "mixed": alias_full}
        for language in ("english", "hindi", "mixed"):
            fir_id = f"SYN-{identity:03d}-{language[:2].upper()}"
            if language == "english":
                lines = [f"FIR {fir_id}: fictional training report.",
                         f"Accused: {full}, also known as {alias_full}.",
                         f"Phone {phone}; bank account {account}.",
                         f"Alleged section: {section[2]}."]
                persons = [full, alias_full]
            elif language == "hindi":
                lines = [f"एफआईआर {fir_id}: काल्पनिक प्रशिक्षण रिपोर्ट।",
                         f"आरोपी: {hindi}।",
                         f"फोन {phone.translate(DEV_DIGITS)}; बैंक खाता {account.translate(DEV_DIGITS)}।",
                         f"लागू {section[3]}।"]
                persons = [hindi]
            else:
                lines = [f"FIR {fir_id}: काल्पनिक training report.",
                         f"आरोपी / Suspect: {alias_full}, alias {full}.",
                         f"मोबाइल {phone}; account {account}.",
                         f"धारा / {section[2]}."]
                persons = [alias_full, full]
            firs.append({"id": fir_id, "split": split, "language": language,
                         "person_id": f"P{identity:03d}", "text": "\n".join(lines),
                         "gold": {"person": persons, "phone": [phone], "account": [account],
                                  "legal_section": [{"act": section[0], "section": section[1]}]}})
        other = identity ^ 1  # a distinct, deliberately similar given name with the same surname
        other_given = GIVEN[other % 10][0]
        other_full = f"{other_given} {surname}"
        for language in ("english", "hindi", "mixed"):
            pairs.append({"id": f"PAIR-{identity:03d}-{language}-same", "split": split,
                          "language": language, "query": names[language],
                          "candidate": names["mixed" if language == "english" else "english"],
                          "same_person": True})
            pairs.append({"id": f"PAIR-{identity:03d}-{language}-different", "split": split,
                          "language": language, "query": names[language],
                          "candidate": other_full, "same_person": False})
    return firs, pairs


def main() -> None:
    ROOT.mkdir(parents=True, exist_ok=True)
    firs, pairs = make_records()
    for name, rows in (("firs.jsonl", firs), ("name_pairs.jsonl", pairs)):
        (ROOT / name).write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
    print(f"Wrote {len(firs)} FIRs and {len(pairs)} labelled name pairs to {ROOT}")


if __name__ == "__main__":
    main()
