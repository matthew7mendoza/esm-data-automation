"""
Cache backend logic for the ESM scanner.
"""

import contextlib
import json
import logging
import sqlite3
from pathlib import Path
from typing import Protocol, TypedDict, cast

logger = logging.getLogger(__name__)


class FileMetadata(TypedDict):
    """Strongly typed structure for extracted dataset metadata."""

    file_name: str
    file_size_bytes: int
    status: str
    variables: list[str]
    dimensions: dict[str, int]
    global_attributes: dict[str, object]


class CacheEntry(TypedDict):
    """Strongly typed structure for the legacy incremental cache entries."""

    modification_time: float
    metadata: FileMetadata


class CacheBackendProtocol(Protocol):
    """Protocol defining a unified interface for JSON and SQLite caches."""

    def get_cached_metadata(
        self, file_path: str, current_modification_time: float
    ) -> FileMetadata | None: ...

    def update_cache_entry(
        self, file_path: str, modification_time: float, metadata: FileMetadata
    ) -> None: ...

    def finalize_cache(self) -> None: ...


class JsonCacheBackend:
    """Standard lightweight cache backend writing directly to JSON."""

    def __init__(self, cache_file_path: Path) -> None:
        self.cache_file_path = cache_file_path
        self.cache_data: dict[str, CacheEntry] = {}

        if not self.cache_file_path.exists():
            logger.info(f"No existing cache found at {self.cache_file_path}.")
            return

        try:
            raw_text = self.cache_file_path.read_text(encoding="utf-8")
            self.cache_data = json.loads(raw_text)
            logger.info(f"Successfully loaded JSON cache from {self.cache_file_path}.")
        except (json.JSONDecodeError, OSError) as cache_read_error:
            logger.error(
                f"Failed to read JSON cache at {self.cache_file_path}: "
                f"{cache_read_error}"
            )
            self.cache_data = {}

    def get_cached_metadata(
        self, file_path: str, current_modification_time: float
    ) -> FileMetadata | None:
        cached_entry = self.cache_data.get(file_path)
        if cached_entry is None:
            return None

        if cached_entry.get("modification_time") != current_modification_time:
            return None

        return cached_entry["metadata"]

    def update_cache_entry(
        self, file_path: str, modification_time: float, metadata: FileMetadata
    ) -> None:
        self.cache_data[file_path] = {
            "modification_time": modification_time,
            "metadata": metadata,
        }

    def finalize_cache(self) -> None:
        try:
            raw_text = json.dumps(self.cache_data, indent=4)
            self.cache_file_path.write_text(raw_text, encoding="utf-8")
            logger.info(f"Successfully saved JSON cache to {self.cache_file_path}.")
        except (OSError, TypeError) as cache_save_error:
            logger.error(
                f"Failed to save JSON cache to {self.cache_file_path}: "
                f"{cache_save_error}"
            )


class SqliteCacheBackend:
    """Heavy-duty cache backend scaling to millions with zero memory bloat."""

    def __init__(self, database_file_path: Path) -> None:
        self.database_file_path = database_file_path
        self.connection = sqlite3.connect(str(database_file_path))

        schema_query = (
            "CREATE TABLE IF NOT EXISTS file_cache ("
            "file_path TEXT PRIMARY KEY, "
            "modification_time REAL, "
            "metadata_json TEXT)"
        )
        with contextlib.closing(self.connection.cursor()) as cursor:
            cursor.execute(schema_query)
        self.connection.commit()

    def get_cached_metadata(
        self, file_path: str, current_modification_time: float
    ) -> FileMetadata | None:
        query = (
            "SELECT modification_time, metadata_json FROM file_cache "
            "WHERE file_path = ?"
        )
        with contextlib.closing(self.connection.cursor()) as cursor:
            cursor.execute(query, (file_path,))
            fetched_row = cursor.fetchone()

        if fetched_row is None:
            return None

        cached_modification_time = fetched_row[0]
        if cached_modification_time != current_modification_time:
            return None

        try:
            parsed_metadata = json.loads(fetched_row[1])
            return cast("FileMetadata", parsed_metadata)
        except json.JSONDecodeError as decode_error:
            logger.warning(f"Corrupted cache JSON for {file_path}: {decode_error}")
            return None

    def update_cache_entry(
        self, file_path: str, modification_time: float, metadata: FileMetadata
    ) -> None:
        query = (
            "INSERT OR REPLACE INTO file_cache "
            "(file_path, modification_time, metadata_json) "
            "VALUES (?, ?, ?)"
        )
        metadata_json = json.dumps(metadata)
        with contextlib.closing(self.connection.cursor()) as cursor:
            cursor.execute(query, (file_path, modification_time, metadata_json))

    def finalize_cache(self) -> None:
        try:
            self.connection.commit()
            self.connection.close()
            logger.info(
                f"Successfully committed SQLite database at {self.database_file_path}"
            )
        except sqlite3.Error as database_error:
            logger.error(
                f"Failed to finalize database {self.database_file_path}: "
                f"{database_error}"
            )
