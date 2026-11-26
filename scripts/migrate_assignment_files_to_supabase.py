import argparse
import asyncio
import hashlib
import logging
import sys
import uuid
from pathlib import Path

from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db.connection import AsyncSessionLocal, engine
from app.services.supabase_storage import ASSIGNMENT_STORAGE_BUCKET, SupabaseStorage

logger = logging.getLogger("assignment-storage-migration")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Copy existing local assignment files to the private Supabase bucket."
    )
    parser.add_argument(
        "--legacy-root",
        type=Path,
        default=Path("private_submission_files"),
        help="Directory containing the existing local assignment files.",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Upload objects and update database rows. Without this flag, only validate and report.",
    )
    return parser.parse_args()


def local_source_path(storage_url: str, legacy_root: Path) -> Path | None:
    if "/" not in storage_url and "\\" not in storage_url and not Path(storage_url).is_absolute():
        return None
    source = Path(storage_url)
    if not source.is_absolute():
        source = Path.cwd() / source
    source = source.resolve()
    if not source.is_relative_to(legacy_root):
        raise ValueError(f"Local file path is outside the configured legacy directory: {storage_url}")
    if not source.is_file():
        raise FileNotFoundError(f"Local assignment file is missing: {source}")
    return source


async def migrate(legacy_root: Path, apply: bool) -> int:
    legacy_root = legacy_root.resolve()
    processed = 0
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            text(
                "SELECT file_id, file_name, file_size, mime_type, sha256_hash, storage_bucket, storage_url "
                "FROM public.files "
                "WHERE category IN ('Assignment_submission', 'Assignment_attachment') "
                "ORDER BY file_id"
            )
        )
        rows = [dict(row) for row in result.mappings().all()]
        for row in rows:
            source = local_source_path(row["storage_url"], legacy_root)
            if source is None:
                continue
            content = source.read_bytes()
            if len(content) != row["file_size"]:
                raise ValueError(f"File size mismatch for file_id={row['file_id']}")
            content_hash = hashlib.sha256(content).hexdigest()
            stored_hash = str(row["sha256_hash"]).strip() if row["sha256_hash"] else None
            if stored_hash is not None and stored_hash != content_hash:
                raise ValueError(f"File integrity mismatch for file_id={row['file_id']}")
            object_key = f"{uuid.uuid4().hex}{source.suffix.lower()}"
            logger.info(
                "%s file_id=%s (%s)",
                "Migrating" if apply else "Would migrate",
                row["file_id"],
                source.name,
            )
            if not apply:
                processed += 1
                continue

            await SupabaseStorage.upload_object(
                ASSIGNMENT_STORAGE_BUCKET,
                object_key,
                content,
                row["mime_type"],
            )
            try:
                uploaded_content = await SupabaseStorage.download_object(
                    ASSIGNMENT_STORAGE_BUCKET,
                    object_key,
                    max_bytes=len(content),
                )
                if uploaded_content != content:
                    raise RuntimeError(f"Supabase object verification failed for file_id={row['file_id']}")
                updated = await session.execute(
                    text(
                        "UPDATE public.files "
                        "SET storage_bucket = :storage_bucket, storage_url = :storage_url, "
                        "sha256_hash = COALESCE(sha256_hash, :sha256_hash) "
                        "WHERE file_id = :file_id AND storage_url = :old_storage_url"
                    ),
                    {
                        "storage_bucket": ASSIGNMENT_STORAGE_BUCKET,
                        "storage_url": object_key,
                        "sha256_hash": content_hash,
                        "file_id": row["file_id"],
                        "old_storage_url": row["storage_url"],
                    },
                )
                if updated.rowcount != 1:
                    raise RuntimeError(f"File row changed while migrating file_id={row['file_id']}")
                await session.commit()
            except Exception:
                await session.rollback()
                try:
                    await SupabaseStorage.delete_object(ASSIGNMENT_STORAGE_BUCKET, object_key)
                except Exception:
                    logger.exception("Could not remove unreferenced object after migration failure")
                raise
            processed += 1
    return processed


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    args = parse_args()
    try:
        count = await migrate(args.legacy_root, args.apply)
    finally:
        await engine.dispose()
    action = "Migrated" if args.apply else "Validated"
    logger.info("%s %s local assignment file(s).", action, count)
    if not args.apply and count:
        logger.info("Run again with --apply to upload them and update their database records.")


if __name__ == "__main__":
    asyncio.run(main())
