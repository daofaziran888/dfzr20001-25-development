"""业务路由汇总：专用业务路由先注册，通用资源路由兜底。"""
from __future__ import annotations

from app.routers import resource, pipeline_routes, leaf_handover_routes

# leaf_handover_routes 必须在 resource 之前：其前缀 /api/leaf-handover 下的
# 固定路径（如 /deliveries）不能被通用资源路由 /api/{module}/{entry_id} 抢先匹配。
ROUTERS = [leaf_handover_routes, pipeline_routes, resource]
