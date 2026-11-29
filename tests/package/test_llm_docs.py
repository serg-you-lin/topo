# tests/package/test_llm_docs.py
"""topo/LLM.md, topo/llms.txt and docs/API.md say what the code does: every name exists, every signature matches."""

import inspect
import math
import re
import unittest
import warnings

import topo
import topo_dxf
from tests.paths import PROJECT_ROOT
from tests.invariants import all_codes

with warnings.catch_warnings():
    warnings.simplefilter("ignore")
    import topo_pdf

LLM_MD = PROJECT_ROOT / "topo" / "LLM.md"
LLMS = PROJECT_ROOT / "topo" / "llms.txt"
API_MD = PROJECT_ROOT / "docs" / "API.md"

# Names the documents write on purpose as wrong, to say "never this".
NEGATIVE = {"topo.contour_shape"}


def _resolve(name: str):
    """The object a documented name stands for, or None. A bare name is looked up in topo, topo.experimental, topo.model."""
    roots = {"topo": topo, "topo_dxf": topo_dxf, "topo_pdf": topo_pdf,
             # the variable names the examples use for topo's objects
             "fg": topo.geometry, "result": topo.Result, "cluster": topo.Cluster, "s": topo.primitives.CircleSeg}
    head, _, rest = name.partition(".")
    if name.startswith("cluster.overlay."):
        candidates = [(topo.Overlay, name.removeprefix("cluster.overlay."))]
    elif head in roots and rest:
        candidates = [(roots[head], rest)]
    else:
        candidates = [(space, name) for space in (topo, topo.experimental, topo.model, topo.geometry,
                                                  topo.primitives, topo_dxf, topo.Network, topo.Result,
                                                  topo.primitives.CircleSeg, topo.primitives.ClothoidSeg)]
    for obj, path in candidates:
        for part in filter(None, path.split(".")):
            obj = getattr(obj, part, None)
            if obj is None:
                break
        else:
            return obj
    return None


def _rows():
    """(names, signature cell) for every table row of LLM.md whose first cell names something."""
    for line in LLM_MD.read_text(encoding="utf-8").splitlines():
        if not line.startswith("| `"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        names = re.findall(r"`([\w.]+)`", cells[0])
        # a "a.b / c / d" cell: the bare names after the first share its prefix
        prefix = names[0].rpartition(".")[0] if names else ""
        names = [names[0]] + [n if "." in n or not prefix else f"{prefix}.{n}" for n in names[1:]]
        signature = next((c for c in cells[1:] if c.startswith("`(")), None)
        yield names, signature


def _documented_params(cell: str) -> list[str]:
    """The parameters of a `(a, *, b=1) -> X` cell, split at the top level only."""
    body = cell.strip("`").split("`")[0][1:]
    depth, current, out = 0, "", []
    for ch in body:
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            if depth == 0:
                break
            depth -= 1
        if ch == "," and depth == 0:
            out.append(current.strip())
            current = ""
        else:
            current += ch
    if current.strip():
        out.append(current.strip())
    return out


def _code_params(func) -> list[tuple[str, object]]:
    out, star = [], False
    for p in inspect.signature(func).parameters.values():
        if p.name == "self":
            continue
        if p.kind is p.KEYWORD_ONLY and not star:
            out.append(("*", p.empty))
            star = True
        if p.kind is p.VAR_POSITIONAL:
            star = True
            out.append((f"*{p.name}", p.empty))
        elif p.kind is p.VAR_KEYWORD:
            out.append((f"**{p.name}", p.empty))
        else:
            out.append((p.name, p.default))
    return out


def _split_top(body: str) -> list[str]:
    depth, current, out = 0, "", []
    for ch in body:
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        if ch == "," and depth == 0:
            out.append(current.strip())
            current = ""
        else:
            current += ch
    if current.strip():
        out.append(current.strip())
    return out


def _calls(span: str):
    """(name, [argument]) for every `name(...)` in a span whose name is a documented callable."""
    for m in re.finditer(r"(?<![\w.])([A-Za-z_][\w.]*)\(", span):
        depth, i = 1, m.end()
        while i < len(span) and depth:
            depth += {"(": 1, ")": -1}.get(span[i], 0)
            i += 1
        if depth:
            continue
        name = m.group(1)
        func = _resolve(name)
        if func is None or not callable(func):
            continue
        yield name, _split_top(span[m.end():i - 1])


def _misfit(name: str, args: list[str]) -> str:
    """Why `args` cannot be passed to `name`, or ''. Type hints in a written signature are dropped."""
    try:
        params = [p for p in inspect.signature(_resolve(name)).parameters.values() if p.name != "self"]
    except (TypeError, ValueError):
        return ""
    if any(p.kind in (p.VAR_POSITIONAL, p.VAR_KEYWORD) for p in params):
        return ""
    positional = [p for p in params if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)]
    by_name = {p.name: p for p in params}
    count = 0
    for a in args:
        if a in ("*", "...", ""):
            continue
        key = re.match(r"([A-Za-z_]\w*)\s*(?::[^=]*)?=", a)
        if key and not a.startswith(("'", '"')):
            if key.group(1) not in by_name:
                return f"no parameter {key.group(1)!r}"
            continue
        bare = re.fullmatch(r"([A-Za-z_]\w*)\s*(?::.*)?", a)
        if bare and bare.group(1) in by_name and by_name[bare.group(1)].kind is inspect.Parameter.KEYWORD_ONLY:
            continue
        count += 1
    if count > len(positional):
        return f"{count} positional, the code takes {len(positional)}"
    return ""


# Calls the documents write on purpose as wrong, to say "never this".
NEGATIVE_CALLS = {"topo.heal(doc, 0.5)"}


class TestLlmDocs(unittest.TestCase):

    def test_every_table_name_exists(self):
        missing = [n for names, _ in _rows() for n in names if _resolve(n) is None]
        self.assertEqual(missing, [])

    def test_every_dotted_name_exists(self):
        for path in (LLM_MD, LLMS, API_MD):
            text = path.read_text(encoding="utf-8")
            names = {m.rstrip(".") for m in re.findall(r"`((?:topo_dxf|topo_pdf|topo)\.[A-Za-z_][\w.]*)", text)}
            with self.subTest(path.name):
                self.assertEqual(sorted(n for n in names - NEGATIVE if _resolve(n) is None), [])

    def test_every_signature_matches_the_code(self):
        namespace = {"math": math, **{k: getattr(topo.precision, k) for k in dir(topo.precision) if k.isupper()}}
        wrong = []
        for names, cell in _rows():
            if cell is None or len(names) != 1:
                continue
            func = _resolve(names[0])
            try:
                code = _code_params(func)
            except (TypeError, ValueError):
                continue
            documented = _documented_params(cell)
            doc_names = [d.split("=")[0].split(":")[0].strip() for d in documented]
            if doc_names != [n for n, _ in code]:
                wrong.append(f"{names[0]}: documented {doc_names}, code {[n for n, _ in code]}")
                continue
            for d, (name, default) in zip(documented, code):
                if "=" not in d:
                    continue
                if default is inspect.Parameter.empty:
                    wrong.append(f"{names[0]}: documented default {d}, code has none")
                    continue
                written = eval(d.split("=", 1)[1].strip(), namespace)
                if written != default:
                    wrong.append(f"{names[0]}: documented {d}, code {name}={default!r}")
        self.assertEqual(wrong, [])

    def test_every_written_call_fits_the_signature(self):
        wrong = []
        for path in (LLM_MD, LLMS, API_MD):
            text = path.read_text(encoding="utf-8")
            spans = re.findall(r"```python\n(.*?)```", text, re.S) + re.findall(r"`([^`\n]+)`", text)
            for span in spans:
                for name, args in _calls(span):
                    if any("#" in a for a in args):
                        continue  # a signature laid out over lines with comments, checked by its table row
                    if f"{name}({', '.join(args)})" in NEGATIVE_CALLS:
                        continue
                    problem = _misfit(name, args)
                    if problem:
                        wrong.append(f"{path.name}: {name}({', '.join(args)}): {problem}")
        self.assertEqual(sorted(set(wrong)), [])

    def test_every_written_signature_matches_the_code(self):
        # an inline `name(a, b=default)` whose positionals are the parameter names and whose
        # keywords carry the code's defaults is a signature, not a call: it must be the whole truth
        namespace = {"math": math, **{k: getattr(topo.precision, k) for k in dir(topo.precision) if k.isupper()}}
        wrong = []
        for path in (LLM_MD, LLMS, API_MD):
            for span in re.findall(r"`([^`\n]+)`", path.read_text(encoding="utf-8")):
                for name, args in _calls(span):
                    try:
                        code = _code_params(_resolve(name))
                    except (TypeError, ValueError):
                        continue
                    if not args or any(n.startswith("*") and n != "*" for n, _ in code):
                        continue
                    defaults = dict(code)
                    written = [a.split("=")[0].split(":")[0].strip() for a in args]
                    shaped = True
                    for a, w in zip(args, written):
                        if "=" in a:
                            value = a.split("=", 1)[1].strip()
                            try:
                                shaped &= w in defaults and eval(value, namespace) == defaults[w]
                            except Exception:
                                shaped = False
                        else:
                            shaped &= w in defaults or w == "*"
                    if not shaped:
                        continue
                    code_names = [n for n, _ in code]
                    # trailing parameters with defaults may be left out
                    if written != code_names[:len(written)] or (
                            "*" in code_names[len(written):] and any(
                                d is inspect.Parameter.empty for _, d in code[len(written):] if _ != "*")):
                        wrong.append(f"{path.name}: {name}({', '.join(args)}), code {code_names}")
        self.assertEqual(sorted(set(wrong)), [])

    def test_every_diagnostic_code_is_documented(self):
        text = LLM_MD.read_text(encoding="utf-8")
        self.assertEqual(sorted(c for c in all_codes() if f"`{c}`" not in text), [])

    def test_every_api_card_signature_matches_the_code(self):
        # an API.md card opens with a block `name(params) -> X`, laid out over lines with comments
        namespace = {"math": math, **{k: getattr(topo.precision, k) for k in dir(topo.precision) if k.isupper()}}
        wrong, checked = [], 0
        for block in re.findall(r"```python\n(.*?)```", API_MD.read_text(encoding="utf-8"), re.S):
            text = " ".join(re.sub(r"\s+#\s.*$", "", line) for line in block.splitlines())
            m = re.match(r"\s*([\w.]+)\(", text)
            if not m or "->" not in text or _resolve(m.group(1)) is None:
                continue
            try:
                code = _code_params(_resolve(m.group(1)))
            except (TypeError, ValueError):
                continue
            body = text[m.end() - 1:]
            depth = 0
            for i, ch in enumerate(body):
                depth += {"(": 1, ")": -1}.get(ch, 0)
                if depth == 0:
                    break
            if not body[i + 1:].lstrip().startswith("->"):
                continue  # a call written as an example, not a card
            written = [a for a in _split_top(body[1:i]) if a]
            names = [a.split("=")[0].split(":")[0].strip() for a in written]
            checked += 1
            if names != [n for n, _ in code]:
                wrong.append(f"{m.group(1)}: documented {names}, code {[n for n, _ in code]}")
                continue
            for a, (name, default) in zip(written, code):
                if "=" in a and default is not inspect.Parameter.empty:
                    try:
                        value = eval(a.split("=", 1)[1].strip(), namespace)
                    except Exception:
                        continue  # a default written as a name (`None` in a type) is not compared
                    if value != default:
                        wrong.append(f"{m.group(1)}: documented {a}, code {name}={default!r}")
        self.assertGreater(checked, 40)
        self.assertEqual(wrong, [])

    def test_python_blocks_compile(self):
        for path in (LLM_MD, LLMS):
            for k, block in enumerate(re.findall(r"```python\n(.*?)```", path.read_text(encoding="utf-8"), re.S)):
                with self.subTest(f"{path.name} block {k}"):
                    compile(block, f"{path.name}#{k}", "exec")


if __name__ == "__main__":
    unittest.main()
