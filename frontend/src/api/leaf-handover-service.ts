/** 萎凋交料与杀青补秤 API：实物交接、秤单、欠重回执、补秤入口、投叶受理。 */
import { request } from './client'
import type {
  DeliveryItem,
  HandoverDetail,
  LeafHandover,
  ShortageReceipt,
  SupplementPanel,
  WeighingTicket,
} from '@/domain/fixing'

const API = '/api/leaf-handover'

async function postJson<T>(path: string, body: unknown = {}): Promise<T> {
  const response = await request(path, {
    method: 'POST',
    body: JSON.stringify(body),
  })
  if (!response.ok) {
    const data = await response.json().catch(() => ({ detail: '请求失败' }))
    throw new Error(typeof data.detail === 'string' ? data.detail : '请求失败')
  }
  return (await response.json()) as T
}

async function getJson<T>(path: string): Promise<T> {
  const response = await request(path)
  if (!response.ok) {
    const data = await response.json().catch(() => ({ detail: '读取失败' }))
    throw new Error(typeof data.detail === 'string' ? data.detail : '读取失败')
  }
  return (await response.json()) as T
}

interface ResultEnvelope<T> {
  ok: boolean
  message: string
  entry: T
}

export function createHandover(values: Record<string, unknown>): Promise<ResultEnvelope<LeafHandover>> {
  return postJson(`${API}/handovers`, { values })
}

export function confirmHandover(handoverId: number): Promise<ResultEnvelope<LeafHandover>> {
  return postJson(`${API}/handovers/${handoverId}/confirm`)
}

export function addWeighingTicket(
  handoverId: number,
  values: Record<string, unknown>,
): Promise<ResultEnvelope<WeighingTicket>> {
  return postJson(`${API}/handovers/${handoverId}/tickets`, { values })
}

export function registerShortage(
  handoverId: number,
  values: Record<string, unknown> = {},
): Promise<ResultEnvelope<ShortageReceipt>> {
  return postJson(`${API}/handovers/${handoverId}/shortage`, { values })
}

export function fetchSupplementPanel(handoverId: number): Promise<{ ok: boolean; detail: SupplementPanel }> {
  return getJson(`${API}/handovers/${handoverId}/supplement`)
}

export function fetchHandoverDetail(handoverId: number): Promise<{ ok: boolean; detail: HandoverDetail }> {
  return getJson(`${API}/handovers/${handoverId}`)
}

export function acceptLeaf(
  fixingId: number,
  handoverId: number,
  ticketId: number,
): Promise<ResultEnvelope<Record<string, unknown>>> {
  return postJson(`${API}/fixing/${fixingId}/accept`, { handover_id: handoverId, ticket_id: ticketId })
}

export function fetchDeliveryList(): Promise<{ ok: boolean; items: DeliveryItem[] }> {
  return getJson(`${API}/deliveries`)
}
