#!/usr/bin/env python3
"""Ask a vision model what each candidate of the PlanetScope trial shows.

    python planet_boats_ask.py OUT_DIR MODEL_DIR [EXAMPLES.json]

A comparison for scripts/planet_boats.py, which judges candidates by rules. This asks
the model the Sentinel-2 count uses (Qwen3-VL-8B, on the cluster's GPU, through vLLM:
the cluster repository's boats-classify.py) about the same pictures. It runs on the
cluster's gpu partition with the llm module loaded, not on the web server and not in
the tests.

Reads OUT_DIR/candidates.json and OUT_DIR/chips/<id>.png, as planet_boats.py scan
writes them. Writes OUT_DIR/labels-model.jsonl, one line a candidate and a way of
asking: {"id", "asked", "kind", "moving"}. Each candidate is asked twice over: with no
examples ("plain"), and, when EXAMPLES.json is given, after being shown its pictures
with their answers ("shown"). EXAMPLES.json is a list of {"id", "kind", "moving"};
the examples themselves are not asked about in that round.

The pictures are cut from files ordered from Planet. OUT_DIR on the cluster must be
private storage, never the public results container (docs/boats.md).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

KIND_QUESTION = (
    "This is a satellite picture of the sea, 192 metres across, with 3 metre pixels shown as "
    "squares. Look only at the object in the exact centre. Is it a BOAT (a bright white spot a "
    "few pixels across, or a bright spot at the head of a pale wake), LAND (a rock, an islet, a "
    "sandbank, a beach or the shore: larger, and brown, green or sand-coloured), GLINT (a faint "
    "pale streak or patch on the water with no bright spot in it: sunlight on rough water, or a "
    "breaking wave), or OTHER? Answer with one word: BOAT, LAND, GLINT or OTHER."
)
MOVING_QUESTION = (
    "This is a satellite picture of the sea, 192 metres across, with 3 metre pixels shown as "
    "squares. There is a boat in the exact centre. Is it MOVING (a pale wake trails from it, or "
    "it has a coloured fringe at one end) or STILL (a compact spot with no wake)? Answer with "
    "one word: MOVING or STILL."
)
KINDS = ("BOAT", "LAND", "GLINT", "OTHER")
MOVES = ("MOVING", "STILL")
BATCH = 32


def pick(answer: str, names: tuple[str, ...]) -> str:
    """The first of names found in the model's answer, or UNCLEAR."""
    answer = answer.strip().upper()
    return next((name for name in names if name in answer), "UNCLEAR")


def turns(question: str, examples: list[tuple[object, str]], image: object) -> list[dict]:
    """One conversation: each example as an earlier turn with its answer, then the question."""
    messages = []
    for shown, label in examples:
        messages += [
            {
                "role": "user",
                "content": [
                    {"type": "image_pil", "image_pil": shown},
                    {"type": "text", "text": question},
                ],
            },
            {"role": "assistant", "content": label},
        ]
    messages.append(
        {
            "role": "user",
            "content": [
                {"type": "image_pil", "image_pil": image},
                {"type": "text", "text": question},
            ],
        }
    )
    return messages


def main(out_dir: str, model_dir: str, examples_path: str | None) -> None:
    from PIL import Image
    from vllm import LLM, SamplingParams

    out = Path(out_dir)
    ids = [c["id"] for c in json.loads((out / "candidates.json").read_text())["candidates"]]
    examples = json.loads(Path(examples_path).read_text()) if examples_path else []

    def image(candidate_id: str):
        return Image.open(out / "chips" / f"{candidate_id}.png").convert("RGB")

    llm = LLM(
        model=model_dir,
        max_model_len=8192,
        gpu_memory_utilization=0.85,
        limit_mm_per_prompt={"image": len(examples) + 1},
    )
    params = SamplingParams(temperature=0.0, max_tokens=4)

    def ask(question: str, shown: list[tuple[object, str]], asked: list[str]) -> list[str]:
        answers = []
        for start in range(0, len(asked), BATCH):
            batch = asked[start : start + BATCH]
            messages = [turns(question, shown, image(i)) for i in batch]
            answers += [r.outputs[0].text for r in llm.chat(messages, params, use_tqdm=False)]
            print(f"  {start + len(batch)} of {len(asked)}", flush=True)
        return answers

    rounds = [("plain", [], ids)]
    if examples:
        rounds.append(("shown", examples, [i for i in ids if i not in {e["id"] for e in examples}]))
    with (out / "labels-model.jsonl").open("w") as log:
        for name, shown, asked in rounds:
            print(f"{name}: {len(asked)} pictures, {len(shown)} examples", flush=True)
            kind_shown = [(image(e["id"]), e["kind"]) for e in shown]
            kinds = [pick(a, KINDS) for a in ask(KIND_QUESTION, kind_shown, asked)]
            boats = [i for i, kind in zip(asked, kinds, strict=True) if kind == "BOAT"]
            move_shown = [(image(e["id"]), e["moving"]) for e in shown if e.get("moving")]
            moves = dict(
                zip(
                    boats,
                    (pick(a, MOVES) for a in ask(MOVING_QUESTION, move_shown, boats)),
                    strict=True,
                )
            )
            for candidate_id, kind in zip(asked, kinds, strict=True):
                row = {
                    "id": candidate_id,
                    "asked": name,
                    "kind": kind,
                    "moving": moves.get(candidate_id),
                }
                log.write(json.dumps(row) + "\n")
            log.flush()


if __name__ == "__main__":
    if len(sys.argv) not in (3, 4):
        raise SystemExit(__doc__)
    main(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) == 4 else None)
