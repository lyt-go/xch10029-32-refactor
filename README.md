# 地质灾害隐患点管理系统

地质工程师、监测员和应急指挥员共同管理地质灾害隐患点巡查监测，记录变形数据和触发因素，核验预警等级后启动应急响应方案。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 隐患点登记 | `hazard_point` | 隐患点 | 隐患点编号、灾害类型、地理位置 |
| 监测设备 | `monitor_device` | 仪器档案 | 设备编号、设备类型、安装位置 |
| 位移监测 | `displacement_data` | 位移数据 | 关联设备、水平位移、垂直位移 |
| 降雨记录 | `rainfall_record` | 降雨数据 | 监测站点、小时雨量、日累计雨量 |
| 巡查路线 | `patrol_route` | 巡查方案 | 路线名称、途经隐患点、巡查周期 |
| 现场检查 | `site_inspect` | 检查记录 | 检查隐患点、检查项目、检查结果 |
| 应急方案 | `emergency_plan` | 应急预案 | 方案名称、适用灾种、响应级别 |
| 疏散演练 | `evacuation_drill` | 演练记录 | 演练方案、演练区域、参与人数 |
| 预警发布 | `early_warning` | 预警信息 | 预警编号、隐患点、预警等级 |
| 避让搬迁 | `relocate_record` | 搬迁档案 | 隐患点、受威胁户数、受威胁人数 |
| 地质调查 | `geology_survey` | 调查报告 | 调查区域、地层岩性、构造特征 |
| 专家评审 | `expert_review` | 评审意见 | 评审项目、评审专家、评审意见 |
| 工程治理 | `engineering_treat` | 治理工程 | 关联隐患点、工程类型、承建单位 |
| 资金拨付 | `fund_allocate` | 资金台账 | 项目名称、资金来源、申请金额 |
| 无人机巡查 | `drone_survey` | 航拍任务 | 任务区域、飞行路线、拍摄分辨率 |
| 卫星InSAR | `satellite_insar` | 形变分析 | 分析区域、数据源、形变速率 |
| 科普宣传 | `public_education` | 宣传活动 | 活动主题、宣传形式、受众群体 |
| 值班安排 | `duty_schedule` | 值班记录 | 值班人员、值班时段、值班区域 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 活跃预警统一口径

风险仪表板（`GET /api/dashboard/risk`）与隐患点点位汇总（`GET /api/dashboard/hazard-points`）
原先各自内联了一份「活跃预警 = 状态为 `已研判`/`已发布`」的判断，现已收敛到
`backend/app/warning_criteria.py` 唯一实现：

- `is_active_warning` / `active_warnings` / `count_active_warnings` /
  `warning_level_counts` / `active_warning_level` 供两个聚合入口与值班核验域共用；
- 筛选保持仓库原始顺序、不按隐患点去重，因此同一隐患点的两个警次都会保留；
- 重构后两个接口在示例数据上的统计值、列表与字段与重构前完全一致。

## 接警交班核验与现场队派班

值班安排通过「接警交班核验记录」（模块 key `duty_verification`，班次号 `SH-xxx`）
确认每个班次实际领用的警次（`EW-xxx`），配套集合 `alarm_acceptance`（受理号 `SL-xxxx`）
与 `field_dispatch`（派班单号 `PB-xxxx`）。专用接口前缀 `/api/duty-verification`
（另有 `/api/duty/*`、`/api/alarm-acceptance/*`、`/api/field-dispatch/*` 别名）：

| 用例 | 接口 | 关键规则 |
| --- | --- | --- |
| 建立/打开班次核验单 | `POST /api/duty-verification/shifts` | 按 SH 编号幂等打开 |
| 接警受理 | `POST /api/duty-verification/accept` | 发放受理号；首次选择冻结为原始选择；已解除警次拒绝记为新领 |
| 中断派班页面 | `POST /api/duty-verification/interrupt` | 留存当前选择草稿，可恢复 |
| 申请现场队 | `POST /api/duty-verification/dispatch` | 本班唯一现场队同时只允许一条占用；冲突返回负责人与可继续时间 |
| 恢复原受理 | `POST /api/duty-verification/resume` | 凭原受理号重开同一选择；已解除警不自动新派 |
| 交班核验签成 | `POST /api/duty-verification/handover` | 写入不可改写的签交快照，冻结当时真正领用的警次 |
| 警次跨班次历史 | `GET /api/duty-verification/warnings/{ew}/acceptances` | 同一警次在不同 SH 班次的受理与签交冻结记录 |
| 班次核验档案 | `GET /api/duty-verification/shifts/{sh}` | 同一选择的当前状态、解除先后、现场队占用、已办成旧结果、时间线 |
| 现场队占用 | `GET /api/duty-verification/field-team/occupancy` | 负责人、占用时间、可继续时间 |

前端入口：侧边栏「接警交班核验」（`/duty-verification`，`frontend/src/views/DutyVerifyView.vue`），
值班安排工作台顶部也有跳转入口。

完整场景（SH-718 有效历史 → SH-719 受理 EW-192 → 解除前中断 → EW-192 解除 →
乙用 EW-193 占用现场队 → 恢复原受理 → 核验实际派班/受理状态/SH-718 历史）可用标准库脚本
一键端到端核验（先启动后端，再执行）：

```bash
python3 scripts/verify_duty_scenario.py http://127.0.0.1:8000
```

脚本共 46 项断言，全部通过时退出码为 0，并把报告写到 `/tmp/scenario-report.json`。

