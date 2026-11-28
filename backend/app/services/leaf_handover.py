"""萎凋交料与杀青补秤领域服务。

承载杀青工位「投叶量为空」空态下的完整实物流程：
1. 先办实物交接：萎凋组把同筐萎凋实物交给杀青工位（leaf_handover）。
2. 秤单是原始称量记录（leaf_weighing）：同一筐可以有两份有效秤单（萎凋组原秤、
   杀青现场复查），登记后永久保留、互不覆盖。
3. 未知（没称出来，weight_known=False / weighed_weight=None）与实测为 0
   （weight_known=True / weighed_weight=0.0）在存储与展示上始终分开。
4. 补秤入口只放行「属于此次交接实际同筐、有效、未受理、可核且大于 0」的秤单。
5. 欠重处理回执（weight_shortage_receipt）记录两份真实秤单的差异，缺重确认后
   两份原始记录仍然都达到用料要求时，任选一份受理；一筐只受理一次投叶。
6. 受理时同时登记杀青记录的实际投入与源萎凋记录，并扣减同筐账面剩量（不负）。
"""
from __future__ import annotations

import time
from typing import Any

from app.store import store

# 这锅杀青的用料要求（公斤）：两份有效原始记录都达到该值才算够料
DEFAULT_MIN_POT_WEIGHT = 8.0


class LeafHandoverService:
    """萎凋交料聚合：交接单为根，秤单与欠重回执挂在同一次交接（同筐）下。"""

    MODULE = "leaf_handover"

    def __init__(self) -> None:
        self._seq = 0

    # ── 内部工具 ──

    def _next_no(self, prefix: str) -> str:
        self._seq += 1
        return f"{prefix}-{int(time.time()) % 1000000:06d}-{self._seq:02d}"

    def _find_handover(self, handover_id: int) -> dict[str, Any] | None:
        return store.find("leaf_handover", handover_id)

    def tickets_of(self, handover_id: int, *, only_valid: bool = False) -> list[dict[str, Any]]:
        """返回某次交接（同筐）下的全部秤单，按登记先后排列。"""
        rows = [
            dict(t) for t in store.rows("leaf_weighing")
            if t.get("handover_id") == handover_id
        ]
        if only_valid:
            rows = [t for t in rows if t.get("status") == "有效"]
        rows.sort(key=lambda t: int(t.get("id", 0)))
        return rows

    def _receipts_of(self, handover_id: int) -> list[dict[str, Any]]:
        return [
            dict(r) for r in store.rows("weight_shortage_receipt")
            if r.get("handover_id") == handover_id
        ]

    # ── 1. 实物交接 ──

    def create_handover(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        """登记萎凋交料草稿，必须关联已确认的源萎凋记录与同筐账面重量。"""
        errors: list[str] = []
        withering_id = values.get("withering_id")
        if withering_id is None:
            errors.append("必须关联源萎凋记录")
        else:
            withering = store.find("withering", int(withering_id))
            if withering is None:
                errors.append(f"萎凋记录 {withering_id} 不存在")
            elif withering.get("status") != "已确认":
                errors.append(f"萎凋记录 {withering_id} 未确认，不能交接实物")

        basket_no = str(values.get("basket_no") or "").strip()
        if not basket_no:
            errors.append("筐号不能为空")

        book_weight = store.parse_weight(values.get("book_weight", 0))
        if book_weight <= 0:
            errors.append("账面重量必须大于0")

        if errors:
            return None, errors

        # 同一筐同时只允许一张进行中的交接单
        for row in store.rows("leaf_handover"):
            if row.get("basket_no") == basket_no and row.get("status") != "已结案":
                return None, [f"筐 {basket_no} 已有进行中的交接单 {row['handover_no']}"]

        rows = store.rows("leaf_handover")
        entry = {
            "id": max((int(r.get("id", 0)) for r in rows), default=0) + 1,
            "handover_no": values.get("handover_no") or self._next_no("WH"),
            "batch_no": values.get("batch_no") or "",
            "withering_id": int(withering_id),
            "basket_no": basket_no,
            "book_weight": book_weight,
            "available_weight": book_weight,
            "status": "草稿",
            "handed_at": None,
            "handed_by": values.get("handed_by") or "",
            "received_by": values.get("received_by") or "",
            "accepted_fixing_id": None,
            "adopted_ticket_id": None,
            "adopted_weight": None,
            "shortage_confirmed": False,
            "shortage_receipt_id": None,
            "remark": values.get("remark") or "",
        }
        rows.append(entry)
        store.log_event("leaf_handover", entry["id"], "create", {"basket_no": basket_no})
        return entry, []

    def confirm_handover(self, handover_id: int) -> tuple[dict[str, Any] | None, str]:
        """先办实物交接：草稿 -> 已交接，杀青工位此后才能受理投叶。"""
        entry = self._find_handover(handover_id)
        if entry is None:
            return None, f"交接单 {handover_id} 不存在"
        if entry["status"] != "草稿":
            return None, f"交接单状态为「{entry['status']}」，无需重复交接"
        entry["status"] = "已交接"
        entry["handed_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        store.log_event("leaf_handover", handover_id, "handover", {})
        return entry, "实物交接完成，等待杀青工位受理投叶"

    # ── 2. 秤单（原始称量记录）──

    def add_weighing_ticket(
        self, handover_id: int, values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, list[str]]:
        """为某次交接（同筐）登记一份秤单。

        重量留空（None/空串）表示「没称出来」，进入未知栏；
        显式传 0 表示「确实称为 0」，进入实测 0 栏，两栏永不混淆。
        同一筐的第二次称量作为独立有效原始记录保留，不覆盖第一份。
        """
        handover = self._find_handover(handover_id)
        if handover is None:
            return None, [f"交接单 {handover_id} 不存在"]

        raw_weight = values.get("weighed_weight", None)
        if raw_weight is None or str(raw_weight).strip() == "":
            weight_known = False
            weighed_weight: float | None = None
        else:
            weight_known = True
            weighed_weight = store.parse_weight(raw_weight)
            if weighed_weight < 0:
                return None, ["实测重量不能为负"]

        rows = store.rows("leaf_weighing")
        ticket = {
            "id": max((int(r.get("id", 0)) for r in rows), default=0) + 1,
            "ticket_no": values.get("ticket_no") or self._next_no("WT"),
            "handover_id": handover_id,
            "batch_no": handover.get("batch_no", ""),
            "basket_no": handover["basket_no"],
            "weight_known": weight_known,
            "weighed_weight": weighed_weight,
            "weighed_by": values.get("weighed_by") or "",
            "weighed_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "source": values.get("source") or "补秤",
            "status": "有效",
            "fixing_id": None,
            "remark": values.get("remark") or "",
        }
        rows.append(ticket)
        store.log_event(
            "leaf_weighing", ticket["id"], "weigh",
            {"handover_id": handover_id, "weight_known": weight_known,
             "weighed_weight": weighed_weight},
        )
        return ticket, []

    # ── 3. 欠重处理回执 ──

    def register_shortage(
        self, handover_id: int, values: dict[str, Any] | None = None
    ) -> tuple[dict[str, Any] | None, str]:
        """萎凋组核对原秤单与现场复查秤单后确认缺重，登记欠重处理回执。

        两份真实秤单都保留原值，回执只记录差异与核对结论，不改写任何秤单。
        """
        values = values or {}
        handover = self._find_handover(handover_id)
        if handover is None:
            return None, f"交接单 {handover_id} 不存在"
        if handover.get("shortage_confirmed"):
            return None, "缺重登记已经确认，不能重复确认"

        tickets = self.tickets_of(handover_id, only_valid=True)
        known = [t for t in tickets if t["weight_known"]]
        if len(known) < 2:
            return None, "同一筐需要两份可核重量的有效秤单才能登记欠重处理回执"

        original = next((t for t in known if "原秤" in str(t.get("source", ""))), known[0])
        recheck = next((t for t in known if t["id"] != original["id"]), known[1])
        difference = round(
            float(original["weighed_weight"]) - float(recheck["weighed_weight"]), 3
        )

        rows = store.rows("weight_shortage_receipt")
        receipt = {
            "id": max((int(r.get("id", 0)) for r in rows), default=0) + 1,
            "receipt_no": values.get("receipt_no") or self._next_no("WS"),
            "handover_id": handover_id,
            "basket_no": handover["basket_no"],
            "ticket_ids": [original["id"], recheck["id"]],
            "original_ticket_id": original["id"],
            "recheck_ticket_id": recheck["id"],
            "original_weight": original["weighed_weight"],
            "recheck_weight": recheck["weighed_weight"],
            "difference": difference,
            "shortage_status": "缺重已确认",
            "confirmed_by": values.get("confirmed_by") or "萎凋组",
            "remark": values.get("remark") or "",
        }
        rows.append(receipt)
        handover["shortage_confirmed"] = True
        handover["shortage_receipt_id"] = receipt["id"]
        store.log_event(
            "weight_shortage_receipt", receipt["id"], "confirm",
            {"original": original["weighed_weight"], "recheck": recheck["weighed_weight"],
             "difference": difference},
        )
        return receipt, (
            f"欠重处理回执已登记：原秤 {original['weighed_weight']}kg、"
            f"复查 {recheck['weighed_weight']}kg、差 {difference}kg，两份原始秤单均保留"
        )

    # ── 4. 补秤入口 ──

    def supplement_tickets(self, handover_id: int) -> dict[str, Any]:
        """补秤入口：把同筐秤单分成可补空 / 等待补秤(未知) / 实测0 / 已占用四栏。"""
        handover = self._find_handover(handover_id)
        tickets = self.tickets_of(handover_id) if handover else []
        usable: list[dict[str, Any]] = []
        waiting: list[dict[str, Any]] = []
        zero_blocked: list[dict[str, Any]] = []
        used_or_invalid: list[dict[str, Any]] = []
        for ticket in tickets:
            if ticket.get("status") != "有效" or ticket.get("fixing_id") is not None:
                used_or_invalid.append(ticket)
            elif not ticket["weight_known"]:
                waiting.append(ticket)          # 没有可核重量：等待补秤
            elif float(ticket["weighed_weight"]) <= 0:
                zero_blocked.append(ticket)     # 实测 0：不可投料
            else:
                usable.append(ticket)
        return {
            "handover_id": handover_id,
            "basket_no": handover["basket_no"] if handover else None,
            "handover_status": handover["status"] if handover else None,
            "usable_tickets": usable,
            "waiting_tickets": waiting,
            "zero_tickets": zero_blocked,
            "used_or_invalid_tickets": used_or_invalid,
            "min_pot_weight": DEFAULT_MIN_POT_WEIGHT,
        }

    # ── 5. 一筐一次投叶受理 ──

    def accept_leaf(
        self, fixing_id: int, handover_id: int, ticket_id: int
    ) -> tuple[dict[str, Any] | None, str]:
        """杀青工位受理一次投叶。

        不变量：
        - 必须先办实物交接；
        - 只有属于此次交接实际同筐的有效秤单能够补空；
        - 没有可核重量时等待补秤，实测 0 不可投料；
        - 一筐只受理一次投叶，选择任何一份可核定值之后都不能重复领料；
        - 同筐剩量不允许为负；
        - 受理时同时登记实际投入与源萎凋记录，两份真实秤单进快照，原值不改。
        """
        fixing = store.find("fixing", fixing_id)
        if fixing is None:
            return None, f"杀青记录 {fixing_id} 不存在"
        if fixing.get("status") == "已确认":
            return None, "杀青已正式记录，采用的值不允许修改"

        handover = self._find_handover(handover_id)
        if handover is None:
            return None, f"交接单 {handover_id} 不存在"
        if handover["status"] == "草稿":
            return None, "实物尚未交接，请先办理实物交接再受理投叶"
        if handover.get("accepted_fixing_id") is not None:
            return None, (
                f"筐 {handover['basket_no']} 已由杀青记录 "
                f"{handover['accepted_fixing_id']} 受理，一筐只受理一次投叶，不能重复领料"
            )

        ticket = store.find("leaf_weighing", ticket_id)
        if ticket is None:
            return None, f"秤单 {ticket_id} 不存在"
        if (ticket.get("handover_id") != handover_id
                or ticket.get("basket_no") != handover["basket_no"]):
            return None, "该秤单不属于此次交接的实际同筐实物，不能补空"
        if ticket.get("status") != "有效":
            return None, "秤单已作废，不能用于投叶"
        if not ticket["weight_known"]:
            return None, "该秤单没有可核重量，等待补秤后再受理"
        weight = float(ticket["weighed_weight"])
        if weight <= 0:
            return None, "实测重量为0公斤，不可投料"
        if weight < DEFAULT_MIN_POT_WEIGHT:
            return None, (
                f"投叶量 {weight}kg 未达到这锅用料要求 "
                f"{DEFAULT_MIN_POT_WEIGHT}kg，不能受理"
            )
        if weight > float(handover["available_weight"]):
            return None, (
                f"投叶量 {weight}kg 超过同筐剩量 "
                f"{handover['available_weight']}kg，同筐剩量不允许为负"
            )

        # ── 受理：扣减账面、锁定同筐、回写杀青草稿 ──
        handover["available_weight"] = round(
            float(handover["available_weight"]) - weight, 3
        )
        handover["accepted_fixing_id"] = fixing_id
        handover["adopted_ticket_id"] = ticket_id
        handover["adopted_weight"] = weight
        handover["status"] = "已投叶"
        ticket["fixing_id"] = fixing_id

        fixing["投叶量"] = weight
        fixing["weight_state"] = "已核定"
        fixing["handover_id"] = handover_id
        fixing["ticket_id"] = ticket_id
        fixing["basket_no"] = handover["basket_no"]
        fixing["上游工序"] = "withering"
        fixing["上游记录ID"] = handover["withering_id"]
        fixing["上游重量"] = handover["book_weight"]
        fixing["adopted_weight"] = weight
        # 两份（或多份）真实秤单快照，正式记录后不静默修改
        fixing["weighing_snapshot"] = [
            {
                "ticket_id": t["id"],
                "ticket_no": t["ticket_no"],
                "source": t["source"],
                "weight_known": t["weight_known"],
                "weighed_weight": t["weighed_weight"],
                "weighed_by": t["weighed_by"],
            }
            for t in self.tickets_of(handover_id, only_valid=True)
        ]
        if handover.get("batch_no"):
            fixing["批次号"] = handover["batch_no"]
            store.register_lineage(handover["batch_no"], "fixing", fixing_id)

        store.log_event(
            "fixing", fixing_id, "accept_leaf",
            {"handover_id": handover_id, "ticket_id": ticket_id, "weight": weight},
        )
        return fixing, (
            f"筐 {handover['basket_no']} 投叶受理成功：实际投入 {weight}kg，"
            f"源萎凋记录 {handover['withering_id']}，同筐剩量 "
            f"{handover['available_weight']}kg"
        )

    # ── 6. 查询：继续办理 / 交料列表 ──

    def handover_detail(self, handover_id: int) -> dict[str, Any] | None:
        """继续办理：一张交接单的原来缺量、两份真实秤单、回执与受理情况。"""
        handover = self._find_handover(handover_id)
        if handover is None:
            return None
        tickets = self.tickets_of(handover_id)
        return {
            "handover": dict(handover),
            "tickets": tickets,
            "unknown_tickets": [t for t in tickets if not t["weight_known"]],
            "zero_tickets": [
                t for t in tickets
                if t["weight_known"] and float(t["weighed_weight"]) <= 0
            ],
            "receipts": self._receipts_of(handover_id),
            "supplement": self.supplement_tickets(handover_id),
            "reduced_weight": round(
                float(handover["book_weight"]) - float(handover["available_weight"]), 3
            ),
        }

    def delivery_list(self) -> list[dict[str, Any]]:
        """萎凋交料列表：核对每锅真正采用的投叶量、两次称量与账上实际减少重量。"""
        result = []
        for handover in store.rows("leaf_handover"):
            tickets = self.tickets_of(int(handover["id"]))
            result.append({
                "handover_id": handover["id"],
                "handover_no": handover["handover_no"],
                "batch_no": handover.get("batch_no", ""),
                "basket_no": handover["basket_no"],
                "withering_id": handover["withering_id"],
                "book_weight": handover["book_weight"],
                "available_weight": handover["available_weight"],
                "reduced_weight": round(
                    float(handover["book_weight"]) - float(handover["available_weight"]), 3
                ),
                "status": handover["status"],
                "shortage_confirmed": handover["shortage_confirmed"],
                "accepted_fixing_id": handover.get("accepted_fixing_id"),
                "adopted_ticket_id": handover.get("adopted_ticket_id"),
                "adopted_weight": handover.get("adopted_weight"),
                "weighings": [
                    {
                        "ticket_id": t["id"],
                        "ticket_no": t["ticket_no"],
                        "source": t["source"],
                        "weight_known": t["weight_known"],
                        "weighed_weight": t["weighed_weight"],
                        "weighed_by": t["weighed_by"],
                        "status": t["status"],
                        "fixing_id": t.get("fixing_id"),
                    }
                    for t in tickets
                ],
            })
        return result

    def fixing_weight_context(self, fixing_id: int) -> dict[str, Any] | None:
        """杀青记录的重量上下文：原来缺量、两份真实秤单、采用值与回执。"""
        fixing = store.find("fixing", fixing_id)
        if fixing is None:
            return None
        handover_id = fixing.get("handover_id")
        context: dict[str, Any] = {
            "fixing_id": fixing_id,
            "weight_state": fixing.get("weight_state", self._infer_state(fixing)),
            "adopted_weight": fixing.get("adopted_weight"),
            "adopted_ticket_id": fixing.get("ticket_id"),
            "weighing_snapshot": fixing.get("weighing_snapshot", []),
            "handover": None,
            "receipts": [],
        }
        if handover_id is not None:
            detail = self.handover_detail(int(handover_id))
            if detail:
                context["handover"] = detail["handover"]
                context["receipts"] = detail["receipts"]
                context["tickets"] = detail["tickets"]
        return context

    @staticmethod
    def _infer_state(fixing: dict[str, Any]) -> str:
        raw = fixing.get("投叶量", "")
        if raw is None or str(raw).strip() == "":
            return "待补秤"
        if store.parse_weight(raw) <= 0:
            return "实测0"
        return "已核定"


# 全局单例
leaf_handover_service = LeafHandoverService()
