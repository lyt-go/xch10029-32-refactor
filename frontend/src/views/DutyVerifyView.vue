<template>
  <section class="page" data-view="duty-verification">
    <header class="page-head">
      <div>
        <h2>接警交班核验台</h2>
        <p class="page-desc">
          值班安排以「接警交班核验记录」确认本班实际领用的警次：受理号保留、原始选择不被静默替换、
          解除前签成的交班永久冻结当时警次，现场队占用可查负责人与可继续时间。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn" type="button" data-testid="dv-refresh" @click="reloadAll">刷新档案</button>
      </div>
    </header>

    <p v-if="error" class="error-text dv-alert" role="alert" data-testid="dv-error">{{ error }}</p>
    <p v-else-if="notice" class="dv-notice" role="status" data-testid="dv-notice">{{ notice }}</p>

    <!-- 班次核验单选择 / 新建 -->
    <div class="dv-panel">
      <div class="dv-panel-title">班次核验单（SH 编号）</div>
      <div class="dv-row">
        <label class="dv-field">
          <span>选择已有班次</span>
          <select v-model="currentCode" data-testid="dv-shift-select" @change="onSelectShift">
            <option value="" disabled>请选择班次</option>
            <option v-for="r in records" :key="String(r.id)" :value="String(r.班次编号)">
              {{ r.班次编号 }}（{{ r.status }}）
            </option>
          </select>
        </label>
        <label class="dv-field">
          <span>新建班次编号</span>
          <input v-model="newShift.班次编号" data-testid="dv-new-code" placeholder="如 SH-719" />
        </label>
        <label class="dv-field">
          <span>值班人员</span>
          <input v-model="newShift.值班人员" data-testid="dv-new-operator" placeholder="如 乙" />
        </label>
        <label class="dv-field">
          <span>关联隐患点</span>
          <input v-model="newShift.关联隐患点" data-testid="dv-new-point" placeholder="如 HP-192" />
        </label>
        <button class="btn primary" type="button" data-testid="dv-create-shift" :disabled="busy" @click="createShift">
          建立/打开班次
        </button>
      </div>
    </div>

    <template v-if="currentCode && dossier">
      <!-- 关键状态卡片 -->
      <div class="stat-row dv-stats">
        <article class="stat-card">
          <span class="stat-label">班次状态</span>
          <strong class="stat-value">{{ dossier.shift?.status ?? '—' }}</strong>
        </article>
        <article class="stat-card">
          <span class="stat-label">原始冻结警次</span>
          <strong class="stat-value">{{ dossier.selection?.预警编号 ?? '—' }}</strong>
          <span class="dv-sub">{{ dossier.selection?.受理号 || dossier.shift?.原始受理号 || '尚无受理号' }}</span>
        </article>
        <article class="stat-card">
          <span class="stat-label">该警次当前状态</span>
          <strong class="stat-value" :class="{ 'dv-released': dossier.selection?.已解除 }">
            {{ dossier.selection?.当前状态 || '—' }}
          </strong>
        </article>
        <article class="stat-card">
          <span class="stat-label">本班实际派班</span>
          <strong class="stat-value">
            {{ dossier.actual_dispatch?.预警编号 || dossier.shift?.实际预警编号 || '未派班' }}
          </strong>
          <span class="dv-sub">
            {{ dossier.actual_dispatch?.派班单号 || dossier.shift?.实际派班单号 || '' }}
            {{ dossier.actual_dispatch?.负责人 ? `· 负责人 ${dossier.actual_dispatch.负责人}` : '' }}
          </span>
        </article>
        <article class="stat-card">
          <span class="stat-label">现场队当前占用</span>
          <strong class="stat-value">{{ dossier.occupancy?.预警编号 || '空闲' }}</strong>
          <span class="dv-sub">
            <template v-if="dossier.occupancy">
              {{ dossier.occupancy.负责人 }} · 可继续 {{ dossier.occupancy.可继续时间 }}
            </template>
            <template v-else>本班唯一现场队可申请</template>
          </span>
        </article>
      </div>

      <div class="dv-grid">
        <!-- 接警受理 -->
        <div class="dv-panel">
          <div class="dv-panel-title">① 接警受理（取得受理号，原选择冻结）</div>
          <div class="dv-row">
            <label class="dv-field">
              <span>预警编号（警次）</span>
              <input v-model="acceptForm.预警编号" data-testid="dv-accept-warning" placeholder="EW-192" />
            </label>
            <label class="dv-field">
              <span>接警人</span>
              <input v-model="acceptForm.接警人" data-testid="dv-accept-person" placeholder="甲" />
            </label>
            <button class="btn primary" type="button" data-testid="dv-accept" :disabled="busy" @click="doAccept">
              接收警次并出受理号
            </button>
          </div>
          <p class="dv-hint">已解除的警次会被拒绝记为新领；同一班次后续受理只追加历史，不覆盖原始受理号。</p>
        </div>

        <!-- 中断 / 恢复 -->
        <div class="dv-panel">
          <div class="dv-panel-title">② 派班页面中断与恢复原受理</div>
          <div class="dv-row">
            <button class="btn" type="button" data-testid="dv-interrupt" :disabled="busy" @click="doInterrupt">
              中断派班页面（留存选择）
            </button>
            <button class="btn primary" type="button" data-testid="dv-resume" :disabled="busy" @click="doResume">
              恢复原受理（凭 {{ dossier.selection?.受理号 || '原受理号' }} 重开）
            </button>
          </div>
          <p class="dv-hint">
            恢复只重开档案：若原警次已解除，不会为它新派现场队；页面会同时展示解除先后、现场队占用与历史旧结果。
          </p>
        </div>

        <!-- 现场队申请 -->
        <div class="dv-panel">
          <div class="dv-panel-title">③ 申请本班唯一现场队（显式选择，不替换原选择）</div>
          <div class="dv-row">
            <label class="dv-field">
              <span>使用警次</span>
              <input v-model="dispatchForm.预警编号" data-testid="dv-dispatch-warning" placeholder="EW-193" />
            </label>
            <label class="dv-field">
              <span>申请人</span>
              <input v-model="dispatchForm.申请人" data-testid="dv-dispatch-applicant" placeholder="乙" />
            </label>
            <label class="dv-field">
              <span>负责人</span>
              <input v-model="dispatchForm.负责人" data-testid="dv-dispatch-owner" placeholder="乙" />
            </label>
            <label class="dv-field">
              <span>可继续时间</span>
              <input v-model="dispatchForm.可继续时间" data-testid="dv-dispatch-continue" placeholder="2026-12-04 21:30" />
            </label>
            <button class="btn primary" type="button" data-testid="dv-dispatch" :disabled="busy" @click="doDispatch">
              申请并占用现场队
            </button>
          </div>
          <div v-if="occupancy" class="dv-occupancy" data-testid="dv-occupancy">
            <strong>占用中：</strong>{{ occupancy.预警编号 }} · 负责人 {{ occupancy.负责人 }} ·
            占用时间 {{ occupancy.占用时间 }} · 何时继续 {{ occupancy.可继续时间 }}
            <button class="btn ghost dv-inline-btn" type="button" @click="loadOccupancy">刷新占用</button>
          </div>
        </div>

        <!-- 交班核验 -->
        <div class="dv-panel">
          <div class="dv-panel-title">④ 交班核验签成（冻结当时真正领用的警次）</div>
          <div class="dv-row">
            <label class="dv-field">
              <span>交班人</span>
              <input v-model="handoverForm.交班人" :placeholder="dossier.shift?.值班人员 || '交班人'" data-testid="dv-handover-from" />
            </label>
            <label class="dv-field">
              <span>接班人</span>
              <input v-model="handoverForm.接班人" placeholder="接班人" data-testid="dv-handover-to" />
            </label>
            <button class="btn primary" type="button" data-testid="dv-handover" :disabled="busy" @click="doHandover">
              签成交班核验
            </button>
          </div>
          <div v-if="dossier.shift?.签交快照" class="dv-snapshot" data-testid="dv-snapshot">
            <strong>已冻结签交：</strong>
            {{ dossier.shift.签交快照.班次编号 }} 当时领用
            <b>{{ dossier.shift.签交快照.预警编号 }}</b>（受理号
            {{ dossier.shift.签交快照.受理号 || '—' }}），签交时间
            {{ dossier.shift.签交快照.签交时间 }}
          </div>
        </div>
      </div>

      <!-- 档案明细 -->
      <h3 class="dv-section-title">同一选择的核验档案</h3>
      <div class="dv-grid dv-grid-wide">
        <div class="dv-panel">
          <div class="dv-panel-title">本班次受理记录</div>
          <div class="table-scroll"><table class="data-table">
            <thead><tr><th>受理号</th><th>警次</th><th>接警人</th><th>受理时间</th><th>当时状态</th></tr></thead>
            <tbody>
              <tr v-for="a in dossier.acceptance_history || []" :key="a.受理号" :data-testid="`dv-acc-${a.受理号}`">
                <td>{{ a.受理号 }}</td><td>{{ a.预警编号 }}</td><td>{{ a.接警人 || '—' }}</td>
                <td>{{ a.受理时间 }}</td><td>{{ a.预警当时状态 }}</td>
              </tr>
              <tr v-if="!(dossier.acceptance_history || []).length">
                <td colspan="5" class="empty-state">暂无受理记录</td>
              </tr>
            </tbody>
          </table></div>
        </div>

        <div class="dv-panel">
          <div class="dv-panel-title">解除先后（同隐患点预警流水）</div>
          <div class="table-scroll"><table class="data-table">
            <thead><tr><th>警次</th><th>当前状态</th><th>解除时间</th></tr></thead>
            <tbody>
              <tr v-for="x in dossier.release_order || []" :key="x.预警编号">
                <td>{{ x.预警编号 }}</td>
                <td>{{ x.当前状态 }}</td>
                <td>{{ x.解除时间 || '—' }}</td>
              </tr>
              <tr v-if="!(dossier.release_order || []).length">
                <td colspan="3" class="empty-state">暂无同点预警</td>
              </tr>
            </tbody>
          </table></div>
        </div>
      </div>

      <div class="dv-grid dv-grid-wide">
        <div class="dv-panel">
          <div class="dv-panel-title">已经办成的旧结果（跨班次有效历史）</div>
          <div class="table-scroll"><table class="data-table">
            <thead><tr><th>班次</th><th>当时领用警次</th><th>受理号</th><th>交班人</th><th>签交时间</th><th>派班结果</th></tr></thead>
            <tbody>
              <tr v-for="c in dossier.completed_results || []" :key="c.班次编号" :data-testid="`dv-old-${c.班次编号}`">
                <td>{{ c.班次编号 }}</td><td>{{ c.领用警次 }}</td><td>{{ c.受理号 || '—' }}</td>
                <td>{{ c.交班人 || '—' }}</td><td>{{ c.签交时间 }}</td>
                <td>
                  <span v-for="d in c.dispatches || []" :key="d.派班单号">
                    {{ d.派班单号 }}/{{ d.预警编号 }}/{{ d.状态 }}<br />
                  </span>
                  <span v-if="!(c.dispatches || []).length">—</span>
                </td>
              </tr>
              <tr v-if="!(dossier.completed_results || []).length">
                <td colspan="6" class="empty-state">暂无已生效的历史交班核验</td>
              </tr>
            </tbody>
          </table></div>
        </div>

        <div class="dv-panel">
          <div class="dv-panel-title">核验时间线</div>
          <ul class="dv-timeline" data-testid="dv-timeline">
            <li v-for="(line, i) in dossier.timeline || []" :key="i">{{ line }}</li>
            <li v-if="!(dossier.timeline || []).length" class="empty-state">暂无事件</li>
          </ul>
        </div>
      </div>
    </template>

    <!-- 同一警次跨班次历史受理 -->
    <div class="dv-panel">
      <div class="dv-panel-title">同一警次在不同班次上的历史受理</div>
      <div class="dv-row">
        <label class="dv-field">
          <span>预警编号</span>
          <input v-model="historyCode" data-testid="dv-history-code" placeholder="EW-192" />
        </label>
        <button class="btn" type="button" data-testid="dv-history-query" @click="loadHistory">核验历史受理</button>
      </div>
      <div v-if="history" class="table-scroll"><table class="data-table" data-testid="dv-history-table">
        <thead><tr><th>受理号</th><th>班次</th><th>警次</th><th>接警人</th><th>受理时间</th><th>班次状态</th><th>签交冻结警次</th><th>签交时间</th></tr></thead>
        <tbody>
          <tr v-for="i in history.items || []" :key="`${i.班次编号}-${i.受理号}`">
            <td>{{ i.受理号 }}</td><td>{{ i.班次编号 }}</td><td>{{ i.预警编号 }}</td>
            <td>{{ i.接警人 || '—' }}</td><td>{{ i.受理时间 }}</td><td>{{ i.班次状态 }}</td>
            <td><b>{{ i.签交冻结警次 || '未签交' }}</b></td><td>{{ i.签交时间 || '—' }}</td>
          </tr>
          <tr v-if="!(history.items || []).length">
            <td colspan="8" class="empty-state">该警次暂无跨班次受理记录</td>
          </tr>
        </tbody>
      </table></div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import {
  acceptAlarm,
  applyFieldDispatch,
  ensureShift,
  interruptDispatch,
  listVerificationRecords,
  resumeAcceptance,
  shiftDossier,
  signHandover,
  teamOccupancy,
  warningAcceptanceHistory,
} from '@/api/duty-verify'

const records = ref<any[]>([])
const currentCode = ref('')
const dossier = ref<any>(null)
const occupancy = ref<any>(null)
const error = ref('')
const notice = ref('')
const busy = ref(false)

const newShift = ref({ 班次编号: '', 值班人员: '', 关联隐患点: '' })
const acceptForm = ref({ 预警编号: 'EW-192', 接警人: '甲' })
const dispatchForm = ref({
  预警编号: 'EW-193', 申请人: '乙', 负责人: '乙',
  现场队: '现场一队', 可继续时间: '2026-12-04 21:30',
})
const handoverForm = ref({ 交班人: '', 接班人: '' })
const historyCode = ref('EW-192')
const history = ref<any>(null)

function flash(message: string, isError = false) {
  if (isError) {
    error.value = message
    notice.value = ''
  } else {
    notice.value = message
    error.value = ''
  }
}

async function loadRecords(preferCode = '') {
  const result = await listVerificationRecords()
  records.value = result.items ?? []
  if (preferCode) {
    currentCode.value = preferCode
  } else if (!currentCode.value && records.value.length) {
    currentCode.value = String(records.value[records.value.length - 1].班次编号)
  }
}

async function loadOccupancy() {
  try {
    occupancy.value = await teamOccupancy('')
  } catch (e) {
    occupancy.value = null
  }
}

async function refreshDossier() {
  if (!currentCode.value) {
    dossier.value = null
    return
  }
  dossier.value = await shiftDossier(currentCode.value)
  occupancy.value = dossier.value?.occupancy ? { occupancy: dossier.value.occupancy } : await teamOccupancy('')
}

async function reloadAll() {
  error.value = ''
  try {
    await loadRecords()
    await refreshDossier()
    await loadHistory()
  } catch (e) {
    flash(e instanceof Error ? e.message : '档案读取失败', true)
  }
}

async function onSelectShift() {
  error.value = ''
  notice.value = ''
  if (currentCode.value) {
    await refreshDossier()
  }
}

async function createShift() {
  busy.value = true
  error.value = ''
  try {
    const code = newShift.value.班次编号.trim()
    if (!code) {
      flash('请填写班次编号（如 SH-719）', true)
      return
    }
    const result = await ensureShift({ ...newShift.value })
    if (!result.ok) {
      flash(result.message || '班次建立失败', true)
      return
    }
    flash(result.message || '班次核验单已建立')
    newShift.value.班次编号 = ''
    await loadRecords(code)
    await refreshDossier()
  } catch (e) {
    flash(e instanceof Error ? e.message : '班次建立失败', true)
  } finally {
    busy.value = false
  }
}

async function runAction(label: string, fn: () => Promise<any>, after?: () => Promise<void>) {
  busy.value = true
  error.value = ''
  try {
    const result = await fn()
    if (result && result.ok === false) {
      flash(`${label}被拒绝：${result.message || '未知原因'}`, true)
    } else {
      flash(result?.message || `${label}完成`)
    }
    await loadRecords()
    await refreshDossier()
    await loadOccupancy()
    await loadHistory()
    if (after) await after()
  } catch (e) {
    flash(e instanceof Error ? e.message : `${label}失败`, true)
  } finally {
    busy.value = false
  }
}

function doAccept() {
  return runAction('接警受理', () =>
    acceptAlarm({ 班次编号: currentCode.value, ...acceptForm.value }),
  )
}

function doInterrupt() {
  return runAction('中断派班页面', () =>
    interruptDispatch({ 班次编号: currentCode.value }),
  )
}

function doResume() {
  const accNo = dossier.value?.selection?.受理号 || dossier.value?.shift?.原始受理号 || ''
  return runAction('恢复原受理', async () => {
    const result = await resumeAcceptance({ 班次编号: currentCode.value, 受理号: accNo })
    if (result?.ok) dossier.value = result
    return result
  })
}

function doDispatch() {
  return runAction('现场队派班', () =>
    applyFieldDispatch({ 班次编号: currentCode.value, ...dispatchForm.value }),
  )
}

function doHandover() {
  return runAction('交班核验', () =>
    signHandover({
      班次编号: currentCode.value,
      交班人: handoverForm.value.交班人 || dossier.value?.shift?.值班人员 || '',
      接班人: handoverForm.value.接班人,
    }),
  )
}

async function loadHistory() {
  const code = historyCode.value.trim()
  if (!code) return
  try {
    history.value = await warningAcceptanceHistory(code)
  } catch (e) {
    history.value = null
    flash(e instanceof Error ? e.message : '历史受理读取失败', true)
  }
}

onMounted(async () => {
  try {
    await loadRecords()
    await refreshDossier()
    await loadOccupancy()
    await loadHistory()
  } catch (e) {
    flash(e instanceof Error ? e.message : '核验台初始化失败', true)
  }
})
</script>

<style scoped>
.dv-panel {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 12px 14px;
  margin-bottom: 12px;
}
.dv-panel-title { font-size: 13px; font-weight: 600; margin-bottom: 10px; color: #1f2937; }
.dv-row { display: flex; flex-wrap: wrap; gap: 10px; align-items: flex-end; }
.dv-field { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted); }
.dv-field input, .dv-field select {
  border: 1px solid var(--border); border-radius: 6px; padding: 7px 9px; font-size: 13px; min-width: 150px;
  background: #fff; color: #1f2937;
}
.dv-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
.dv-grid-wide { grid-template-columns: repeat(2, minmax(0, 1fr)); }
.dv-stats .stat-value { display: block; }
.dv-sub { display: block; font-size: 12px; color: var(--muted); margin-top: 4px; font-weight: 400; }
.dv-released { color: #b42318; }
.dv-hint { font-size: 12px; color: var(--muted); margin: 8px 0 0; line-height: 1.6; }
.dv-alert { background: #fef3f2; border: 1px solid #fecdca; padding: 8px 12px; border-radius: 6px; }
.dv-notice { background: #ecfdf3; border: 1px solid #abefc6; color: #067647; padding: 8px 12px; border-radius: 6px; font-size: 13px; }
.dv-occupancy, .dv-snapshot {
  margin-top: 10px; padding: 8px 10px; border-radius: 6px; font-size: 13px; line-height: 1.7;
  background: #f8fafc; border: 1px dashed var(--border);
}
.dv-snapshot { background: #f0f9ff; border-color: #bae6fd; }
.dv-inline-btn { margin-left: 8px; padding: 2px 8px; font-size: 12px; }
.dv-section-title { margin: 18px 0 10px; font-size: 15px; }
.dv-timeline { margin: 0; padding-left: 18px; max-height: 260px; overflow-y: auto; font-size: 13px; line-height: 1.9; }
@media (max-width: 1100px) { .dv-grid, .dv-grid-wide { grid-template-columns: 1fr; } }
</style>
