"""杀青工序领域服务：记录杀青参数，校验锅温与投叶量范围，校验上游萎凋。

空态规则（投叶量为空）：
- 杀青草稿允许没有投叶量：weight_state=待补秤，此时只提示等待补秤，
  不能记录杀青，也不存在「继续办理」之外的放行路径。
- 投叶量未知（空）与实测为 0 始终分开：空值进待补秤，显式 0 直接拒绝登记。
- 正式「记录杀青」必须已经通过补秤入口完成投叶受理（关联萎凋实物交接单），
  采用的实际投入值在正式记录后不静默修改。
"""
from __future__ import annotations
from typing import Any
from app.services.base import BaseModuleService
from app.services.leaf_handover import leaf_handover_service
from app.store import store

class FixingService(BaseModuleService):
    MODULE = "fixing"
    ENTITY = "杀青记录"
    OPERATION_TERM = "记录杀青"
    LIST_FIELDS = ["锅温设定", "杀青时长", "投叶量", "失重率", "登记编号", "负责人", "生效版本", "备注说明"]
    # 投叶量不再是登记时必填：允许「投叶量为空」的草稿空态，等补秤核实后再受理
    REQUIRED_FIELDS = ["锅温设定", "杀青时长", "失重率"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"记录杀青": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = []

    def validate_entry(self, values: dict[str, Any]) -> list[str]:
        errors = []
        temp = store.parse_weight(values.get("锅温设定", "0"))
        if temp < 180:
            errors.append("锅温设定不得低于180℃")
        elif temp > 350:
            errors.append("锅温设定不得高于350℃")
        # 投叶量：空值允许（待补秤空态）；显式 0 与未知分开处理
        raw_leaf = values.get("投叶量", None)
        if raw_leaf is None or str(raw_leaf).strip() == "":
            pass  # 未知/没称出来：进入待补秤，不在这里报错
        else:
            leaf_weight = store.parse_weight(raw_leaf)
            if leaf_weight <= 0:
                errors.append("实测投叶量为0公斤，不可投料；请补秤核实后再登记")
        weight_loss = store.parse_weight(values.get("失重率", "0"))
        if weight_loss < 0 or weight_loss > 50:
            errors.append("杀青失重率应在0-50%之间")
        # 上游工序校验
        upstream_module = values.get("上游工序")
        upstream_id = values.get("上游记录ID")
        if upstream_module and upstream_id is not None:
            upstream = store.find(upstream_module, int(upstream_id))
            if upstream is None:
                errors.append(f"上游记录 {upstream_module}/{upstream_id} 不存在")
            elif upstream.get("status") != "已确认":
                errors.append(f"上游记录 {upstream_module}/{upstream_id} 未确认，不能进行杀青")
        return errors

    def on_confirm(self, entry: dict[str, Any], action: str) -> tuple[bool, str | None]:
        """杀青确认前的实物门槛与重量计算。"""
        if action == "记录杀青":
            state = entry.get("weight_state") or leaf_handover_service._infer_state(entry)
            handover_id = entry.get("handover_id")

            if state == "待补秤" and handover_id is None:
                return False, "投叶量为空且没有可核重量，等待补秤核实后才能记录杀青"
            if state == "实测0":
                return False, "实测投叶量为0公斤，不可投料，不能记录杀青"

            if handover_id is not None:
                handover = store.find("leaf_handover", int(handover_id))
                if handover is None:
                    return False, f"实物交接单 {handover_id} 不存在，不能记录杀青"
                if handover.get("accepted_fixing_id") != int(entry["id"]):
                    return False, "该筐尚未受理投叶，请先在补秤入口完成投叶受理再记录杀青"
                # 采用值冻结：正式记录时的实际投入不允许被悄悄改写
                adopted = handover.get("adopted_weight")
                current = store.parse_weight(entry.get("投叶量", 0))
                if adopted is None or current <= 0:
                    return False, "缺少已核定的实际投叶量，等待补秤后再记录杀青"
                if abs(float(adopted) - current) > 1e-6:
                    return False, (
                        f"投叶量 {current}kg 与受理时采用的 {adopted}kg 不一致，"
                        "已正式采用的值不允许修改"
                    )
            else:
                # 无实物交接的历史路径：仍要求有正的可核投叶量
                if store.parse_weight(entry.get("投叶量", 0)) <= 0:
                    return False, "投叶量为空且没有可核重量，等待补秤核实后才能记录杀青"

            upstream_weight = store.parse_weight(entry.get("上游重量", "0"))
            input_weight = store.parse_weight(entry.get("投叶量", "0"))
            loss_rate = store.parse_weight(entry.get("失重率", "0")) / 100.0
            if input_weight > 0 and loss_rate > 0:
                entry["产出重量"] = round(input_weight * (1.0 - loss_rate), 3)
            elif upstream_weight > 0 and loss_rate > 0:
                entry["产出重量"] = round(upstream_weight * (1.0 - loss_rate), 3)
        return True, None

    def calc_weight_after_fixing(self, input_weight: float, loss_rate: float) -> float:
        """根据投入重量和失重率计算杀青后重量。"""
        return round(input_weight * (1.0 - loss_rate / 100.0), 3)

    def get_upstream_withering(self, entry_id: int) -> dict[str, Any] | None:
        """获取杀青记录的上游萎凋记录。"""
        row = store.find(self.MODULE, entry_id)
        if row is None:
            return None
        upstream_module = row.get("上游工序")
        upstream_id = row.get("上游记录ID")
        if upstream_module and upstream_id is not None:
            return store.find(upstream_module, int(upstream_id))
        return None

    def get_weight_context(self, entry_id: int) -> dict[str, Any] | None:
        """查询杀青记录关联的缺量、两份真实秤单、采用值与欠重回执。"""
        return leaf_handover_service.fixing_weight_context(entry_id)
