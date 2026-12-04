#!/usr/bin/env python3
"""端到端核验：接警交班核验 + 现场队派班场景（对应任务叙述的完整脚本）。

用法：
    python3 scripts/verify_duty_scenario.py [BASE_URL]

默认 BASE_URL=http://127.0.0.1:8013。建议对一个全新的 WORKBENCH_DB
启动后端后运行本脚本（脚本会自行登记 HP-192、EW-192/EW-193 与 SH-718 历史）。

仅使用 Python 标准库；每条断言打印 PASS/FAIL，最后给出汇总并以退出码反映结果。
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from datetime import datetime

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8013"
CHECKS: list[dict] = []


def check(name: str, cond: bool, detail: str = "") -> bool:
    CHECKS.append({"name": name, "pass": bool(cond), "detail": detail})
    mark = "PASS" if cond else "FAIL"
    print(f"[{mark}] {name}" + (f" — {detail}" if detail else ""))
    return bool(cond)


def call(method: str, path: str, body: dict | None = None, *, expect_json: bool = True):
    url = f"{BASE}{path}"
    data = None
    headers = {"Content-Type": "application/json"}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read().decode("utf-8")
            status = resp.status
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        status = exc.code
    try:
        payload = json.loads(raw) if raw else None
    except json.JSONDecodeError:
        payload = {"ok": False, "message": f"非 JSON 响应 HTTP {status}: {raw[:200]}",
                   "http_status": status}
    return status, payload


def post(path: str, body: dict):
    return call("POST", path, body)


def get(path: str):
    return call("GET", path)


def find_warning(code: str) -> dict:
    _, payload = get("/api/early_warning?size=200")
    for w in payload["items"]:
        if w.get("预警编号") == code:
            return w
    raise AssertionError(f"warning {code} not found")


def warning_status(code: str) -> str:
    return find_warning(code).get("status", "")


def main() -> int:
    print(f"== 场景核验目标：{BASE}  时间 {datetime.now():%Y-%m-%d %H:%M:%S} ==\n")

    # 0) 健康检查
    st, health = get("/api/health")
    check("后端健康检查", st == 200 and health.get("ok") is True, str(health))

    # 1) 登记同一隐患点 HP-192（EW-192 / EW-193 共用）
    st, res = post("/api/hazard_point", {"values": {
        "隐患点编号": "HP-192", "灾害类型": "滑坡", "地理位置": "场景核验区",
        "威胁对象": "核验用", "风险等级": "高", "登记人": "核验脚本",
        "登记日期": "2026-12-04", "备注说明": "SH-718/SH-719 场景共用隐患点",
    }})
    check("登记隐患点 HP-192", res.get("ok") is True, res.get("message", ""))
    hp = next((h for h in get("/api/hazard_point?size=200")[1]["items"]
               if h.get("隐患点编号") == "HP-192"), None)
    if hp:
        post(f"/api/hazard_point/{hp['id']}/actions", {"action": "开始监测"})

    # 2) 登记并发布两个警次 EW-192、EW-193（同一隐患点）
    for code, level, publisher in [("EW-192", "红色", "甲"), ("EW-193", "橙色", "乙")]:
        st, res = post("/api/early_warning", {"values": {
            "预警编号": code, "隐患点": "HP-192", "预警等级": level,
            "影响范围": f"{code} 场景影响范围", "发布范围": "场景值班室",
            "发布人": publisher, "发布时间": "2026-12-04 09:00",
            "备注说明": f"场景警次 {code}",
        }})
        check(f"登记预警 {code}", res.get("ok") is True, res.get("message", ""))
        w = find_warning(code)
        st, r1 = post(f"/api/early_warning/{w['id']}/actions", {"action": "分析研判"})
        check(f"{code} 分析研判→已研判", r1.get("ok") is True and warning_status(code) == "已研判",
              r1.get("message", ""))
        st, r2 = post(f"/api/early_warning/{w['id']}/actions", {"action": "确认发布"})
        check(f"{code} 确认发布→已发布（活跃）", r2.get("ok") is True and warning_status(code) == "已发布",
              r2.get("message", ""))

    # 3) 口径一致性（状态稳定时）：两个原入口对 HP-192 的活跃数一致，
    #    且与直接按统一口径（已研判/已发布）计算的结果相同。
    _, risk = get("/api/dashboard/risk")
    _, points = get("/api/dashboard/hazard-points")
    hp_row = next(p for p in points["items"] if p["编号"] == "HP-192")
    _, warns = get("/api/early_warning?size=200")
    expect_active = [w for w in warns["items"]
                     if w.get("隐患点") == "HP-192" and w.get("status") in ("已研判", "已发布")]
    dashboard_has_both = {w["预警编号"] for w in risk["active_warning_details"]
                          if w.get("隐患点") == "HP-192"}
    check("点位汇总 HP-192 活跃预警数=2（两个警次都在）", hp_row["活跃预警数"] == 2,
          f"实际 {hp_row['活跃预警数']}，最高等级 {hp_row['最高预警等级']}")
    check("仪表板活跃详情同时包含 EW-192 与 EW-193",
          {"EW-192", "EW-193"} <= dashboard_has_both, str(sorted(dashboard_has_both)))
    check("两入口与统一口径计算一致", len(expect_active) == hp_row["活跃预警数"] == 2,
          f"口径计算 {len(expect_active)} / 点位汇总 {hp_row['活跃预警数']}")
    check("点位汇总最高预警等级取首条活跃 EW-192=红色（既有字段行为）",
          hp_row["最高预警等级"] == "红色", hp_row["最高预警等级"])

    # 4) SH-718：上一班已经签成的有效历史（解除前签交，真正领了 EW-192，旧结果已办成）
    st, r = post("/api/duty-verification/shifts", {
        "班次编号": "SH-718", "值班人员": "周工",
        "值班时段": "2026-12-03 20:00 - 2026-12-04 08:00",
        "值班区域": "HP-192 夜间值守", "关联隐患点": "HP-192",
    })
    check("建立历史班次 SH-718", r.get("ok") is True, r.get("message", ""))

    st, r = post("/api/duty-verification/accept", {
        "班次编号": "SH-718", "预警编号": "EW-192", "接警人": "周工",
    })
    acc718 = r.get("受理号", "")
    check("SH-718 为 EW-192 取得接警受理号", r.get("ok") is True and bool(acc718),
          f"受理号={acc718} msg={r.get('message')}")

    st, r = post("/api/duty-verification/dispatch", {
        "班次编号": "SH-718", "预警编号": "EW-192", "申请人": "周工", "负责人": "周工",
        "现场队": "现场一队", "可继续时间": "2026-12-04 08:00",
    })
    pb718 = r.get("派班单号", "")
    check("SH-718 派现场队给 EW-192（旧派班）", r.get("ok") is True and bool(pb718),
          f"派班单号={pb718} msg={r.get('message')}")

    st, r = post(f"/api/duty-verification/dispatch/{pb718}/complete", {
        "办理结果": "EW-192 夜班现场处置完成，队伍撤回待命",
    })
    check("SH-718 旧派班已办结（已经办成的旧结果）", r.get("ok") is True
          and r.get("dispatch", {}).get("status") == "已完成", r.get("message", ""))

    st, r = post("/api/duty-verification/handover", {
        "班次编号": "SH-718", "交班人": "周工", "接班人": "王监测",
        "核验结论": "夜班接警 EW-192，现场处置已完成，核验有效",
    })
    snap718 = r.get("snapshot", {})
    check("SH-718 交班核验签成并冻结领用警次 EW-192",
          r.get("ok") is True and snap718.get("预警编号") == "EW-192"
          and snap718.get("受理号") == acc718,
          f"snapshot={json.dumps(snap718, ensure_ascii=False)}")

    st, r2 = post("/api/duty-verification/handover", {"班次编号": "SH-718", "交班人": "后来人"})
    check("SH-718 重复签交幂等且快照不被改写",
          r2.get("ok") is True and r2.get("already_signed") is True
          and r2.get("snapshot", {}).get("预警编号") == "EW-192"
          and r2.get("snapshot", {}).get("交班人") == "周工",
          f"交班人={r2.get('snapshot', {}).get('交班人')}")

    # 5) 本班 SH-719：先收到 EW-192 的接警受理号
    st, r = post("/api/duty-verification/accept", {
        "班次编号": "SH-719", "预警编号": "EW-192", "接警人": "甲",
    })
    acc719 = r.get("受理号", "")
    check("本班 SH-719 先收到 EW-192 接警受理号",
          r.get("ok") is True and bool(acc719) and r.get("is_original_selection") is True,
          f"受理号={acc719}")
    shift719_before = r.get("shift", {})
    check("SH-719 原始选择冻结为 EW-192 / 原受理号",
          shift719_before.get("原始预警编号") == "EW-192"
          and shift719_before.get("原始受理号") == acc719,
          f"原始={shift719_before.get('原始预警编号')}/{shift719_before.get('原始受理号')}")

    # 6) 解除前中断派班页面（选择留存）
    st, r = post("/api/duty-verification/interrupt", {
        "班次编号": "SH-719", "受理号": acc719, "原因": "派班页面意外中断",
    })
    draft = r.get("draft", {})
    check("解除前中断派班页面且原选择已留存",
          r.get("ok") is True and draft.get("预警编号") == "EW-192"
          and draft.get("受理号") == acc719
          and r.get("shift", {}).get("选择状态") == "派班中断",
          f"draft={json.dumps(draft, ensure_ascii=False)}")

    # 中断期间 EW-192 解除（已生效）
    w192 = find_warning("EW-192")
    st, r = post(f"/api/early_warning/{w192['id']}/actions", {"action": "解除预警"})
    check("EW-192 解除预警已生效", r.get("ok") is True and warning_status("EW-192") == "已解除",
          r.get("message", ""))

    # 7) 乙用仍活动的 EW-193 申请本班唯一的现场队（去占现场队）
    st, r = post("/api/duty-verification/dispatch", {
        "班次编号": "SH-719", "预警编号": "EW-193",
        "申请人": "乙", "负责人": "乙", "现场队": "现场一队",
        "可继续时间": "2026-12-04 21:30",
    })
    pb719 = r.get("派班单号", "")
    occ193 = r.get("occupancy", {})
    check("乙以 EW-193 成功占用本班唯一现场队",
          r.get("ok") is True and bool(pb719) and occ193.get("预警编号") == "EW-193"
          and occ193.get("负责人") == "乙",
          f"派班单号={pb719} msg={r.get('message')}")

    st, dossier_live = get("/api/duty-verification/shifts/SH-719")
    check("EW-193 派班后 SH-719 原选择未被悄悄替换",
          dossier_live.get("shift", {}).get("原始预警编号") == "EW-192"
          and dossier_live.get("shift", {}).get("原始受理号") == acc719
          and dossier_live.get("shift", {}).get("实际预警编号") == "EW-193",
          f"原始={dossier_live.get('shift', {}).get('原始预警编号')} "
          f"实际={dossier_live.get('shift', {}).get('实际预警编号')}")

    # 占用查询：负责人及何时继续
    st, occ = get("/api/duty-verification/field-team/occupancy?team=%E7%8E%B0%E5%9C%BA%E4%B8%80%E9%98%9F")
    o = occ.get("occupancy") or {}
    check("现场队占用可查负责人与可继续时间",
          occ.get("occupied") is True and o.get("预警编号") == "EW-193"
          and o.get("负责人") == "乙" and bool(o.get("可继续时间")),
          f"occupancy={json.dumps(o, ensure_ascii=False)}")
    st, occ_alias = get("/api/field-dispatch/active")
    check("占用查询别名 /api/field-dispatch/active 可用",
          occ_alias.get("occupied") is True and (occ_alias.get("occupancy") or {}).get("预警编号") == "EW-193")

    # 冲突占用再次申请必须被拒并带回占用信息
    st, r = post("/api/duty-verification/dispatch", {
        "班次编号": "SH-719", "预警编号": "EW-193", "申请人": "乙", "负责人": "乙",
    })
    check("现场队被占时重复派班被拒且返回负责人/继续时间",
          r.get("ok") is False and r.get("code") == "TEAM_OCCUPIED"
          and (r.get("occupancy") or {}).get("负责人") == "乙"
          and bool((r.get("occupancy") or {}).get("可继续时间")),
          r.get("message", ""))

    # 8) 恢复原受理（凭同一个受理号重开正在签的警次）
    st, dossier = post("/api/duty-verification/resume", {
        "班次编号": "SH-719", "受理号": acc719,
    })
    sel = dossier.get("selection", {})
    guard = dossier.get("resume_guard", {})
    check("恢复原受理：借同一选择回到 EW-192",
          dossier.get("ok") is True and sel.get("预警编号") == "EW-192"
          and sel.get("受理号") == acc719 and sel.get("已解除") is True,
          f"selection={json.dumps(sel, ensure_ascii=False)[:300]}")
    check("恢复守卫：已解除警不能新派（can_dispatch_original=False）",
          guard.get("can_dispatch_original") is False and "解除" in guard.get("reason", ""),
          guard.get("reason", ""))

    check("档案显示本班实际派给 EW-193/乙（派班单 %s）" % pb719,
          (dossier.get("actual_dispatch") or {}).get("预警编号") == "EW-193"
          and (dossier.get("actual_dispatch") or {}).get("负责人") == "乙"
          and (dossier.get("actual_dispatch") or {}).get("派班单号") == pb719,
          json.dumps(dossier.get("actual_dispatch"), ensure_ascii=False))

    rel = dossier.get("release_order", [])
    ew192_rel = next((x for x in rel if x.get("预警编号") == "EW-192"), None)
    check("同一选择可查解除先后（EW-192 解除时间入流水）",
          ew192_rel is not None and ew192_rel.get("当前状态") == "已解除"
          and bool(ew192_rel.get("解除时间")),
          f"release_order={json.dumps(rel, ensure_ascii=False)}")

    old = dossier.get("completed_results", [])
    sh718_old = next((x for x in old if x.get("班次编号") == "SH-718"), None)
    check("档案可查到 SH-718 已经办成的旧结果（同警次 EW-192）",
          sh718_old is not None and sh718_old.get("领用警次") == "EW-192"
          and sh718_old.get("same_warning") is True
          and any(d.get("派班单号") == pb718 and d.get("状态") == "已完成"
                  for d in sh718_old.get("dispatches", [])),
          json.dumps(sh718_old, ensure_ascii=False)[:400] if sh718_old else "missing")

    check("恢复档案带回 EW-193 现场队占用（负责人乙/何时继续）",
          (dossier.get("occupancy") or {}).get("预警编号") == "EW-193"
          and (dossier.get("occupancy") or {}).get("负责人") == "乙"
          and bool((dossier.get("occupancy") or {}).get("可继续时间")),
          json.dumps(dossier.get("occupancy"), ensure_ascii=False))

    # 9) 硬不变量：解除警不能再记为新领；原活动警不能替换原选择
    st, r = post("/api/duty-verification/accept", {
        "班次编号": "SH-719", "预警编号": "EW-192", "接警人": "甲",
    })
    check("EW-192 解除后再次受理被拒（不能记为新领）",
          r.get("ok") is False and r.get("code") == "WARNING_RELEASED", r.get("message", ""))

    st, r = post("/api/duty-verification/dispatch", {
        "班次编号": "SH-719", "预警编号": "EW-192", "申请人": "甲",
    })
    check("对已解除 EW-192 的恢复派班被拒（不产生新派班单）",
          r.get("ok") is False and r.get("code") == "WARNING_RELEASED", r.get("message", ""))

    # 10) 同一警次跨班次历史受理可核
    st, hist = get("/api/duty-verification/warnings/EW-192/acceptances")
    items = hist.get("items", [])
    codes = [(i.get("班次编号"), i.get("受理号"), i.get("签交冻结警次")) for i in items]
    check("EW-192 跨班次历史受理=2（SH-718、SH-719，受理号不同）",
          hist.get("total_acceptances") == 2
          and {c[0] for c in codes} == {"SH-718", "SH-719"}
          and len({c[1] for c in codes}) == 2,
          json.dumps(codes, ensure_ascii=False))
    sh718_hist = next((i for i in items if i.get("班次编号") == "SH-718"), None)
    check("SH-718 历史仍显示当时冻结的 EW-192（未被后来警次改写）",
          sh718_hist is not None and sh718_hist.get("签交冻结警次") == "EW-192"
          and sh718_hist.get("签交时间") is not None,
          json.dumps(sh718_hist, ensure_ascii=False))

    st, sh718 = get("/api/duty-verification/shifts/SH-718")
    check("GET SH-718 核验单：状态已有效且快照为 EW-192/原受理号",
          sh718.get("shift", {}).get("status") == "已有效"
          and (sh718.get("snapshot") or sh718.get("shift", {}).get("签交快照", {})
               ).get("预警编号") == "EW-192",
          f"status={sh718.get('shift', {}).get('status')}")

    # 别名路由抽查
    st, hist_alias = get("/api/duty/warnings/EW-192/acceptances")
    check("别名 /api/duty/warnings/{code}/acceptances 可用",
          hist_alias.get("total_acceptances") == 2)
    st, resume_alias = post("/api/duty/restore", {"班次编号": "SH-719", "受理号": acc719})
    check("别名 /api/duty/restore 恢复原受理可用且选择不变",
          resume_alias.get("ok") is True
          and resume_alias.get("selection", {}).get("预警编号") == "EW-192")

    # 11) 状态变化后两个原入口仍共用口径、字段兼容
    _, risk2 = get("/api/dashboard/risk")
    _, points2 = get("/api/dashboard/hazard-points")
    hp_row2 = next(p for p in points2["items"] if p["编号"] == "HP-192")
    check("解除后点位汇总 HP-192 活跃预警数=1（仅 EW-193）",
          hp_row2["活跃预警数"] == 1 and hp_row2["最高预警等级"] == "橙色",
          f"活跃={hp_row2['活跃预警数']} 最高={hp_row2['最高预警等级']}")
    hp_detail = {w["预警编号"] for w in risk2["active_warning_details"] if w.get("隐患点") == "HP-192"}
    check("仪表板 HP-192 活跃详情仅剩 EW-193（两个入口口径一致）", hp_detail == {"EW-193"},
          str(sorted(hp_detail)))
    check("仪表板全局活跃数=种子4 + EW-193 新增1（EW-192 已解除）",
          risk2["active_warnings"] == 5, f"active_warnings={risk2['active_warnings']}")
    check("预警等级分布红色计数随 EW-192 解除回落（种子红色2）",
          risk2["warning_levels"].get("红色") == 2
          and risk2["warning_levels"].get("橙色") == 2,
          json.dumps(risk2["warning_levels"], ensure_ascii=False))

    # 12) 通用模块入口仍可列出新核验记录（兼容既有工作台路由）
    _, gen = get("/api/duty_verification?size=200")
    gen_codes = {i.get("班次编号") for i in gen["items"]}
    check("通用 /api/duty_verification 列表包含 SH-718/SH-719",
          {"SH-718", "SH-719"} <= gen_codes, str(sorted(gen_codes)))
    sh719_gen = next(i for i in gen["items"] if i.get("班次编号") == "SH-719")
    st, one = get(f"/api/duty_verification/{sh719_gen['id']}")
    check("通用详情 /api/duty_verification/{id} 可打开 SH-719",
          st == 200 and one.get("班次编号") == "SH-719", f"id={sh719_gen['id']}")

    # 报告落盘
    passed = sum(1 for c in CHECKS if c["pass"])
    report = {"base": BASE, "at": datetime.now().isoformat(),
              "passed": passed, "total": len(CHECKS), "checks": CHECKS,
              "acc718": acc718, "acc719": acc719, "pb718": pb718, "pb719": pb719}
    with open("/tmp/scenario-report.json", "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    _, final_dossier = get("/api/duty-verification/shifts/SH-719")
    with open("/tmp/scenario-dossier.json", "w", encoding="utf-8") as f:
        json.dump(final_dossier, f, ensure_ascii=False, indent=2)

    print(f"\n== 结果：{passed}/{len(CHECKS)} 项通过；报告 /tmp/scenario-report.json ==")
    return 0 if passed == len(CHECKS) else 1


if __name__ == "__main__":
    sys.exit(main())
