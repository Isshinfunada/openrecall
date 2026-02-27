import glob
import os
import sqlite3
import logging
import time
from collections import namedtuple
import numpy as np
from typing import Any, List, Optional, Tuple

from openrecall.config import db_path, screenshots_path

logger = logging.getLogger(__name__)

# Define the structure of a database entry using namedtuple
Entry = namedtuple("Entry", ["id", "app", "title", "text", "timestamp", "embedding"])


def create_db() -> None:
    """
    Creates the SQLite database and the 'entries' table if they don't exist.

    The table schema includes columns for an auto-incrementing ID, application name,
    window title, extracted text, timestamp, and text embedding.
    """
    try:
        with sqlite3.connect(db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """CREATE TABLE IF NOT EXISTS entries (
                       id INTEGER PRIMARY KEY AUTOINCREMENT,
                       app TEXT,
                       title TEXT,
                       text TEXT,
                       timestamp INTEGER UNIQUE,
                       embedding BLOB
                   )"""
            )
            # Add index on timestamp for faster lookups
            cursor.execute(
                "CREATE INDEX IF NOT EXISTS idx_timestamp ON entries (timestamp)"
            )
            conn.commit()
    except sqlite3.Error as e:
        print(f"Database error during table creation: {e}")


def get_all_entries() -> List[Entry]:
    """
    Retrieves all entries from the database.

    Returns:
        List[Entry]: A list of all entries as Entry namedtuples.
                     Returns an empty list if the table is empty or an error occurs.
    """
    entries: List[Entry] = []
    try:
        with sqlite3.connect(db_path) as conn:
            conn.row_factory = sqlite3.Row  # Return rows as dictionary-like objects
            cursor = conn.cursor()
            cursor.execute("SELECT id, app, title, text, timestamp, embedding FROM entries ORDER BY timestamp DESC")
            results = cursor.fetchall()
            for row in results:
                # Deserialize the embedding blob back into a NumPy array
                embedding = np.frombuffer(row["embedding"], dtype=np.float32) # Assuming float32, adjust if needed
                entries.append(
                    Entry(
                        id=row["id"],
                        app=row["app"],
                        title=row["title"],
                        text=row["text"],
                        timestamp=row["timestamp"],
                        embedding=embedding,
                    )
                )
    except sqlite3.Error as e:
        print(f"Database error while fetching all entries: {e}")
    return entries


def get_timestamps() -> List[int]:
    """
    Retrieves all timestamps from the database, ordered descending.

    Returns:
        List[int]: A list of all timestamps.
                   Returns an empty list if the table is empty or an error occurs.
    """
    timestamps: List[int] = []
    try:
        with sqlite3.connect(db_path) as conn:
            cursor = conn.cursor()
            # Use the index for potentially faster retrieval
            cursor.execute("SELECT timestamp FROM entries ORDER BY timestamp DESC")
            results = cursor.fetchall()
            timestamps = [result[0] for result in results]
    except sqlite3.Error as e:
        print(f"Database error while fetching timestamps: {e}")
    return timestamps


def insert_entry(
    text: str, timestamp: int, embedding: np.ndarray, app: str, title: str
) -> Optional[int]:
    """
    Inserts a new entry into the database.

    Args:
        text (str): The extracted text content.
        timestamp (int): The Unix timestamp of the screenshot.
        embedding (np.ndarray): The embedding vector for the text.
        app (str): The name of the active application.
        title (str): The title of the active window.

    Returns:
        Optional[int]: The ID of the newly inserted row, or None if insertion fails.
                       Prints an error message to stderr on failure.
    """
    embedding_bytes: bytes = embedding.astype(np.float32).tobytes() # Ensure consistent dtype
    last_row_id: Optional[int] = None
    try:
        with sqlite3.connect(db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """INSERT INTO entries (text, timestamp, embedding, app, title)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(timestamp) DO NOTHING""", # Avoid duplicates based on timestamp
                (text, timestamp, embedding_bytes, app, title),
            )
            conn.commit()
            if cursor.rowcount > 0: # Check if insert actually happened
                last_row_id = cursor.lastrowid
            # else:
                # Optionally log that a duplicate timestamp was encountered
                # print(f"Skipped inserting entry with duplicate timestamp: {timestamp}")

    except sqlite3.Error as e:
        # More specific error handling can be added (e.g., IntegrityError for UNIQUE constraint)
        print(f"Database error during insertion: {e}")
    return last_row_id


def migrate_embeddings(target_dim: int = 512) -> None:
    """
    Re-embeds all existing entries whose embedding dimension doesn't match target_dim.

    This handles the migration from all-MiniLM-L6-v2 (384-dim) to ruri-v3-130m (512-dim).
    Entries are detected by checking the byte length of the embedding BLOB:
    old = 384 * 4 = 1536 bytes, new = 512 * 4 = 2048 bytes.
    """
    from openrecall.nlp import get_embedding

    target_bytes = target_dim * 4  # float32 = 4 bytes

    try:
        with sqlite3.connect(db_path) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            cursor.execute(
                "SELECT id, text, LENGTH(embedding) as emb_len FROM entries "
                "WHERE LENGTH(embedding) != ?",
                (target_bytes,),
            )
            rows = cursor.fetchall()

            if not rows:
                logger.info("No embedding migration needed.")
                return

            logger.info(f"Migrating {len(rows)} embeddings to {target_dim}-dim...")

            for row in rows:
                text = row["text"]
                if not text or text.isspace():
                    continue

                new_emb = get_embedding(text)
                new_bytes = new_emb.astype(np.float32).tobytes()

                cursor.execute(
                    "UPDATE entries SET embedding = ? WHERE id = ?",
                    (new_bytes, row["id"]),
                )

            conn.commit()
            logger.info(f"Embedding migration complete: {len(rows)} entries updated.")

    except Exception as e:
        logger.error(f"Embedding migration failed: {e}", exc_info=True)


def cleanup_old_entries(retention_days: int = 5) -> None:
    """
    Delete DB entries and screenshot files older than retention_days.

    Runs at startup to keep storage usage bounded.
    Screenshots are identified by timestamp-based filenames (e.g. 1740000000.webp).
    """
    cutoff_ts = time.time() - (retention_days * 86400)

    try:
        with sqlite3.connect(db_path) as conn:
            cursor = conn.cursor()

            # Count entries to delete (for logging)
            cursor.execute(
                "SELECT COUNT(*) FROM entries WHERE timestamp < ?", (cutoff_ts,)
            )
            count = cursor.fetchone()[0]

            if count == 0:
                logger.info(
                    f"Storage cleanup: no entries older than {retention_days} days."
                )
                return

            # Delete old DB entries
            cursor.execute("DELETE FROM entries WHERE timestamp < ?", (cutoff_ts,))
            conn.commit()

            logger.info(
                f"Storage cleanup: deleted {count} DB entries "
                f"older than {retention_days} days."
            )

    except sqlite3.Error as e:
        logger.error(f"Storage cleanup DB error: {e}")

    # Delete old screenshot files
    deleted_files = 0
    try:
        for f in glob.glob(os.path.join(screenshots_path, "*.webp")):
            try:
                ts = int(os.path.basename(f).replace(".webp", ""))
                if ts < cutoff_ts:
                    os.remove(f)
                    deleted_files += 1
            except (ValueError, OSError):
                pass

        if deleted_files > 0:
            logger.info(
                f"Storage cleanup: deleted {deleted_files} screenshot files."
            )
    except Exception as e:
        logger.error(f"Storage cleanup screenshot error: {e}")
