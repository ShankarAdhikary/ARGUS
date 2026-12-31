"""Train the four-field FIR suggestion baseline from the ICDAR 2023 annotations."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fir_field_model import train_public  # noqa: E402


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--annotations", type=Path, required=True, help="FIR_details.json from the official repository")
    args = parser.parse_args()
    print(json.dumps(train_public(args.annotations), indent=2))
