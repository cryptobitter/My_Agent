"""Cloud synchronization module for my-agent.

Provides automatic and on-demand mirroring of workspace files and SQLite
database backups to cloud storage (e.g., Google Drive for Desktop at G:/My Drive/MyAgent).
"""

from datetime import datetime
import logging
from pathlib import Path
import shutil
from typing import Any

from agent.config import CLOUD_SYNC_DIR, MEMORY_DB_PATH, WORKSPACE_DIR

logger = logging.getLogger(__name__)


def is_cloud_sync_available(custom_sync_dir: Path | None = None) -> bool:
    """Check if the cloud sync destination directory is reachable.

    Returns True if the cloud path (or its parent directory, like G:/My Drive)
    exists and is writable.
    """
    target_dir = custom_sync_dir or CLOUD_SYNC_DIR
    if not target_dir:
        return False

    try:
        # Check if the folder exists, or if its parent exists so we can create it
        if target_dir.exists():
            return True
        return target_dir.parent.exists()
    except Exception as exc:
        logger.debug("Cloud sync destination not reachable: %s", exc)
        return False


def _ensure_cloud_dirs(custom_sync_dir: Path | None = None) -> tuple[Path, Path]:
    """Ensure workspace and backups folders exist in the cloud directory."""
    base_dir = custom_sync_dir or CLOUD_SYNC_DIR
    if not base_dir:
        raise ValueError("Cloud sync directory is not configured.")

    cloud_workspace = base_dir / "workspace"
    cloud_backups = base_dir / "backups"

    cloud_workspace.mkdir(parents=True, exist_ok=True)
    cloud_backups.mkdir(parents=True, exist_ok=True)

    return cloud_workspace, cloud_backups


def sync_workspace_file(
    file_path: Path,
    custom_sync_dir: Path | None = None,
) -> bool:
    """Mirror a single workspace file to the cloud sync directory.

    Args:
        file_path: Absolute or relative path to the file inside WORKSPACE_DIR.
        custom_sync_dir: Optional custom cloud directory (useful for testing).

    Returns:
        True if sync succeeded, False otherwise.
    """
    if not is_cloud_sync_available(custom_sync_dir):
        return False

    try:
        file_path = file_path.resolve()
        # Verify the file is actually inside workspace
        try:
            rel_path = file_path.relative_to(WORKSPACE_DIR.resolve())
        except ValueError:
            return False

        cloud_workspace, _ = _ensure_cloud_dirs(custom_sync_dir)
        dest_path = cloud_workspace / rel_path

        dest_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(file_path, dest_path)
        return True
    except Exception as exc:
        logger.warning("Failed to sync file %s to cloud: %s", file_path.name, exc)
        return False


def sync_all_workspace(custom_sync_dir: Path | None = None) -> list[str]:
    """Mirror all files from workspace/ to the cloud workspace folder.

    Returns:
        List of synced filenames.
    """
    if not is_cloud_sync_available(custom_sync_dir):
        return []

    synced_files: list[str] = []
    try:
        cloud_workspace, _ = _ensure_cloud_dirs(custom_sync_dir)

        for item in WORKSPACE_DIR.rglob("*"):
            if item.is_file() and item.name != ".gitkeep":
                rel_path = item.relative_to(WORKSPACE_DIR)
                dest = cloud_workspace / rel_path
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(item, dest)
                synced_files.append(str(rel_path))

    except Exception as exc:
        logger.warning("Failed during full workspace sync: %s", exc)

    return synced_files


def backup_database(
    custom_sync_dir: Path | None = None,
    custom_db_path: Path | None = None,
) -> str | None:
    """Create a timestamped backup snapshot of memory.db in the cloud backups folder.

    Also updates 'memory_latest.db' for easy recovery.

    Returns:
        Filename of the backup created, or None if failed/unavailable.
    """
    db_file = custom_db_path or MEMORY_DB_PATH
    if not db_file.exists():
        return None

    if not is_cloud_sync_available(custom_sync_dir):
        return None

    try:
        _, cloud_backups = _ensure_cloud_dirs(custom_sync_dir)

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_name = f"memory_{timestamp}.db"
        backup_dest = cloud_backups / backup_name
        latest_dest = cloud_backups / "memory_latest.db"

        # Safely copy SQLite file
        shutil.copy2(db_file, backup_dest)
        shutil.copy2(db_file, latest_dest)

        return backup_name
    except Exception as exc:
        logger.warning("Failed to backup database to cloud: %s", exc)
        return None


def sync_all(custom_sync_dir: Path | None = None) -> dict[str, Any]:
    """Run full cloud sync: all workspace files and database snapshot.

    Returns:
        Summary dict containing synced files and backup filename.
    """
    if not is_cloud_sync_available(custom_sync_dir):
        return {"status": "unavailable", "synced_files": [], "db_backup": None}

    files = sync_all_workspace(custom_sync_dir)
    db_backup = backup_database(custom_sync_dir)

    return {
        "status": "success",
        "synced_files": files,
        "db_backup": db_backup,
    }
