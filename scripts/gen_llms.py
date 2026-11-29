"""
scripts/gen_llms.py
-------------------
Fills the generated blocks of `topo/llms.txt`, the short entry point for a model
that has never seen topo. The prose around the blocks is written by hand; the
blocks are read from the code and from `topo/LLM.md`, so they cannot go stale:

    signatures  the real signature of each name in NAMES (inspect)
    types       the fields and properties of the main domain types
    sections    every heading of topo/LLM.md with its line range and size

Usage::

    python scripts/gen_llms.py            # rewrites the blocks in topo/llms.txt
    python scripts/gen_llms.py --check    # exit 1 if a block is stale or topo/llms.txt is over MAX_BYTES
"""

import dataclasses
import inspect
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import topo  # noqa: E402
import topo_dxf  # noqa: E402

LLMS = ROOT / "topo" / "llms.txt"
LLM_MD = ROOT / "topo" / "LLM.md"

# The whole point of llms.txt is to cost little in a model's context: every
# turn of a session carries it. LLM.md weighs ~64 KB (~19k tokens).
MAX_BYTES = 12_000

NAMES = [
    ("topo_dxf.load_dxf", topo_dxf.load_dxf),
    ("topo.load_geometry", topo.load_geometry),
    ("topo.load_segments", topo.load_segments),
    ("topo.validate_document", topo.validate_document),
    ("topo.heal", topo.heal),
    ("Network.faces", topo.Network.faces),
    ("Network.outlines", topo.Network.outlines),
    ("topo.split", topo.split),
    ("topo.anchor_texts", topo.anchor_texts),
    ("Result.promote", topo.Result.promote),
    ("topo_dxf.to_dxf", topo_dxf.to_dxf),
    ("topo.save_json", topo.save_json),
    ("topo.name_rules", topo.name_rules),
    ("topo.RoleRule", topo.RoleRule),
    ("topo.non_contour_candidates", topo.non_contour_candidates),
    ("topo.geometry.contour_shape", topo.geometry.contour_shape),
    ("topo.geometry.gap", topo.geometry.gap),
    ("topo.to_shapely", topo.to_shapely),
]

TYPES = [topo.Document, topo.Network, topo.Result, topo.Cluster, topo.Contour, topo.model.Edge, topo.model.Text]


def _signature(func) -> str:
    """The signature without type hints: names, defaults, `*` and the return type."""
    sig = inspect.signature(func)
    params = []
    star_done = False
    for p in sig.parameters.values():
        if p.name == "self":
            continue
        if p.kind is p.KEYWORD_ONLY and not star_done:
            params.append("*")
            star_done = True
        if p.kind is p.VAR_POSITIONAL:
            star_done = True
            params.append(f"*{p.name}")
            continue
        if p.kind is p.VAR_KEYWORD:
            params.append(f"**{p.name}")
            continue
        params.append(p.name if p.default is p.empty else f"{p.name}={p.default!r}")
    ret = ""
    if sig.return_annotation is not sig.empty and not inspect.isclass(func):
        ann = sig.return_annotation
        ann = ann.__name__ if inspect.isclass(ann) else str(ann).strip("'\"").replace("'", "")
        ret = " -> " + ann
    return f"({', '.join(params)}){ret}"


def _members(cls) -> str:
    fields = [f.name for f in dataclasses.fields(cls)] if dataclasses.is_dataclass(cls) else []
    props = [n for n, v in inspect.getmembers(cls) if isinstance(v, property) and n not in fields]
    methods = [n for n, v in vars(cls).items() if inspect.isfunction(v) and n not in fields]
    names = [n for n in fields + props if not n.startswith("_")]
    names += [f"{n}()" for n in methods if not n.startswith("_")]
    return ", ".join(names)


def _sections() -> list[str]:
    lines = LLM_MD.read_text(encoding="utf-8").splitlines()
    heads, fence = [], False
    for i, line in enumerate(lines, 1):
        if line.startswith("```"):
            fence = not fence
        elif not fence and re.match(r"#{2,3} ", line):
            heads.append((i, line.lstrip("#").strip(), line.startswith("###")))
    out = []
    for k, (start, title, sub) in enumerate(heads):
        end = heads[k + 1][0] - 1 if k + 1 < len(heads) else len(lines)
        size = sum(len(lines[j - 1].encode("utf-8")) + 1 for j in range(start, end + 1))
        out.append(f"{'  ' if sub else ''}- {start}-{end} ({size / 1000:.1f} KB) {title}")
    return out


def blocks() -> dict[str, str]:
    return {
        "signatures": "\n".join(f"{name}{_signature(func)}" for name, func in NAMES),
        "types": "\n".join(f"{cls.__name__}: {_members(cls)}" for cls in TYPES),
        "sections": "\n".join(_sections()),
    }


def render(text: str) -> str:
    for name, body in blocks().items():
        pattern = re.compile(rf"(<!-- gen:{name} -->\n).*?(<!-- /gen:{name} -->)", re.S)
        if not pattern.search(text):
            raise SystemExit(f"llms.txt: block gen:{name} missing")
        text = pattern.sub(lambda m: m.group(1) + body + "\n" + m.group(2), text)
    return text


def main() -> int:
    current = LLMS.read_text(encoding="utf-8")
    fresh = render(current)
    size = len(fresh.encode("utf-8"))
    if "--check" in sys.argv:
        problems = []
        if fresh != current:
            problems.append("llms.txt is stale: run python scripts/gen_llms.py")
        if size > MAX_BYTES:
            problems.append(f"llms.txt is {size} bytes, over MAX_BYTES = {MAX_BYTES}")
        print("\n".join(problems) or f"llms.txt up to date, {size} bytes")
        return 1 if problems else 0
    LLMS.write_text(fresh, encoding="utf-8", newline="\n")
    print(f"llms.txt written, {size} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
