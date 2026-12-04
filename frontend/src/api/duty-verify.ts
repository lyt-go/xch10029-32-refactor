/** 接警交班核验 / 现场队派班专用接口封装。 */
import { request } from './client'

export type DutyResult = Record<string, any>

async function postJson(path: string, body: Record<string, unknown>): Promise<DutyResult> {
  const response = await request(path, {
    method: 'POST',
    body: JSON.stringify(body),
  })
  const payload = await response.json().catch(() => ({
    ok: false,
    message: `接口返回 ${response.status}`,
  }))
  return payload as DutyResult
}

async function getJson(path: string): Promise<DutyResult> {
  const response = await request(path)
  if (!response.ok) {
    const detail = await response.json().catch(() => ({}))
    throw new Error(detail?.message ?? `接口返回 ${response.status}`)
  }
  return (await response.json()) as DutyResult
}

/** 建立或打开一个班次核验单（SH-xxx）。 */
export function ensureShift(values: Record<string, string>): Promise<DutyResult> {
  return postJson('/api/duty-verification/shifts', values)
}

/** 接警受理：为班次中的警次取得受理号。 */
export function acceptAlarm(values: Record<string, string>): Promise<DutyResult> {
  return postJson('/api/duty-verification/accept', values)
}

/** 中断派班页面，留存当前选择草稿。 */
export function interruptDispatch(values: Record<string, string>): Promise<DutyResult> {
  return postJson('/api/duty-verification/interrupt', values)
}

/** 恢复原受理：凭同一个受理号重开正在签的警次档案。 */
export function resumeAcceptance(values: Record<string, string>): Promise<DutyResult> {
  return postJson('/api/duty-verification/resume', values)
}

/** 申请本班唯一现场队并占用。 */
export function applyFieldDispatch(values: Record<string, string>): Promise<DutyResult> {
  return postJson('/api/duty-verification/dispatch', values)
}

/** 交班核验签成，冻结当时真正领用的警次。 */
export function signHandover(values: Record<string, string>): Promise<DutyResult> {
  return postJson('/api/duty-verification/handover', values)
}

/** 班次完整核验档案（同一选择的解除先后、占用、旧结果、时间线）。 */
export function shiftDossier(code: string, acceptanceNo = ''): Promise<DutyResult> {
  const query = acceptanceNo ? `?acceptance_no=${encodeURIComponent(acceptanceNo)}` : ''
  return getJson(`/api/duty-verification/shifts/${encodeURIComponent(code)}${query}`)
}

/** 同一警次在不同班次上的历史受理。 */
export function warningAcceptanceHistory(code: string): Promise<DutyResult> {
  return getJson(`/api/duty-verification/warnings/${encodeURIComponent(code)}/acceptances`)
}

/** 现场队当前占用（负责人与可继续时间）。 */
export function teamOccupancy(team = ''): Promise<DutyResult> {
  const query = team ? `?team=${encodeURIComponent(team)}` : ''
  return getJson(`/api/duty-verification/field-team/occupancy${query}`)
}

/** 全部接警交班核验记录（通用列表之外的便捷查询）。 */
export function listVerificationRecords(): Promise<DutyResult> {
  return getJson('/api/duty-verification/records')
}
