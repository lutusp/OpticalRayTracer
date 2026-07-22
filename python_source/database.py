"""
SQLite database layer for ray tracer sessions.

Each saved session is its own .db file inside the session_databases/ directory.
The session's display name becomes the filename (sanitized for portability).

Schema inside each file:
  session_meta  -- one row holding the session name and trace parameters
  lenses        -- one row per lens, individual columns, no JSON

Startup: the session_databases/ directory is created automatically if missing.
"""

import sqlite3
import os
import re
from datetime import datetime, timezone
from dataclasses import dataclass
from typing import Optional, List

# Database directory lives alongside this module.
_DB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "session_databases")

# Sanitize a session name → valid filename on Linux & Windows.
# Allowed: a-z A-Z 0-9 _ - . (spaces/dots become underscores; other chars stripped)
_SANITIZE_RE = re.compile(r'[^a-zA-Z0-9_\-.]')


def _sanitize_name(name: str) -> str:
    """Convert a session name into a safe filename stem."""
    stem = _SANITIZE_RE.sub('_', name)
    # Collapse multiple underscores/dots
    stem = re.sub(r'[_\.]{2,}', '_', stem)
    # Strip leading/trailing separators
    stem = stem.strip('_-.')
    # SQLite files should not be empty
    if not stem:
        stem = 'unnamed'
    # Truncate to a reasonable length (Linux max is 255 minus .db)
    if len(stem) > 245:
        stem = stem[:245]
    return stem


def name_to_db_path(name: str) -> str:
    """Return the absolute path for a session-named database file."""
    return os.path.join(_DB_DIR, _sanitize_name(name) + ".db")


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class LensRow:
    """One lens within a session."""
    id: Optional[int] = None
    name: str = ""
    enabled: bool = True
    x_offset: float = 0.0
    y_offset: float = 0.0
    left_surface: str = ""
    right_surface: str = ""
    a_value: float = 0.5
    b_value: float = 0.5
    refractive_index: float = 1.5
    rect_width: float = 0.65
    rect_height: float = 1.5
    auto_align: bool = True
    element_type: str = "lens"
    rotation_deg: float = 0.0


@dataclass
class SessionConfig:
    """A saved ray tracer session (backed by one .db file)."""
    id: Optional[int] = None          # unused now; the file IS the session
    name: str = ""                    # also the filename stem
    ray_count: int = 20
    ray_center_y_user: float = 0.0
    ray_height_user: float = 1.5
    target_x_user: float = 1.9
    convergence_angle_deg: float = 0.0
    tilt_angle_deg: float = 0.0
    display_width: float = 800.0
    display_height: float = 400.0
    created_at: str = ""
    updated_at: str = ""


# ---------------------------------------------------------------------------
# Directory / connection helpers
# ---------------------------------------------------------------------------

def _ensure_db_dir() -> None:
    """Create the database directory if it doesn't exist."""
    os.makedirs(_DB_DIR, exist_ok=True)


def _connection_for(name: str) -> sqlite3.Connection:
    """Return a connection to the named session's database file."""
    _ensure_db_dir()
    path = name_to_db_path(name)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    _init_schema(conn)
    return conn


def _init_schema(conn: sqlite3.Connection) -> None:
    """Create tables if they don't exist."""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS session_meta (
            id                  INTEGER PRIMARY KEY CHECK (id = 1),
            session_name        TEXT    NOT NULL,
            ray_count           INTEGER NOT NULL,
            ray_center_y_user   REAL    NOT NULL,
            ray_height_user     REAL    NOT NULL,
            target_x_user       REAL    NOT NULL,
            convergence_angle_deg REAL  NOT NULL,
            tilt_angle_deg      REAL    NOT NULL,
            display_width       REAL    NOT NULL,
            display_height      REAL    NOT NULL,
            created_at          TEXT    NOT NULL,
            updated_at          TEXT    NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS lenses (
            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
            name                TEXT    NOT NULL,
            enabled             INTEGER NOT NULL,
            x_offset            REAL    NOT NULL,
            y_offset            REAL    NOT NULL,
            left_surface        TEXT    NOT NULL,
            right_surface       TEXT    NOT NULL,
            a_value             REAL    NOT NULL,
            b_value             REAL    NOT NULL,
            refractive_index    REAL    NOT NULL,
            rect_width          REAL    NOT NULL,
            rect_height         REAL    NOT NULL,
            auto_align          INTEGER NOT NULL,
            element_type        TEXT    NOT NULL DEFAULT 'lens',
            rotation_deg        REAL    NOT NULL
        )
    """)
    conn.commit()

    # Migrate old schema: mirror_mode INTEGER → element_type TEXT
    try:
        col_info = conn.execute("PRAGMA table_info(lenses)").fetchall()
        col_names = [c[1] for c in col_info]
        if 'element_type' not in col_names and 'mirror_mode' in col_names:
            # SQLite doesn't support ALTER COLUMN; recreate the table
            rows = conn.execute("SELECT * FROM lenses").fetchall()
            conn.execute("DROP TABLE lenses")
            conn.execute("""
                CREATE TABLE lenses (
                    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
                    name                TEXT    NOT NULL,
                    enabled             INTEGER NOT NULL,
                    x_offset            REAL    NOT NULL,
                    y_offset            REAL    NOT NULL,
                    left_surface        TEXT    NOT NULL,
                    right_surface       TEXT    NOT NULL,
                    a_value             REAL    NOT NULL,
                    b_value             REAL    NOT NULL,
                    refractive_index    REAL    NOT NULL,
                    rect_width          REAL    NOT NULL,
                    rect_height         REAL    NOT NULL,
                    auto_align          INTEGER NOT NULL,
                    element_type        TEXT    NOT NULL DEFAULT 'lens',
                    rotation_deg        REAL    NOT NULL
                )
            """)
            for r in rows:
                mirror = bool(r[col_names.index('mirror_mode')])
                auto_align = bool(r[col_names.index('auto_align')])
                rotation_deg = r[col_names.index('rotation_deg')]
                conn.execute(
                    """INSERT INTO lenses (id, name, enabled, x_offset, y_offset,
                       left_surface, right_surface, a_value, b_value,
                       refractive_index, rect_width, rect_height,
                       auto_align, element_type, rotation_deg)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8],
                     r[9], r[10], r[11], auto_align, 'mirror' if mirror else 'lens',
                     rotation_deg),
                )
            conn.commit()
        elif 'element_type' not in col_names:
            # DB has neither column — recreate from scratch with defaults
            conn.execute("DROP TABLE lenses")
            conn.execute("""
                CREATE TABLE lenses (
                    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
                    name                TEXT    NOT NULL,
                    enabled             INTEGER NOT NULL,
                    x_offset            REAL    NOT NULL,
                    y_offset            REAL    NOT NULL,
                    left_surface        TEXT    NOT NULL,
                    right_surface       TEXT    NOT NULL,
                    a_value             REAL    NOT NULL,
                    b_value             REAL    NOT NULL,
                    refractive_index    REAL    NOT NULL,
                    rect_width          REAL    NOT NULL,
                    rect_height         REAL    NOT NULL,
                    auto_align          INTEGER NOT NULL,
                    element_type        TEXT    NOT NULL DEFAULT 'lens',
                    rotation_deg        REAL    NOT NULL
                )
            """)
            conn.commit()
    except Exception:
        pass


def _meta_to_session(row: sqlite3.Row) -> SessionConfig:
    return SessionConfig(
        name=row["session_name"],
        ray_count=row["ray_count"],
        ray_center_y_user=row["ray_center_y_user"],
        ray_height_user=row["ray_height_user"],
        target_x_user=row["target_x_user"],
        convergence_angle_deg=row["convergence_angle_deg"],
        tilt_angle_deg=row["tilt_angle_deg"],
        display_width=row["display_width"],
        display_height=row["display_height"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _row_to_lens(row: sqlite3.Row) -> LensRow:
    return LensRow(
        id=row["id"],
        name=row["name"],
        enabled=bool(row["enabled"]),
        x_offset=row["x_offset"],
        y_offset=row["y_offset"],
        left_surface=row["left_surface"],
        right_surface=row["right_surface"],
        a_value=row["a_value"],
        b_value=row["b_value"],
        refractive_index=row["refractive_index"],
        rect_width=row["rect_width"],
        rect_height=row["rect_height"],
        auto_align=bool(row["auto_align"]),
        element_type=row["element_type"],
        rotation_deg=row["rotation_deg"],
    )


# ---------------------------------------------------------------------------
# CRUD: list / read / write / delete
# ---------------------------------------------------------------------------

def list_sessions() -> List[SessionConfig]:
    """Scan the session_databases directory for .db files and return their metadata.

    The session name is derived from the filename stem (not the internal
    session_name column), so the list is always consistent with the files
    actually present on disk.
    """
    _ensure_db_dir()
    results = []
    try:
        entries = os.listdir(_DB_DIR)
    except OSError:
        return results

    for fname in entries:
        if not fname.endswith(".db"):
            continue
        stem = fname[:-3]  # strip .db → session name
        path = os.path.join(_DB_DIR, fname)
        if not os.path.isfile(path):
            continue
        try:
            conn = sqlite3.connect(path)
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT * FROM session_meta WHERE id = 1"
            ).fetchone()
            conn.close()
            if row is not None:
                s = _meta_to_session(row)
                # Use filename stem as the canonical session name so the
                # identifier always matches the actual file on disk.
                s.name = stem
                s.id = hash(path)  # stable int, not meaningful beyond API
                results.append(s)
        except Exception:
            # Corrupt or inaccessible file -- skip silently
            continue

    # Sort alphabetically by name
    results.sort(key=lambda s: s.name)
    return results


def load_session_by_name(name: str) -> Optional[SessionConfig]:
    """Load a session's metadata by filename stem. Returns None if not found."""
    _ensure_db_dir()
    # Use the filename stem directly — the API identifier IS the filename.
    # If the name is already sanitized (which it is when passed from the API),
    # just append .db. If it might have special chars, sanitize first.
    clean_name = _sanitize_name(name) if not name.endswith(".db") else name[:-3]
    path = name_to_db_path(clean_name)
    if not os.path.isfile(path):
        return None
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            "SELECT * FROM session_meta WHERE id = 1"
        ).fetchone()
        if row is None:
            return None
        s = _meta_to_session(row)
        # Override with filename stem as canonical name
        s.name = clean_name
        s.id = hash(path)
        return s
    finally:
        conn.close()


def load_lenses_by_name(name: str) -> List[LensRow]:
    """Load all lenses for a session by display name."""
    path = name_to_db_path(name)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    _init_schema(conn)
    try:
        rows = conn.execute(
            "SELECT * FROM lenses ORDER BY id"
        ).fetchall()
        return [_row_to_lens(r) for r in rows]
    finally:
        conn.close()


def _connection_for_path(path: str) -> sqlite3.Connection:
    """Return a connection to a specific .db file path, creating schema if needed."""
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    _init_schema(conn)
    return conn


def save_session(config: SessionConfig, lens_rows: List[LensRow]) -> str:
    """Save (or overwrite) a session. Returns the sanitized filename stem."""
    now = datetime.now(timezone.utc).isoformat()
    name = config.name or "unnamed"
    path = name_to_db_path(name)
    _ensure_db_dir()

    conn = _connection_for_path(path)
    try:
        # Upsert session_meta (id=1 is the only row)
        conn.execute("""
            INSERT INTO session_meta (id, session_name, ray_count,
                ray_center_y_user, ray_height_user, target_x_user,
                convergence_angle_deg, tilt_angle_deg,
                display_width, display_height, created_at, updated_at)
            VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                session_name=excluded.session_name,
                ray_count=excluded.ray_count,
                ray_center_y_user=excluded.ray_center_y_user,
                ray_height_user=excluded.ray_height_user,
                target_x_user=excluded.target_x_user,
                convergence_angle_deg=excluded.convergence_angle_deg,
                tilt_angle_deg=excluded.tilt_angle_deg,
                display_width=excluded.display_width,
                display_height=excluded.display_height,
                updated_at=excluded.updated_at
        """, (
            name,
            config.ray_count,
            config.ray_center_y_user,
            config.ray_height_user,
            config.target_x_user,
            config.convergence_angle_deg,
            config.tilt_angle_deg,
            config.display_width,
            config.display_height,
            config.created_at or now,
            now,
        ))

        # Replace all lenses
        conn.execute("DELETE FROM lenses")
        for lens in lens_rows:
            conn.execute(
                """INSERT INTO lenses (name, enabled, x_offset, y_offset,
                   left_surface, right_surface, a_value, b_value,
                   refractive_index, rect_width, rect_height,
                   auto_align, element_type, rotation_deg)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    lens.name,
                    1 if lens.enabled else 0,
                    lens.x_offset, lens.y_offset,
                    lens.left_surface, lens.right_surface,
                    lens.a_value, lens.b_value,
                    lens.refractive_index,
                    lens.rect_width, lens.rect_height,
                    1 if lens.auto_align else 0,
                    lens.element_type,
                    lens.rotation_deg,
                ),
            )

        conn.commit()
    finally:
        conn.close()

    return _sanitize_name(name)


def delete_session_by_name(name: str) -> bool:
    """Delete a session's database file. Returns True if file was removed."""
    path = name_to_db_path(name)
    try:
        os.remove(path)
        return True
    except FileNotFoundError:
        return False
    except OSError:
        return False


def save_default_session() -> str:
    """Create and return the default session name (only if none exist yet).

    If a database directory exists but is empty, writes a default session.
    Returns the session name that was created, or None if sessions already exist.
    """
    _ensure_db_dir()
    existing = list_sessions()
    if existing:
        return None

    now = datetime.now(timezone.utc).isoformat()
    config = SessionConfig(
        name="Default",
        ray_count=20,
        ray_center_y_user=0.0,
        ray_height_user=1.5,
        target_x_user=1.9,
        convergence_angle_deg=0.0,
        tilt_angle_deg=0.0,
        display_width=800.0,
        display_height=400.0,
        created_at=now,
        updated_at=now,
    )
    lens_rows = [LensRow(
        name="Lens 1",
        enabled=True,
        x_offset=0.0,
        y_offset=0.0,
        left_surface="-A*sqrt(1-y*y)",
        right_surface="B*sqrt(1-y*y)",
        a_value=0.5,
        b_value=0.5,
        refractive_index=1.5,
        rect_width=0.65,
        rect_height=1.5,
        auto_align=True,
        element_type="lens",
        rotation_deg=0.0,
    )]
    save_session(config, lens_rows)
    return config.name


def clone_session(source_name: str, suffix: str = "_01") -> str | None:
    """Clone a session database file with a new name (source_name + suffix).
    Returns the new session name, or None if the source was not found."""
    src_path = name_to_db_path(source_name)
    if not os.path.isfile(src_path):
        return None

    new_name = f"{source_name}{suffix}"
    new_path = name_to_db_path(new_name)
    _ensure_db_dir()

    import shutil
    shutil.copy2(src_path, new_path)

    conn = _connection_for_path(new_path)
    try:
        conn.execute(
            "UPDATE session_meta SET session_name = ?, updated_at = ?",
            (new_name, datetime.now(timezone.utc).isoformat()),
        )
        conn.commit()
    finally:
        conn.close()

    return new_name


def list_session_names() -> List[str]:
    """Return a sorted list of saved session names (filename stems without .db)."""
    _ensure_db_dir()
    names = []
    try:
        for fname in os.listdir(_DB_DIR):
            if fname.endswith(".db"):
                stem = fname[:-3]  # strip .db
                names.append(stem)
    except OSError:
        pass
    return sorted(names)
