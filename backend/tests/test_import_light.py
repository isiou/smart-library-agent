"""冷导入守卫：app.main 不应在模块导入阶段加载 chromadb 或 langchain_ollama"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def test_app_import_keeps_heavy_modules_lazy():
    """测试app导入保持heavymoduleslazy信息"""
    backend = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    env.update(
        {
            "ONLINE_DATA_MODE": "off",
            "LLM_PROVIDER": "ollama",
            "SECRET_KEY": "test-secret-key-not-for-production",
            "ENABLE_API_DOCS": "false",
            "EMBEDDING_MODEL": "bge-m3",
        }
    )
    code = (
        "import sys; import app.main; "
        "assert 'chromadb' not in sys.modules, 'chromadb imported eagerly'; "
        "assert 'langchain_ollama' not in sys.modules, 'langchain_ollama imported eagerly'; "
        "assert 'langchain_deepseek' not in sys.modules, 'langchain_deepseek imported eagerly'"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=backend,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr[-2000:]
