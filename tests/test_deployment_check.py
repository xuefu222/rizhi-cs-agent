import asyncio
import os

import pytest

from customer import deployment_check


def test_real_packaged_mcp_startup_uses_temporary_database(tmp_path, monkeypatch):
    existing_db = tmp_path / "keep.sqlite"
    existing_db.write_bytes(b"must not be opened or overwritten")
    monkeypatch.setenv("RIZHI_DB_PATH", str(existing_db))

    result = asyncio.run(deployment_check.check_mcp())

    assert result["status"] == "passed"
    assert result["transport"] == "stdio"
    assert result["tool_call"] == "get_product"
    assert os.environ["RIZHI_DB_PATH"] == str(existing_db)
    assert existing_db.read_bytes() == b"must not be opened or overwritten"


def test_mcp_v2_fails_with_rebuild_message(monkeypatch):
    monkeypatch.setattr(deployment_check, "version", lambda name: "2.0.0")
    with pytest.raises(RuntimeError, match="Rebuild the image"):
        asyncio.run(deployment_check.check_mcp())
