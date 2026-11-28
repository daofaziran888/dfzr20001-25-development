"""杀青补秤与萎凋交料实物交接测试。

覆盖需求场景：
- 投叶量为空只剩输入错误的空态，无实物时只能等秤与继续办理；
- 补秤入口和欠重处理回执，杀青草稿关联萎凋实物，核实后记录杀青；
- 只有属于此次交接实际同筐的秤单能够补空；
- 没有可核重量时等待补秤，实测 0 不可投料；
- 同一筐两份秤单有差异（11kg / 10kg），缺重确认后两条有效原始记录都达到用料要求；
- 一筐只受理一次投叶，受理时同时登记实际投入和源萎凋记录，同筐剩量不负；
- 继续办理能查原来缺量及两份真实秤单，已正式记录杀青时采用的值不静默修改；
- 先交接再分别用两份秤单尝试记录杀青，再从交料列表核对采用值、两次称量、账上减少；
- 选择任一份可核定值后不能重复领料；
- 未知的一栏和以后确实称为 0 的一栏继续分开。

每个用例自建数据，不改动全局种子行，避免用例间共享状态污染。
"""
from __future__ import annotations

import unittest

from app.services import service_for
from app.services.leaf_handover import DEFAULT_MIN_POT_WEIGHT, leaf_handover_service
from app.store import store


class LeafHandoverTestBase(unittest.TestCase):
    def setUp(self) -> None:
        # 记录本用例开始前各表行数，tearDown 只清理本用例新增的数据
        self._mark: dict[str, int] = {
            name: len(store.rows(name))
            for name in ("withering", "fixing", "leaf_handover",
                         "leaf_weighing", "weight_shortage_receipt")
        }

    def tearDown(self) -> None:
        for name, length in self._mark.items():
            rows = store.rows(name)
            if len(rows) > length:
                del rows[length:]

    # ── 辅助构造 ──

    def _add_withering(self, batch_no: str) -> dict:
        rows = store.rows("withering")
        row = {
            "id": max((int(r.get("id", 0)) for r in rows), default=0) + 1,
            "status": "已确认",
            "pending": False,
            "abnormal": False,
            "批次号": batch_no,
            "登记编号": f"WITH-T-{row_seed()}",
            "失水率": "20",
        }
        rows.append(row)
        store.register_lineage(batch_no, "withering", int(row["id"]))
        return row

    def _open_handover(self, basket: str, withering_id: int,
                       batch_no: str = "BATCH-FIX-LEAF",
                       book_weight: float = 12.0) -> dict:
        entry, errors = leaf_handover_service.create_handover({
            "withering_id": withering_id,
            "basket_no": basket,
            "batch_no": batch_no,
            "book_weight": book_weight,
            "handed_by": "萎凋组",
            "received_by": "杀青工位",
        })
        self.assertIsNotNone(entry, errors)
        return entry  # type: ignore[return-value]

    def _empty_fixing_draft(self) -> dict:
        """投叶量为空的杀青草稿（空态）。"""
        svc = service_for("fixing")
        entry, errors = svc.create_entry({
            "锅温设定": "260",
            "杀青时长": "12",
            "投叶量": "",
            "失重率": "10",
            "登记编号": f"FIX-T-{row_seed()}",
            "负责人": "杀青师",
        })
        self.assertIsNotNone(entry, errors)
        return entry  # type: ignore[return-value]


_counter = {"n": 0}


def row_seed() -> int:
    _counter["n"] += 1
    return _counter["n"]


class TestEmptyLeafState(LeafHandoverTestBase):
    """空态：投叶量为空只剩一条输入错误，无实物等秤与继续办理。"""

    def test_empty_leaf_draft_waits_for_supplement(self):
        draft = self._empty_fixing_draft()
        self.assertEqual(draft["weight_state"], "待补秤")
        self.assertEqual(draft.get("投叶量"), "")

        # 没有实物交接时直接记录杀青必须被拒绝：等待补秤，而非放行
        entry, message = service_for("fixing").run_action(int(draft["id"]), "记录杀青")
        self.assertIsNone(entry)
        self.assertIn("补秤", message)

    def test_zero_leaf_is_distinct_from_unknown_and_rejected(self):
        # 未知（空）一栏
        unknown = self._empty_fixing_draft()
        self.assertEqual(unknown["weight_state"], "待补秤")

        # 以后确实称为 0 的一栏：登记时直接报错，不与未知混淆
        entry, errors = service_for("fixing").create_entry({
            "锅温设定": "260",
            "杀青时长": "12",
            "投叶量": "0",
            "失重率": "10",
            "登记编号": f"FIX-T-{row_seed()}",
        })
        self.assertIsNone(entry)
        self.assertTrue(any("0公斤" in e and "不可投料" in e for e in errors))

    def test_no_physical_handover_no_continue(self):
        draft = self._empty_fixing_draft()
        # 交接单不存在，补秤入口 404 由路由保证；服务层返回空筐号
        detail = leaf_handover_service.supplement_tickets(999999)
        self.assertIsNone(detail["basket_no"])
        # 草稿自身没有可用秤单上下文
        ctx = leaf_handover_service.fixing_weight_context(int(draft["id"]))
        self.assertEqual(ctx["weight_state"], "待补秤")
        self.assertEqual(ctx["weighing_snapshot"], [])


class TestSupplementScope(LeafHandoverTestBase):
    """补秤入口：只有属于此次交接实际同筐的秤单能够补空。"""

    def test_foreign_basket_ticket_cannot_fill_empty(self):
        withering = self._add_withering("BATCH-SCOPE")
        handover_a = self._open_handover("筐A", int(withering["id"]), book_weight=12.0)
        handover_b = self._open_handover("筐B", int(withering["id"]), book_weight=12.0)
        leaf_handover_service.confirm_handover(int(handover_a["id"]))
        leaf_handover_service.confirm_handover(int(handover_b["id"]))

        # 筐B 的有效秤单
        ticket_b, errs = leaf_handover_service.add_weighing_ticket(
            int(handover_b["id"]),
            {"weighed_weight": "10", "weighed_by": "杀青工位", "source": "现场复查秤"},
        )
        self.assertIsNotNone(ticket_b, errs)

        draft = self._empty_fixing_draft()
        # 用筐B的秤单补筐A的空 -> 拒绝
        entry, message = leaf_handover_service.accept_leaf(
            int(draft["id"]), int(handover_a["id"]), int(ticket_b["id"])
        )
        self.assertIsNone(entry)
        self.assertIn("同筐", message)

    def test_unknown_waits_zero_blocked(self):
        withering = self._add_withering("BATCH-WZ")
        handover = self._open_handover("筐WZ", int(withering["id"]))
        leaf_handover_service.confirm_handover(int(handover["id"]))

        unknown, _ = leaf_handover_service.add_weighing_ticket(
            int(handover["id"]),
            {"weighed_weight": "", "weighed_by": "萎凋组", "source": "原秤"},
        )
        zero, _ = leaf_handover_service.add_weighing_ticket(
            int(handover["id"]),
            {"weighed_weight": "0", "weighed_by": "杀青工位", "source": "现场复查秤"},
        )
        self.assertFalse(unknown["weight_known"])
        self.assertIsNone(unknown["weighed_weight"])
        self.assertTrue(zero["weight_known"])
        self.assertEqual(zero["weighed_weight"], 0.0)

        # 补秤入口分栏：未知等待补秤，实测0不可投料，均不在可用栏
        panel = leaf_handover_service.supplement_tickets(int(handover["id"]))
        self.assertEqual([t["id"] for t in panel["waiting_tickets"]], [unknown["id"]])
        self.assertEqual([t["id"] for t in panel["zero_tickets"]], [zero["id"]])
        self.assertEqual(panel["usable_tickets"], [])

        draft = self._empty_fixing_draft()
        # 未知：等待补秤
        e1, m1 = leaf_handover_service.accept_leaf(
            int(draft["id"]), int(handover["id"]), int(unknown["id"]))
        self.assertIsNone(e1)
        self.assertIn("等待补秤", m1)
        # 实测 0：不可投料
        e2, m2 = leaf_handover_service.accept_leaf(
            int(draft["id"]), int(handover["id"]), int(zero["id"]))
        self.assertIsNone(e2)
        self.assertIn("0公斤", m2)


class TestTwoTicketsDifference(LeafHandoverTestBase):
    """同一筐两次称量有差异：11kg 原秤 vs 10kg 复查，缺重确认后都达标。"""

    def _prepare(self) -> tuple[dict, dict, dict, dict]:
        withering = self._add_withering("BATCH-TWO")
        handover = self._open_handover("筐TWO", int(withering["id"]), book_weight=12.0)
        leaf_handover_service.confirm_handover(int(handover["id"]))
        original, _ = leaf_handover_service.add_weighing_ticket(
            int(handover["id"]),
            {"weighed_weight": "11", "weighed_by": "萎凋组", "source": "萎凋组原秤"},
        )
        recheck, _ = leaf_handover_service.add_weighing_ticket(
            int(handover["id"]),
            {"weighed_weight": "10", "weighed_by": "杀青工位", "source": "杀青现场复查秤"},
        )
        return withering, handover, original, recheck

    def test_shortage_receipt_keeps_both_original_records(self):
        _, handover, original, recheck = self._prepare()
        self.assertGreaterEqual(11.0, DEFAULT_MIN_POT_WEIGHT)
        self.assertGreaterEqual(10.0, DEFAULT_MIN_POT_WEIGHT)

        receipt, message = leaf_handover_service.register_shortage(int(handover["id"]))
        self.assertIsNotNone(receipt, message)
        self.assertEqual(receipt["original_weight"], 11.0)
        self.assertEqual(receipt["recheck_weight"], 10.0)
        self.assertEqual(receipt["difference"], 1.0)
        self.assertEqual(receipt["shortage_status"], "缺重已确认")

        # 两份真实秤单原值都还在，回执没有改写它们
        self.assertEqual(store.find("leaf_weighing", int(original["id"]))["weighed_weight"], 11.0)
        self.assertEqual(store.find("leaf_weighing", int(recheck["id"]))["weighed_weight"], 10.0)

        # 缺重确认不能重复登记
        again, msg2 = leaf_handover_service.register_shortage(int(handover["id"]))
        self.assertIsNone(again)
        self.assertIn("重复", msg2)

    def test_accept_with_either_ticket_then_no_second_acceptance(self):
        withering, handover, original, recheck = self._prepare()
        leaf_handover_service.register_shortage(int(handover["id"]))

        draft = self._empty_fixing_draft()

        # 先实物交接再受理：未交接时拒绝（此处已交接，校验正向通过）
        fixing, message = leaf_handover_service.accept_leaf(
            int(draft["id"]), int(handover["id"]), int(recheck["id"]))
        self.assertIsNotNone(fixing, message)

        # 受理时同时登记实际投入与源萎凋记录
        self.assertEqual(fixing["投叶量"], 10.0)
        self.assertEqual(fixing["adopted_weight"], 10.0)
        self.assertEqual(fixing["ticket_id"], recheck["id"])
        self.assertEqual(fixing["上游工序"], "withering")
        self.assertEqual(fixing["上游记录ID"], withering["id"])
        self.assertEqual(fixing["basket_no"], "筐TWO")

        # 快照保留两份真实秤单，包括未被采用的 11kg
        snapshot = {s["ticket_id"]: s["weighed_weight"] for s in fixing["weighing_snapshot"]}
        self.assertEqual(snapshot[original["id"]], 11.0)
        self.assertEqual(snapshot[recheck["id"]], 10.0)

        # 同筐账面按采用值扣减且不负：12 - 10 = 2
        self.assertEqual(handover["available_weight"], 2.0)
        self.assertEqual(handover["adopted_weight"], 10.0)

        # 选择任一份可核定值之后都不能重复领料（再用另一份秤单也不行）
        other_draft = self._empty_fixing_draft()
        again, msg = leaf_handover_service.accept_leaf(
            int(other_draft["id"]), int(handover["id"]), int(original["id"]))
        self.assertIsNone(again)
        self.assertIn("一筐只受理一次", msg)

    def test_cannot_accept_before_physical_handover(self):
        withering = self._add_withering("BATCH-NH")
        handover = self._open_handover("筐NH", int(withering["id"]))  # 故意不确认交接
        ticket, _ = leaf_handover_service.add_weighing_ticket(
            int(handover["id"]),
            {"weighed_weight": "10", "source": "现场复查秤"})
        draft = self._empty_fixing_draft()
        entry, message = leaf_handover_service.accept_leaf(
            int(draft["id"]), int(handover["id"]), int(ticket["id"]))
        self.assertIsNone(entry)
        self.assertIn("实物尚未交接", message)


class TestRecordFixingFreeze(LeafHandoverTestBase):
    """正式记录杀青后采用值不静默修改。"""

    def test_confirmed_fixing_value_is_frozen(self):
        withering = self._add_withering("BATCH-FRZ")
        handover = self._open_handover("筐FRZ", int(withering["id"]), book_weight=12.0)
        leaf_handover_service.confirm_handover(int(handover["id"]))
        original, _ = leaf_handover_service.add_weighing_ticket(
            int(handover["id"]),
            {"weighed_weight": "11", "source": "萎凋组原秤"})
        recheck, _ = leaf_handover_service.add_weighing_ticket(
            int(handover["id"]),
            {"weighed_weight": "10", "source": "杀青现场复查秤"})
        leaf_handover_service.register_shortage(int(handover["id"]))

        draft = self._empty_fixing_draft()
        leaf_handover_service.accept_leaf(
            int(draft["id"]), int(handover["id"]), int(original["id"]))  # 采用 11kg

        confirmed, message = service_for("fixing").run_action(
            int(draft["id"]), "记录杀青")
        self.assertIsNotNone(confirmed, message)
        self.assertEqual(confirmed["status"], "已确认")
        self.assertEqual(confirmed["投叶量"], 11.0)
        # 产出按采用值与失重率计算：11 * (1 - 0.1) = 9.9
        self.assertEqual(confirmed["产出重量"], 9.9)

        # 已确认记录不允许再受理/改写
        again, msg = leaf_handover_service.accept_leaf(
            int(draft["id"]), int(handover["id"]), int(recheck["id"]))
        self.assertIsNone(again)
        self.assertIn("不允许修改", msg)

        # 基类状态机也拦住再次动作：已确认记录不允许再执行记录杀青
        entry2, msg2 = service_for("fixing").run_action(
            int(draft["id"]), "记录杀青")
        self.assertIsNone(entry2)
        self.assertIn("已确认", msg2)
        # 采用值没有被静默修改
        self.assertEqual(store.find("fixing", int(draft["id"]))["投叶量"], 11.0)

    def test_tampered_leaf_value_blocks_confirmation(self):
        withering = self._add_withering("BATCH-TAMP")
        handover = self._open_handover("筐TAMP", int(withering["id"]), book_weight=12.0)
        leaf_handover_service.confirm_handover(int(handover["id"]))
        ticket, _ = leaf_handover_service.add_weighing_ticket(
            int(handover["id"]),
            {"weighed_weight": "10", "source": "杀青现场复查秤"})

        draft = self._empty_fixing_draft()
        leaf_handover_service.accept_leaf(
            int(draft["id"]), int(handover["id"]), int(ticket["id"]))
        # 有人试图把采用值改成别的数
        draft["投叶量"] = 10.5
        entry, message = service_for("fixing").run_action(
            int(draft["id"]), "记录杀青")
        self.assertIsNone(entry)
        self.assertIn("不允许修改", message)


class TestContinueAndDeliveryList(LeafHandoverTestBase):
    """继续办理与萎凋交料列表核对。"""

    def test_continue_shows_shortage_and_both_tickets(self):
        withering = self._add_withering("BATCH-CONT")
        handover = self._open_handover("筐CONT", int(withering["id"]), book_weight=12.0)
        leaf_handover_service.confirm_handover(int(handover["id"]))
        leaf_handover_service.add_weighing_ticket(
            int(handover["id"]),
            {"weighed_weight": "11", "source": "萎凋组原秤"})
        leaf_handover_service.add_weighing_ticket(
            int(handover["id"]),
            {"weighed_weight": "10", "source": "杀青现场复查秤"})
        receipt, _ = leaf_handover_service.register_shortage(int(handover["id"]))

        detail = leaf_handover_service.handover_detail(int(handover["id"]))
        # 原来缺量与两份真实秤单都查得到
        self.assertEqual(detail["receipts"][0]["id"], receipt["id"])
        self.assertEqual(detail["receipts"][0]["difference"], 1.0)
        weights = sorted(t["weighed_weight"] for t in detail["tickets"])
        self.assertEqual(weights, [10.0, 11.0])
        # 补秤入口两份都可用且达标
        self.assertEqual(len(detail["supplement"]["usable_tickets"]), 2)

    def test_delivery_list_adopted_weight_two_weighings_and_reduction(self):
        withering = self._add_withering("BATCH-DEL")
        handover = self._open_handover("筐DEL", int(withering["id"]), book_weight=12.0)
        leaf_handover_service.confirm_handover(int(handover["id"]))
        original, _ = leaf_handover_service.add_weighing_ticket(
            int(handover["id"]),
            {"weighed_weight": "11", "source": "萎凋组原秤"})
        recheck, _ = leaf_handover_service.add_weighing_ticket(
            int(handover["id"]),
            {"weighed_weight": "10", "source": "杀青现场复查秤"})
        leaf_handover_service.register_shortage(int(handover["id"]))

        draft = self._empty_fixing_draft()
        # 分别用两份秤单尝试：第一次采用复查秤 10kg，第二次（同筐第二次）被拒
        leaf_handover_service.accept_leaf(
            int(draft["id"]), int(handover["id"]), int(recheck["id"]))
        second = self._empty_fixing_draft()
        blocked, _ = leaf_handover_service.accept_leaf(
            int(second["id"]), int(handover["id"]), int(original["id"]))
        self.assertIsNone(blocked)
        service_for("fixing").run_action(int(draft["id"]), "记录杀青")

        items = leaf_handover_service.delivery_list()
        mine = next(i for i in items if i["handover_id"] == handover["id"])
        # 真正采用的投叶量
        self.assertEqual(mine["adopted_weight"], 10.0)
        self.assertEqual(mine["adopted_ticket_id"], recheck["id"])
        # 两次称量都在列表里，未采用的原秤单仍是有效原始记录
        self.assertEqual(len(mine["weighings"]), 2)
        self.assertEqual(
            sorted(w["weighed_weight"] for w in mine["weighings"]), [10.0, 11.0])
        # 账上实际减少的重量等于采用值，剩量 2kg 不负
        self.assertEqual(mine["reduced_weight"], 10.0)
        self.assertEqual(mine["available_weight"], 2.0)
        self.assertEqual(mine["status"], "已投叶")
        self.assertTrue(mine["shortage_confirmed"])


class TestAvailableWeightNotNegative(LeafHandoverTestBase):
    """同筐剩量不负。"""

    def test_overdraw_rejected(self):
        withering = self._add_withering("BATCH-OVER")
        handover = self._open_handover("筐OVER", int(withering["id"]), book_weight=9.0)
        leaf_handover_service.confirm_handover(int(handover["id"]))
        ticket, _ = leaf_handover_service.add_weighing_ticket(
            int(handover["id"]),
            {"weighed_weight": "10", "source": "杀青现场复查秤"})
        draft = self._empty_fixing_draft()
        entry, message = leaf_handover_service.accept_leaf(
            int(draft["id"]), int(handover["id"]), int(ticket["id"]))
        self.assertIsNone(entry)
        self.assertIn("剩量", message)
        self.assertEqual(handover["available_weight"], 9.0)


if __name__ == "__main__":
    unittest.main()
