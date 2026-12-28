import os

_PKG_DIR = os.path.dirname(os.path.abspath(__file__))
_ROOT_DIR = os.path.dirname(_PKG_DIR)

# 本地 embedding 模型目录（text_drift 用）。模型在 src/ 的上一级（eval_data/embedding）
EMBEDDING_DIR = os.environ.get(
    "EVAL_EMBEDDING_DIR",
    os.path.join(_ROOT_DIR, "embedding"),
)

from .data_loader import CSVDataLoader
from .eval_tasks import DIM_ALIASES, DIM_HANDLERS, EVAL_SCHEMAS, run_task