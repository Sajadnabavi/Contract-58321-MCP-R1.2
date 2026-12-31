"""Static dependency inventory for the Contract 58321 ChatGPT-first migration.

This is an inventory tool, not proof that a stage executes in ChatGPT.
It deliberately reports unknowns rather than inferring successful execution.
"""
from __future__ import annotations
import ast
import hashlib
import json
from pathlib import Path
from typing import Any

NETWORK_NAMES = {"httpx", "requests", "urllib", "aiohttp", "socket", "ftplib", "websocket"}
DB_NAMES = {"psycopg", "psycopg2", "sqlite3", "sqlalchemy", "redis", "pymongo"}
EXTERNAL_MODULES = NETWORK_NAMES | DB_NAMES | {"subprocess", "boto3", "google"}
NETWORK_CALLS = {"get", "post", "put", "patch", "delete", "request", "urlopen", "create_connection", "connect"}
STORAGE_CALLS = {"open", "write_text", "write_bytes", "to_csv", "to_parquet", "commit", "execute"}


def _dotted(node: ast.AST) -> str:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr); node = node.value
    if isinstance(node, ast.Name): parts.append(node.id)
    return ".".join(reversed(parts))


def inspect_file(path: Path, root: Path) -> dict[str, Any]:
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    try:
        tree = ast.parse(raw.decode("utf-8"), filename=str(path))
        parse_error = None
    except (UnicodeDecodeError, SyntaxError) as exc:
        return {"path": path.relative_to(root).as_posix(), "sha256": digest,
                "parse_status": "FAILED", "parse_error": str(exc),
                "imports": [], "environment_access": [], "network_calls": [],
                "storage_calls": [], "classification": "UNKNOWN_REQUIRES_REVIEW"}
    imports: set[str] = set(); env: set[str] = set(); network: set[str] = set(); storage: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.add(node.module.split(".")[0])
        elif isinstance(node, ast.Call):
            name = _dotted(node.func)
            if name.endswith(("os.getenv", "getenv")) or name.endswith(("os.environ.get", "environ.get")):
                env.add(name)
            if any(name == mod or name.startswith(mod + ".") for mod in NETWORK_NAMES) and name.rsplit(".",1)[-1] in NETWORK_CALLS:
                network.add(name)
            if any(name == mod or name.startswith(mod + ".") for mod in DB_NAMES) or name.rsplit(".",1)[-1] in STORAGE_CALLS:
                storage.add(name)
    external = sorted(imports & EXTERNAL_MODULES)
    classification = "CHATGPT_PORTABLE_CANDIDATE" if not external and not network and not storage else "ADAPTER_OR_STORAGE_REVIEW"
    return {"path": path.relative_to(root).as_posix(), "sha256": digest,
            "parse_status": "PASS", "parse_error": parse_error,
            "imports": sorted(imports), "external_imports": external,
            "environment_access": sorted(env), "network_calls": sorted(network),
            "storage_calls": sorted(storage), "classification": classification}


def build_inventory(root: Path) -> dict[str, Any]:
    root = root.resolve()
    files = sorted(p for p in root.rglob("*.py") if ".git" not in p.parts and "__pycache__" not in p.parts)
    rows = [inspect_file(p, root) for p in files]
    return {"schema": "contract58321.dependency-inventory.v1", "root": str(root),
            "files_scanned": len(rows), "parse_failures": sum(r["parse_status"] != "PASS" for r in rows),
            "classification_counts": {key: sum(r["classification"] == key for r in rows)
                for key in ("CHATGPT_PORTABLE_CANDIDATE", "ADAPTER_OR_STORAGE_REVIEW", "UNKNOWN_REQUIRES_REVIEW")},
            "execution_claim": "NONE_STATIC_INVENTORY_ONLY", "files": rows}


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("--output", type=Path, default=Path("contract58321_dependency_inventory.json"))
    args = parser.parse_args()
    report = build_inventory(args.root)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("files_scanned", "parse_failures", "classification_counts", "execution_claim")}, indent=2))

if __name__ == "__main__": main()
