"""Item library, FTS5 search, detail, revisioned edit, and delete endpoints."""

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status

from engine.auth import get_current_user
from engine.db import Database
from engine.extractors.validation import compute_edited_recipe_status
from engine.models import (
    ItemDetail,
    ItemsListResponse,
    ItemUpdateRequest,
    TargetType,
)

router = APIRouter()


@router.get("/v1/items", response_model=ItemsListResponse, tags=["items"])
async def list_items(
    request: Request,
    item_type: TargetType | None = Query(default=None, alias="type"),
    q: str | None = Query(default=None),
    created_by: str | None = Query(default=None),
    _: str = Depends(get_current_user),
) -> ItemsListResponse:
    db: Database = request.app.state.db
    normalized_q = q.strip() if q and q.strip() else None
    normalized_created_by = created_by.strip() if created_by and created_by.strip() else None
    items = db.list_items(
        item_type=item_type,
        q=normalized_q,
        created_by=normalized_created_by,
    )
    return ItemsListResponse(items=items)


@router.get("/v1/items/{item_id}", response_model=ItemDetail, tags=["items"])
async def get_item(
    item_id: str,
    request: Request,
    _: str = Depends(get_current_user),
) -> ItemDetail:
    db: Database = request.app.state.db
    item = db.get_item(item_id)
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Item '{item_id}' not found",
        )
    return item


@router.patch("/v1/items/{item_id}", response_model=ItemDetail, tags=["items"])
async def update_item(
    item_id: str,
    body: ItemUpdateRequest,
    request: Request,
    current_user: str = Depends(get_current_user),
) -> ItemDetail:
    db: Database = request.app.state.db
    existing = db.get_item(item_id)
    if existing is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Item '{item_id}' not found",
        )

    base_payload = (
        body.payload.model_copy(deep=True)
        if body.payload is not None
        else existing.payload.model_copy(deep=True)
    )
    updates: dict[str, str] = {}
    if body.title is not None:
        updates["title"] = body.title
    if body.summary is not None:
        updates["summary"] = body.summary

    new_payload = base_payload.model_copy(update=updates) if updates else base_payload
    if new_payload == existing.payload:
        return existing
    new_status = compute_edited_recipe_status(new_payload)

    updated = db.update_item(
        item_id=item_id,
        payload=new_payload,
        status=new_status,
        edited_by=current_user,
    )
    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Item '{item_id}' not found",
        )
    return updated


@router.delete("/v1/items/{item_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["items"])
async def delete_item(
    item_id: str,
    request: Request,
    _: str = Depends(get_current_user),
) -> Response:
    db: Database = request.app.state.db
    deleted = db.delete_item(item_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Item '{item_id}' not found",
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
