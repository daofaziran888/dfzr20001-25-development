<template>
  <section class="leaf-panel" data-testid="fixing-leaf-panel">
    <header class="leaf-head">
      <h3>萎凋实物交接与补秤</h3>
      <p class="leaf-tip">
        投叶量为空时先办实物交接、再补秤核实；未知与实测 0 分栏，一筐只受理一次投叶。
      </p>
    </header>

    <div v-if="message" class="leaf-msg" :class="messageKind" data-testid="leaf-message">
      {{ message }}
    </div>

    <!-- 第一步：登记实物交接 -->
    <form class="leaf-form" @submit.prevent="onCreateHandover">
      <h4>1. 登记萎凋交料（实物交接）</h4>
      <div class="leaf-grid">
        <label>
          <span>源萎凋记录ID</span>
          <input v-model="form.withering_id" required data-testid="handover-withering-id" placeholder="如 3" />
        </label>
        <label>
          <span>筐号</span>
          <input v-model="form.basket_no" required data-testid="handover-basket" placeholder="如 筐A-01" />
        </label>
        <label>
          <span>批次号</span>
          <input v-model="form.batch_no" data-testid="handover-batch" placeholder="BATCH-..." />
        </label>
        <label>
          <span>账面重量(kg)</span>
          <input v-model="form.book_weight" required data-testid="handover-book-weight"
            type="number" min="0.1" step="0.1" />
        </label>
      </div>
      <button class="btn primary" type="submit" data-testid="create-handover">登记交接草稿</button>
    </form>

    <!-- 交料列表 -->
    <div class="leaf-block">
      <div class="leaf-block-head">
        <h4>萎凋交料列表</h4>
        <button class="btn ghost" type="button" data-testid="refresh-deliveries" @click="loadDeliveries">
          刷新
        </button>
      </div>
      <table v-if="deliveries.length" class="leaf-table" data-testid="delivery-table">
        <thead>
          <tr>
            <th>交接单</th><th>筐号</th><th>源萎凋</th><th>账面/剩量(kg)</th>
            <th>账上减少(kg)</th><th>两次称量</th><th>采用投叶量(kg)</th><th>缺重</th><th>状态</th><th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in deliveries" :key="item.handover_id"
            :data-testid="`delivery-${item.handover_id}`">
            <td>{{ item.handover_no }}</td>
            <td>{{ item.basket_no }}</td>
            <td>#{{ item.withering_id }}</td>
            <td>{{ item.book_weight }} / {{ item.available_weight }}</td>
            <td>{{ item.reduced_weight }}</td>
            <td>
              <span v-for="w in item.weighings" :key="w.ticket_id" class="weight-chip"
                :class="chipClass(w)">
                {{ w.source }}：{{ formatWeight(w) }}
              </span>
            </td>
            <td>
              <strong v-if="item.adopted_weight !== null">{{ item.adopted_weight }}</strong>
              <span v-else class="muted">待补秤</span>
            </td>
            <td>{{ item.shortage_confirmed ? '已确认' : '—' }}</td>
            <td>{{ item.status }}</td>
            <td>
              <button class="link" type="button" data-testid="continue-handover"
                @click="openDetail(item.handover_id)">
                继续办理
              </button>
            </td>
          </tr>
        </tbody>
      </table>
      <p v-else class="leaf-empty" data-testid="delivery-empty">
        暂无交料记录，先在上方登记实物交接。
      </p>
    </div>

    <!-- 继续办理抽屉：秤单、欠重回执、补秤入口 -->
    <div v-if="detail" class="leaf-detail" data-testid="handover-detail">
      <div class="leaf-block-head">
        <h4>继续办理 · 筐 {{ detail.handover.basket_no }}（{{ detail.handover.handover_no }}）</h4>
        <button class="btn ghost" type="button" @click="detail = null">关闭</button>
      </div>

      <div class="leaf-grid-3">
        <div class="leaf-stat">
          <span class="muted">账面重量</span><strong>{{ detail.handover.book_weight }} kg</strong>
        </div>
        <div class="leaf-stat">
          <span class="muted">同筐剩量</span><strong>{{ detail.handover.available_weight }} kg</strong>
        </div>
        <div class="leaf-stat">
          <span class="muted">账上减少</span><strong>{{ detail.reduced_weight }} kg</strong>
        </div>
      </div>

      <!-- 登记秤单：留空=未知，填 0=实测0 -->
      <form class="leaf-form inline" @submit.prevent="onAddTicket">
        <h4>2. 登记秤单（重量留空=未知；填 0=确实称为 0）</h4>
        <div class="leaf-grid">
          <label>
            <span>实测重量(kg，可留空)</span>
            <input v-model="ticketForm.weighed_weight" data-testid="ticket-weight"
              type="number" min="0" step="0.1" placeholder="留空表示没称出来" />
          </label>
          <label>
            <span>称量来源</span>
            <input v-model="ticketForm.source" data-testid="ticket-source" placeholder="萎凋组原秤 / 现场复查秤" />
          </label>
          <label>
            <span>称量人</span>
            <input v-model="ticketForm.weighed_by" data-testid="ticket-weigher" />
          </label>
        </div>
        <button class="btn" type="submit" data-testid="add-ticket">登记秤单</button>
      </form>

      <!-- 补秤入口分栏 -->
      <div class="leaf-block" data-testid="supplement-panel">
        <h4>3. 补秤入口（仅同筐有效秤单可补空，用料要求 {{ detail.supplement.min_pot_weight }}kg）</h4>
        <div class="leaf-columns">
          <div class="leaf-col usable">
            <h5>可补空（可核且&gt;0）</h5>
            <ul>
              <li v-for="t in detail.supplement.usable_tickets" :key="t.id">
                <span>{{ t.source }}：{{ formatWeight(t) }}（{{ t.weighed_by }}）</span>
                <button class="link" type="button" :data-testid="`accept-ticket-${t.id}`"
                  :disabled="!fixingId"
                  :title="fixingId ? '' : '请先在下方关联杀青草稿'"
                  @click="onAccept(t.id)">
                  受理投叶
                </button>
              </li>
            </ul>
            <p v-if="!detail.supplement.usable_tickets.length" class="muted">暂无可补空秤单</p>
          </div>
          <div class="leaf-col waiting">
            <h5>等待补秤（未知栏）</h5>
            <ul>
              <li v-for="t in detail.supplement.waiting_tickets" :key="t.id">
                {{ t.source }}：{{ formatWeight(t) }}
              </li>
            </ul>
            <p v-if="!detail.supplement.waiting_tickets.length" class="muted">无</p>
          </div>
          <div class="leaf-col zero">
            <h5>实测 0（不可投料）</h5>
            <ul>
              <li v-for="t in detail.supplement.zero_tickets" :key="t.id">
                {{ t.source }}：{{ formatWeight(t) }}
              </li>
            </ul>
            <p v-if="!detail.supplement.zero_tickets.length" class="muted">无</p>
          </div>
          <div class="leaf-col used">
            <h5>已占用/作废</h5>
            <ul>
              <li v-for="t in detail.supplement.used_or_invalid_tickets" :key="t.id">
                {{ t.source }}：{{ formatWeight(t) }}（杀青#{{ t.fixing_id }}）
              </li>
            </ul>
            <p v-if="!detail.supplement.used_or_invalid_tickets.length" class="muted">无</p>
          </div>
        </div>
      </div>

      <!-- 欠重处理回执 -->
      <div class="leaf-block">
        <h4>4. 欠重处理回执</h4>
        <div v-if="detail.receipts.length" data-testid="receipt-list">
          <article v-for="r in detail.receipts" :key="r.id" class="receipt">
            <strong>{{ r.receipt_no }}（{{ r.shortage_status }}）</strong>
            <span>原秤 {{ r.original_weight }}kg / 复查 {{ r.recheck_weight }}kg / 差 {{ r.difference }}kg</span>
            <span class="muted">确认人：{{ r.confirmed_by }}</span>
          </article>
        </div>
        <p v-else class="muted">尚未登记欠重回执（需同筐两份可核秤单）。</p>
        <button class="btn" type="button" data-testid="register-shortage"
          :disabled="detail.handover.shortage_confirmed"
          @click="onRegisterShortage">
          {{ detail.handover.shortage_confirmed ? '缺重已确认' : '登记欠重处理回执' }}
        </button>
      </div>

      <!-- 关联杀青草稿并完成实物交接 -->
      <div class="leaf-block">
        <h4>5. 关联杀青草稿与交接确认</h4>
        <div class="leaf-grid">
          <label>
            <span>杀青草稿ID（投叶量为空）</span>
            <input v-model.number="fixingId" type="number" min="1" data-testid="fixing-id-input" />
          </label>
        </div>
        <button class="btn" type="button" data-testid="confirm-handover"
          :disabled="detail.handover.status !== '草稿'"
          @click="onConfirmHandover">
          {{ detail.handover.status === '草稿' ? '先办实物交接' : '实物已交接' }}
        </button>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import {
  acceptLeaf,
  addWeighingTicket,
  confirmHandover,
  createHandover,
  fetchDeliveryList,
  fetchHandoverDetail,
  registerShortage,
} from '@/api/leaf-handover-service'
import type { DeliveryItem, HandoverDetail, WeightLike, WeighingTicket } from '@/domain/fixing'
import { formatWeight } from '@/domain/fixing'

const deliveries = ref<DeliveryItem[]>([])
const detail = ref<HandoverDetail | null>(null)
const fixingId = ref<number | null>(null)
const message = ref('')
const messageKind = ref<'ok' | 'err'>('ok')

const form = ref({ withering_id: '', basket_no: '', batch_no: '', book_weight: '' })
const ticketForm = ref({ weighed_weight: '', source: '', weighed_by: '' })

function flash(text: string, kind: 'ok' | 'err' = 'ok') {
  message.value = text
  messageKind.value = kind
}

function chipClass(ticket: WeightLike): string {
  if (!ticket.weight_known) return 'chip-unknown'
  if (Number(ticket.weighed_weight) === 0) return 'chip-zero'
  return 'chip-known'
}

async function loadDeliveries() {
  try {
    const data = await fetchDeliveryList()
    deliveries.value = data.items
  } catch (error) {
    flash(error instanceof Error ? error.message : '交料列表读取失败', 'err')
  }
}

async function onCreateHandover() {
  try {
    const result = await createHandover({
      withering_id: Number(form.value.withering_id),
      basket_no: form.value.basket_no,
      batch_no: form.value.batch_no,
      book_weight: Number(form.value.book_weight),
    })
    flash(result.message)
    form.value = { withering_id: '', basket_no: '', batch_no: '', book_weight: '' }
    await loadDeliveries()
    await openDetail(result.entry.id)
  } catch (error) {
    flash(error instanceof Error ? error.message : '交接登记失败', 'err')
  }
}

async function openDetail(handoverId: number) {
  try {
    const data = await fetchHandoverDetail(handoverId)
    detail.value = data.detail
  } catch (error) {
    flash(error instanceof Error ? error.message : '继续办理读取失败', 'err')
  }
}

async function onConfirmHandover() {
  if (!detail.value) return
  try {
    const result = await confirmHandover(detail.value.handover.id)
    flash(result.message)
    await openDetail(detail.value.handover.id)
    await loadDeliveries()
  } catch (error) {
    flash(error instanceof Error ? error.message : '实物交接失败', 'err')
  }
}

async function onAddTicket() {
  if (!detail.value) return
  try {
    const values: Record<string, unknown> = {
      source: ticketForm.value.source || '补秤',
      weighed_by: ticketForm.value.weighed_by,
    }
    // 留空字段不传 weighed_weight，后端按「未知」处理；填 0 则显式传 0
    if (ticketForm.value.weighed_weight !== '') {
      values.weighed_weight = ticketForm.value.weighed_weight
    }
    const result = await addWeighingTicket(detail.value.handover.id, values)
    flash(`秤单已登记：${formatWeight(result.entry)}`)
    ticketForm.value = { weighed_weight: '', source: '', weighed_by: '' }
    await openDetail(detail.value.handover.id)
    await loadDeliveries()
  } catch (error) {
    flash(error instanceof Error ? error.message : '秤单登记失败', 'err')
  }
}

async function onRegisterShortage() {
  if (!detail.value) return
  try {
    const result = await registerShortage(detail.value.handover.id)
    flash(result.message)
    await openDetail(detail.value.handover.id)
    await loadDeliveries()
  } catch (error) {
    flash(error instanceof Error ? error.message : '欠重回执登记失败', 'err')
  }
}

async function onAccept(ticketId: number) {
  if (!detail.value || !fixingId.value) {
    flash('请先填写要补空的杀青草稿ID', 'err')
    return
  }
  try {
    const result = await acceptLeaf(fixingId.value, detail.value.handover.id, ticketId)
    flash(result.message)
    await openDetail(detail.value.handover.id)
    await loadDeliveries()
  } catch (error) {
    flash(error instanceof Error ? error.message : '投叶受理失败', 'err')
  }
}

onMounted(loadDeliveries)

defineExpose({ openDetail, loadDeliveries })
</script>

<style scoped>
.leaf-panel {
  margin: 16px 0;
  padding: 16px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
}
.leaf-head h3 { margin: 0 0 4px; font-size: 16px; color: #1e293b; }
.leaf-tip { margin: 0 0 12px; color: #64748b; font-size: 12px; }
.leaf-msg { margin-bottom: 12px; padding: 8px 12px; border-radius: 4px; font-size: 13px; }
.leaf-msg.ok { background: #d4edda; color: #155724; border: 1px solid #c3e6cb; }
.leaf-msg.err { background: #f8d7da; color: #721c24; border: 1px solid #f5c6cb; }
.leaf-form { margin-bottom: 14px; padding: 12px; background: white; border-radius: 6px; }
.leaf-form h4, .leaf-block h4 { margin: 0 0 10px; font-size: 13px; color: #334155; }
.leaf-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 10px; margin-bottom: 10px; }
.leaf-grid label { display: flex; flex-direction: column; font-size: 12px; color: #64748b; gap: 4px; }
.leaf-grid input { padding: 6px 8px; border: 1px solid #cbd5e1; border-radius: 4px; }
.leaf-block { margin-top: 14px; padding: 12px; background: white; border-radius: 6px; }
.leaf-block-head { display: flex; justify-content: space-between; align-items: center; }
.leaf-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.leaf-table th, .leaf-table td { border: 1px solid #e2e8f0; padding: 6px 8px; text-align: left; }
.leaf-empty { color: #94a3b8; font-size: 12px; }
.weight-chip { display: inline-block; margin: 1px 4px 1px 0; padding: 1px 6px; border-radius: 10px; font-size: 11px; }
.chip-known { background: #dcfce7; color: #166534; }
.chip-unknown { background: #fef9c3; color: #854d0e; }
.chip-zero { background: #fee2e2; color: #991b1b; }
.muted { color: #94a3b8; }
.leaf-grid-3 { display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; margin-bottom: 12px; }
.leaf-stat { display: flex; flex-direction: column; background: #f8fafc; padding: 8px 10px; border-radius: 6px; }
.leaf-columns { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 10px; }
.leaf-col { padding: 10px; border-radius: 6px; background: #f8fafc; }
.leaf-col h5 { margin: 0 0 8px; font-size: 12px; }
.leaf-col.usable { border-left: 3px solid #16a34a; }
.leaf-col.waiting { border-left: 3px solid #ca8a04; }
.leaf-col.zero { border-left: 3px solid #dc2626; }
.leaf-col.used { border-left: 3px solid #94a3b8; }
.leaf-col ul { list-style: none; margin: 0; padding: 0; font-size: 12px; }
.leaf-col li { display: flex; justify-content: space-between; align-items: center; gap: 6px; padding: 4px 0; }
.receipt { display: flex; flex-direction: column; gap: 2px; padding: 8px; background: #f8fafc; border-radius: 6px; margin-bottom: 6px; font-size: 12px; }
.btn { padding: 6px 14px; border: 1px solid #cbd5e1; border-radius: 4px; background: white; cursor: pointer; font-size: 12px; }
.btn.primary { background: #2563eb; color: white; border-color: #2563eb; }
.btn.ghost { background: transparent; }
.btn:disabled { opacity: 0.5; cursor: not-allowed; }
.link { border: none; background: none; color: #2563eb; cursor: pointer; padding: 2px 4px; font-size: 12px; }
.link:disabled { color: #94a3b8; cursor: not-allowed; }
</style>
