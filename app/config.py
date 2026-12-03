import os
from pathlib import Path

# 仓库根目录：默认取本文件所在 app/ 的父目录，clone 后无需任何改动即可运行。
# 部署时可用 MES_ROOT 覆盖（例如把数据盘挂在别处）。
ROOT = Path(os.environ.get("MES_ROOT") or Path(__file__).resolve().parent.parent)
DATA = Path(os.environ.get("MES_DATA", str(ROOT / "data" / "pack")))
MODELS = ROOT / "models"
LOGS = ROOT / "logs"

DSN = os.environ.get("PGDSN", "host=127.0.0.1 port=5432 dbname=mesagent user=postgres password=mesagent")
EMBED_MODEL = str(MODELS / "bge-m3")

LLM_BASE = os.environ.get("LLM_BASE", "http://127.0.0.1:8000/v1")
LLM_MODEL = os.environ.get("LLM_MODEL", "qwen3-14b")
LLM_TIMEOUT = 120

TOPK_RECALL = 40
TOPK_FINAL = 6
RRF_K = 60

# 型号 / 中文品名 -> 产品号
MODEL_TO_PRODUCT = {
    "A100S": "P-A100S", "A100": "P-A100", "B100": "P-B100", "B200": "P-B200",
    "C300": "P-C300", "C310": "P-C310", "D400": "P-D400", "E500": "P-E500",
}
NAME_TO_PRODUCT = {
    "A型壳体": "P-A100", "B型支架": "P-B100", "C型端盖": "P-C300",
    "D型法兰": "P-D400", "E型连接套": "P-E500",
}
WORKCENTER_HINTS = {
    "WC-CUT": ["下料"], "WC-CNC": ["机加", "铣", "镗", "车削"],
    "WC-WASH": ["清洗"], "WC-ASM": ["装配", "拧紧"],
    "WC-QC": ["检验", "三坐标"],
}
DOC_TYPE_HINTS = {
    "8D": ["8d"], "ECN": ["ecn", "变更"], "DRAWING": ["图纸", "图号"],
    "INSPECTION": ["检验标准", "验收标准"], "MANUAL": ["手册", "报警"],
    "SOP": ["sop", "作业指导书", "工艺文件"],
}

# 对比题拆解开关（评测显示关闭时更稳）
ENABLE_COMPARISON = False
# 跨文档两段式（先抽事实再合成）
ENABLE_SYNTHESIS = True
# 先规划子问题再作答（复杂/跨文件题）
PLAN_MODE = False
# Qwen3 等混合推理模型：关闭思考模式，否则答案里会带推理过程
DISABLE_THINKING = True
# 交叉编码重排（bge-reranker-base）
USE_RERANK = True
# 每条答案最多引用几条（2 条比 3 条更可信）
CITATION_LIMIT = 2
# 低相关度闸门（阈值用 eval 校准后写入 MIN_SCORE）
ENABLE_SCORE_GATE = True
MIN_SCORE = 0.20  # 由 app/calibrate.py 在 60 题上扫出：拒答召回 1.0 / 误拒 0.026
RERANK_MODEL = str(MODELS / "bge-reranker-base")
