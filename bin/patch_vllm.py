#!/usr/bin/env python3
"""vLLM 0.31 warmup 补丁（幂等）。重装 vllm 后跑一次即可恢复。

问题：kernel_warmup() 无条件 import MiniMax-M3 模块，其 Triton kernel 在
triton 3.7 下 JIT 解析失败（re.search(...).start() 对 None 取值），任何模型都会崩。

用法：
    python patch_vllm.py --check   # 只检查，0=已打补丁，1=未打
    python patch_vllm.py --apply   # 打补丁（可重复执行）
"""
import pathlib
import py_compile
import sys
import sysconfig

# 从当前解释器定位 site-packages，避免绑定某个固定的 venv 路径
TARGET = pathlib.Path(sysconfig.get_paths()["purelib"]) / (
    "vllm/model_executor/warmup/kernel_warmup.py"
)

OLD = """    from vllm.model_executor.warmup.minimax_m3_msa_warmup import (
        minimax_m3_msa_warmup,
    )
"""

NEW = """    try:
        from vllm.model_executor.warmup.minimax_m3_msa_warmup import (
            minimax_m3_msa_warmup,
        )
    except Exception:  # Triton 3.7 无法为 MiniMax-M3 的 kernel 建 JITFunction；
        # 该 warmup 只对 MiniMax-M3 有意义，其他模型是空操作
        def minimax_m3_msa_warmup(worker):
            return None
"""


def is_patched(src: str) -> bool:
    return "def minimax_m3_msa_warmup(worker):" in src


def main() -> int:
    if not TARGET.exists():
        print(f"[skip] 目标不存在（vllm 未安装？）: {TARGET}")
        return 0
    src = TARGET.read_text(encoding="utf-8")
    if is_patched(src):
        print("[ok] 补丁已在位")
        return 0
    if "--check" in sys.argv:
        print("[miss] 未打补丁")
        return 1
    if OLD not in src:
        print("[warn] 未找到待替换片段，vllm 版本可能已变化，需人工确认")
        return 2
    TARGET.write_text(src.replace(OLD, NEW, 1), encoding="utf-8")
    py_compile.compile(str(TARGET), doraise=True)
    print("[applied] 补丁已应用并通过语法检查")
    return 0


if __name__ == "__main__":
    sys.exit(main())
