# mes-agent · 工厂 MES / 工艺知识 Agent

面向制造业工艺文件与 MES 数据的检索问答系统。回答必须能溯源到具体文档的具体页码，或追溯到具体 SQL；资料不足时明确拒答，而不是让模型猜。

全本地推理，不依赖任何外部 API：`bge-m3` 混合检索 + `bge-reranker-base` 交叉编码重排 + `Qwen3-14B-AWQ`（vLLM）生成。

## 为什么不用纯向量 RAG

工艺文件的问答有三个普通 RAG 处理不好的特征，这个项目的设计基本都由它们决定：

| 问题 | 现象 | 本项目做法 |
|---|---|---|
| 同一文档多版本共存 | 作废版参数与现行版并存，取错版本就是安全事故 | 按 `effective_to` 过滤，问题含「上一版/作废」时才放开 |
| 表格承担主要信息 | 参数表被按页切碎后丢列名，检索到也无法解读 | 按 `<!-- page:N -->` 切页、按标题切块，**表格整块保留** |
| 型号只差一个字符 | A100 与 A100S 的扭矩、螺钉数、转速全都不同 | 实体识别 + 双路检索 + 型号一致性校验 |

## 链路

```
问题
 ├─ 实体识别：型号 / 中文品名 / 工位 / 文档类型
 ├─ 双路检索
 │    ├─ 窄路：带 doc_types 偏好（问「变更」偏 ECN，问「报警」偏 MANUAL）
 │    └─ 宽路：无约束，保证召回兜底
 ├─ RRF 融合（k=60）→ bge-reranker 交叉编码重排 → 取 TOPK_FINAL=6
 ├─ 统计类问题（doc_db）：生成只读 SQL → 结果作为 [Q1] 证据并入
 ├─ 生成：只依据证据作答，强制内联引用
 ├─ 数值校验：答案中的数字须在引用原文出现，否则记 unsupported_numbers
 └─ 引用挑选：必须含答案数值、同文档只取一次、须带来新覆盖
```

## 快速开始

### 1. 准备环境

单卡 22 G 显存可跑（14B-AWQ 约占 15.7 G，检索与重排模型约 3.6 G）。显存更小可换 `Qwen2.5-7B-AWQ`。

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
# PostgreSQL 需装 pgvector 扩展
```

### 2. 准备模型

模型不打进仓库，放到 `models/` 下：

```bash
pip install modelscope
modelscope download --model Qwen/Qwen3-14B-AWQ        --local_dir models/qwen3-14b-awq
modelscope download --model BAAI/bge-m3               --local_dir models/bge-m3
modelscope download --model BAAI/bge-reranker-base    --local_dir models/bge-reranker-base
```

国内网络可用 `export HF_ENDPOINT=https://hf-mirror.com` 走镜像。模型仓库名如与实际不符，按 `app/config.py` 里的路径改。

### 3. 建库与入库

```bash
python -m app.db        # 建表 + 灌入 12 张 MES 表
python -m app.ingest    # 文档切块 + 向量化
```

### 4. 启动

```bash
bash bin/start_all.sh   # PG + vLLM + API，最后自动体检
bash bin/doctor.sh      # 只体检：GPU / 库 / 模型 / 服务 / 向量库
bash bin/stop_all.sh    # 全部停止
```

- 前端：<http://127.0.0.1:6006/>
- API 文档：<http://127.0.0.1:6006/docs>

> 鉴权密钥从 `AUTH_SECRET` 环境变量读取。未设置时进程内随机生成，重启后 token 失效；多副本部署必须显式设置：`export AUTH_SECRET=$(openssl rand -hex 32)`。

## 数据

`data/pack/` 是**合成数据包**，不含任何真实企业信息：

- `01_docs/`：39 份文档（SOP / 检验标准 / 设备手册 / 8D 报告 / ECN / 图纸），含 1 组多版本对照
- `02_mes/`：12 张 MES 表，300 工单 / 3000 条报工 / 1500 条不良 / 1200 条检验记录，另附 `_dirty_rows.csv` 脏数据样本
- `03_eval/`：评测集与术语表（见下节）

重新生成数据不必要——包内数据即最终版本。

## 评测

评测集分四类，判分标准写在 `app/eval.py` 里：

- **direct**：单文档单参数，考参数表命中
- **cross_doc**：跨文档拼合，考版本追溯 / 型号消歧 / 8D↔SOP 闭环
- **doc_db**：统计类，考 NL2SQL 与聚合正确性
- **reject**：文档未覆盖 / 文档不存在 / 数据越界，考拒答而不编造

`eval.py` 的判定不看语义相似度，只看三件事：期望数值是否被覆盖（区间与等价写法算命中）、期望页码是否落在检索证据 top-k 内、引用是否命中期望页。

### 历史结果（60 题，2026-11-27）

| 指标 | 值 |
|---|---|
| 总正确率 | **0.917**（55/60） |
| 分类正确率 direct / cross_doc / doc_db / reject | 0.944 / 0.778 / 1.000 / 1.000 |
| Recall@8 | 0.972 |
| 引用精确率 | 0.296 |
| 未溯源数值率 | 0.000 |
| 拒答精确率 | 1.000 |
| 延迟 P50 | 约 5.5 s（其中生成 4.9 s） |

口径说明：该结果基于 `data/pack/03_eval/eval_questions_60.csv`，单卡 22 G，配置与本仓库 `app/config.py` 一致（`TOPK_FINAL=6`、`CITATION_LIMIT=2`、`MIN_SCORE=0.20`）。**主评测集现已扩至 200 题并被 `eval.py` 默认读取，覆盖 39/39 文档，但尚未在该规模上重跑**，因此不引用其分数。

复现历史结果：

```bash
cp data/pack/03_eval/eval_questions.csv data/pack/03_eval/eval_questions.200.csv
cp data/pack/03_eval/eval_questions_60.csv data/pack/03_eval/eval_questions.csv
RERANK_DEVICE=cpu python -m app.eval        # 与 vLLM 同卡时强制重排走 CPU，避免争显存
```

评测会自动写 `reports/eval_<时间戳>.md` 与 `.json`，含失败样本的期望值、实际值、引用与证据页码。

### 引用精确率为什么只有 0.296

不是 bug，是取舍。引用挑选有三条硬约束：必须含答案中的数值、同一文档只取一次、必须带来新的信息覆盖。多数问题的正确答案只需 1 条引用即可完整溯源，系统就不再多引。分母小、分子更小，指标自然低。也曾把上限从 2 放宽到 3 实测，只在极少数题上多出引用，且均不命中期望源，因此回滚到 2。

## API

```bash
curl -s http://127.0.0.1:6006/chat \
  -H 'Content-Type: application/json' \
  -d '{"question":"A型壳体 OP20 精铣工序的主轴转速是多少","user_id":"demo","role":"process"}'
```

返回：`answer / refused / citations[] / evidence[] / sql / unsupported_numbers / latency_ms`

鉴权走 `POST /auth/login` 换取 Bearer token，角色（operator / process / quality / manager）决定可见文档类型与工位。演示账号见 `app/auth.py`，生产环境应替换为企业 SSO。

> 演示账号的口令是明文写在 `app/auth.py` 里的（为了让人 clone 后能直接登录看效果）。**若把服务映射到公网，请先改掉这组口令并设置 `AUTH_SECRET`**，否则任何人都能以 `manager` 身份登录。

## 目录

```
├─ app/
│  ├─ config.py    检索参数、型号映射、路径（默认取仓库根，可用 MES_ROOT 覆盖）
│  ├─ db.py        建表 + MES CSV 灌库
│  ├─ ingest.py    文档按页/按标题切块 → bge-m3 → pgvector
│  ├─ retrieve.py  BM25(jieba) + 向量 + RRF + 版本/元数据过滤
│  ├─ rerank.py    bge-reranker 重排，GPU 不足时自动降级 CPU
│  ├─ mes_sql.py   参数化查询模板（确定性路径）
│  ├─ tools.py     search_docs / query_mes / incident_history / draft_ticket
│  ├─ agent.py     实体识别 → 检索 → 排重 → 重排 → 生成 → 数值校验
│  ├─ eval.py      评测：召回 / 数值命中 / 引用 / 拒答 / 延迟
│  ├─ api.py       FastAPI + 审计落库 + 启动预热
│  ├─ auth.py      HMAC token + 角色过滤
│  ├─ trace.py     链路追踪
│  └─ index.html   单页前端
├─ data/pack/      合成数据包（文档 + MES + 评测集）
├─ bin/            启停与体检脚本
├─ scripts/        演示、压测、评测集构建
└─ tests/          脚本式断言（python tests/xxx.py 直接跑）
```

## 已知限制

- **cross_doc 是短板（0.778）**：需要跨两份文档拼合时，模型常只答一半。已用「证据覆盖检查」缓解，未根治。
- **doc_db 依赖 LLM 写 SQL**：复杂聚合仍会写错，`mes_sql.py` 的参数化模板只覆盖高频问法。
- **引用精确率低是有意为之**，理由见上。
- **2070/2080Ti 等 Turing 卡无 FlashAttention2**，vLLM 走 Triton attention，吞吐低于 Ampere。
- **vLLM 0.31 有上游 warmup bug**，`bin/patch_vllm.py` 打的补丁在重装 vllm 后会被覆盖，`start_llm.sh` 会自动重打。

## License

MIT
