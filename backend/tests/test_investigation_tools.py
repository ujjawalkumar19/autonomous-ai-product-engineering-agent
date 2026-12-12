import pytest
from sqlalchemy import create_engine, text
from app.investigation_tools import inspect_api, payment_totals, read_file


def test_read_file_blocks_escape_and_secrets(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "app.py").write_text("print('hello')")
    (root / ".env").write_text("secret")
    (tmp_path / "outside").write_text("secret")
    (root / "link").symlink_to(tmp_path / "outside")
    assert read_file(root, "app.py").data == "print('hello')"
    with pytest.raises(PermissionError):
        read_file(root, "../outside")
    with pytest.raises(PermissionError):
        read_file(root, "link")
    with pytest.raises(PermissionError):
        read_file(root, ".env")


def test_api_rejects_external_url():
    with pytest.raises(ValueError):
        inspect_api("http://localhost:8000", "//other-host/path")


def test_fixed_database_aggregate():
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE payments (status TEXT, amount_paise INTEGER)"))
        connection.execute(text("INSERT INTO payments VALUES ('settled', 100), ('cleared', 20)"))
    assert payment_totals(engine).data == [{"status": "cleared", "count": 1, "total_paise": 20}, {"status": "settled", "count": 1, "total_paise": 100}]
