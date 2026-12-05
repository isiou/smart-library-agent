"""测试套件共用的 fixture、替身与离线环境隔离"""

# 环境隔离必须先于任何 `app.config` 导入完成

import os
import shutil


_BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 测试目录放 backend/data/ 下并按 PID 唯一化；系统临时目录在本机不可用
# 内部结构与生产 data/ 对齐：db / checkpoints / runtime 各自独立
_TEST_DATA_DIR = os.path.join(_BACKEND_DIR, "data", ".pytest", f"p{os.getpid()}")
_TEST_DB_DIR = os.path.join(_TEST_DATA_DIR, "db")
_TEST_CHECKPOINT_DIR = os.path.join(_TEST_DATA_DIR, "checkpoints")
_TEST_RUNTIME_DIR = os.path.join(_TEST_DATA_DIR, "runtime")

shutil.rmtree(_TEST_DATA_DIR, ignore_errors=True)
for _directory in (
    _TEST_DATA_DIR,
    _TEST_DB_DIR,
    _TEST_CHECKPOINT_DIR,
    _TEST_RUNTIME_DIR,
):
    os.makedirs(_directory, exist_ok=True)

# 必须在任何地方 import app.config 之前设置，使测试不需要 DeepSeek key 也能 import 应用
os.environ["ONLINE_DATA_MODE"] = "off"
os.environ.setdefault("LLM_PROVIDER", "ollama")
os.environ.setdefault("SEARCH_PROVIDER", "none")
# Fetch 没有 `SEARCH_PROVIDER` 门控，测试进程一律关闭
os.environ.setdefault("DEEPSEEK_FETCH_ENABLED", "0")
os.environ.setdefault("SECRET_KEY", "test-secret-key-not-for-production")
# 生产默认关闭 API 文档；测试仍需要 /openapi.json 校验响应模型
os.environ.setdefault("ENABLE_API_DOCS", "true")
# 文档整理 Provider 默认是 `deepseek`，最新消息的审核路径会用它
os.environ.setdefault("REFINE_PROVIDER", "ollama")
# 测试进程不发起任何官网抓取
os.environ.setdefault("LATEST_NEWS_SYNC_ENABLED", "0")
os.environ["CATALOG_HIGHLIGHTS_SYNC_ENABLED"] = "0"
os.environ["OFFICIAL_CONTENT_SYNC_ENABLED"] = "0"
# 强制本地库，在线分支由用例显式 monkeypatch
os.environ["BOOK_DATA_SOURCE"] = "db"

# 隔离的数据库与向量库一律强制覆盖，不给外部环境变量留余地
os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///" + os.path.join(_TEST_DB_DIR, "library.db").replace(
    "\\", "/"
)
os.environ["CHROMA_PERSIST_DIR"] = os.path.join(_TEST_DATA_DIR, "chroma_db")
# checkpoint 与上传目录必须同样隔离：否则测试清理会话状态、保存 PDF 时会写生产目录
os.environ["CHECKPOINT_DB_PATH"] = os.path.join(_TEST_CHECKPOINT_DIR, "checkpoints.db")
# 任务快照独立于主库，避免并行 worker 共用同一文件
os.environ["TASK_SNAPSHOT_PATH"] = os.path.join(_TEST_RUNTIME_DIR, "background_tasks.json")
os.environ["UPLOAD_DIR"] = os.path.join(_TEST_DATA_DIR, "uploads")
os.makedirs(os.environ["UPLOAD_DIR"], exist_ok=True)
# 对话附件原件同样必须隔离；默认值会写进 backend/data/attachments，测试因此污染开发目录
os.environ["ATTACHMENT_STORAGE_DIR"] = os.path.join(_TEST_DATA_DIR, "attachments")
os.makedirs(os.environ["ATTACHMENT_STORAGE_DIR"], exist_ok=True)

# 给 SQLite（以及 ChromaDB）一个真的能建文件的临时目录。见 `_TEST_DATA_DIR` 的说明
os.environ["TEMP"] = _TEST_DATA_DIR
os.environ["TMP"] = _TEST_DATA_DIR

import asyncio  # noqa: E402
import atexit  # noqa: E402
import sys  # noqa: E402

import httpx  # noqa: E402
import pytest  # noqa: E402


@atexit.register
def _cleanup_test_data_dir() -> None:
    """cleanup测试数据dir信息"""
    shutil.rmtree(_TEST_DATA_DIR, ignore_errors=True)


if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)


def _run_async(coro):
    """在独立事件循环里执行一次异步入口，Windows 上用 SelectorEventLoop"""
    kwargs = {}
    if sys.platform == "win32":
        kwargs["loop_factory"] = asyncio.SelectorEventLoop
    return asyncio.run(coro, **kwargs)


# 数据库


@pytest.fixture(scope="session", autouse=True)
def _seeded_database():
    """按会话播种一次性测试库，套件依赖 `student1` 账号登录"""
    # 测试库必须显式播种，不依赖开发者本地库的状态
    from seed_data import seed

    _run_async(seed())
    yield


# 图谱语料的条目。两条不同类型，使 `by_type` 与特藏检索都有内容
GRAPH_ITEMS = (
    {
        "title": "图谱语料：嘉庚沿革",
        "collection_type": "minnan",
        "creator": "测试",
        "era": "近现代",
        "content": "厦门大学嘉庚学院由厦门大学创办，校主为陈嘉庚。\n学院位于漳州。",
        "keywords": ["陈嘉庚", "嘉庚", "闽南", "厦门大学嘉庚学院"],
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
        "keywords": ["红树", "能源"],
        "source_url": "libdata:scholar:林伯强",
    },
)

# `(条目序号, 主语, 谓词, 宾语, 主语类型, 宾语类型)`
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

# 图谱语料的枢纽实体与最热门人物主体
GRAPH_HUB = "厦门大学嘉庚学院"
GRAPH_TOP_SUBJECT = "林伯强"


def _insert_graph_corpus() -> list[int]:
    """插入图谱corpus信息

    Returns:
        处理结果
    """
    from app.database.models import KnowledgeTriple, SpecialCollectionItem
    from app.database.session import async_session

    async def run() -> list[int]:
        """运行信息

        Returns:
            处理结果
        """
        async with async_session() as session:
            items = [
                # `is_vectorized=True`：这些条目已索引，于是 `POST /reindex` 不会为了它们去真的调用嵌入后端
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


@pytest.fixture(autouse=True)
def _reset_rate_limiter():
    """限流是进程内状态；隔离每个用例，避免登录/检索次数跨用例串扰"""
    from app.utils import rate_limit

    rate_limit.reset()
    yield
    rate_limit.reset()


@pytest.fixture(autouse=True)
def _reset_interest_graph_cache():
    """兴趣快照是进程级缓存；测试之间必须清掉，否则会读到上一个用例的数据"""
    from app.services import interest_graph_service as igs

    igs.reset_cache()
    yield
    igs.reset_cache()


@pytest.fixture(scope="session")
def graph_corpus(_seeded_database) -> dict:
    """知识图谱用例的确定性语料"""
    # 回归绊线：断言不得依赖开放数据导入，否则这些用例只能在导入过 `LibData` 的机器上通过
    item_ids = _insert_graph_corpus()
    return {
        "item_ids": item_ids,
        "items": len(GRAPH_ITEMS),
        "triples": len(GRAPH_TRIPLES),
        "hub": GRAPH_HUB,
        "top_subject": GRAPH_TOP_SUBJECT,
    }


# 座位预约语料。三个区域、三种状态，使区域分布与超时率都有内容
SPACE_SEATS = (
    ("S0001", "2", "北", "北25", "07:00-12:00", "签退"),
    ("S0002", "2", "北", "北26", "12:00-18:00", "超时签退"),
    ("S0003", "3", "南", "南11", "12:00-18:00", "签退"),
    ("S0004", "3", "东", "东07", "18:00-23:00", "释放"),
)

# 研讨室预约语料
SPACE_ROOMS = (
    ("图书馆307室", "20:00-22:00", "A,B"),
    ("图书馆305室", "14:00-16:00", ""),
)

# `(读者标识, 刷卡时间, 通道, 院系)`，院系一律非空
SPACE_GATE_ACCESSES = (
    ("R0001", (2024, 12, 2, 8, 15), "1号通道", "计算机系"),
    ("R0002", (2024, 12, 2, 8, 40), "1号通道", "计算机系"),
    ("R0003", (2024, 12, 2, 12, 5), "2号通道", "汉语言文学系"),
    ("R0004", (2024, 12, 2, 18, 20), "2号通道", "汉语言文学系"),
    ("R0005", (2024, 12, 3, 18, 55), "3号通道", "英语系"),
    ("R0006", (2024, 12, 3, 22, 10), "4号通道", "会计系"),
)

# 入馆人次（每人一条累计值）
SPACE_GATE_VISITS = (
    ("R0001", "计算机系", 120),
    ("R0002", "计算机系", 30),
    ("R0003", "汉语言文学系", 0),
)

# `(学号, 备考类型, 年级, 预约时间)`，两人登记三条，其中一人重复登记，“跨学期备考”这条结论依赖这个形态
SPACE_EXAM_PREP = (
    ("E0001", "考研", "大四", (2011, 9, 1, 9, 0)),
    ("E0001", "考研", "大四", (2024, 3, 1, 9, 0)),
    ("E0002", "考公务员", "大三", (2024, 9, 1, 9, 0)),
)


def _insert_space_corpus() -> None:
    """插入空间corpus信息"""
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
        """运行信息"""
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
            # 洞察列表端点默认读快照，不落库的话 `/space/insights` 永远是空的
            await svc.analyze_space_usage(session, persist=True)

    _run_async(run())


@pytest.fixture(scope="session")
def space_corpus(_seeded_database) -> dict:
    """空间用例的确定性语料，写入少量行并落一次洞察快照"""
    # 回归绊线：五份空间数据集只来自开放数据导入，轻量档一条都没有，断言相关表非空只能在导入 41 万行的机器上通过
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


# 出站 HTTP


@pytest.fixture
def mock_httpx(monkeypatch):
    """安装出站 httpx 的 `MockTransport`，可按客户端类把 DNS 指到公网地址"""

    def install(handler, *, client=httpx.AsyncClient, public_dns: bool = False):
        """install信息

        Args:
            handler: 处理器参数
            client: 客户端参数
            public_dns: 布尔结果

        Returns:
            处理结果
        """
        real_client = client

        def factory(*args, **kwargs):
            """factory信息"""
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


# ChromaDB / 嵌入替身


class FakeCollection:
    """Chroma 集合的最小替身：只实现检索与索引路径用到的几个方法"""

    def __init__(self, documents=None, metadatas=None, distances=None):
        """初始化信息"""
        self.documents = list(documents or [])
        self.metadatas = list(metadatas or [])
        self.distances = list(distances) if distances is not None else [0.0] * len(self.documents)
        self.added: list[dict] = []
        self.deleted: list[dict] = []

    @classmethod
    def from_distances(cls, distances) -> "FakeCollection":
        """按距离列表造一份结果，供距离→相似度换算的用例使用"""
        return cls(
            documents=[f"doc {i}" for i in range(len(distances))],
            metadatas=[
                {"entry_id": i, "title": f"t{i}", "category": "hongshu"} for i in range(len(distances))
            ],
            distances=distances,
        )

    def count(self) -> int:
        """统计信息"""
        return len(self.documents)

    def query(self, query_embeddings=None, n_results=None, include=None, **kwargs) -> dict:
        # 尊重 n_results：忽略它会让 top_k 被截断的用例在替身上永远成立
        """查询信息"""
        limit = len(self.documents) if n_results is None else max(0, int(n_results))
        return {
            "documents": [self.documents[:limit]],
            "metadatas": [self.metadatas[:limit]],
            "distances": [self.distances[:limit]],
        }

    def get(self, where=None, include=None, **kwargs) -> dict:
        """获取信息"""
        return {"ids": [f"existing-{i}" for i in range(len(self.documents))]}

    def add(self, **kwargs) -> None:
        """add信息"""
        self.added.append(kwargs)

    def delete(self, **kwargs) -> None:
        """删除信息"""
        self.deleted.append(kwargs)


class FakeEmbedder:
    """固定维度零向量，避免真实调用 Ollama 嵌入"""

    def __init__(self, dim: int = 4):
        """初始化信息"""
        self.dim = dim

    def embed(self, _text: str) -> list[float]:
        """embed信息"""
        return [0.0] * self.dim

    def embed_batch(self, texts) -> list[list[float]]:
        """embedbatch信息"""
        return [[0.0] * self.dim for _ in texts]


def install_fake_embedder(monkeypatch) -> None:
    """把 `EmbeddingService.get_instance` 换成 `FakeEmbedder` 的构造器"""
    from app.services.embedding_service import EmbeddingService

    monkeypatch.setattr(EmbeddingService, "get_instance", staticmethod(FakeEmbedder))


@pytest.fixture
def patch_chroma(monkeypatch):
    """把特藏语义检索的集合与嵌入换成替身，需同时替换 `rag_service` 的模块级绑定"""

    def install(distances) -> FakeCollection:
        """install信息"""
        from app.services import rag_service

        fake = FakeCollection.from_distances(distances)
        monkeypatch.setattr("app.database.chroma.get_or_create_collection", lambda name: fake)
        monkeypatch.setattr(rag_service, "get_or_create_collection", lambda name: fake)
        install_fake_embedder(monkeypatch)
        return fake

    return install


@pytest.fixture
def rag_fake_collections(monkeypatch):
    """RAG 多集合检索的替身，`per_collection` 形如 `{"knowledge_entries": (docs, metadatas)}`，重排器保持输入顺序"""

    def install(per_collection: dict, *, rerank: bool = True) -> None:
        """install信息

        Args:
            per_collection: 字典结果
            rerank: 布尔结果

        Returns:
            无返回结果
        """
        from app.database import chroma
        from app.services import rag_service

        def make(name):
            """构造信息"""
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


# 助手


def login_headers(client, user: str = "admin") -> dict:
    """用 `seed_data.py` 的 `123456` 账号登录并返回 `Authorization` 头，协议是 multipart 的 `OAuth2PasswordRequestForm`"""
    resp = client.post("/api/v1/auth/login", data={"username": user, "password": "123456"})
    assert resp.status_code == 200, f"{user} 登录失败：{resp.status_code} {resp.text}"
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def wait_for_task(client, headers: dict, task_id: str, *, timeout: float = 60.0) -> dict:
    """轮询 202 回执里的 `task_id` 直到终态并返回任务状态"""
    import time

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        resp = client.get(f"/api/v1/admin/tasks/{task_id}", headers=headers)
        assert resp.status_code == 200, resp.text
        body = resp.json()
        if body["status"] in {"done", "failed", "interrupted"}:
            return body
        time.sleep(0.02)
    raise AssertionError(f"任务 {task_id} 在 {timeout} 秒内没有结束")


def assert_schema_covers(schema, payload, where: str) -> None:
    """断言 `payload` 的每个键都在 Pydantic 模型里声明"""
    # 回归绊线：Pydantic 对未声明的键静默丢弃，`GraphStatsOut.by_predicate` 曾因此丢失，前端筛选下拉框永远是空的
    missing = sorted(set(payload) - set(schema.model_fields))
    assert not missing, f"{where} 返回了 {schema.__name__} 未声明的键，会被静默丢弃：{missing}"


def quick_reference_section(prompt: str) -> str:
    """截取 `## [场景 → 工具速查]` 到下一个 `## [` 之间的正文"""
    marker = "## [场景 → 工具速查]"
    start = prompt.index(marker) + len(marker)
    end = prompt.find("\n## [", start)
    return prompt[start:] if end == -1 else prompt[start:end]


@pytest.fixture(name="login_headers")
def _login_headers_fixture():
    """把 `login_headers` 暴露为 fixture，测试里免去 import conftest"""
    return login_headers


@pytest.fixture(name="wait_for_task")
def _wait_for_task_fixture():
    """把 `wait_for_task` 暴露为 fixture"""
    return wait_for_task


@pytest.fixture(name="assert_schema_covers")
def _assert_schema_covers_fixture():
    """把 `assert_schema_covers` 暴露为 fixture"""
    return assert_schema_covers


@pytest.fixture(name="quick_reference_section")
def _quick_reference_section_fixture():
    """把 `quick_reference_section` 暴露为 fixture"""
    return quick_reference_section


@pytest.fixture(name="fake_collection")
def _fake_collection_fixture():
    """把 `FakeCollection` 暴露为 fixture"""
    return FakeCollection


@pytest.fixture
def admin(client) -> dict:
    """管理员登录头"""
    return login_headers(client, "admin")


@pytest.fixture
def student(client) -> dict:
    """学生登录头"""
    return login_headers(client, "student1")


@pytest.fixture
def make_activity(client, admin):
    """新建活动并在用例结束后删除"""
    # 回归绊线：清理登记必须发生在断言之前，否则用例早退会静默漏删，残留让下一次运行继续失败

    created_ids: list[int] = []

    def make(**payload) -> dict:
        """构造信息"""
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
    """通过管理端新建图书并在用例结束后删除，登记同样先于断言"""

    created_ids: list[int] = []

    def make(**payload) -> dict:
        """构造信息"""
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
    """跑真实 lifespan 的 `TestClient`，会初始化 SQLite 与 ChromaDB"""
    from app.services.reranker_service import RerankerService

    monkeypatch.setattr(RerankerService, "warm_up_async", classmethod(lambda cls: None))

    # 启动预热会真的加载 Ollama 嵌入并编译对话图；测试用桩模型，不需要这些副作用
    import app.main as main_module

    async def _no_warm() -> None:
        """warm信息"""
        return None

    monkeypatch.setattr(main_module, "_warm_runtime", _no_warm)

    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as test_client:
        yield test_client


def migration_columns() -> dict[str, set[str]]:
    """从 session.py 的 ensure_columns 调用中提取"表 -> 列名集合"。"""
    import ast
    from pathlib import Path

    from app.database import session as session_module

    tree = ast.parse(Path(session_module.__file__).read_text(encoding="utf-8"))
    result: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        if (
            not isinstance(node, ast.Call)
            or not isinstance(node.func, ast.Name)
            or node.func.id != "ensure_columns"
            or len(node.args) < 2
            or not isinstance(node.args[0], ast.Constant)
        ):
            continue
        table = node.args[0].value
        columns: set[str] = set()
        if isinstance(node.args[1], (ast.Tuple, ast.List)):
            for element in node.args[1].elts:
                if (
                    isinstance(element, ast.Tuple)
                    and element.elts
                    and isinstance(element.elts[0], ast.Constant)
                ):
                    columns.add(element.elts[0].value)
        result.setdefault(table, set()).update(columns)
    return result
