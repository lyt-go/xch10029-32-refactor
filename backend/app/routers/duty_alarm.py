"""接警交班核验与现场队派班接口。

业务规则全部在 ``app.services.duty_verification.DutyVerificationService``。
本路由必须先于通用资源路由注册（见 ``app.routers.__init__``），
避免 ``/api/{module}/{entry_id}`` 这类动态路径抢先匹配。

为兼容不同调用方的命名习惯，同一用例同时挂了
``/api/duty-verification/*``（主）、``/api/duty/*`` 与
``/api/alarm-acceptance/*``、``/api/field-dispatch/*`` 等别名。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query

from app.services.duty_verification import (
    ACCEPT_MODULE,
    DISPATCH_MODULE,
    duty_verification_service as flow,
)
from app.store import store

router = APIRouter(prefix="/api", tags=["接警交班核验"])


def _body(payload: dict[str, Any] | None) -> dict[str, Any]:
    return payload or {}


# ───────────────────────── 班次核验单 ─────────────────────────

@router.post("/duty-verification/shifts")
@router.post("/duty/shifts")
def ensure_shift(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    return flow.ensure_shift(_body(payload))


@router.get("/duty-verification/shifts/{code}")
@router.get("/duty/shifts/{code}")
def get_shift(code: str) -> dict[str, Any]:
    dossier = flow.build_dossier(code)
    if not dossier.get("ok"):
        raise HTTPException(status_code=404, detail=dossier.get("message", "班次核验单不存在"))
    return dossier


@router.get("/duty-verification/shifts/{code}/dossier")
@router.get("/duty/shifts/{code}/dossier")
def shift_dossier(code: str, acceptance_no: str = Query(default="")) -> dict[str, Any]:
    dossier = flow.build_dossier(code, acceptance_no)
    if not dossier.get("ok"):
        raise HTTPException(status_code=404, detail=dossier.get("message", "班次核验单不存在"))
    return dossier


# ───────────────────────── 接警受理（受理号） ─────────────────────────

@router.post("/duty-verification/accept")
@router.post("/duty/accept")
@router.post("/alarm-acceptance")
@router.post("/alarm-acceptance/accept")
def accept_alarm(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    return flow.accept(_body(payload))


@router.get("/duty-verification/warnings/{code}/acceptances")
@router.get("/duty/warnings/{code}/acceptances")
@router.get("/alarm-acceptance/by-warning/{code}")
def warning_acceptance_history(code: str) -> dict[str, Any]:
    return flow.warning_history(code)


# ───────────────────────── 派班页面中断 / 恢复原受理 ─────────────────────────

@router.post("/duty-verification/interrupt")
@router.post("/duty/interrupt")
@router.post("/dispatch/interrupt")
def interrupt_dispatch(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    return flow.interrupt(_body(payload))


@router.post("/duty-verification/resume")
@router.post("/duty/resume")
@router.post("/duty-verification/restore")
@router.post("/duty/restore")
def resume_acceptance(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    return flow.resume(_body(payload))


# ───────────────────────── 现场队派班 / 占用查询 / 办结 ─────────────────────────

@router.post("/duty-verification/dispatch")
@router.post("/duty/dispatch")
@router.post("/field-dispatch/apply")
@router.post("/field-dispatch")
def apply_dispatch(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    return flow.apply_dispatch(_body(payload))


@router.get("/duty-verification/field-team/occupancy")
@router.get("/duty/field-team/occupancy")
@router.get("/field-dispatch/active")
def team_occupancy(team: str = Query(default="")) -> dict[str, Any]:
    return flow.occupancy(team)


@router.post("/duty-verification/dispatch/{ref}/complete")
@router.post("/duty/dispatch/{ref}/complete")
@router.post("/field-dispatch/{ref}/complete")
def complete_dispatch(ref: str, payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    body = _body(payload)
    body.setdefault("派班单号", ref)
    body.setdefault("dispatch_no", ref)
    return flow.complete_dispatch(body)


# ───────────────────────── 交班核验签成（冻结历史） ─────────────────────────

@router.post("/duty-verification/handover")
@router.post("/duty/handover")
@router.post("/duty-verification/sign")
@router.post("/duty/sign")
def sign_handover(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    return flow.sign_handover(_body(payload))


@router.get("/duty-verification/records")
def list_verification_records(code: str = Query(default="")) -> dict[str, Any]:
    """列出全部接警交班核验记录（通用列表的便捷别名，支持按班次号过滤）。"""
    rows = store.rows(flow.MODULE)
    if code:
        rows = [
            r for r in rows
            if str(r.get("班次编号") or r.get("核验编号") or "") == str(code)
        ]
    return {"total": len(rows), "items": rows}


@router.get("/duty-verification/acceptances")
@router.get("/duty/acceptances")
def list_acceptances(code: str = Query(default=""), warning: str = Query(default="")) -> dict[str, Any]:
    """列出全部接警受理记录，可按班次号或预警编号过滤。"""
    rows = list(store.rows(ACCEPT_MODULE))
    if code:
        rows = [r for r in rows if str(r.get("班次编号") or "") == str(code)]
    if warning:
        rows = [r for r in rows if str(r.get("预警编号") or "") == str(warning)]
    return {"total": len(rows), "items": rows}


@router.get("/duty-verification/dispatches")
@router.get("/duty/dispatches")
def list_dispatches(code: str = Query(default=""), warning: str = Query(default="")) -> dict[str, Any]:
    """列出全部现场队派班/占用记录，可按班次号或预警编号过滤。"""
    rows = list(store.rows(DISPATCH_MODULE))
    if code:
        rows = [r for r in rows if str(r.get("班次编号") or "") == str(code)]
    if warning:
        rows = [r for r in rows if str(r.get("预警编号") or "") == str(warning)]
    return {"total": len(rows), "items": rows}
