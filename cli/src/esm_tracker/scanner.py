import concurrent.futures
import contextlib
import fnmatch
import itertools
import logging
import multiprocessing
from pathlib import Path
from typing import Final

import xarray

from .cache import (
    CacheBackendProtocol,
    JsonCacheBackend,
    SqliteCacheBackend,
)
from .cache import (
    FileMetadata as FileMetadata,  # noqa: PLC0414
)

logger: Final[logging.Logger] = logging.getLogger(__name__)

MASSIVE_FILE_COUNT_THRESHOLD: Final[int] = 50_000


def get_file_modification_time(file_path: Path) -> float:
    try:
        return file_path.stat().st_mtime
    except OSError as os_error:
        logger.warning(f"Could not read modification time for {file_path}: {os_error}")
        return 0.0


def extract_metadata_from_dataset(
    dataset: xarray.Dataset, file_path: Path
) -> FileMetadata:
    file_name = file_path.name
    file_size = file_path.stat().st_size

    data_variables = [str(key) for key in dataset.data_vars]
    dimensions = {str(key): int(value) for key, value in dataset.sizes.items()}
    global_attributes = dict(dataset.attrs)

    return {
        "file_name": file_name,
        "file_size_bytes": file_size,
        "status": "ok",
        "variables": data_variables,
        "dimensions": dimensions,
        "global_attributes": global_attributes,
    }


def _create_error_metadata(file_path: Path, status_reason: str) -> FileMetadata:
    file_size = 0
    with contextlib.suppress(OSError):
        file_size = file_path.stat().st_size

    return {
        "file_name": file_path.name,
        "file_size_bytes": file_size,
        "status": status_reason,
        "variables": [],
        "dimensions": {},
        "global_attributes": {},
    }


def scan_data_file(file_path: Path) -> FileMetadata | None:
    logger.debug(f"Attempting to scan file: {file_path}")

    path_to_check = file_path
    if file_path.suffix == ".zarr":
        metadata_file = file_path / ".zmetadata"
        if not metadata_file.exists():
            return _create_error_metadata(file_path, "tape_migrated")
        path_to_check = metadata_file

    try:
        file_stat = path_to_check.stat()
        if file_stat.st_size > 0 and getattr(file_stat, "st_blocks", 1) == 0:
            logger.warning(f"File appears to be offline on tape storage: {file_path}")
            return _create_error_metadata(file_path, "tape_migrated")
    except OSError as os_error:
        logger.warning(f"Could not stat file {path_to_check}: {os_error}")

    try:
        engine_map = {".nc": "netcdf4", ".zarr": "zarr"}
        engine = engine_map.get(file_path.suffix)
        if not engine:
            logger.debug(f"File {file_path} is neither .nc nor .zarr. Skipping.")
            return None
        dataset = xarray.open_dataset(file_path, engine=engine)
    except PermissionError as permission_error:
        logger.warning(f"Permission denied accessing {file_path}: {permission_error}")
        return _create_error_metadata(file_path, "permission_denied")
    except (OSError, ValueError, KeyError) as general_error:
        logger.warning(f"Corrupted or invalid data file {file_path}: {general_error}")
        return _create_error_metadata(file_path, "corrupted")

    try:
        logger.debug(f"File {file_path.name} opened. Extracting physical metadata.")
        extracted_metadata = extract_metadata_from_dataset(dataset, file_path)
        variable_count = len(extracted_metadata["variables"])
        logger.info(f"Extracted {variable_count} variables from {file_path.name}.")
        return extracted_metadata
    except KeyError as key_error:
        logger.warning(f"Missing keys in dataset {file_path}: {key_error}")
        return _create_error_metadata(file_path, "corrupted")
    finally:
        dataset.close()


def process_files_in_parallel(
    files_to_scan: list[Path],
) -> list[FileMetadata | None]:
    if not files_to_scan:
        logger.info("No new files require parallel scanning.")
        return []

    logger.info(f"Initiating parallel scan for {len(files_to_scan)} files.")
    process_context = multiprocessing.get_context("spawn")

    with concurrent.futures.ProcessPoolExecutor(
        mp_context=process_context
    ) as process_executor:
        parallel_results_iterator = process_executor.map(scan_data_file, files_to_scan)
        parallel_results = list(parallel_results_iterator)

    logger.info("Parallel scanning completely finished.")
    return parallel_results


def determine_file_requires_scanning(
    data_file: Path, include_pattern: str, exclude_pattern: str
) -> bool:
    file_name = data_file.name

    if not fnmatch.fnmatch(file_name, include_pattern):
        logger.debug(f"File {file_name} skipped (no match).")
        return False

    if exclude_pattern and fnmatch.fnmatch(file_name, exclude_pattern):
        logger.debug(f"File {file_name} skipped because it matches exclude pattern.")
        return False

    return True


def is_valid_directory(target_directory: Path) -> bool:
    if not target_directory.exists():
        logger.error(f"Target directory does not exist: {target_directory}")
        return False
    if not target_directory.is_dir():
        logger.error(f"Target path is not a valid directory: {target_directory}")
        return False
    return True


def _migrate_json_to_sqlite(json_cache: Path, sqlite_cache: Path) -> None:
    logger.info("Migrating JSON cache to SQLite backend due to massive dataset size.")
    json_backend = JsonCacheBackend(cache_file_path=json_cache)
    sqlite_backend = SqliteCacheBackend(database_file_path=sqlite_cache)

    for file_path, cache_entry in json_backend.cache_data.items():
        sqlite_backend.update_cache_entry(
            file_path=file_path,
            modification_time=cache_entry["modification_time"],
            metadata=cache_entry["metadata"],
        )

    sqlite_backend.finalize_cache()

    migrated_backup_path = json_cache.with_suffix(".json.migrated")
    with contextlib.suppress(OSError):
        json_cache.rename(migrated_backup_path)
        logger.info(f"Backed up legacy JSON cache to {migrated_backup_path}")


def _initialize_cache_backend(
    target_directory: Path, discovered_files: list[Path]
) -> CacheBackendProtocol:
    hidden_directory = target_directory / ".esm"
    hidden_directory.mkdir(parents=True, exist_ok=True)

    json_cache = hidden_directory / ".esm-cache.json"
    sqlite_cache = hidden_directory / ".esm-cache.db"

    if sqlite_cache.exists():
        return SqliteCacheBackend(database_file_path=sqlite_cache)

    total_files = len(discovered_files)
    dataset_is_massive = total_files > MASSIVE_FILE_COUNT_THRESHOLD

    if not dataset_is_massive:
        return JsonCacheBackend(cache_file_path=json_cache)

    if json_cache.exists():
        _migrate_json_to_sqlite(json_cache=json_cache, sqlite_cache=sqlite_cache)

    return SqliteCacheBackend(database_file_path=sqlite_cache)


def _discover_all_data_files(target_directory: Path) -> list[Path]:
    data_files_generator = itertools.chain(
        target_directory.rglob("*.nc"), target_directory.rglob("*.zarr")
    )
    return list(data_files_generator)


def discover_files(
    target_directory: Path,
    include_pattern: str = "*",
    exclude_pattern: str = "",
) -> dict[str, str | int | list[str]]:
    empty_result: dict[str, str | int | list[str]] = {
        "total": 0,
        "nc_count": 0,
        "zarr_count": 0,
        "filtered_count": 0,
        "files": [],
    }

    if not is_valid_directory(target_directory):
        return empty_result

    all_discovered_files = _discover_all_data_files(target_directory)
    nc_count = sum(1 for file in all_discovered_files if file.suffix == ".nc")
    zarr_count = sum(1 for file in all_discovered_files if file.suffix == ".zarr")

    filtered_files = [
        file_path
        for file_path in all_discovered_files
        if determine_file_requires_scanning(file_path, include_pattern, exclude_pattern)
    ]

    return {
        "total": len(all_discovered_files),
        "nc_count": nc_count,
        "zarr_count": zarr_count,
        "filtered_count": len(filtered_files),
        "files": [str(file) for file in filtered_files],
    }


def scan_directory(
    target_directory: Path,
    include_pattern: str = "*",
    exclude_pattern: str = "",
) -> list[FileMetadata]:
    logger.info(f"Starting directory scan at root path: {target_directory}")

    if not is_valid_directory(target_directory):
        return []

    all_discovered_files = _discover_all_data_files(target_directory)
    cache_backend = _initialize_cache_backend(target_directory, all_discovered_files)

    found_metadata = []
    files_to_scan = []

    for data_file in all_discovered_files:
        needs_scan = determine_file_requires_scanning(
            data_file, include_pattern, exclude_pattern
        )
        if not needs_scan:
            continue

        modification_time = get_file_modification_time(data_file)
        cached_metadata = cache_backend.get_cached_metadata(
            str(data_file), modification_time
        )

        if cached_metadata is not None:
            logger.debug(f"Cache hit for {data_file}. Skipping re-scan.")
            found_metadata.append(cached_metadata)
        else:
            logger.debug(f"Cache miss for {data_file}. Queuing for parallel scan.")
            files_to_scan.append(data_file)

    parallel_results = process_files_in_parallel(files_to_scan)

    for file_path, scan_result in zip(files_to_scan, parallel_results, strict=False):
        if scan_result is None:
            continue
        modification_time = get_file_modification_time(file_path)
        cache_backend.update_cache_entry(str(file_path), modification_time, scan_result)
        found_metadata.append(scan_result)

    cache_backend.finalize_cache()

    total_files_processed = len(found_metadata)
    logger.info(f"Scan complete. Processed {total_files_processed} files.")

    return found_metadata
