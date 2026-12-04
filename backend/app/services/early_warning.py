"""预警发布领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from datetime import datetime

from app.services.base import BaseModuleService
from app.store import store


class EarlyWarningService(BaseModuleService):
    MODULE = "early_warning"
    ENTITY = "预警信息"
    OPERATION_TERM = "分析研判"
    ACTION_HOLD = None
    LIST_FIELDS = ["预警编号", "隐患点", "预警等级", "影响范围", "发布范围", "发布人", "发布时间", "备注说明"]
    REQUIRED_FIELDS = ["预警编号", "隐患点", "预警等级"]
    STATUS_ORDER = ["待研判", "已研判", "已发布", "已解除"]
    ACTION_RULES = {"分析研判": "已研判", "确认发布": "已发布", "解除预警": "已解除", "升级预警": "待研判"}
    NEGATIVE_ACTIONS = []

    def _run_action(self, entry_id: int, action: str):
        entry, message = super()._run_action(entry_id, action)
        # 记录预警状态流转流水，供值班核验域回答「解除先后」；
        # 事件与预警状态变更在同一写事务内提交，不改变既有动作返回字段。
        if entry is not None and action in self.ACTION_RULES:
            store.append_row(
                "warning_event",
                {
                    "action": action,
                    "status": entry.get("status"),
                    "预警编号": entry.get("预警编号", ""),
                    "隐患点": entry.get("隐患点", ""),
                    "预警等级": entry.get("预警等级", ""),
                    "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "message": message,
                },
            )
        return entry, message
