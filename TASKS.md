# TASKS.md

本文件是仓库任务状态、依赖和验证依据的唯一事实来源。

## 已完成

- [x] 按 `Format.md` 全量审查并格式化 `backend/` 代码。验证依据：294 个 Python 文件的去 docstring AST 指纹与基线一致，统一执行 pytest 后 1515 passed、3 skipped、0 failed。
- [x] 按同等规则全量审查并格式化 `frontend/` 的 JavaScript 与 Vue 代码。验证依据：177 个文件的去注释 AST 与索引版本一致，`npm run format:code:check` 通过，15 个 verify 脚本中 14 个通过，唯一失败项由沙箱 safe-delete 守卫阻断而非代码问题。

- [x] 规范化全仓 Markdown 文档，并按专业严谨风格审查注释、文档与语法表达。验证依据：37 个第一方 Markdown 通过 `npm run format:md:check`；`check_comments.py` 通过；`check_docs.py` 通过；`npm run format:check` 通过；293 个未改代码的 backend 文件去 docstring AST 指纹与基线一致，`start.py` 去 docstring AST 与索引版本一致；提示词正文与 `@tool` docstring 未改写语义；既有 staged 修改与 staged 删除均保留。
- [x] 修正 `check_comments.py` 英文 docstring 误报：英文判定改用剥离行内代码后的文本，避免缩进后的 `Args:` / `Returns:` 被当作英文正文。该修正是有意的唯一 backend 代码语义变更。
- [x] 按仓库 ruff 配置格式化 94 个 backend 文件，消除生成器留下的单行 docstring 折行，并同步明确 `Format.md`：单行文档字符串可写在同一行，多行文档字符串的结束三引号单独成行。
- [x] 规范全部 5 个 env 文件注释，移除中文句号并按语义改用分号，键名、顺序与配置值保持不变；`backend/.env` 与 `backend/.env.example` 注释一致，`tests/test_env_contract.py` 4/4 通过。
- [x] 将 `start.py`、`init.py`、`seed_demo.py`、`migrate_lib_data_layout.py` 的长篇叙事模块 docstring 收为一句职责说明，详细用法迁移到独立 `CLI_EPILOG` 常量；四个脚本的 `--help` 开关集合保持不变，说明文本改为结构化表达。另将 `check_comments.py` 与 `test_deepseek_api_alignment.py` 的长模块 docstring 收为单句。验证依据：全仓无超过 300 字符的模块 docstring；ruff check/format 通过，`check_comments.py`、`check_docs.py` 通过，`test_init_scripts.py`、`test_env_contract.py`、`test_deepseek_api_alignment.py` 共 52 passed。

## 说明

- 本文件于 2026-12-05 补建，用于补齐 `AGENTS.md` §2 要求的仓库级任务事实来源。
- `python start.py --check` 的 ruff check 与 ruff format 均通过；pytest 阶段因沙箱 safe-delete 守卫锁定临时目录而退出码 1，测试条目本身未出现失败断言，需在有沙箱外权限的环境复跑完整总检查。
- 自定义风格扫描剩余 4 项命中均为明确例外：2 项为测试中允许的历史绊线注释，2 项为术语规范中列举废弃写法的规则正文。
