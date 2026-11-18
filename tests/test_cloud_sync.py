"""Unit tests for the cloud sync and backup module."""

from pathlib import Path
from agent.cloud_sync import (
    backup_database,
    is_cloud_sync_available,
    sync_all,
    sync_all_workspace,
    sync_workspace_file,
)
from agent.config import WORKSPACE_DIR


def test_is_cloud_sync_available(tmp_path: Path):
    """Verify availability check detects valid and invalid directories."""
    valid_dir = tmp_path / "CloudDrive" / "MyAgent"
    valid_dir.parent.mkdir(parents=True, exist_ok=True)
    assert is_cloud_sync_available(valid_dir) is True

    invalid_dir = Path("Z:/NonExistentDrive/MyAgent")
    assert is_cloud_sync_available(invalid_dir) is False


def test_sync_workspace_file(tmp_path: Path):
    """Verify syncing a single file mirrors it into cloud workspace."""
    cloud_dir = tmp_path / "Cloud"
    cloud_dir.mkdir(parents=True, exist_ok=True)

    test_file = WORKSPACE_DIR / "test_cloud_sync.txt"
    test_file.write_text("Hello Cloud!", encoding="utf-8")

    try:
        success = sync_workspace_file(test_file, custom_sync_dir=cloud_dir)
        assert success is True

        cloud_target = cloud_dir / "workspace" / "test_cloud_sync.txt"
        assert cloud_target.exists()
        assert cloud_target.read_text(encoding="utf-8") == "Hello Cloud!"
    finally:
        if test_file.exists():
            test_file.unlink()


def test_sync_workspace_file_outside_workspace_rejected(tmp_path: Path):
    """Verify files outside WORKSPACE_DIR are never synced."""
    cloud_dir = tmp_path / "Cloud"
    outside_file = tmp_path / "secret.txt"
    outside_file.write_text("secret", encoding="utf-8")

    success = sync_workspace_file(outside_file, custom_sync_dir=cloud_dir)
    assert success is False


def test_sync_all_workspace(tmp_path: Path):
    """Verify bulk sync copies all workspace files."""
    cloud_dir = tmp_path / "Cloud"
    cloud_dir.mkdir(parents=True, exist_ok=True)

    f1 = WORKSPACE_DIR / "file1.txt"
    f2 = WORKSPACE_DIR / "file2.txt"
    f1.write_text("1", encoding="utf-8")
    f2.write_text("2", encoding="utf-8")

    try:
        synced = sync_all_workspace(custom_sync_dir=cloud_dir)
        assert "file1.txt" in synced
        assert "file2.txt" in synced

        assert (cloud_dir / "workspace" / "file1.txt").exists()
        assert (cloud_dir / "workspace" / "file2.txt").exists()
    finally:
        if f1.exists():
            f1.unlink()
        if f2.exists():
            f2.unlink()


def test_backup_database(tmp_path: Path):
    """Verify database snapshot and memory_latest.db creation."""
    cloud_dir = tmp_path / "Cloud"
    fake_db = tmp_path / "fake_memory.db"
    fake_db.write_text("SQLITE DATA", encoding="utf-8")

    backup_name = backup_database(custom_sync_dir=cloud_dir, custom_db_path=fake_db)
    assert backup_name is not None
    assert backup_name.startswith("memory_")
    assert backup_name.endswith(".db")

    cloud_backups = cloud_dir / "backups"
    assert (cloud_backups / backup_name).exists()
    assert (cloud_backups / "memory_latest.db").exists()
    assert (cloud_backups / "memory_latest.db").read_text(encoding="utf-8") == "SQLITE DATA"


def test_sync_all(tmp_path: Path):
    """Verify full sync executes and returns clean summary."""
    cloud_dir = tmp_path / "Cloud"
    cloud_dir.mkdir(parents=True, exist_ok=True)

    res = sync_all(custom_sync_dir=cloud_dir)
    assert res["status"] == "success"
    assert isinstance(res["synced_files"], list)
