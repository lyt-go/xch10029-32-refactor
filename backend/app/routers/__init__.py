"""业务路由汇总：所有模块共用一套资源路由，由领域服务完成分派。

接警交班核验的专用流程路由必须放在通用资源路由之前注册，
其多段路径虽不会与 ``/{module}`` 单段路由冲突，提前注册可避免
``/{module}/{entry_id}``（entry_id 为 int）对两段式别名的误匹配。
"""
from app.routers import duty_alarm, resource

ROUTERS = [duty_alarm, resource]
