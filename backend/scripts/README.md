# 后端脚本

所有脚本都用 `backend/.venv/Scripts/python.exe` 运行，共用 `app/cli/support.py` 的输出、子进程、路径与 SQLite 连接；不要在脚本里另写一份。

## 守卫

| 脚本                | 用途                                              |
| ------------------- | ------------------------------------------------- |
| `check_docs.py`     | 文档计数一致性；`--fix` 直接改写数字              |
| `check_comments.py` | 注释 / docstring 规范；`--fingerprint-*` 比对 AST |

## 初始化

| 脚本                    | 用途                                             |
| ----------------------- | ------------------------------------------------ |
| `init.py`               | 初始化总入口：轻量 / 完整档、逐项自检            |
| `seed_demo.py`          | 填充演示数据；`--reset` 只删演示数据             |
| `fetch_demo_sources.py` | 从 Wikidata 抓取可再生的演示语料（需联网）       |
| `generate_demo_data.py` | 虚拟读者生成函数，被 `seed_demo.py` 调用，非 CLI |
| `verify_demo_seed.py`   | 填充 / 幂等 / 重置的完整循环验证                 |

## 数据导入与迁移

| 脚本                                    | 用途                                                              |
| --------------------------------------- | ----------------------------------------------------------------- |
| `import_lib_data.py`                    | 图书馆开放数据导入（scholars / books / borrowings / space / all） |
| `migrations/normalize_data_dir.py`      | 把 `backend/data/` 迁到分层布局；默认试运行                       |
| `migrations/migrate_lib_data_layout.py` | 把 `LibData/` 迁到 ASCII 布局；默认试运行                         |

## 运维

| 脚本                       | 用途                                                   |
| -------------------------- | ------------------------------------------------------ |
| `clean_scholar_archive.py` | 按规则裁剪学人论文、归档无关学人；默认 dry-run，可回滚 |
| `sync_official_content.py` | 手动同步官网服务指南 / 规章 / 阅读活动；需 online 模式 |

## 约定

- 会改数据的脚本默认 dry-run，显式 `--apply` / `--yes` 才落盘。
- 路径常量从 `app/lib_data.py` 或 `app/config.py` 取，不在脚本里拼。
- 新脚本先判断是否属于 `app/cli/support.py` 已有的能力，避免复制子进程与编码处理。
