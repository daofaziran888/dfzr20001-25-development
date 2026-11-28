"""萎凋交料与杀青补秤路由：实物交接、秤单、欠重回执、补秤入口、投叶受理。

路由前缀 /api/leaf-handover，与通用资源路由并存；状态流转只在领域服务内判断。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.services.fixing import FixingService
from app.services.leaf_handover import leaf_handover_service

router = APIRouter(prefix="/api/leaf-handover", tags=["萎凋交料与杀青补秤"])


class HandoverPayload(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)


class TicketPayload(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)


class ShortagePayload(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)


class AcceptLeafPayload(BaseModel):
    handover_id: int
    ticket_id: int


def _require(entry: dict[str, Any] | None, message: str) -> dict[str, Any]:
    if entry is None:
        raise HTTPException(status_code=400, detail=message)
    return entry


@router.post("/handovers")
def create_handover(payload: HandoverPayload) -> dict[str, Any]:
    """登记萎凋交料草稿（先办实物交接的第一步）。"""
    entry, errors = leaf_handover_service.create_handover(payload.values)
    if entry is None:
        raise HTTPException(status_code=400, detail="；".join(errors))
    return {"ok": True, "message": "萎凋交料草稿已登记", "entry": entry}


@router.post("/handovers/{handover_id}/confirm")
def confirm_handover(handover_id: int) -> dict[str, Any]:
    """完成实物交接，杀青工位才能受理投叶。"""
    entry, message = leaf_handover_service.confirm_handover(handover_id)
    if entry is None:
        raise HTTPException(status_code=400, detail=message)
    return {"ok": True, "message": message, "entry": entry}


@router.post("/handovers/{handover_id}/tickets")
def add_ticket(handover_id: int, payload: TicketPayload) -> dict[str, Any]:
    """登记同筐秤单；重量留空=未知（待补秤），显式 0=实测0（不可投料），两栏分开。"""
    ticket, errors = leaf_handover_service.add_weighing_ticket(handover_id, payload.values)
    if ticket is None:
        raise HTTPException(status_code=400, detail="；".join(errors))
    return {"ok": True, "message": "秤单已登记", "entry": ticket}


@router.post("/handovers/{handover_id}/shortage")
def register_shortage(handover_id: int, payload: ShortagePayload) -> dict[str, Any]:
    """登记欠重处理回执：两份真实秤单的差异被确认，原始记录不修改。"""
    receipt, message = leaf_handover_service.register_shortage(handover_id, payload.values)
    if receipt is None:
        raise HTTPException(status_code=400, detail=message)
    return {"ok": True, "message": message, "entry": receipt}


@router.get("/handovers/{handover_id}/supplement")
def supplement_tickets(handover_id: int) -> dict[str, Any]:
    """补秤入口：只返回属于此次交接实际同筐的秤单，并按可补/待补/实测0/已占用分栏。"""
    detail = leaf_handover_service.supplement_tickets(handover_id)
    if detail["basket_no"] is None:
        raise HTTPException(status_code=404, detail=f"交接单 {handover_id} 不存在")
    return {"ok": True, "detail": detail}


@router.get("/handovers/{handover_id}")
def handover_detail(handover_id: int) -> dict[str, Any]:
    """继续办理：原来缺量、两份真实秤单、欠重回执与账上减少重量。"""
    detail = leaf_handover_service.handover_detail(handover_id)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"交接单 {handover_id} 不存在")
    return {"ok": True, "detail": detail}


@router.post("/fixing/{fixing_id}/accept")
def accept_leaf(fixing_id: int, payload: AcceptLeafPayload) -> dict[str, Any]:
    """一筐一次投叶受理：登记实际投入与源萎凋记录，扣减同筐账面剩量。"""
    entry, message = leaf_handover_service.accept_leaf(
        fixing_id, payload.handover_id, payload.ticket_id
    )
    if entry is None:
        raise HTTPException(status_code=400, detail=message)
    return {"ok": True, "message": message, "entry": entry}


@router.get("/fixing/{fixing_id}/weight-context")
def fixing_weight_context(fixing_id: int) -> dict[str, Any]:
    """查询杀青记录采用的投叶量、两次称量与欠重回执。"""
    context = leaf_handover_service.fixing_weight_context(fixing_id)
    if context is None:
        raise HTTPException(status_code=404, detail=f"杀青记录 {fixing_id} 不存在")
    return {"ok": True, "detail": context}


@router.get("/deliveries")
def delivery_list() -> dict[str, Any]:
    """萎凋交料列表：核对每锅采用值、两次称量与账上实际减少重量。"""
    return {"ok": True, "items": leaf_handover_service.delivery_list()}
