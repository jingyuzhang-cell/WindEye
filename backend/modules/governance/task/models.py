"""监管任务数据模型（统一由 db.models 定义，这里 re-export）。"""

from db.models import SupervisionResult, SupervisionTask

__all__ = ["SupervisionTask", "SupervisionResult"]
