/**
 * 杀青补秤与萎凋交料领域层（纯前端）。
 *
 * 承载杀青工位「投叶量为空」空态的业务差异，与后端
 * app/services/leaf_handover.py 的规则保持一致：
 * - 未知（没称出来）与实测 0 严格分栏；
 * - 只有同筐、有效、可核且大于 0 的秤单能补空；
 * - 一筐只受理一次投叶，采用值正式记录后不静默修改。
 */

/** 用料要求（公斤）：两份有效原始记录都达到该值才够这锅用料。 */
export const MIN_POT_WEIGHT = 8

export type WeightState = '待补秤' | '实测0' | '已核定'

export interface WeighingTicket {
  id: number
  ticket_no: string
  handover_id: number
  batch_no: string
  basket_no: string
  /** false=没称出来（未知栏）；true=已经称出（含实测 0）。 */
  weight_known: boolean
  /** 未知时为 null；实测 0 时为 0，两者永不混用。 */
  weighed_weight: number | null
  weighed_by: string
  weighed_at: string
  source: string
  status: string
  fixing_id: number | null
  remark?: string
}

export interface LeafHandover {
  id: number
  handover_no: string
  batch_no: string
  withering_id: number
  basket_no: string
  book_weight: number
  available_weight: number
  status: '草稿' | '已交接' | '已投叶' | '已结案'
  handed_at: string | null
  handed_by: string
  received_by: string
  accepted_fixing_id: number | null
  adopted_ticket_id: number | null
  adopted_weight: number | null
  shortage_confirmed: boolean
  shortage_receipt_id: number | null
  remark?: string
}

export interface ShortageReceipt {
  id: number
  receipt_no: string
  handover_id: number
  basket_no: string
  ticket_ids: number[]
  original_ticket_id: number
  recheck_ticket_id: number
  original_weight: number
  recheck_weight: number
  difference: number
  shortage_status: string
  confirmed_by: string
  remark?: string
}

export interface SupplementPanel {
  handover_id: number
  basket_no: string | null
  handover_status: string | null
  usable_tickets: WeighingTicket[]
  waiting_tickets: WeighingTicket[]
  zero_tickets: WeighingTicket[]
  used_or_invalid_tickets: WeighingTicket[]
  min_pot_weight: number
}

export interface HandoverDetail {
  handover: LeafHandover
  tickets: WeighingTicket[]
  unknown_tickets: WeighingTicket[]
  zero_tickets: WeighingTicket[]
  receipts: ShortageReceipt[]
  supplement: SupplementPanel
  reduced_weight: number
}

/** 交料列表中的称量摘要（后端用 ticket_id 字段，形状与完整秤单不同）。 */
export interface DeliveryWeighing {
  ticket_id: number
  ticket_no: string
  source: string
  weight_known: boolean
  weighed_weight: number | null
  weighed_by: string
  status: string
  fixing_id: number | null
}

export interface DeliveryItem {
  handover_id: number
  handover_no: string
  batch_no: string
  basket_no: string
  withering_id: number
  book_weight: number
  available_weight: number
  reduced_weight: number
  status: string
  shortage_confirmed: boolean
  accepted_fixing_id: number | null
  adopted_ticket_id: number | null
  adopted_weight: number | null
  weighings: DeliveryWeighing[]
}

/** 推断杀青草稿的重量状态：空值=待补秤，0=实测0，正数=已核定。 */
export function inferWeightState(rawLeaf: unknown): WeightState {
  if (rawLeaf === null || rawLeaf === undefined || String(rawLeaf).trim() === '') {
    return '待补秤'
  }
  const num = Number.parseFloat(String(rawLeaf))
  if (!Number.isFinite(num) || num <= 0) {
    return '实测0'
  }
  return '已核定'
}

/** 未知栏与实测 0 栏的展示文案，保证两栏在界面上继续分开。 */
export type WeightLike = Pick<WeighingTicket, 'weight_known' | 'weighed_weight'>

export function formatWeight(ticket: WeightLike): string {
  if (!ticket.weight_known) {
    return '未知（待补秤）'
  }
  if (Number(ticket.weighed_weight) === 0) {
    return '实测 0 kg（不可投料）'
  }
  return `${ticket.weighed_weight} kg`
}

/** 一份秤单是否允许用于补空：同筐有效、可核、大于 0 且未被占用。 */
export function isTicketUsable(ticket: WeighingTicket): boolean {
  return (
    ticket.status === '有效' &&
    ticket.fixing_id === null &&
    ticket.weight_known &&
    Number(ticket.weighed_weight) > 0
  )
}

/** 是否达到这锅的用料要求。 */
export function meetsPotRequirement(ticket: WeighingTicket): boolean {
  return isTicketUsable(ticket) && Number(ticket.weighed_weight) >= MIN_POT_WEIGHT
}
