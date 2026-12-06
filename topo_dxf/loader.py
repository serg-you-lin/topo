
"""
topo_dxf/loader.py
------------------
Single entry point to open a DXF or DWG file.

Public functions:
    load_dxf — opens, audits, upgrades, sanitizes, translates → Document

load_dxf is the ONLY point where ezdxf is touched for reading: after it the
source ezdxf document disappears and heal()/write() work only on the returned
Document.
"""

import os
import sys
import shutil
from typing import Callable, Sequence, Union

import ezdxf
from ezdxf.addons import odafc

from .sanitize import sanitize, _explode_inserts, _explode_hatches, _explode_fills, _explode_leaders
from .adapter import DxfAdapter, _CURVE_TYPES
from .text_extractor import DxfTextExtractor, bare_dimensions, carries_string, hand_written_dimensions
from topo.model import Diagnostic, Document, RoleRule

# Path of the ODA File Converter executable. `topo` does NOT read DWGs by
# itself: ezdxf's DWG support IS the `odafc` addon, a wrapper around ODA File
# Converter (it converts the DWG to a temporary DXF, ezdxf re-reads the DXF).
# Download (free): https://www.opendesign.com/guestfiles/oda_file_converter
ODA_DOWNLOAD_URL = "https://www.opendesign.com/guestfiles/oda_file_converter"
ODA_PATH = os.environ.get("ODA_PATH")

# Quick guide to the environment variables per OS — pointer in the error messages.
_ENV_VAR_HELP = (
    "How to set ODA_PATH:\n"
    "  Windows (permanente): setx ODA_PATH \"C:\\Program Files\\ODA\\"
    "ODAFileConverter X.Y.Z\\ODAFileConverter.exe\"  (open a new terminal)\n"
    "  Windows (session)   : $env:ODA_PATH = \"...\\ODAFileConverter.exe\"  (PowerShell)\n"
    "  Linux / macOS       : export ODA_PATH=\"/opt/ODAFileConverter/ODAFileConverter\" "
    "in ~/.bashrc or ~/.zshrc\n"
    "  Or put the ODAFileConverter executable on the system PATH."
)

DWG_VERSIONS = {
    'AC1012': 'R13',
    'AC1014': 'R14',
    'AC1015': 'R2000',
    'AC1018': 'R2004',
    'AC1021': 'R2007',
    'AC1024': 'R2010',
    'AC1027': 'R2013',
    'AC1032': 'R2018+',
}


# --- DWG → doc via odafc ---

def _text_signature(text) -> tuple:
    return (round(text.position[0], 3), round(text.position[1], 3), text.text)


def _merge_texts(base: list, extra: list) -> None:
    """Add to `base` the texts of `extra` not already present (by signature)."""
    seen = {_text_signature(t) for t in base}
    for text in extra:
        sig = _text_signature(text)
        if sig not in seen:
            seen.add(sig)
            base.append(text)


# Types topo knows how to re-materialize in to_dxf(): cutting geometry + texts.
# Everything else is lost in the write-back.
_ROUNDTRIP_TYPES = frozenset({
    "LINE", "ARC", "CIRCLE", "ELLIPSE", "SPLINE", "LWPOLYLINE", "POLYLINE",
    "POINT", "TEXT", "MTEXT", "DIMENSION", "LEADER", "MULTILEADER", "INSERT",
})


def _warn_non_roundtrip_types(msp, sink: list, verbose: bool = False) -> list[str]:
    """Warn about the entity types to_dxf() does not rewrite (HATCH, IMAGE, …); returns them."""
    lost = sorted({
        e.dxftype() for e in msp if e.dxftype() not in _ROUNDTRIP_TYPES
    })
    if lost:
        _emit(sink, Diagnostic(
            "dxf-not-modeled", f"entity types topo does not model, not written back by to_dxf(): {', '.join(lost)}",
            notes=["their geometry is not in the Document"]), verbose)
    return lost


def _curve_handles(doc) -> dict[str, str]:
    """Handle → type of every curve in the model space and in the blocks."""
    return {e.dxf.handle: e.dxftype()
            for block in doc.blocks if not block.name.lower().startswith("*paper_space")
            for e in block if e.dxftype() in _CURVE_TYPES}


def _warn_removed_curves(doc, before: dict[str, str], auditor, sink: list, verbose: bool = False) -> None:
    """Warn about the curves the ezdxf audit deleted (a SPLINE with too few control
    points): the audit records them only as fixes, and they would vanish unsaid."""
    gone = [h for h in before if doc.entitydb.get(h) is None or not doc.entitydb[h].is_alive]
    if not gone:
        return
    reasons = [str(fix.message) for fix in auditor.fixes]
    notes = []
    for handle in gone:
        reason = next((r for r in reasons if f"(#{handle})" in r), "")
        notes.append(f"{before[handle]} #{handle}" + (f": {reason}" if reason else ""))
    _emit(sink, Diagnostic(
        "dxf-audit-removed", f"curves the ezdxf audit deleted as invalid, not read: {len(gone)}",
        notes=notes[:5] + ([f"and {len(gone) - 5} more"] if len(gone) > 5 else [])), verbose)


def _warn_bare_dimensions(msp, sink: list, verbose: bool = False) -> None:
    """Warn about dimensions with no drawing in the file (only the string remains)
    and those with the number written by hand."""
    n = bare_dimensions(msp)
    if n:
        _emit(sink, Diagnostic(
            "dxf-dimension-no-block",
            f"DIMENSION with no drawing stored in the file, only its string read: {n}",
            notes=["their lines, arrows and text style are drawn by whoever opens the file, not stored in it"]), verbose)
    n = hand_written_dimensions(msp)
    if n:
        _emit(sink, Diagnostic(
            "dxf-dimension-written-number",
            f"DIMENSION whose number is written by hand, kept as written, not checked against its points: {n}",
            notes=["their measures carry no decimals nor drawn_to_real"]), verbose)


def _emit(sink: list, msg: str, verbose: bool = False) -> None:
    """Add `msg` (a `Diagnostic`) to the `sink` channel; print it only if verbose."""
    if sink is not None:
        sink.append(msg)
    if verbose:
        print(f"[loader] {msg}")


def _configure_odafc(sink: list = None, verbose: bool = False) -> None:
    """Point the `odafc` addon at the ODA File Converter executable.

    Search order:
      1. environment variable ODA_PATH (full path of the executable)
      2. `ODAFileConverter` in the system PATH (odafc finds it by itself)

    Raises:
        EnvironmentError: ODA_PATH not set AND no ODAFileConverter in the PATH.
                          The message includes the download link and the guide to
                          the environment variables per OS."""
    # on Windows odafc uses "win_exec_path", on Linux/macOS "unix_exec_path"
    opt_key = "win_exec_path" if sys.platform == "win32" else "unix_exec_path"

    if ODA_PATH:
        if os.path.isfile(ODA_PATH):
            ezdxf.options.set("odafc-addon", opt_key, ODA_PATH)
            return
        _emit(sink, Diagnostic(
            "dxf-oda-path", f"ODA_PATH is set but is not a file: {ODA_PATH!r}; looking for ODAFileConverter on PATH",
            help="point ODA_PATH at the ODAFileConverter executable"), verbose)

    if shutil.which("ODAFileConverter"):
        return  # odafc will find it by itself

    raise EnvironmentError(
        "Cannot open the DWG: ODA File Converter not found.\n"
        "topo (like ezdxf) converts DWG files through ODA File Converter.\n\n"
        f"1. Download it (free) from: {ODA_DOWNLOAD_URL}\n"
        f"2. {_ENV_VAR_HELP}\n\n"
        "Note: if ODA is installed in a folder named after its version "
        "(e.g. 'ODAFileConverter X.Y.Z'), ODA_PATH must be the full path of "
        "the executable, not of the folder."
    )


def _read_dwg(path: str, sink: list = None, verbose: bool = False, notes: list = None):
    """Read a DWG file using ezdxf.addons.odafc (wrapper of ODA File Converter).

    Raises:
        EnvironmentError: ODA File Converter not found (see `_configure_odafc`)
        RuntimeError: the DWG→DXF conversion failed"""
    from ezdxf.addons import odafc

    with open(path, 'rb') as f:
        version_code = f.read(6).decode('ascii', errors='ignore')
    version_name = DWG_VERSIONS.get(version_code, version_code)
    _emit(notes, Diagnostic("dxf-dwg-converted", f"DWG {version_name} ({version_code}) converted through odafc",
                            level="note"), verbose)

    _configure_odafc(sink=sink, verbose=verbose)

    try:
        doc = odafc.readfile(path)
    except Exception as ex:
        raise RuntimeError(
            f"DWG conversion failed ({type(ex).__name__}: {ex}).\n"
            f"If the message says 'ODAFileConverter not installed', "
            f"download it from {ODA_DOWNLOAD_URL} and set ODA_PATH.\n{_ENV_VAR_HELP}"
        )

    return doc

# ---------------------------------------------------------------------------
# Upgrade R12 → R2010
# ---------------------------------------------------------------------------

def _upgrade_to_r2010(doc, sink: list = None, verbose: bool = False, notes: list = None) -> object:
    """Convert a legacy DXF document to R2010. Explodes INSERT and POLYLINE in place,
    then copies everything into the new doc. Private function — called by load_dxf."""
    if doc.dxfversion >= 'AC1015':
        return doc

    _emit(notes, Diagnostic("dxf-upgraded", f"legacy file {doc.dxfversion} upgraded to R2010", level="note"),
          verbose)
    failed = []

    new_doc = ezdxf.new('R2010')
    new_msp = new_doc.modelspace()
    old_msp = doc.modelspace()

    for entity in list(old_msp.query('INSERT')):
        try:
            entity.explode()
        except Exception as ex:
            failed.append(f"INSERT: {ex}")

    for entity in list(old_msp.query('POLYLINE')):
        try:
            entity.explode()
        except Exception as ex:
            failed.append(f"POLYLINE: {ex}")
    if failed:
        _emit(sink, Diagnostic("dxf-explode-failed", f"entities that could not be exploded in the upgrade: {len(failed)}",
                               notes=failed[:5]), verbose)

    for entity in old_msp:
        # The entities must be copied into the new document: it is not allowed to
        # transfer an entity from one DXF to another via add_entity().
        new_msp.add_entity(entity.copy())

    return new_doc


# --- Public entry point ---

def load_dxf(
    path: str,
    *,
    upgrade: bool = False,
    explode_inserts: bool = True,
    flatten_z: bool = True,
    verbose: bool = False,
    role_rules: Sequence[RoleRule] = (),
    skip_layers: Union[Sequence[str], Callable[[str], bool]] = (),
) -> Document:
    """
    Opens a DXF or DWG document and translates it into a Document.

    Sequence:
        1. if DWG → conversion via odafc (ODA File Converter)
        2. readfile
        3. audit (prints only if there are errors)
        4. upgrade to R2010 if needed or requested
        5. explode INSERTs if requested
        6. sanitize (normalize_ocs + flatten_z)
        7. translation: DxfAdapter.to_edges() + DxfTextExtractor.extract()

    Args:
        path:            path of the .dxf or .dwg file
        upgrade:         if True, forces an upgrade to R2010
        explode_inserts: if True (default), explodes INSERTs into primitive
                         entities. Pass False only to ignore blocks on
                         purpose: an unexploded INSERT is discarded and its
                         geometry disappears from the output.
        flatten_z:       if True (default), brings entities with Z != 0 onto
                         the plane
        verbose:         if True, prints entity detail in sanitize
        role_rules:      caller's rules that assign the role to Edges at
                         translation time (RoleRule); the name
                         evaluated by `name`/`name_contains` is the layer
        skip_layers:     layers whose geometry is skipped: exact
                         names, case-insensitive, or a function
                         `name -> bool` (part of the name, a regex,
                         whatever is needed). By default `()`: every layer
                         is read. To read back a file written by
                         topo without its `loose` and text layers, pass
                         `SKIP_LAYERS`. The curves skipped are counted per
                         layer in a `dxf-layer-skipped` warning

    Returns:
        Document (edges + texts + warnings) — ready for
        heal(). What should be looked at on the raw file (audit, unexploded
        INSERTs, unmodeled types) ends up in `doc.warnings`, what the adapter
        did on its own (exploded INSERTs, duplicates removed, Z flattened) in
        `doc.notes`, all `Diagnostic`; with verbose=True also
        printed. `topo.validate_document(doc)` re-raises them.

    Raises:
        ValueError: the file has entities but none topo models (e.g. only
            3DFACE): an empty Document would read as an empty sheet.
            A file with no entities at all gives an empty Document.
    """
    warnings: list = []
    notes: list = []

    if str(path).lower().endswith('.dwg'):
        doc = _read_dwg(path, sink=warnings, verbose=verbose, notes=notes)
    else:
        doc = ezdxf.readfile(path)

    if upgrade or doc.dxfversion < 'AC1015':
        doc = _upgrade_to_r2010(doc, sink=warnings, verbose=verbose, notes=notes)

    # The texts must be extracted BEFORE doc.audit(): ezdxf's auditor deletes the
    # DIMENSIONs that reference an undefined geometry block (dims saved with no
    # pre-rendering) — they are still valid texts to carry to the output.
    # `get_measurement()` / `virtual_entities()` do not need the audited document.
    texts = DxfTextExtractor(doc.modelspace(), role_rules).extract()
    _warn_bare_dimensions(doc.modelspace(), warnings, verbose)

    curves = _curve_handles(doc)
    auditor = doc.audit()
    _warn_removed_curves(doc, curves, auditor, warnings, verbose)
    if auditor.errors:
        _emit(warnings, Diagnostic(
            "dxf-audit", f"{len(auditor.errors)} problems found by the ezdxf audit",
            notes=[str(err) for err in auditor.errors[:5]]), verbose)

    msp = doc.modelspace()

    inserts_found = list(msp.query("INSERT"))
    if inserts_found:
        if explode_inserts:
            n = _explode_inserts(msp, sink=warnings)
            if n:
                _emit(notes, Diagnostic("dxf-inserts-exploded", f"INSERT exploded into the entities of its block: {n}",
                                        level="note"), verbose)
        else:
            _emit(warnings, Diagnostic(
                "dxf-inserts-ignored", f"INSERT not exploded, its geometry ignored: {len(inserts_found)}",
                points=[tuple(i.dxf.insert)[:2] for i in inserts_found],
                help="topo_dxf.load_dxf(path, explode_inserts=True) reads them"), verbose)

    n = _explode_leaders(msp, sink=warnings)
    if n:
        _emit(notes, Diagnostic("dxf-leaders-exploded", f"LEADER with no string of its own exploded into curves: {n}",
                                level="note"), verbose)

    n = _explode_hatches(msp, sink=warnings)
    if n:
        _emit(notes, Diagnostic("dxf-hatches-exploded", f"HATCH exploded into its pattern lines: {n}",
                                level="note"), verbose)

    # duplicates are decided by topo (normalize), with the single threshold

    # after deduplication: a filled side equal to a line of the drawing yields to
    # the line, which stays without the mark
    filled = _explode_fills(msp, sink=warnings)
    if filled:
        _emit(notes, Diagnostic("dxf-fills-exploded", f"sides of filled areas read as filled curves: {len(filled)}",
                                level="note"), verbose)

    flattened = sanitize(msp, flatten_z_flag=flatten_z, verbose=verbose)
    if flattened:
        _emit(notes, Diagnostic("dxf-flattened", f"entities with Z != 0 brought onto the plane: {flattened}",
                                level="note"), verbose)

    adapter = DxfAdapter(msp, role_rules=role_rules, skip_layers=skip_layers, filled_handles=filled)
    edges = adapter.to_edges()
    for msg in adapter.warnings:
        _emit(warnings, msg, verbose)

    # After explode, TEXT/MTEXT that were inside blocks may surface: we add them to
    # those captured pre-audit, without duplicating.
    if inserts_found and explode_inserts:
        _merge_texts(texts, DxfTextExtractor(msp, role_rules).extract())

    lost = _warn_non_roundtrip_types(msp, warnings, verbose)
    # A file with content but no entity read: an empty Document would say "empty
    # sheet", which is false. A truly empty file stays an empty Document; skipped
    # layers and unexploded INSERTs are the caller's choice, their types are not in
    # `lost`.
    if lost and not edges and not texts:
        raise ValueError(
            f"{path}: nothing topo can read, only entity types it does not model: {', '.join(lost)}"
        )

    return Document(
        edges=edges,
        texts=texts,
        source_path=str(path),
        source_format="dwg" if str(path).lower().endswith(".dwg") else "dxf",
        warnings=warnings,
        notes=notes,
    )


def document_from_msp(
    msp,
    *,
    role_rules: Sequence[RoleRule] = (),
    source_path: str = "",
    skip_layers: Union[Sequence[str], Callable[[str], bool]] = (),
) -> Document:
    """
    Builds a Document from an already-open ezdxf modelspace.

    Useful when the msp does not come from a file (tests, hand-generated
    geometry) or has already been prepared elsewhere. It does no
    audit/upgrade/sanitize: the msp is assumed to be ready.

    `role_rules`, `skip_layers`: see `load_dxf()`.
    """
    adapter = DxfAdapter(msp, role_rules=role_rules, skip_layers=skip_layers)
    edges = adapter.to_edges()
    texts = DxfTextExtractor(msp, role_rules).extract()

    # no explosions here: what stays unread is told by a warning, never by silence —
    # the unmodelled types and the callouts with no string
    warnings = list(adapter.warnings)
    _warn_non_roundtrip_types(msp, warnings)
    _warn_bare_dimensions(msp, warnings)
    bare = [e for e in msp.query("LEADER MULTILEADER") if not carries_string(e)]
    if bare:
        warnings.append(Diagnostic(
            "dxf-not-modeled", f"LEADER with no string of its own not read (not exploded here): {len(bare)}",
            help="topo_dxf.load_dxf reads them as curves"))
    return Document(
        edges=edges, texts=texts,
        source_path=source_path, source_format="dxf",
        warnings=warnings,
    )






