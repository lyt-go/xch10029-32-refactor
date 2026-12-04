"""接警交班核验领域服务。

值班安排不再只看 ``duty_schedule`` 里的文本备注，而是以
「接警交班核验记录」（集合 ``duty_verification``，单号即 SH-xxx 班次号）
确认每个班次**实际领用的警次（EW-xxx）**：

- 接警受理产生不可改写的 ``受理号``（集合 ``alarm_acceptance``）；
  一个班次的第一次选择冻结为 ``原始受理号 / 原始预警编号``，
  后续显式申请可以产生新的派班，但绝不能静默替换原选择。
- 派班页面中断时留存草稿选择；恢复时凭**同一个受理号/选择**重开核验单，
  既能看到预警当前状态与解除先后，也能看到跨班次的历史受理和已办成的旧结果。
- 现场队是班次内唯一资源（集合 ``field_dispatch``）：被占用时可查到
  负责人与可继续时间；已解除的警不能在恢复时新派。
- 交班核验签成后写入 ``签交快照``，冻结当时真正领用的警次，
  之后预警解除、新警出现都不得改写。

路由层只做参数收发，所有业务规则都在本文件与 ``app.warning_criteria``。
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from app.services.base import BaseModuleService
from app.store import store
from app.warning_criteria import is_active_warning, is_released_warning

DUTY_MODULE = "duty_verification"        # 接警交班核验记录（每个班次一条，SH-xxx）
ACCEPT_MODULE = "alarm_acceptance"         # 接警受理记录（受理号 SL-xxxx）
DISPATCH_MODULE = "field_dispatch"         # 现场队派班/占用记录（派班单号 PB-xxxx）

ACTIVE_DISPATCH_STATUSES = ("占用中", "已派班")
DEFAULT_TEAM = "现场一队"
DEFAULT_TEAM_CODE = "FT-01"


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def pick(payload: dict[str, Any], *names: str, default: Any = "") -> Any:
    """按候选字段名取第一个非空值，兼容不同入口的命名习惯。"""
    for name in names:
        value = payload.get(name)
        if value is not None and str(value).strip() != "":
            return value
    return default


def _next_id(rows: list[dict[str, Any]]) -> int:
    return max((int(row.get("id", 0) or 0) for row in rows), default=0) + 1


def occupancy_view(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if not row:
        return None
    return {
        "派班单号": row.get("派班单号", ""),
        "dispatch_no": row.get("派班单号", ""),
        "班次编号": row.get("班次编号", ""),
        "shift_code": row.get("班次编号", ""),
        "预警编号": row.get("预警编号", ""),
        "warning_code": row.get("预警编号", ""),
        "隐患点": row.get("隐患点", ""),
        "现场队": row.get("现场队", DEFAULT_TEAM),
        "team": row.get("现场队", DEFAULT_TEAM),
        "申请人": row.get("申请人", ""),
        "applicant": row.get("申请人", ""),
        "负责人": row.get("负责人", "") or row.get("申请人", ""),
        "owner": row.get("负责人", "") or row.get("申请人", ""),
        "占用时间": row.get("占用时间", "") or row.get("申请时间", ""),
        "occupied_at": row.get("占用时间", "") or row.get("申请时间", ""),
        "可继续时间": row.get("可继续时间", ""),
        "continue_at": row.get("可继续时间", ""),
        "状态": row.get("status", ""),
    }


class DutyVerificationService(BaseModuleService):
    """接警交班核验记录的通用骨架 + 值班核验流程用例。"""

    MODULE = DUTY_MODULE
    ENTITY = "接警交班核验记录"
    OPERATION_TERM = "交班核验"
    LIST_FIELDS = [
        "核验编号", "班次编号", "值班人员", "交班人", "接班人", "关联隐患点",
        "接警受理号", "原始预警编号", "当前预警编号", "选择状态",
        "实际派班单号", "签交时间", "备注说明",
    ]
    REQUIRED_FIELDS = ["班次编号"]
    STATUS_ORDER = ["待接警", "已受理", "派班中断", "已派班", "已签交", "已有效", "异常交接"]
    ACTION_RULES = {"交班核验": "已有效", "异常交接": "异常交接"}
    NEGATIVE_ACTIONS = ["异常交接"]

    # ───────────────────────── 通用动作：工作台按钮 ─────────────────────────

    def _run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        if action == "交班核验":
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            snapshot = self._freeze_snapshot(entry, handover_from=entry.get("值班人员", ""))
            if snapshot is None:
                return None, "该班次尚无接警或派班选择，不能交班核验"
            entry["签交快照"] = snapshot
            entry["交班人"] = snapshot["交班人"]
            entry["签交时间"] = snapshot["签交时间"]
            entry["status"] = "已有效"
            entry["选择状态"] = "已签交"
            entry["pending"] = False
            entry["abnormal"] = False
            entry.setdefault("事件", []).append(
                f"{snapshot['签交时间']} 交班核验签成：冻结领用警次 {snapshot['预警编号']}"
            )
            return entry, f"交班核验完成，实际领用警次 {snapshot['预警编号']} 已冻结"
        return super()._run_action(entry_id, action)

    # ───────────────────────── 查找辅助 ─────────────────────────

    @staticmethod
    def find_warning(code: str) -> dict[str, Any] | None:
        matches = store.find_by_field("early_warning", "预警编号", str(code))
        return matches[0] if matches else None

    def find_shift(self, code: str) -> dict[str, Any] | None:
        code = str(code)
        for row in store.rows(DUTY_MODULE):
            if str(row.get("班次编号") or row.get("核验编号") or row.get("shift_code") or "") == code:
                return row
        return None

    @staticmethod
    def find_acceptance(no: str) -> dict[str, Any] | None:
        no = str(no)
        for row in store.rows(ACCEPT_MODULE):
            if str(row.get("受理号") or row.get("受理编号") or row.get("id")) == no:
                return row
        return None

    @staticmethod
    def active_occupancy(team: str | None = None) -> dict[str, Any] | None:
        for row in store.rows(DISPATCH_MODULE):
            if row.get("status") not in ACTIVE_DISPATCH_STATUSES:
                continue
            if team and str(row.get("现场队") or DEFAULT_TEAM) != str(team):
                continue
            return row
        return None

    def _freeze_snapshot(
        self, shift: dict[str, Any], handover_from: str = "", handover_to: str = "",
        conclusion: str = "核验通过：接警受理、现场派班与实际领用警次一致",
    ) -> dict[str, Any] | None:
        """生成签交冻结快照：优先取实际派班警次，否则取最初受理选择。"""
        warning_code = (
            shift.get("实际预警编号")
            or shift.get("原始预警编号")
            or shift.get("当前预警编号")
            or ""
        )
        if not warning_code:
            return None
        code = shift.get("班次编号") or shift.get("核验编号") or ""
        acc_no = ""
        for acc in store.rows(ACCEPT_MODULE):
            if str(acc.get("班次编号")) == str(code) and str(acc.get("预警编号")) == str(warning_code):
                acc_no = acc.get("受理号", "")
                break
        if not acc_no:
            acc_no = shift.get("原始受理号", "") if warning_code == shift.get("原始预警编号") else ""
        return {
            "班次编号": code,
            "核验编号": code,
            "领用警次": str(warning_code),
            "预警编号": str(warning_code),
            "受理号": acc_no,
            "派班单号": shift.get("实际派班单号", ""),
            "交班人": handover_from or shift.get("交班人") or shift.get("值班人员") or "",
            "接班人": handover_to or shift.get("接班人") or "",
            "签交时间": now_text(),
            "核验结论": conclusion,
            "冻结说明": "签交生效后冻结当时真正领用的警次，不因预警解除或新警出现而改写",
        }

    def _shift_view(self, shift: dict[str, Any]) -> dict[str, Any]:
        """返回带派生状态的班次视图（不改变存储记录）。"""
        view = dict(shift)
        selected = shift.get("原始预警编号") or shift.get("当前预警编号") or ""
        warning = self.find_warning(selected) if selected else None
        view["原始选择活跃"] = is_active_warning(warning)
        view["原始选择已解除"] = is_released_warning(warning)
        view["原始预警当前状态"] = warning.get("status") if warning else ""
        return view

    # ───────────────────────── 用例 1：建立/打开班次核验单 ─────────────────────────

    def ensure_shift(self, payload: dict[str, Any]) -> dict[str, Any]:
        code = pick(payload, "班次编号", "shift_code", "shift", "核验编号")
        if not code:
            return {"ok": False, "message": "缺少班次编号（如 SH-719）"}
        code = str(code)
        with store.edit(DUTY_MODULE):
            shift = self.find_shift(code)
            created = False
            if shift is None:
                rows = store.rows(DUTY_MODULE)
                shift = {
                    "id": _next_id(rows),
                    "status": "待接警",
                    "pending": True,
                    "abnormal": False,
                    "核验编号": code,
                    "班次编号": code,
                    "值班人员": str(pick(payload, "值班人员", "operator", "duty_officer", default="")),
                    "交班人": "",
                    "接班人": "",
                    "关联隐患点": str(pick(payload, "关联隐患点", "隐患点", "hazard_point", default="")),
                    "值班时段": str(pick(payload, "值班时段", "period", default="")),
                    "值班区域": str(pick(payload, "值班区域", "area", default="")),
                    "原始受理号": "",
                    "原始预警编号": "",
                    "原始接警人": "",
                    "原始受理时间": "",
                    "当前受理号": "",
                    "当前预警编号": "",
                    "选择状态": "待接警",
                    "派班草稿": None,
                    "中断时间": "",
                    "恢复时间": "",
                    "实际派班单号": "",
                    "实际预警编号": "",
                    "实际申请人": "",
                    "实际负责人": "",
                    "实际派班时间": "",
                    "签交快照": None,
                    "事件": [f"{now_text()} 班次核验单 {code} 建立"],
                    "备注说明": str(pick(payload, "备注说明", "remark", default="")),
                }
                rows.append(shift)
                created = True
            else:
                for field, aliases in [
                    ("值班人员", ("值班人员", "operator")),
                    ("关联隐患点", ("关联隐患点", "隐患点", "hazard_point")),
                    ("值班时段", ("值班时段", "period")),
                    ("值班区域", ("值班区域", "area")),
                    ("备注说明", ("备注说明", "remark")),
                ]:
                    value = pick(payload, *aliases)
                    if value and not shift.get(field):
                        shift[field] = str(value)
            return {
                "ok": True,
                "message": f"班次 {code} 核验单已{'建立' if created else '打开'}",
                "created": created,
                "班次编号": code,
                "shift": self._shift_view(shift),
            }

    # ───────────────────────── 用例 2：接警受理，发放受理号 ─────────────────────────

    def accept(self, payload: dict[str, Any]) -> dict[str, Any]:
        code = str(pick(payload, "班次编号", "shift_code", "shift", "核验编号", default=""))
        warning_code = str(pick(payload, "预警编号", "warning_code", "warning", "警次", default=""))
        actor = str(pick(payload, "接警人", "受理人", "operator", "actor", default=""))
        remark = str(pick(payload, "备注说明", "remark", default=""))
        if not code or not warning_code:
            return {"ok": False, "message": "缺少班次编号或预警编号（如 SH-719 / EW-192）"}

        warning = self.find_warning(warning_code)
        if warning is None:
            return {
                "ok": False,
                "code": "WARNING_NOT_FOUND",
                "message": f"预警 {warning_code} 不存在，请先在预警发布模块登记并完成研判/发布",
            }
        # 硬不变量：解除已经生效的警次不能再记为新领。
        if is_released_warning(warning):
            return {
                "ok": False,
                "code": "WARNING_RELEASED",
                "message": f"预警 {warning_code} 已解除且解除已生效，不能再记为新领；原受理号保留不变",
                "预警编号": warning_code,
                "warning_status": warning.get("status"),
            }
        # 统一活跃口径：只有活跃警次可以被值班接警领用。
        if not is_active_warning(warning):
            return {
                "ok": False,
                "code": "WARNING_NOT_ACTIVE",
                "message": f"预警 {warning_code} 当前状态为「{warning.get('status')}」，不是活跃警次，不能接警领用",
                "预警编号": warning_code,
                "warning_status": warning.get("status"),
            }

        with store.edit(DUTY_MODULE):
            shift = self.find_shift(code)
            if shift is None:
                # 允许只调受理接口：自动建档，保证「先拿到受理号」的流程可独立执行。
                shift = {
                    "id": _next_id(store.rows(DUTY_MODULE)),
                    "status": "已受理", "pending": False, "abnormal": False,
                    "核验编号": code, "班次编号": code,
                    "值班人员": actor, "交班人": "", "接班人": "",
                    "关联隐患点": warning.get("隐患点", ""),
                    "值班时段": "", "值班区域": "",
                    "原始受理号": "", "原始预警编号": "", "原始接警人": "", "原始受理时间": "",
                    "当前受理号": "", "当前预警编号": "",
                    "选择状态": "已受理", "派班草稿": None,
                    "中断时间": "", "恢复时间": "",
                    "实际派班单号": "", "实际预警编号": "", "实际申请人": "", "实际负责人": "",
                    "实际派班时间": "", "签交快照": None,
                    "事件": [], "备注说明": "",
                }
                store.rows(DUTY_MODULE).append(shift)

            acc_rows = store.rows(ACCEPT_MODULE)
            acc_id = _next_id(acc_rows)
            acc_no = f"SL-{acc_id:04d}"
            accepted_at = now_text()
            acceptance = {
                "id": acc_id,
                "status": "已受理", "pending": False, "abnormal": False,
                "受理号": acc_no,
                "受理编号": acc_no,
                "班次编号": code,
                "核验编号": code,
                "预警编号": warning_code,
                "warning_code": warning_code,
                "隐患点": warning.get("隐患点", shift.get("关联隐患点", "")),
                "接警人": actor or shift.get("值班人员", ""),
                "受理时间": accepted_at,
                "预警当时状态": warning.get("status"),
                "受理状态": "有效",
                "备注说明": remark,
            }
            store.append_row(ACCEPT_MODULE, acceptance)

            # 第一次选择冻结为原始选择；后续受理只追加历史，不覆盖原选择与原受理号。
            is_original = not shift.get("原始受理号")
            if is_original:
                shift["原始受理号"] = acc_no
                shift["原始预警编号"] = warning_code
                shift["原始接警人"] = acceptance["接警人"]
                shift["原始受理时间"] = accepted_at
                if not shift.get("关联隐患点"):
                    shift["关联隐患点"] = acceptance["隐患点"]
            shift["当前受理号"] = acc_no
            shift["当前预警编号"] = warning_code
            if shift.get("选择状态") in ("待接警", ""):
                shift["选择状态"] = "已受理"
            shift["status"] = "已受理"
            shift.setdefault("事件", []).append(
                f"{accepted_at} 接警受理 {warning_code}，受理号 {acc_no}"
                + ("（本班原始选择，已冻结）" if is_original else "（后续受理，不替换原始选择）")
            )
            return {
                "ok": True,
                "message": f"接警受理成功：{code} 已为 {warning_code} 取得受理号 {acc_no}",
                "受理号": acc_no,
                "acceptance_no": acc_no,
                "受理编号": acc_no,
                "班次编号": code,
                "shift_code": code,
                "预警编号": warning_code,
                "warning_code": warning_code,
                "is_original_selection": is_original,
                "acceptance": acceptance,
                "shift": self._shift_view(shift),
            }

    # ───────────────────────── 用例 3：中断派班页面，留存选择 ─────────────────────────

    def interrupt(self, payload: dict[str, Any]) -> dict[str, Any]:
        code = str(pick(payload, "班次编号", "shift_code", "shift", "核验编号", default=""))
        acc_no = str(pick(payload, "受理号", "acceptance_no", default=""))
        warning_code = str(pick(payload, "预警编号", "warning_code", default=""))
        reason = str(pick(payload, "原因", "reason", "备注说明", default="派班页面中断"))
        if not code:
            return {"ok": False, "message": "缺少班次编号（如 SH-719）"}
        with store.edit(DUTY_MODULE):
            shift = self.find_shift(code)
            if shift is None:
                return {"ok": False, "code": "SHIFT_NOT_FOUND", "message": f"班次 {code} 核验单不存在，无法中断派班"}
            chosen_acc = self.find_acceptance(acc_no) if acc_no else None
            if acc_no and chosen_acc is None:
                return {"ok": False, "code": "ACCEPTANCE_NOT_FOUND", "message": f"受理号 {acc_no} 不存在"}
            chosen_warning = warning_code or (chosen_acc.get("预警编号") if chosen_acc else None) \
                or shift.get("当前预警编号") or shift.get("原始预警编号") or ""
            chosen_no = acc_no or (chosen_acc.get("受理号") if chosen_acc else None) \
                or shift.get("当前受理号") or shift.get("原始受理号") or ""
            interrupted_at = now_text()
            draft = {
                "页面": "派班页面",
                "班次编号": code,
                "预警编号": chosen_warning,
                "受理号": chosen_no,
                "保存时间": interrupted_at,
                "中断原因": reason,
                "状态": "已留存，待恢复",
            }
            shift["派班草稿"] = draft
            shift["选择状态"] = "派班中断"
            shift["status"] = "派班中断"
            shift["中断时间"] = interrupted_at
            shift.setdefault("事件", []).append(
                f"{interrupted_at} 派班页面中断（{reason}），选择 {chosen_warning} / {chosen_no} 已留存"
            )
            return {
                "ok": True,
                "message": f"派班页面已中断，班次 {code} 的选择 {chosen_warning}（{chosen_no}）已留存",
                "班次编号": code,
                "draft": draft,
                "shift": self._shift_view(shift),
            }

    # ───────────────────────── 用例 4：申请本班唯一现场队并占用 ─────────────────────────

    def apply_dispatch(self, payload: dict[str, Any]) -> dict[str, Any]:
        code = str(pick(payload, "班次编号", "shift_code", "shift", "核验编号", default=""))
        warning_code = str(pick(payload, "预警编号", "warning_code", "警次", default=""))
        applicant = str(pick(payload, "申请人", "申请值班人", "operator", "actor", default=""))
        owner = str(pick(payload, "负责人", "现场负责人", "owner", default="")) or applicant
        team = str(pick(payload, "现场队", "队伍", "team", default=DEFAULT_TEAM)) or DEFAULT_TEAM
        team_code = str(pick(payload, "现场队编号", "team_code", default=DEFAULT_TEAM_CODE))
        continue_at = str(pick(payload, "可继续时间", "预计继续时间", "预计释放时间", "continue_at", default=""))
        remark = str(pick(payload, "备注说明", "remark", default=""))
        if not code or not warning_code:
            return {"ok": False, "message": "缺少班次编号或预警编号（如 SH-719 / EW-193）"}

        warning = self.find_warning(warning_code)
        if warning is None:
            return {"ok": False, "code": "WARNING_NOT_FOUND",
                    "message": f"预警 {warning_code} 不存在，无法派班"}
        if is_released_warning(warning):
            return {"ok": False, "code": "WARNING_RELEASED",
                    "message": f"预警 {warning_code} 已解除，不能在恢复或申请时新派现场队"}
        if not is_active_warning(warning):
            return {"ok": False, "code": "WARNING_NOT_ACTIVE",
                    "message": f"预警 {warning_code} 状态为「{warning.get('status')}」，非活跃警次，不能派班"}

        with store.edit(DUTY_MODULE):
            shift = self.find_shift(code)
            if shift is None:
                return {"ok": False, "code": "SHIFT_NOT_FOUND",
                        "message": f"班次 {code} 尚未建立接警交班核验记录，请先接警受理"}

            # 本班唯一现场队：同一现场队同时只允许一条有效占用。
            occupied = self.active_occupancy(team)
            if occupied is not None:
                info = occupancy_view(occupied)
                return {
                    "ok": False,
                    "code": "TEAM_OCCUPIED",
                    "message": (
                        f"现场队「{team}」暂被 {occupied.get('预警编号')} 占用，"
                        f"负责人 {occupied.get('负责人') or occupied.get('申请人')}，"
                        f"可继续时间 {occupied.get('可继续时间') or '待确认'}"
                    ),
                    "occupancy": info,
                }

            if not continue_at:
                continue_at = (datetime.now() + timedelta(hours=4)).strftime("%Y-%m-%d %H:%M:%S")
            applied_at = now_text()
            disp_rows = store.rows(DISPATCH_MODULE)
            disp_id = _next_id(disp_rows)
            dispatch_no = f"PB-{disp_id:04d}"
            dispatch = {
                "id": disp_id,
                "status": "占用中",
                "pending": True,
                "abnormal": False,
                "派班单号": dispatch_no,
                "dispatch_no": dispatch_no,
                "班次编号": code,
                "核验编号": code,
                "预警编号": warning_code,
                "warning_code": warning_code,
                "隐患点": warning.get("隐患点", shift.get("关联隐患点", "")),
                "现场队": team,
                "team": team,
                "现场队编号": team_code,
                "申请人": applicant or shift.get("值班人员", ""),
                "applicant": applicant or shift.get("值班人员", ""),
                "负责人": owner or applicant or shift.get("值班人员", ""),
                "owner": owner or applicant or shift.get("值班人员", ""),
                "申请时间": applied_at,
                "占用时间": applied_at,
                "可继续时间": continue_at,
                "continue_at": continue_at,
                "释放时间": "",
                "办理结果": "",
                "备注说明": remark,
            }
            store.append_row(DISPATCH_MODULE, dispatch)

            # 显式申请才更新「实际派班」指针；原始受理选择字段保持不动。
            shift["实际派班单号"] = dispatch_no
            shift["实际预警编号"] = warning_code
            shift["实际申请人"] = dispatch["申请人"]
            shift["实际负责人"] = dispatch["负责人"]
            shift["实际派班时间"] = applied_at
            shift["当前预警编号"] = warning_code
            shift["选择状态"] = "已派班"
            shift["status"] = "已派班"
            shift.setdefault("事件", []).append(
                f"{applied_at} 现场队「{team}」派给 {warning_code}（申请人 {dispatch['申请人']}，"
                f"负责人 {dispatch['负责人']}），派班单号 {dispatch_no}"
            )
            return {
                "ok": True,
                "message": f"现场队「{team}」已按 {warning_code} 派班占用，派班单号 {dispatch_no}",
                "派班单号": dispatch_no,
                "dispatch_no": dispatch_no,
                "班次编号": code,
                "预警编号": warning_code,
                "dispatch": dispatch,
                "occupancy": occupancy_view(dispatch),
                "shift": self._shift_view(shift),
            }

    # ───────────────────────── 用例 5：派班办结 / 释放现场队（旧结果） ─────────────────────────

    def complete_dispatch(self, payload: dict[str, Any]) -> dict[str, Any]:
        ref = str(pick(payload, "派班单号", "dispatch_no", "id", default=""))
        result = str(pick(payload, "办理结果", "result", "备注说明",
                          default="现场处置完成，现场队撤回待命"))
        if not ref:
            return {"ok": False, "message": "缺少派班单号（如 PB-0001）"}
        with store.edit(DISPATCH_MODULE):
            rows = store.rows(DISPATCH_MODULE)
            row = next(
                (d for d in rows if str(d.get("派班单号") or d.get("id")) == ref),
                None,
            )
            if row is None:
                return {"ok": False, "code": "DISPATCH_NOT_FOUND", "message": f"派班单 {ref} 不存在"}
            finished_at = now_text()
            row["status"] = "已完成"
            row["pending"] = False
            row["释放时间"] = finished_at
            row["办理结果"] = result
            code = row.get("班次编号", "")
            shift = self.find_shift(code) if code else None
            if shift is not None:
                shift.setdefault("事件", []).append(
                    f"{finished_at} 派班单 {row.get('派班单号')} 办结：{result}"
                )
            return {"ok": True, "message": f"派班单 {row.get('派班单号')} 已办结", "dispatch": row}

    # ───────────────────────── 用例 6：交班核验签成（冻结当时警次） ─────────────────────────

    def sign_handover(self, payload: dict[str, Any]) -> dict[str, Any]:
        code = str(pick(payload, "班次编号", "shift_code", "shift", "核验编号", default=""))
        handover_from = str(pick(payload, "交班人", "from", default=""))
        handover_to = str(pick(payload, "接班人", "to", "receiver", default=""))
        conclusion = str(pick(payload, "核验结论", "conclusion", default=""))
        if not code:
            return {"ok": False, "message": "缺少班次编号（如 SH-718）"}
        with store.edit(DUTY_MODULE):
            shift = self.find_shift(code)
            if shift is None:
                return {"ok": False, "code": "SHIFT_NOT_FOUND", "message": f"班次 {code} 核验单不存在"}
            existing = shift.get("签交快照")
            if existing:
                # 已签交即历史事实：幂等返回原快照，任何后续调用都不能改写。
                return {
                    "ok": True,
                    "already_signed": True,
                    "message": f"班次 {code} 交班核验已生效，冻结的领用警次 {existing.get('预警编号')} 保持不变",
                    "班次编号": code,
                    "snapshot": existing,
                    "shift": self._shift_view(shift),
                }
            snapshot = self._freeze_snapshot(
                shift, handover_from=handover_from, handover_to=handover_to,
                conclusion=conclusion or "核验通过：接警受理、现场派班与实际领用警次一致",
            )
            if snapshot is None:
                return {"ok": False, "code": "NO_CLAIM",
                        "message": f"班次 {code} 尚无接警/派班选择，不能签成交班核验"}
            shift["签交快照"] = snapshot
            shift["交班人"] = snapshot["交班人"]
            shift["接班人"] = snapshot["接班人"]
            shift["签交时间"] = snapshot["签交时间"]
            shift["status"] = "已有效"
            shift["选择状态"] = "已签交"
            shift["pending"] = False
            shift["abnormal"] = False
            shift.setdefault("事件", []).append(
                f"{snapshot['签交时间']} 交班核验签成：冻结当时领用警次 {snapshot['预警编号']}，"
                f"受理号 {snapshot['受理号'] or '—'}"
            )
            return {
                "ok": True,
                "message": f"交班核验已签成，{code} 当时实际领用警次 {snapshot['预警编号']} 已冻结",
                "班次编号": code,
                "snapshot": snapshot,
                "shift": self._shift_view(shift),
            }

    # ───────────────────────── 用例 7：恢复原受理 / 重开正在签的警次 ─────────────────────────

    def resume(self, payload: dict[str, Any]) -> dict[str, Any]:
        code = str(pick(payload, "班次编号", "shift_code", "shift", "核验编号", default=""))
        acc_no = str(pick(payload, "受理号", "acceptance_no", "原受理号", default=""))
        if not code:
            return {"ok": False, "message": "缺少班次编号（如 SH-719）"}
        shift = self.find_shift(code)
        if shift is None:
            return {"ok": False, "code": "SHIFT_NOT_FOUND", "message": f"班次 {code} 核验单不存在"}

        acceptance = self.find_acceptance(acc_no) if acc_no else None
        if acc_no and acceptance is None:
            return {"ok": False, "code": "ACCEPTANCE_NOT_FOUND", "message": f"受理号 {acc_no} 不存在"}
        if acceptance is not None and str(acceptance.get("班次编号")) != code:
            return {"ok": False, "code": "ACCEPTANCE_SCOPE_MISMATCH",
                    "message": f"受理号 {acc_no} 不属于班次 {code}，不能借该选择恢复"}

        # 「同一个选择」：显式受理号优先；否则回到该班次冻结的原始选择。
        selected_acc = acceptance
        selected_code = (
            (selected_acc.get("预警编号") if selected_acc else None)
            or shift.get("原始预警编号")
            or shift.get("当前预警编号")
            or ""
        )
        selected_no = (
            (selected_acc.get("受理号") if selected_acc else None)
            or shift.get("原始受理号")
            or shift.get("当前受理号")
            or ""
        )
        warning = self.find_warning(selected_code) if selected_code else None

        # 恢复动作只重开档案、留存恢复时间，绝不自动为已解除警次新派。
        with store.edit(DUTY_MODULE):
            fresh = self.find_shift(code)
            fresh["恢复时间"] = now_text()
            if fresh.get("选择状态") == "派班中断":
                fresh["选择状态"] = "已恢复"
            fresh.setdefault("事件", []).append(
                f"{now_text()} 从值班工作台恢复原受理选择 {selected_code}（{selected_no}）重开核验单"
            )

        dossier = self.build_dossier(code, acc_no or selected_no)
        dossier["resumed"] = True
        dossier["resume_guard"] = {
            "can_dispatch_original": is_active_warning(warning),
            "reason": (
                "" if is_active_warning(warning)
                else f"原选择警次 {selected_code} 当前状态为「{warning.get('status') if warning else '不存在'}」，"
                     "已解除的警不能在恢复时新派；原受理号保留"
            ),
        }
        return dossier

    # ───────────────────────── 查询：班次核验档案（同一选择的全部上下文） ─────────────────────────

    def build_dossier(self, code: str, acc_no: str = "") -> dict[str, Any]:
        shift = self.find_shift(code)
        if shift is None:
            return {"ok": False, "code": "SHIFT_NOT_FOUND", "message": f"班次 {code} 核验单不存在"}

        acceptances = [a for a in store.rows(ACCEPT_MODULE) if str(a.get("班次编号")) == str(code)]
        dispatches = [d for d in store.rows(DISPATCH_MODULE) if str(d.get("班次编号")) == str(code)]
        acceptance = self.find_acceptance(acc_no) if acc_no else None
        selected_code = (
            (acceptance.get("预警编号") if acceptance else None)
            or shift.get("原始预警编号") or shift.get("当前预警编号") or ""
        )
        selected_no = (
            (acceptance.get("受理号") if acceptance else None)
            or shift.get("原始受理号") or shift.get("当前受理号") or ""
        )
        warning = self.find_warning(selected_code) if selected_code else None
        point_id = (warning or {}).get("隐患点") or shift.get("关联隐患点", "")

        # 解除先后：同一隐患点全部预警的状态流水（按事件顺序）。
        release_order: list[dict[str, Any]] = []
        events = [e for e in store.rows("warning_event") if str(e.get("隐患点", "")) == str(point_id)]
        seen: dict[str, dict[str, Any]] = {}
        for ev in sorted(events, key=lambda e: (int(e.get("id", 0)), str(e.get("at", "")))):
            wcode = ev.get("预警编号", "")
            if ev.get("action") == "解除预警":
                seen[wcode] = {
                    "预警编号": wcode,
                    "解除时间": ev.get("at", ""),
                    "动作": "解除预警",
                }
        for w in store.rows("early_warning"):
            if str(w.get("隐患点", "")) != str(point_id):
                continue
            item = {
                "预警编号": w.get("预警编号"),
                "当前状态": w.get("status"),
                "解除时间": (seen.get(w.get("预警编号", "")) or {}).get("解除时间", ""),
            }
            if w.get("status") == "已解除" and w.get("预警编号") not in seen:
                item["解除时间"] = w.get("发布时间", "") or ""
            release_order.append(item)
        release_order.sort(key=lambda x: x.get("解除时间") or "9999")

        # 已经办成的旧结果：同警次或同点位、已签交生效的历史班次核验。
        completed_results = []
        for other in store.rows(DUTY_MODULE):
            if str(other.get("班次编号")) == str(code):
                continue
            snap = other.get("签交快照")
            if not snap:
                continue
            same_warning = str(snap.get("预警编号")) == str(selected_code)
            other_point = other.get("关联隐患点", "")
            same_point = bool(point_id) and str(other_point) == str(point_id)
            if same_warning or same_point:
                old_dispatches = [
                    occupancy_view(d) for d in store.rows(DISPATCH_MODULE)
                    if str(d.get("班次编号")) == str(other.get("班次编号"))
                ]
                completed_results.append({
                    "班次编号": other.get("班次编号"),
                    "核验编号": other.get("核验编号"),
                    "领用警次": snap.get("预警编号"),
                    "受理号": snap.get("受理号"),
                    "签交时间": snap.get("签交时间"),
                    "交班人": snap.get("交班人"),
                    "核验结论": snap.get("核验结论"),
                    "same_warning": same_warning,
                    "dispatches": old_dispatches,
                })

        occupancy = self.active_occupancy()  # 当前现场队全局占用（本班唯一现场队）
        team_occupancies = [
            occupancy_view(d) for d in store.rows(DISPATCH_MODULE)
            if d.get("status") in ACTIVE_DISPATCH_STATUSES
        ]
        actual_dispatch = next(
            (occupancy_view(d) for d in reversed(dispatches)
             if str(d.get("派班单号")) == str(shift.get("实际派班单号", ""))),
            occupancy_view(dispatches[-1]) if dispatches else None,
        )

        return {
            "ok": True,
            "班次编号": code,
            "shift_code": code,
            "shift": self._shift_view(shift),
            "selection": {
                "预警编号": selected_code,
                "warning_code": selected_code,
                "受理号": selected_no,
                "acceptance_no": selected_no,
                "warning": warning,
                "活跃": is_active_warning(warning),
                "已解除": is_released_warning(warning),
                "当前状态": warning.get("status") if warning else "",
                "是原始冻结选择": selected_no == shift.get("原始受理号") and bool(shift.get("原始受理号")),
            },
            "acceptances": acceptance,
            "acceptance_history": [
                {
                    "受理号": a.get("受理号"),
                    "班次编号": a.get("班次编号"),
                    "预警编号": a.get("预警编号"),
                    "接警人": a.get("接警人"),
                    "受理时间": a.get("受理时间"),
                    "受理状态": a.get("受理状态"),
                }
                for a in acceptances
            ],
            "dispatches": [occupancy_view(d) for d in dispatches],
            "actual_dispatch": actual_dispatch,
            "occupancy": occupancy_view(occupancy),
            "team_occupancies": team_occupancies,
            "release_order": release_order,
            "completed_results": completed_results,
            "timeline": shift.get("事件", []),
        }

    # ───────────────────────── 查询：同一警次跨班次历史受理 ─────────────────────────

    def warning_history(self, warning_code: str) -> dict[str, Any]:
        warning_code = str(warning_code)
        accs = [a for a in store.rows(ACCEPT_MODULE) if str(a.get("预警编号")) == warning_code]
        items = []
        for acc in sorted(accs, key=lambda a: int(a.get("id", 0))):
            shift = self.find_shift(acc.get("班次编号", ""))
            snap = (shift or {}).get("签交快照")
            items.append({
                "受理号": acc.get("受理号"),
                "acceptance_no": acc.get("受理号"),
                "班次编号": acc.get("班次编号"),
                "shift_code": acc.get("班次编号"),
                "预警编号": acc.get("预警编号"),
                "接警人": acc.get("接警人"),
                "受理时间": acc.get("受理时间"),
                "预警当时状态": acc.get("预警当时状态"),
                "受理状态": acc.get("受理状态"),
                "班次状态": (shift or {}).get("status", ""),
                "签交冻结警次": (snap or {}).get("预警编号", ""),
                "签交时间": (snap or {}).get("签交时间", ""),
            })
        dispatches = [
            occupancy_view(d) for d in store.rows(DISPATCH_MODULE)
            if str(d.get("预警编号")) == warning_code
        ]
        warning = self.find_warning(warning_code)
        return {
            "ok": True,
            "预警编号": warning_code,
            "warning_code": warning_code,
            "warning": warning,
            "active": is_active_warning(warning),
            "released": is_released_warning(warning),
            "total_acceptances": len(items),
            "items": items,
            "acceptances": items,
            "dispatches": dispatches,
        }

    # ───────────────────────── 查询：现场队占用情况 ─────────────────────────

    def occupancy(self, team: str = "") -> dict[str, Any]:
        rows = [
            d for d in store.rows(DISPATCH_MODULE)
            if d.get("status") in ACTIVE_DISPATCH_STATUSES
            and (not team or str(d.get("现场队") or DEFAULT_TEAM) == str(team))
        ]
        items = [occupancy_view(d) for d in rows]
        return {
            "ok": True,
            "team": team or DEFAULT_TEAM,
            "occupied": bool(items),
            "occupancy": items[0] if items else None,
            "items": items,
        }


duty_verification_service = DutyVerificationService()


class AlarmAcceptanceService(BaseModuleService):
    """接警受理记录的通用列表/登记骨架（流程写入由 DutyVerificationService 完成）。"""

    MODULE = ACCEPT_MODULE
    ENTITY = "接警受理记录"
    LIST_FIELDS = ["受理号", "受理编号", "班次编号", "核验编号", "预警编号", "隐患点",
                   "接警人", "受理时间", "预警当时状态", "受理状态", "备注说明"]
    REQUIRED_FIELDS = ["班次编号", "预警编号"]
    STATUS_ORDER = ["已受理", "有效", "已核验", "已作废"]
    ACTION_RULES = {"核验有效": "已核验", "作废受理": "已作废"}
    NEGATIVE_ACTIONS = ["作废受理"]


class FieldDispatchService(BaseModuleService):
    """现场队派班/占用记录的通用列表/登记骨架（占用规则由 DutyVerificationService 执行）。"""

    MODULE = DISPATCH_MODULE
    ENTITY = "现场队派班记录"
    LIST_FIELDS = ["派班单号", "班次编号", "核验编号", "预警编号", "隐患点", "现场队",
                   "现场队编号", "申请人", "负责人", "申请时间", "占用时间",
                   "可继续时间", "释放时间", "办理结果", "备注说明"]
    REQUIRED_FIELDS = ["班次编号", "预警编号", "现场队"]
    STATUS_ORDER = ["占用中", "已派班", "已完成", "已释放", "已拒绝"]
    ACTION_RULES = {"办结派班": "已完成", "释放现场队": "已释放", "拒绝派班": "已拒绝"}
    NEGATIVE_ACTIONS = ["拒绝派班"]


alarm_acceptance_service = AlarmAcceptanceService()
field_dispatch_service = FieldDispatchService()

