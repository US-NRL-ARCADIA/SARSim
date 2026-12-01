"""Export the complete mission catalog as standalone, editable JSON."""
import argparse
import json
from pathlib import Path

from src.utils.bundled_scenarios import mission_keys, read_mission


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=Path("build/scenarios"))
    output = parser.parse_args().output_dir
    output.mkdir(parents=True, exist_ok=True)
    for key in mission_keys():
        (output / Path(key).name).write_text(json.dumps(read_mission(key), indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
