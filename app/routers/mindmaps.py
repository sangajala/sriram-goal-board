"""Mind maps.

A mind map is a free-form canvas of nodes and connections attached to one
goal, milestone, or step - one map per item. The whole canvas is saved at
once as JSON, because that is how it is edited: there is no use case for
querying a single node.
"""

from __future__ import annotations

import json
from typing import List

from fastapi import APIRouter, HTTPException, Response, status

from ..db import connect, transaction, utcnow
from ..deps import CurrentUser, Row, owned_entity
from ..schemas import (
    MindMapCanvas,
    MindMapOut,
    MindMapSave,
    MindMapSummary,
)

router = APIRouter(prefix="/api/mindmaps", tags=["mind maps"])


def _entity_title(entity_type: str, row: Row) -> str:
    return str(row["title"]) if "title" in row.keys() else f"{entity_type} {row['id']}"


def _parse_canvas(raw: str) -> MindMapCanvas:
    """Read a stored canvas, tolerating anything we can no longer validate."""
    try:
        return MindMapCanvas.model_validate(json.loads(raw))
    except Exception:
        # A stored map that no longer fits the schema should not make the
        # endpoint fail; hand back an empty canvas so the user can redraw.
        return MindMapCanvas()


@router.get("", response_model=List[MindMapSummary])
def list_mind_maps(user: Row = CurrentUser) -> List[MindMapSummary]:
    """Every saved map for this user, newest first."""
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT entity_type, entity_id, title, data, updated_at
            FROM mind_maps WHERE user_id = ?
            ORDER BY updated_at DESC, id DESC
            """,
            (int(user["id"]),),
        ).fetchall()

    summaries: List[MindMapSummary] = []
    for row in rows:
        canvas = _parse_canvas(row["data"])
        summaries.append(
            MindMapSummary(
                entity_type=row["entity_type"],
                entity_id=int(row["entity_id"]),
                title=row["title"],
                node_count=len(canvas.nodes),
                updated_at=row["updated_at"],
            )
        )
    return summaries


@router.get("/{entity_type}/{entity_id}", response_model=MindMapOut)
def read_mind_map(entity_type: str, entity_id: int, user: Row = CurrentUser) -> MindMapOut:
    """The saved map for an item, or an empty canvas if it has none yet."""
    with connect() as conn:
        entity = owned_entity(conn, entity_type, entity_id, int(user["id"]))
        row = conn.execute(
            "SELECT title, data, updated_at FROM mind_maps WHERE entity_type = ? AND entity_id = ?",
            (entity_type, entity_id),
        ).fetchone()

    return MindMapOut(
        entity_type=entity_type,
        entity_id=entity_id,
        entity_title=_entity_title(entity_type, entity),
        title=row["title"] if row else "",
        canvas=_parse_canvas(row["data"]) if row else MindMapCanvas(),
        updated_at=row["updated_at"] if row else "",
    )


@router.put("/{entity_type}/{entity_id}", response_model=MindMapOut)
def save_mind_map(
    entity_type: str, entity_id: int, body: MindMapSave, user: Row = CurrentUser
) -> MindMapOut:
    """Create or replace the map for an item."""
    now = utcnow()
    payload = json.dumps(body.canvas.model_dump(), separators=(",", ":"))

    with transaction() as conn:
        entity = owned_entity(conn, entity_type, entity_id, int(user["id"]))
        existing = conn.execute(
            "SELECT id FROM mind_maps WHERE entity_type = ? AND entity_id = ?",
            (entity_type, entity_id),
        ).fetchone()

        if existing is None:
            conn.execute(
                """
                INSERT INTO mind_maps
                    (user_id, entity_type, entity_id, title, data, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (int(user["id"]), entity_type, entity_id, body.title, payload, now, now),
            )
        else:
            conn.execute(
                "UPDATE mind_maps SET title = ?, data = ?, updated_at = ? WHERE id = ?",
                (body.title, payload, now, int(existing["id"])),
            )

        entity_title = _entity_title(entity_type, entity)

    return MindMapOut(
        entity_type=entity_type,
        entity_id=entity_id,
        entity_title=entity_title,
        title=body.title,
        canvas=body.canvas,
        updated_at=now,
    )


@router.delete("/{entity_type}/{entity_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_mind_map(entity_type: str, entity_id: int, user: Row = CurrentUser) -> Response:
    with transaction() as conn:
        owned_entity(conn, entity_type, entity_id, int(user["id"]))
        cursor = conn.execute(
            "DELETE FROM mind_maps WHERE entity_type = ? AND entity_id = ? AND user_id = ?",
            (entity_type, entity_id, int(user["id"])),
        )
        if cursor.rowcount == 0:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No mind map saved for this item")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
