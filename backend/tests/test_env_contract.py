"""环境变量契约：config 读取项、私有 env 与示例文件一致且示例不藏密钥"""

from __future__ import annotations

import re
from pathlib import Path


BACKEND = Path(__file__).resolve().parents[1]
CONFIG = BACKEND / "app" / "config.py"
PRIVATE_ENV = BACKEND / ".env"
EXAMPLE_ENV = BACKEND / ".env.example"
SECRET_NAMES = {
    "SECRET_KEY",
    "DEEPSEEK_API_KEY",
    "BOCHA_API_KEY",
    "BAIDU_API_KEY",
    "WECHAT_APP_ID",
    "WECHAT_APP_SECRET",
}


def _read_keys(path: Path) -> tuple[list[str], list[str]]:
    """读取 env 文件的活动键与注释行"""
    active: list[str] = []
    comments: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("#"):
            comments.append(line)
            continue
        if "=" not in line:
            continue
        key = line.split("=", 1)[0].strip()
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            active.append(key)
    return active, comments


def _example_optional_keys() -> set[str]:
    """提取示例文件中注释掉的可选键"""
    keys = set()
    for line in EXAMPLE_ENV.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^#\s*([A-Za-z_][A-Za-z0-9_]*)=", line)
        if match:
            keys.add(match.group(1))
    return keys


def _config_keys() -> set[str]:
    """提取 config.py 读取的环境变量名"""
    source = CONFIG.read_text(encoding="utf-8")
    return set(
        re.findall(
            r'(?:os\.getenv|_env_num|_env_str|_env_bool)\(\s*["\']([A-Za-z_][A-Za-z0-9_]*)["\']',
            source,
        )
    )


def _values(path: Path) -> dict[str, str]:
    """读取 env 文件的键值"""
    values = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip()
    return values


class TestEnvContract:
    """私有 env 与示例文件的一致性"""

    def test_private_and_example_have_same_keys_and_comments(self):
        """两份 env 文件的键与注释一致且键不重复"""
        private_keys, private_comments = _read_keys(PRIVATE_ENV)
        example_keys, example_comments = _read_keys(EXAMPLE_ENV)
        assert private_keys == example_keys
        assert private_comments == example_comments
        assert len(private_keys) == len(set(private_keys)), "活动键不能重复"

    def test_every_config_read_is_documented(self):
        """config 读取的每个变量都在示例文件中声明"""
        documented = set(_read_keys(EXAMPLE_ENV)[0]) | _example_optional_keys()
        assert _config_keys() <= documented
        # HF_TOKEN 由 huggingface_hub 自己读取，不是 config.py 的配置项
        assert _example_optional_keys() - _config_keys() == {"HF_TOKEN"}

    def test_example_secrets_are_empty(self):
        """示例文件的密钥项为空"""
        example = _values(EXAMPLE_ENV)
        assert all(example.get(key, "") == "" for key in SECRET_NAMES)
        assert "changeme" not in EXAMPLE_ENV.read_text(encoding="utf-8").lower()


def test_test_process_writes_to_isolated_directories():
    """pytest 只能使用 `data/.pytest/p<pid>/`，不能碰生产 checkpoint 与 uploads"""
    from app import config

    assert ".pytest" in Path(config.CHECKPOINT_DB_PATH).parts
    assert ".pytest" in Path(config.UPLOAD_DIR).parts
    assert Path(config.CHECKPOINT_DB_PATH).name == "checkpoints.db"
