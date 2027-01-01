import importlib.util
from pathlib import Path

SPEC = importlib.util.spec_from_file_location("audit", Path(__file__).with_name("audit.py"))
audit = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(audit)


def test_pure_module_is_portable_candidate(tmp_path):
    p = tmp_path / "pure.py"
    p.write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    row = audit.inspect_file(p, tmp_path)
    assert row["parse_status"] == "PASS"
    assert row["classification"] == "CHATGPT_PORTABLE_CANDIDATE"


def test_network_and_env_are_flagged(tmp_path):
    p = tmp_path / "adapter.py"
    p.write_text("import os, httpx\nkey = os.getenv('TOKEN')\nhttpx.get('https://example.com')\n", encoding="utf-8")
    row = audit.inspect_file(p, tmp_path)
    assert row["environment_access"]
    assert row["network_calls"]
    assert row["classification"] == "ADAPTER_OR_STORAGE_REVIEW"


def test_parse_failure_is_not_silently_counted(tmp_path):
    p = tmp_path / "bad.py"
    p.write_text("def broken(:\n", encoding="utf-8")
    row = audit.inspect_file(p, tmp_path)
    assert row["parse_status"] == "FAILED"
    assert row["classification"] == "UNKNOWN_REQUIRES_REVIEW"


def test_inventory_never_claims_execution(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    report = audit.build_inventory(tmp_path)
    assert report["files_scanned"] == 1
    assert report["execution_claim"] == "NONE_STATIC_INVENTORY_ONLY"
