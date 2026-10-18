"""测试套件的共享 fixture 与助手。

测试**离线**运行：不联网、不调 Ollama / DeepSeek，也不写开发者的
`data/library.db` 与 `data/chroma_db`。

下面这段环境隔离必须在任何模块 import `app.config` **之前**完成 ——
`app.config` 在 import 时读一次环境变量，之后设置无效：

1. `REFINE_PROVIDER` 若不覆盖，会沿用 `backend/.env` 里的 `deepseek`，于是「最新消息」
   审核步骤在测试里调用**真实计费**的 API；
2. `DATABASE_URL` / `CHROMA_PERSIST_DIR` 若不重定向，测试会读写生产库与向量库 ——
   重建索引的用例曾往线上集合真实写入向量，两个并发进程还在 SQLite 上死锁；
3. `LATEST_NEWS_SYNC_ENABLED=0` 阻止 lifespan 抓三个官网栏目；没有它套件会挂十几分钟，
   而 CPU 只跑了 9 秒。

图谱与空间类的用例**自带数据**（`graph_corpus` / `space_corpus`）：它们断言的行由
fixture 写进一次性数据库，不能依赖开发者本机的开放数据导入 ——
否则在干净检出上必然失败（这正是这些用例此前长期失败的原因）。
"""

import os
import shutil


_BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# `backend/data/` 已 gitignore、与项目同盘、且确认可写。**不能**用
# `tempfile.mkdtemp()`：本机操作系统临时目录不可用，而 ChromaDB 的 Rust 绑定自己开
# SQLite 句柄、无法告知 `temp_store=MEMORY`（应用自身的引擎可以，这也是 `library.db`
# 不受影响的原因）。临时目录不可用时新建向量库会报
# `InternalError: error returned from database: (code: 14) unable to open database file`。
# 同理重定向 `TEMP` / `TMP`。
_TEST_DATA_DIR = os.path.join(_BACKEND_DIR, "data", ".pytest")

shutil.rmtree(_TEST_DATA_DIR, ignore_errors=True)
os.makedirs(_TEST_DATA_DIR, exist_ok=True)

# 必须在任何地方 import app.config 之前设置，使测试不需要 DeepSeek key 也能 import 应用。
os.environ.setdefault("LLM_PROVIDER", "ollama")
os.environ.setdefault("SEARCH_PROVIDER", "none")
# Fetch 没有 SEARCH_PROVIDER 门控：本机 .env 有 DEEPSEEK_API_KEY 时，
# 若某个用例误调 fetch_web_page 就会真实调用付费 API。测试进程一律关闭。
os.environ.setdefault("DEEPSEEK_FETCH_ENABLED", "0")
os.environ.setdefault("SECRET_KEY", "test-secret-key-not-for-production")
# 文档整理 Provider 默认是 `deepseek`，最新消息的审核路径会用它。
os.environ.setdefault("REFINE_PROVIDER", "ollama")
# 测试进程不发起任何官网抓取。
os.environ.setdefault("LATEST_NEWS_SYNC_ENABLED", "0")

# 隔离的数据库与向量库。用 `setdefault`：外部显式导出的 DATABASE_URL 仍然优先，
# 因此下面的 fixture 只**追加**行，不断言整表行数。
os.environ.setdefault(
    "DATABASE_URL",
    "sqlite+aiosqlite:///" + os.path.join(_TEST_DATA_DIR, "library.db").replace("\\", "/"),
)
os.environ.setdefault("CHROMA_PERSIST_DIR", os.path.join(_TEST_DATA_DIR, "chroma_db"))

# 给 SQLite（以及 ChromaDB）一个真的能建文件的临时目录。见 `_TEST_DATA_DIR` 的说明。
os.environ["TEMP"] = _TEST_DATA_DIR
os.environ["TMP"] = _TEST_DATA_DIR

import asyncio  # noqa: E402
import atexit  # noqa: E402
import inspect  # noqa: E402
import sys  # noqa: E402

import httpx  # noqa: E402
import pytest  # noqa: E402


@atexit.register
def _cleanup_test_data_dir() -> None:
    shutil.rmtree(_TEST_DATA_DIR, ignore_errors=True)


if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)


def _run_async(coro):
    """在独立事件循环里跑一次异步入口（fixture 是同步的）。

    Windows 上默认的 ProactorEventLoop 不能在连续多次 `asyncio.run()` 之间复用，
    与 `seed_data.py` 的入口保持一致改用 SelectorEventLoop。
    连接池是 `NullPool`，因此跨事件循环复用连接不会出问题。
    """
    kwargs = {}
    if sys.platform == "win32":
        kwargs["loop_factory"] = asyncio.SelectorEventLoop
    return asyncio.run(coro, **kwargs)


# ============================================================
# 数据库
# ============================================================


@pytest.fixture(scope="session", autouse=True)
def _seeded_database():
    """一次性播种这个临时数据库。

    没有它套件不是自洽的：fixture 以 `student1` / `123456` 登录，而这个用户只有
    `seed_data.py` 会建。此前「能跑」只是因为开发者的 `data/library.db` 恰好已播种 ——
    这也正是套件在悄悄写生产库的原因。干净检出上这些登录会 `KeyError: 'access_token'`。

    播种在嵌入后端可用时约 13 秒、不可用时约 9 秒（向量化步骤降级为 warning），
    所以按会话做一次而不是每个用例做一次。
    """
    from seed_data import seed

    _run_async(seed())
    yield


#: 图谱语料的条目。两条不同类型，使 `by_type` 与特藏检索都有内容。
GRAPH_ITEMS = (
    {
        "title": "图谱语料：嘉庚沿革",
        "collection_type": "minnan",
        "creator": "测试",
        "era": "近现代",
        "content": "厦门大学嘉庚学院由厦门大学创办，校主为陈嘉庚。\n学院位于漳州。",
        "source_url": "test:graph:jiageng",
    },
    {
        "title": "图谱语料：红树学人",
        "collection_type": "hongshu",
        "creator": "林伯强",
        "content": (
            "林伯强任职于厦门大学。\n"
            "Energy policy in China | Energy Policy | 2011\n"
            "Carbon emission accounting | Applied Energy | 2013"
        ),
        "source_url": "test:graph:scholar",
    },
)

#: `(条目序号, 主语, 谓词, 宾语, 主语类型, 宾语类型)`。
#:
#: 两条不变量都靠这份数据成立：
#:   1. 「厦门大学嘉庚学院」作主语时是 `org`、作宾语时是 `concept` —— 真实数据就是
#:      这个形态，曾经让同一实体裂成两个节点、图谱静默断成两簇；
#:   2. 谓词只有规范化写法（`normalize_predicate` 不动它们），且 `top_subjects`
#:      里唯一的 person 主体是「林伯强」，自我网络的中心因此确定。
GRAPH_TRIPLES = (
    (0, "图书馆", "所属机构为", "厦门大学嘉庚学院", "org", "concept"),
    (0, "厦门大学嘉庚学院", "位于", "漳州", "org", "place"),
    (0, "厦门大学嘉庚学院", "创办", "陈嘉庚", "org", "person"),
    (1, "林伯强", "任职于", "厦门大学", "person", "org"),
    (1, "林伯强", "发表", "Energy policy in China", "person", "work"),
    (1, "林伯强", "刊载于", "Energy Policy", "person", "work"),
    (1, "林伯强", "发表日期", "2011", "person", "time"),
    (1, "Carbon emission accounting", "刊载于", "Applied Energy", "work", "work"),
    (1, "Applied Energy", "收录于", "SCIE 期刊", "work", "concept"),
)

#: 图谱语料的枢纽实体与最热门人物主体。
GRAPH_HUB = "厦门大学嘉庚学院"
GRAPH_TOP_SUBJECT = "林伯强"


def _insert_graph_corpus() -> list[int]:
    from app.database.models import KnowledgeTriple, SpecialCollectionItem
    from app.database.session import async_session

    async def run() -> list[int]:
        async with async_session() as session:
            items = [
                # `is_vectorized=True`：这些条目「已索引」，于是 `POST /reindex`
                # 不会为了它们去真的调用嵌入后端。
                SpecialCollectionItem(is_vectorized=True, **payload)
                for payload in GRAPH_ITEMS
            ]
            session.add_all(items)
            await session.flush()
            item_ids = [item.id for item in items]
            session.add_all(
                KnowledgeTriple(
                    item_id=item_ids[item_index],
                    subject=subject,
                    predicate=predicate,
                    object=object_name,
                    subject_type=subject_type,
                    object_type=object_type,
                    confidence="high",
                    source_span="测试语料",
                )
                for item_index, subject, predicate, object_name, subject_type, object_type in GRAPH_TRIPLES
            )
            await session.commit()
            return item_ids

    return _run_async(run())


@pytest.fixture(scope="session")
def graph_corpus(_seeded_database) -> dict:
    """知识图谱用例的确定性语料。

    图谱的筛选、统计与实体身份此前断言的是**开放数据导入**产生的行，而
    `seed_data.py` 一条三元组都不建 —— 于是这些用例只能在开发者本机通过。
    这个 fixture 把需要的行写进一次性数据库，断言强度不变而不再依赖外部数据。
    """
    item_ids = _insert_graph_corpus()
    return {
        "item_ids": item_ids,
        "items": len(GRAPH_ITEMS),
        "triples": len(GRAPH_TRIPLES),
        "hub": GRAPH_HUB,
        "top_subject": GRAPH_TOP_SUBJECT,
    }


#: 座位预约语料。三个区域、三种状态，使区域分布与超时率都有内容。
SPACE_SEATS = (
    ("S0001", "2", "北", "北25", "07:00-12:00", "签退"),
    ("S0002", "2", "北", "北26", "12:00-18:00", "超时签退"),
    ("S0003", "3", "南", "南11", "12:00-18:00", "签退"),
    ("S0004", "3", "东", "东07", "18:00-23:00", "释放"),
)

#: 研讨室预约语料。
SPACE_ROOMS = (
    ("图书馆307室", "20:00-22:00", "A,B"),
    ("图书馆305室", "14:00-16:00", ""),
)

#: `(读者标识, 刷卡时间, 通道, 院系)`。**院系一律非空** ——
#: 「院系明细之和小于总量」是 `limit` 截断造成的，不是数据缺失。
SPACE_GATE_ACCESSES = (
    ("R0001", (2024, 12, 2, 8, 15), "1号通道", "计算机系"),
    ("R0002", (2024, 12, 2, 8, 40), "1号通道", "计算机系"),
    ("R0003", (2024, 12, 2, 12, 5), "2号通道", "汉语言文学系"),
    ("R0004", (2024, 12, 2, 18, 20), "2号通道", "汉语言文学系"),
    ("R0005", (2024, 12, 3, 18, 55), "3号通道", "英语系"),
    ("R0006", (2024, 12, 3, 22, 10), "4号通道", "会计系"),
)

#: 入馆人次（每人一条累计值）。
SPACE_GATE_VISITS = (
    ("R0001", "计算机系", 120),
    ("R0002", "计算机系", 30),
    ("R0003", "汉语言文学系", 0),
)

#: `(学号, 备考类型, 年级, 预约时间)`。两人登记三条 —— 其中一人重复登记，
#: 「跨学期备考」这条结论依赖这个形态。
SPACE_EXAM_PREP = (
    ("E0001", "考研", "大四", (2011, 9, 1, 9, 0)),
    ("E0001", "考研", "大四", (2024, 3, 1, 9, 0)),
    ("E0002", "考公务员", "大三", (2024, 9, 1, 9, 0)),
)


def _insert_space_corpus() -> None:
    from datetime import date, datetime

    from app.database.models import (
        ExamPrepRegistration,
        GateAccess,
        GateVisitCount,
        SeatReservation,
        StudyRoomReservation,
    )
    from app.database.session import async_session
    from app.services import space_service as svc

    async def run() -> None:
        async with async_session() as session:
            session.add_all(
                SeatReservation(
                    student_id=student_id,
                    floor=floor,
                    area=area,
                    seat_no=seat_no,
                    reserve_date=date(2022, 3, 16),
                    time_slot=slot,
                    status=status,
                )
                for student_id, floor, area, seat_no, slot, status in SPACE_SEATS
            )
            session.add_all(
                StudyRoomReservation(
                    room=room,
                    time_slot=slot,
                    members=members,
                    member_count=svc.parse_member_count(members),
                    reserve_date=date(2018, 1, 7),
                )
                for room, slot, members in SPACE_ROOMS
            )
            session.add_all(
                GateAccess(
                    reader_id=reader_id,
                    accessed_at=datetime(*when),
                    gate=gate,
                    department=department,
                )
                for reader_id, when, gate, department in SPACE_GATE_ACCESSES
            )
            session.add_all(
                GateVisitCount(reader_id=reader_id, department=department, visit_count=count)
                for reader_id, department, count in SPACE_GATE_VISITS
            )
            session.add_all(
                ExamPrepRegistration(
                    student_id=student_id,
                    prep_type=prep_type,
                    grade=grade,
                    registered_at=datetime(*when),
                )
                for student_id, prep_type, grade, when in SPACE_EXAM_PREP
            )
            await session.commit()
            # 洞察列表接口默认读**快照**，不落库的话 `/space/insights` 永远是空的。
            await svc.analyze_space_usage(session, persist=True)

    _run_async(run())


@pytest.fixture(scope="session")
def space_corpus(_seeded_database) -> dict:
    """空间用例的确定性语料。

    五份空间数据集只来自开放数据导入，轻量档一条都没有；此前这些用例断言
    `gate_accesses` 等表非空，于是只能在导入了 41 万行的机器上通过。
    这里写入少量行并落一次洞察快照，断言强度不变而不依赖外部数据。
    """
    _insert_space_corpus()
    return {
        "seats": len(SPACE_SEATS),
        "rooms": len(SPACE_ROOMS),
        "gate_rows": len(SPACE_GATE_ACCESSES),
        "readers": len(SPACE_GATE_VISITS),
        "departments": len({row[3] for row in SPACE_GATE_ACCESSES}),
        "exam_registrations": len(SPACE_EXAM_PREP),
        "exam_students": len({row[0] for row in SPACE_EXAM_PREP}),
    }


# ============================================================
# 出站 HTTP
# ============================================================


@pytest.fixture
def mock_httpx(monkeypatch):
    """安装出站 httpx 的 `MockTransport`。

    搜索 Provider 自己构造 `AsyncClient`，而抓取链路（`scrape_wechat_url`）用的是
    同步 `Client` 并在请求前解析 DNS，所以按**客户端类**参数化：
    `client=httpx.Client` 时一并把 DNS 解析指到公网地址，
    否则第二层 SSRF 校验会先拦掉请求。

    用法：`mock_httpx(handler)` / `mock_httpx(handler, client=httpx.Client, public_dns=True)`。
    """

    def install(handler, *, client=httpx.AsyncClient, public_dns: bool = False):
        real_client = client

        def factory(*args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(handler)
            return real_client(*args, **kwargs)

        monkeypatch.setattr(httpx, client.__name__, factory)
        if public_dns:
            import app.services.document_service as ds

            monkeypatch.setattr(
                ds.socket,
                "getaddrinfo",
                lambda *args, **kwargs: [(None, None, None, None, ("93.184.216.34", 0))],
            )

    return install


# ============================================================
# ChromaDB / 嵌入替身
# ============================================================


class FakeCollection:
    """Chroma 集合的最小替身：只实现检索与索引路径用到的几个方法。"""

    def __init__(self, documents=None, metadatas=None, distances=None):
        self.documents = list(documents or [])
        self.metadatas = list(metadatas or [])
        self.distances = list(distances) if distances is not None else [0.0] * len(self.documents)
        self.added: list[dict] = []
        self.deleted: list[dict] = []

    @classmethod
    def from_distances(cls, distances) -> "FakeCollection":
        """按距离列表造一份结果，供距离→相似度换算的用例使用。"""
        return cls(
            documents=[f"doc {i}" for i in range(len(distances))],
            metadatas=[
                {"entry_id": i, "title": f"t{i}", "category": "hongshu"} for i in range(len(distances))
            ],
            distances=distances,
        )

    def count(self) -> int:
        return len(self.documents)

    def query(self, query_embeddings=None, n_results=None, include=None, **kwargs) -> dict:
        return {
            "documents": [self.documents],
            "metadatas": [self.metadatas],
            "distances": [self.distances],
        }

    def get(self, where=None, include=None, **kwargs) -> dict:
        return {"ids": [f"existing-{i}" for i in range(len(self.documents))]}

    def add(self, **kwargs) -> None:
        self.added.append(kwargs)

    def delete(self, **kwargs) -> None:
        self.deleted.append(kwargs)


class FakeEmbedder:
    """固定维度零向量，避免真实调用 Ollama 嵌入。"""

    def __init__(self, dim: int = 4):
        self.dim = dim

    def embed(self, _text: str) -> list[float]:
        return [0.0] * self.dim

    def embed_batch(self, texts) -> list[list[float]]:
        return [[0.0] * self.dim for _ in texts]


def install_fake_embedder(monkeypatch) -> None:
    """把 `EmbeddingService.get_instance` 换成 `FakeEmbedder` 的构造器。"""
    from app.services.embedding_service import EmbeddingService

    monkeypatch.setattr(EmbeddingService, "get_instance", staticmethod(FakeEmbedder))


@pytest.fixture
def patch_chroma(monkeypatch):
    """特藏语义检索：集合与嵌入都换成替身。"""

    def install(distances) -> FakeCollection:
        fake = FakeCollection.from_distances(distances)
        monkeypatch.setattr("app.database.chroma.get_or_create_collection", lambda name: fake)
        install_fake_embedder(monkeypatch)
        return fake

    return install


@pytest.fixture
def rag_fake_collections(monkeypatch):
    """RAG 多集合检索：`per_collection` 形如 `{"knowledge_entries": (docs, metadatas)}`。

    重排器被替换成保持输入顺序的桩函数，因此断言看到的是**候选如何被拼装**
    （交错、截断），而不是重排结果。
    """

    def install(per_collection: dict, *, rerank: bool = True) -> None:
        from app.database import chroma
        from app.services import rag_service

        def make(name):
            documents, metadatas = per_collection.get(name, ([], []))
            return FakeCollection(documents, metadatas)

        monkeypatch.setattr(chroma, "get_or_create_collection", make)
        monkeypatch.setattr(rag_service, "get_or_create_collection", make)
        install_fake_embedder(monkeypatch)
        monkeypatch.setattr(rag_service, "RAG_RERANK_ENABLED", rerank)
        monkeypatch.setattr(
            rag_service.RerankerService,
            "rerank_with_indices",
            staticmethod(
                lambda query, docs, top_k: [(doc, 1.0 - i * 0.1, i) for i, doc in enumerate(docs)][:top_k]
            ),
        )

    return install


# ============================================================
# 助手
# ============================================================


def login_headers(client, user: str = "admin") -> dict:
    """登录并返回 `Authorization` 头。

    登录协议是 `OAuth2PasswordRequestForm`（multipart），不是 JSON；
    密码取 `seed_data.py` 建库时写死的 `123456`。此前 11 个测试模块各写了一份。
    """
    resp = client.post("/api/v1/auth/login", data={"username": user, "password": "123456"})
    assert resp.status_code == 200, f"{user} 登录失败：{resp.status_code} {resp.text}"
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def source_of(func) -> str:
    """函数源码，剥掉 docstring 与整行注释。

    对源码做子串断言前必须剥掉说明文字，否则断言测的是注释：
    `_review_batch` 的 docstring 里写着「不要写成 X」，子串检查因此永远失败。
    能对**真实载荷**断言的场合优先不用本函数。
    """
    text = inspect.getsource(func)
    docstring = func.__doc__ or ""
    for quote in ('"""', "'''"):
        text = text.replace(f"{quote}{docstring}{quote}", "")
    return "\n".join(line for line in text.splitlines() if not line.strip().startswith("#"))


def code_of_tool(tool) -> str:
    """`@tool` 包装后的函数体源码。

    `@tool` 装饰**异步**函数时函数体在 `.coroutine` 上，同步工具才放 `.func`；
    取错了会得到 `TypeError: ... got NoneType`。
    """
    func = getattr(tool, "func", None) or getattr(tool, "coroutine", None)
    assert func is not None, f"拿不到 {tool!r} 的函数体"
    return source_of(func)


def assert_schema_covers(schema, payload, where: str) -> None:
    """`payload` 的每个键都必须在 Pydantic 模型里声明。

    Pydantic 对未声明的键是**静默丢弃**：端点返回 200、测试全绿，前端却拿不到字段
    （`GraphStatsOut.by_predicate` 就这样丢过一次，筛选下拉框永远是空的）。
    """
    missing = sorted(set(payload) - set(schema.model_fields))
    assert not missing, f"{where} 返回了 {schema.__name__} 未声明的键，会被静默丢弃：{missing}"


def quick_reference_section(prompt: str) -> str:
    """截取 `## [场景 → 工具速查]` 到下一个 `## [` 之间的正文。

    模型按场景选工具时看的就是这一段；工具只出现在正文别处是不够的。
    """
    marker = "## [场景 → 工具速查]"
    start = prompt.index(marker) + len(marker)
    end = prompt.find("\n## [", start)
    return prompt[start:] if end == -1 else prompt[start:end]


@pytest.fixture(name="login_headers")
def _login_headers_fixture():
    """把 `login_headers` 暴露为 fixture，测试里免去 import conftest。"""
    return login_headers


@pytest.fixture(name="source_of")
def _source_of_fixture():
    """把 `source_of` 暴露为 fixture。"""
    return source_of


@pytest.fixture(name="code_of_tool")
def _code_of_tool_fixture():
    """把 `code_of_tool` 暴露为 fixture。"""
    return code_of_tool


@pytest.fixture(name="assert_schema_covers")
def _assert_schema_covers_fixture():
    """把 `assert_schema_covers` 暴露为 fixture。"""
    return assert_schema_covers


@pytest.fixture(name="quick_reference_section")
def _quick_reference_section_fixture():
    """把 `quick_reference_section` 暴露为 fixture。"""
    return quick_reference_section


@pytest.fixture(name="fake_collection")
def _fake_collection_fixture():
    """把 `FakeCollection` 暴露为 fixture。"""
    return FakeCollection


@pytest.fixture
def admin(client) -> dict:
    """管理员登录头。"""
    return login_headers(client, "admin")


@pytest.fixture
def student(client) -> dict:
    """学生登录头。"""
    return login_headers(client, "student1")


@pytest.fixture
def make_activity(client, admin):
    """新建活动，并在用例结束后删除。

    登记发生在断言**之前**：`POST` 已经建出行的场合（哪怕断言随后失败）都会被清掉。
    此前清理列表在断言之后才 append，用例早退就静默漏删，残留让下一次运行继续失败。
    """

    created_ids: list[int] = []

    def make(**payload) -> dict:
        body = {"title": "测试活动", "kind": "其他", "status": "published"}
        body.update(payload)
        resp = client.post("/api/v1/activities", json=body, headers=admin)
        created = resp.json() if resp.status_code == 201 else {}
        if "id" in created:
            created_ids.append(created["id"])
        assert resp.status_code == 201, resp.text
        return created

    yield make
    for activity_id in created_ids:
        client.delete(f"/api/v1/activities/{activity_id}", headers=admin)


@pytest.fixture
def make_book(client, admin):
    """通过管理端新建图书，并在用例结束后删除。同样先登记再断言。"""

    created_ids: list[int] = []

    def make(**payload) -> dict:
        body = {"title": "测试书", "status": "available"}
        body.update(payload)
        resp = client.post("/api/v1/admin/books", json=body, headers=admin)
        created = resp.json() if resp.status_code == 201 else {}
        if "id" in created:
            created_ids.append(created["id"])
        assert resp.status_code == 201, resp.text
        return created

    yield make
    for book_id in created_ids:
        client.delete(f"/api/v1/admin/books/{book_id}", headers=admin)


@pytest.fixture
def client(monkeypatch):
    """跑真实 lifespan 的 `TestClient`（会初始化 SQLite 与 ChromaDB）。

    重排模型的预热被打桩，测试因此不会触发几 GB 的 HuggingFace 下载。
    数据库与向量库是 import 时配置的一次性副本，不是开发者的 `data/`。
    """
    from app.services.reranker_service import RerankerService

    monkeypatch.setattr(RerankerService, "warm_up_async", classmethod(lambda cls: None))

    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as test_client:
        yield test_client
