"""Build the optional historical evaluation dataset. Requires external services."""
import asyncio
import json
from pathlib import Path

OUTPUT_PATH = Path(__file__).parent / "questions" / "question_dataset.json"


async def make_dataset():
    from . import dataset, dataset_multi_hop

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    dataset.main()
    await dataset_multi_hop.main()
    rows = []
    for source in (dataset.OUTPUT_PATH, dataset_multi_hop.OUTPUT_PATH):
        rows.extend(json.loads(source.read_text(encoding="utf-8")))
    OUTPUT_PATH.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    asyncio.run(make_dataset())
