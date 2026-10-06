import asyncio
import os
import sys


sys.path.insert(0, os.path.dirname(__file__))

from datetime import date, datetime

from sqlalchemy import func, select

from app.config import ensure_directories
from app.database.models import (
    Book,
    BorrowingRecord,
    KnowledgeEntry,
    Location,
    RecommendationRecord,
    Regulation,
    User,
    UserPreferenceTag,
)
from app.database.session import async_session, close_database, init_database
from app.services.document_service import DocumentService
from app.services.rag_service import RAGService
from app.utils.auth import get_password_hash


# 种子书的中图法类号。
#
# 种子书原本没有编号，演示时全部显示 `N/A`，于是「按索书号查书」这条链路在
# **示例数据**上走不通 —— 只有导入的 45 万册才有编号。
#
# 为什么不按 `category` 派生：种子书的分类是英文 demo 标签（`fiction` / `science`），
# 粒度远粗于中图法。一对多映射会产出**看似合理但错误**的号 —— 红楼梦被归到 I267
# （散文）而不是 I242.4（章回小说），懂图书馆的人一眼能看出。所以逐本精确指定。
CLCN_BY_TITLE = {
    "三体": "I247.55",
    "三体II：黑暗森林": "I247.55",
    "三体III：死神永生": "I247.55",
    "百年孤独": "I775.45",
    "红楼梦": "I242.4",
    "高等数学（第七版）": "O13",
    "普林斯顿微积分读本": "O172",
    "费恩曼物理学讲义": "O4",
    "算法导论（第三版）": "TP301.6",
    "深度学习": "TP181",
    "Python编程：从入门到实践": "TP311.561",
    "史记": "K204.2",
    "万历十五年": "K248.09",
    "人类简史": "K02",
    "论语译注": "B222.22",
    "道德经": "B223.12",
    "苏菲的世界": "B1",
    "艺术的故事": "J110.9",
    "美的历程": "B83-092",
    "时间简史": "P159",
    "设计模式：可复用面向对象软件的基础": "TP311.5",
    "我与地坛": "I267",
}


def assign_book_identifiers(books) -> None:
    """Give each seed book a call number and a bibliographic record number.

    ``marc_no`` must be unique (the column carries a unique index), so the record
    number is derived from the position in ``books`` rather than the class — two
    novels would otherwise collide on the same generated number.
    """
    for index, book in enumerate(books, start=1):
        base = CLCN_BY_TITLE.get(book.title or "", "Z429")
        book.call_no = f"{base}/{index}"
        book.marc_no = f"SEED{index:04d}"


async def seed():
    ensure_directories()
    await init_database()

    async with async_session() as session:
        # Check users
        user_count = (await session.execute(select(func.count(User.id)))).scalar()
        if not user_count or user_count == 0:
            print("Seeding test users...")
            users = [
                User(
                    username="admin",
                    password_hash=get_password_hash("123456"),
                    full_name="系统管理员",
                    role="admin",
                    department="IT",
                    major="信息管理",
                    grade="管理员",
                    preferences={"reading_level": "expert"},
                ),
                User(
                    username="student1",
                    password_hash=get_password_hash("123456"),
                    full_name="张三",
                    role="student",
                    department="计算机系",
                    major="软件工程",
                    grade="大三",
                    preferences={
                        "interests": ["科幻", "编程", "算法", "人工智能"],
                        "tone": "friendly",
                    },
                ),
                User(
                    username="student2",
                    password_hash=get_password_hash("123456"),
                    full_name="小孙",
                    role="student",
                    department="汉语言文学系",
                    major="中国古代文学",
                    grade="研一",
                    preferences={
                        "interests": ["小说", "历史", "诗歌", "古典文学"],
                        "tone": "formal",
                    },
                ),
            ]
            session.add_all(users)
            await session.flush()

        # Check if already seeded
        count = (await session.execute(select(func.count(Book.id)))).scalar()
        if count and count > 0:
            # Commit the users first: this early return used to exit before any
            # commit, silently rolling back the freshly flushed test accounts.
            await session.commit()
            print(f"Database already has {count} books, skipping seed.")
            return

        # --- Locations ---
        locations = [
            Location(floor=1, section="A", shelf="A-01", description="文学小说类"),
            Location(floor=1, section="A", shelf="A-02", description="文学散文类"),
            Location(floor=2, section="B", shelf="B-01", description="自然科学-数学"),
            Location(floor=2, section="B", shelf="B-02", description="自然科学-物理"),
            Location(floor=2, section="C", shelf="C-01", description="计算机科学"),
            Location(floor=3, section="D", shelf="D-01", description="历史类"),
            Location(floor=3, section="D", shelf="D-02", description="哲学类"),
            Location(floor=3, section="E", shelf="E-01", description="艺术类"),
        ]
        session.add_all(locations)
        await session.flush()

        # --- Books ---
        books = [
            Book(
                title="三体",
                author="刘慈欣",
                isbn="9787536692930",
                publisher="重庆出版社",
                category="fiction",
                description="文化大革命如火如荼进行的同时，军方探寻外星文明的绝秘计划取得了突破性进展。",
                location_id=locations[0].id,
                status="available",
            ),
            Book(
                title="三体II：黑暗森林",
                author="刘慈欣",
                isbn="9787536693968",
                publisher="重庆出版社",
                category="fiction",
                description="三体人在利用魔法般的科技锁死了地球人的科学之后，庞大的宇宙舰队开始向地球进发。",
                location_id=locations[0].id,
                status="borrowed",
            ),
            Book(
                title="三体III：死神永生",
                author="刘慈欣",
                isbn="9787536693999",
                publisher="重庆出版社",
                category="fiction",
                description="与三体文明的战争使人类第一次看到了宇宙黑暗的真相。",
                location_id=locations[0].id,
                status="available",
            ),
            Book(
                title="百年孤独",
                author="加西亚·马尔克斯",
                isbn="9787544253994",
                publisher="南海出版公司",
                category="fiction",
                description="魔幻现实主义文学的代表作，描写了布恩迪亚家族七代人的传奇故事。",
                location_id=locations[0].id,
                status="available",
            ),
            Book(
                title="红楼梦",
                author="曹雪芹",
                isbn="9787020002207",
                publisher="人民文学出版社",
                category="literature",
                description="中国古典四大名著之一，以贾宝玉、林黛玉爱情悲剧为主线。",
                location_id=locations[1].id,
                status="available",
            ),
            Book(
                title="高等数学（第七版）",
                author="同济大学数学系",
                isbn="9787040396638",
                publisher="高等教育出版社",
                category="science",
                description="高等学校理工科各专业的重要基础课教材。",
                location_id=locations[2].id,
                status="available",
            ),
            Book(
                title="普林斯顿微积分读本",
                author="Adrian Banner",
                isbn="9787115317333",
                publisher="人民邮电出版社",
                category="science",
                description="一本将微积分概念和应用巧妙结合的优秀入门读物。",
                location_id=locations[2].id,
                status="reserved",
            ),
            Book(
                title="费恩曼物理学讲义",
                author="理查德·费曼",
                isbn="9787547808559",
                publisher="上海科学技术出版社",
                category="science",
                description="诺贝尔物理学奖得主费曼的经典物理学教材。",
                location_id=locations[3].id,
                status="available",
            ),
            Book(
                title="算法导论（第三版）",
                author="Thomas H. Cormen",
                isbn="9787111407010",
                publisher="机械工业出版社",
                category="technology",
                description="计算机科学领域最权威、最经典的算法参考书。",
                location_id=locations[4].id,
                status="available",
            ),
            Book(
                title="深度学习",
                author="Ian Goodfellow",
                isbn="9787115471222",
                publisher="人民邮电出版社",
                category="technology",
                description="深度学习领域奠基性经典教材，由三位深度学习创始人合著。",
                location_id=locations[4].id,
                status="available",
            ),
            Book(
                title="Python编程：从入门到实践",
                author="Eric Matthes",
                isbn="9787115546081",
                publisher="人民邮电出版社",
                category="technology",
                description="零基础学Python的入门佳作，理论与实践并重。",
                location_id=locations[4].id,
                status="borrowed",
            ),
            Book(
                title="史记",
                author="司马迁",
                isbn="9787101003048",
                publisher="中华书局",
                category="history",
                description="中国第一部纪传体通史，记载了上古至汉武帝时期的历史。",
                location_id=locations[5].id,
                status="available",
            ),
            Book(
                title="万历十五年",
                author="黄仁宇",
                isbn="9787108009821",
                publisher="生活·读书·新知三联书店",
                category="history",
                description="以万历十五年为切入点，展现了大明帝国衰落的历史逻辑。",
                location_id=locations[5].id,
                status="available",
            ),
            Book(
                title="人类简史",
                author="尤瓦尔·赫拉利",
                isbn="9787508647357",
                publisher="中信出版社",
                category="history",
                description="从十万年前有生命迹象开始，到21世纪资本、科技交织的人类发展史。",
                location_id=locations[5].id,
                status="available",
            ),
            Book(
                title="论语译注",
                author="杨伯峻",
                isbn="9787101050240",
                publisher="中华书局",
                category="philosophy",
                description="儒家经典著作《论语》的权威译注版本。",
                location_id=locations[6].id,
                status="available",
            ),
            Book(
                title="道德经",
                author="老子",
                isbn="9787101029178",
                publisher="中华书局",
                category="philosophy",
                description="道家学派的经典著作，阐述'道'与'德'的哲学思想。",
                location_id=locations[6].id,
                status="available",
            ),
            Book(
                title="苏菲的世界",
                author="乔斯坦·贾德",
                isbn="9787506341275",
                publisher="作家出版社",
                category="philosophy",
                description="以小说的形式，通过哲学导师向少女苏菲传授哲学知识。",
                location_id=locations[6].id,
                status="available",
            ),
            Book(
                title="艺术的故事",
                author="E.H.贡布里希",
                isbn="9787549585872",
                publisher="广西美术出版社",
                category="art",
                description="全球最受欢迎的艺术史通识读本，从原始洞穴画到当今实验艺术。",
                location_id=locations[7].id,
                status="available",
            ),
            Book(
                title="美的历程",
                author="李泽厚",
                isbn="9787108040534",
                publisher="生活·读书·新知三联书店",
                category="art",
                description="从龙飞凤舞的远古图腾到明清工艺，宏观描述中华民族审美意识的变化。",
                location_id=locations[7].id,
                status="available",
            ),
            Book(
                title="时间简史",
                author="斯蒂芬·霍金",
                isbn="9787535715754",
                publisher="湖南科学技术出版社",
                category="science",
                description="讲述探索时间和空间核心秘密的故事。",
                location_id=locations[3].id,
                status="available",
            ),
            Book(
                title="设计模式：可复用面向对象软件的基础",
                author="GoF",
                isbn="9787111618331",
                publisher="机械工业出版社",
                category="technology",
                description="面向对象设计的经典著作，定义了23种设计模式。",
                location_id=locations[4].id,
                status="reserved",
            ),
            Book(
                title="我与地坛",
                author="史铁生",
                isbn="9787020097182",
                publisher="人民文学出版社",
                category="literature",
                description="史铁生经典散文集，以北京地坛公园为背景，思考生命与死亡。",
                location_id=locations[1].id,
                status="available",
            ),
        ]
        session.add_all(books)

        # --- 索书号 / 书目记录号 ---
        assign_book_identifiers(books)

        # --- Regulations ---
        regulations = [
            Regulation(
                title="图书馆借阅规则",
                content=(
                    "借书总量（册）：\n"
                    "· 嘉庚教工、厦大教工：200册\n"
                    "· 嘉庚本科、厦大双创学院本科、厦大国际学院预科、联培硕士生：200册\n"
                    "· 附属单位（校外集体办证）：10册 / 5册\n\n"
                    "允许预约数（册）：\n"
                    "· 嘉庚教工、厦大教工：10册\n"
                    "· 嘉庚本科等：10册\n"
                    "· 附属单位（校外集体办证）：10册 / 5册\n\n"
                    "允许委托数（册）：\n"
                    "· 嘉庚教工、厦大教工：10册\n"
                    "· 嘉庚本科等：10册\n"
                    "· 附属单位（校外集体办证）：10册 / 5册\n\n"
                    "欠款停借（元）：所有读者类型均为10元\n\n"
                    "普通类型图书：\n"
                    "· 借期（天）：嘉庚教工 180（嘉庚系统）/ 60（厦大系统）；厦大教工 60；嘉庚本科等 60；附属单位 60\n"
                    "· 续借：所有读者类型最多3次，每次30天\n\n"
                    "其他文献类型：\n"
                    "· 过刊：规则同普通类型图书一致\n"
                    "· 现刊：最多3册，借期最长5天，仅限教工借阅，学生暂未开通权限\n"
                    "· 中日交流中心日文文献：可借1册（教研周和实践周期可借4册），借期30天，到期前10天可续借1次15天\n"
                    "· 二级书库：在馆阅览\n"
                    "· 特藏：仅限相关读者在馆阅览\n"
                    "· 工具书、报纸：在馆阅览\n\n"
                    "说明：\n"
                    "1. 普通类型图书：指收藏于嘉庚中文书库、嘉庚外文书库、部分密集书库的图书。\n"
                    "2. 厦大借阅系统预约催还规则：\n"
                    "   - 图书无人预约时，执行正常外借规则。\n"
                    "   - 有人预约时，启动催还规则：①若借出未满15天，须在借出之日起22天内归还；"
                    "②若借出已超15天，须在接到通知后7天内归还；③逾期未还：违约并冻结借阅权限，还书后需交纳超期滞还金。\n"
                    "3. 委托和预约服务：仅限厦大借阅系统使用，嘉庚系统暂未开放。\n"
                    "4. 附属单位：仅支持嘉庚系统借阅。"
                ),
                category="borrowing",
            ),
            Regulation(
                title="开馆时间",
                content=(
                    "1. 平日开放时间：07:00-23:00\n"
                    "\n"
                    "阅览区：周一至周日 07:00-23:00\n"
                    "图书借还：周一至周日 08:00-22:30\n"
                    "※ 备注：周三 12:00-17:00 暂停借还及人工服务\n"
                    "\n"
                    "前台其他业务（如密码修改、证明盖章等）：\n"
                    "周一至周五 08:00-12:00，13:00-17:00\n"
                    "\n"
                    "2. 短时开放时间：08:00-17:00\n"
                    "（寒暑假及国家法定节假日短时开放，具体以图书馆公告为准）"
                ),
                category="hours",
            ),
            Regulation(
                title="图书馆文明守则",
                content=(
                    "一、进入图书馆请保持安静，手机调至静音或振动模式。\n"
                    "二、请勿在馆内吸烟、饮食（饮水除外）。\n"
                    "三、爱护图书和公共设施，不得在书刊上涂画、撕页。\n"
                    "四、阅览完毕后请将图书放回原位或指定还书车。\n"
                    "五、请勿用物品占座，离座超过30分钟将视为放弃座位。\n"
                    "六、请妥善保管个人物品，贵重物品请随身携带。\n"
                    "七、如有任何问题，请咨询各楼层服务台工作人员。"
                ),
                category="conduct",
            ),
            Regulation(
                title="电子资源使用规定",
                content=(
                    "一、图书馆电子资源仅限校内读者使用。\n"
                    "二、严禁批量下载或使用自动下载工具，每个IP每日下载上限为200篇。\n"
                    "三、不得将电子资源用于商业用途或转发给非授权用户。\n"
                    "四、使用Wi-Fi网络请遵守国家网络安全法规。\n"
                    "五、发现违规使用将暂停该读者的网络和借阅权限。"
                ),
                category="borrowing",
            ),
            Regulation(
                title="图书捐赠管理办法",
                content=(
                    "厦门大学嘉庚学院图书馆诚挚征求本校师生、校友、社会团体及各界人士捐赠图书、手稿等其它类型的文献资料。对于受赠品，图书馆将秉承“物尽其用”的原则，依据入藏标准确定是否收藏。被收藏的捐赠品将归厦门大学嘉庚学院所有，图书馆根据捐赠品的实际状况决定收藏、保管和加工处理的方式并入编图书馆读者查询目录。对不符合收藏标准的捐赠品，图书馆将以合适的方式进行处置。\n\n"
                    "一、捐赠图书入藏标准\n\n"
                    "1．内容健康，适合大学水平以上的读者阅读；\n\n"
                    "2．本馆尚未收藏，或虽有收藏但复本不足（一般不超过5本）；\n\n"
                    "3．文献状况基本完好。\n\n"
                    "二、联系方式\n\n"
                    "凡有意提供捐赠的人士或团体请与我们联系。\n\n"
                    "联系人：林老师\n\n"
                    "联系电话：0596-6288455\n\n"
                    "E-mail : linyaly@xujc.com\n\n"
                    "通信地址：福建省招商局漳州开发区厦门大学漳州校区\n\n"
                    "邮政编码：363105"
                ),
                category="conduct",
            ),
            Regulation(
                title="座位预约规则（一）",
                content=(
                    "为提高图书馆阅览室座位的使用效率，保护读者公平利用图书馆的权益，在指定区域利用座位管理系统，现制定如下规则：\n\n"
                    "一、读者选座方式：\n\n"
                    "1、在座位管理系统内选号，并于图书馆内签到刷卡，对号入座；\n\n"
                    "2、预约座位：读者登录“PC端网页版座位管理系统”或“微信端座位系统”即可预约座位，请在预约使用座位起始时间点的前后30分钟内（其中7:00-12:00时段在8:00前）至选座终端刷卡签到并对号入座。如临时选择的座位，则需在选座后30分钟内签到。\n\n"
                    "使用“即时随机”预约座位的，在当前选座时段结束前30分钟内预约的，只能使用下一时段座位。\n\n"
                    "3、选座时间：7:00-12:00，12:00—18:00,18:00—23:00\n\n"
                    "4、读者一天内可选座10次。如连续选择多个时段，在首个时段规定时间签到，最后时段结束前签退即可。签退一次即默认后面所有已预约时间签退放出，包含完整时段。\n\n"
                    "5、成功签退后，如还需使用座位，可继续进行选座。\n\n"
                    "二、读者拥有所选座位优先使用权。若遇纠纷或使用问题，可寻求工作人员帮助。\n\n"
                    "三、读者离开座位时，请务必在读卡器上刷卡签退后离开：\n\n"
                    "1、如暂时离开阅览室，须在座位管理系统页面操作选择“暂时离开”状态，座位将予以临时保留30分钟。目前同一时段内暂离3次（如连续选座两个时段，则午餐时段11:00-12:30，可保留90分钟；晚餐时段17:00-18:30可保留90分钟）。返回时必须在读卡器处刷卡确认回座，以免暂离超时被记录违规；\n\n"
                    "2、如长时间离开阅览室请选择“本次离开”，释放座位供他人使用。\n\n"
                ),
                category="conduct",
            ),
            Regulation(
                title="座位预约规则（二）",
                content=(
                    "四、读者有以下情形之一，记一次违规：\n\n"
                    "1、使用他人校园卡或账号选座；\n\n"
                    "2、预约座位后未在规定时间内到读卡器处刷卡确认；\n\n"
                    "3、离开座位时未在终端机上刷卡设置离开状态，形成事实占位；\n\n"
                    "4、设置“暂时离开”状态且未在规定时间内返回重新刷卡确认就坐。\n\n"
                    "5、其它违反馆内相关规定的。\n\n"
                    "五、违规累计达2次，则该读者即进入黑名单，4天无法选座。\n\n"
                    "六、读者须维护室内秩序，请勿随意存放物品。对于违规占座的物品，读者可寻求督导台工作人员帮助。\n\n"
                    "七、复习备考期间，座位管理系统规则将进行调整，读者若违规一次即直接进入黑名单，并停止选座权限4天。\n\n"
                    "八、为规范座位系统管理，只有在图书馆读者数据库中有效状态的读者才可选座。\n\n"
                    "九、本规则从2020年9月9日起暂定试运行，2021年10月26日修订。"
                ),
                category="conduct",
            ),
            Regulation(
                title="书籍委托",
                content=(
                    "通过书籍检索系统查找图书，当所需图书为非本馆馆藏书籍时，可选择“书籍委托”服务。\n\n"
                    "办理流程：\n\n"
                    "1、登录“我的图书馆”→检索你要的书→查看该书馆藏地是否为非嘉庚馆藏→点击委托→取书地选择“漳州分馆”。\n\n"
                    "2、 当委托书发往取书地所在的分馆时，图书馆将向您的电子邮箱发出取书通知，请尚未登记E-mail地址的读者尽快在“我的图书馆”中登记（原系统中已注册的读者无须重新登记）。\n\n"
                    "3、 如属跨校区委托图书（校本部－漳州校区）或该书为异地还书（如总馆藏书还在漳州馆），“委托通知”栏显示”委托途中“，请在收到Email通知后1至2个工作日后再到馆取书。"
                ),
                category="borrowing",
            ),
        ]
        session.add_all(regulations)

        # --- Knowledge Entries ---
        knowledge_entries = [
            KnowledgeEntry(
                title="关于流通日常业务（一）",
                content=(
                    "1.身份关闭但有超期欠款，无法用卡缴费怎么办？\n"
                    "在周一至周五8:00-17:00到一楼总服务台找值班老师处理。\n\n"
                    "3.已还未刷书怎么处理？\n"
                    "在周一至周五8:00-17:00到一楼总服务台找值班老师处理。\n\n"
                    "4.预约书找不到怎么办？\n"
                    "首先查看该预约书是否运送中，接着查看取书地是否为漳州分馆一，排除后预约书架上仍未找到，找前台值班老师处理。\n\n"
                    "5.委托书找不到怎么办？\n"
                    "首先查看该委托书是否运送中，接着查看取书地是否是漳州分馆一，排除后委托书架上仍未找到，找前台值班老师处理。\n\n"
                    "8.书已经借了，但在借阅记录里查不到？\n"
                    "图书馆有两个借书系统，请读者分别登录厦大馆藏和嘉庚馆藏“我的图书馆”查询。\n\n"
                    "9.为什么我的书籍超期了，没有收到邮件？\n"
                    "请读者登录“我的图书馆”里进行邮箱认证。\n\n"
                    "10.一本书可以续借多久，续几次？一共可以借多少册？\n"
                    "1）普通外借：最多可借400册（厦大系统和嘉庚系统各200册），借期60天。可办理续借3次，每次续借30天。\n"
                    "2）教师资料库：最多可借40册，借期500天。图书到期前30天可续借3次，每次续借365天。\n"
                    "3）中日交流中心：可借1册（教研周和实践周可借4册），借期30天。到期前10天可续借1次15天。\n"
                    "4）现刊借阅：教师凭本人图书证借阅期刊，学生暂未开通权限。借阅册数最多为3册，期刊的副刊、赠刊、随刊资料等视为1册，借期最长为5天。借阅时需填写《现刊借阅登记表》，归还时需在表格上登记归还时间。\n"
                    "5）报纸、工具书仅限在馆阅览。\n\n"
                ),
                category="faq",
                source="manual",
            ),
            KnowledgeEntry(
                title="关于流通日常业务（二）",
                content=(
                    "11.为什么显示在馆的书籍，我找不到？\n"
                    "请读者来前台咨询。\n\n"
                    "12.我密码忘了怎么办？\n"
                    "厦大馆藏需读者登录“我的图书馆”自行修改；嘉庚馆藏请读者自行修改或周一至周五8:00-17:00到一楼总服务台找值班老师修改密码。\n\n"
                    "13.我的卡为什么被注销了？\n"
                    "读者在校期间存在学籍异动，如有异议请来前台咨询处理。\n\n"
                    "14.我的卡是停借状态？\n"
                    "读者可能在图书馆存在违规行为，如有异议请来前台咨询处理。\n\n"
                    "15.我查不到某本书？\n"
                    "您要搜索的书籍馆藏没有或者您的搜索方式不准确。\n\n"
                    "16.我登入不了嘉庚系统的我的图书馆？\n"
                    "读者可能长期没有登录或者邮箱没有验证，需要读者来前台处理。\n\n"
                    "17.请问想借的书要到那儿找？\n"
                    "请读者登录图书馆检索系统查询图书的具体位置。\n\n"
                    "18.声明丢失书籍要怎么办？\n"
                    "在周一至周五8:00-17:00到一楼总服务台找值班老师处理。\n\n"
                    "20.嘉庚系统借阅的时候提示“本馆藏地不可外借”要怎么解决？\n"
                    "嘉庚系统中馆藏地为“教师资料库”的图书，普通读者不可借阅，需要送编目部修改馆藏地后方可借出。\n\n"
                    "21.图书馆的期刊是否可以外借？\n"
                    "现刊：仅限教师，可以在总服务台填写《现刊借阅登记表》借阅，每人最多借阅3册，借期5天。\n"
                    "过刊合订本：所有读者均可借阅，使用厦大汇文系统按图书借阅借期30天。\n\n"
                    "22.某本期刊图书馆有无订购？\n"
                    "在厦门大学书目检索系统中检索期刊名称，在检索结果页面右侧“文献类型”中选择“中文期刊”在详细页面的馆藏信息中如有“嘉庚学院期刊”的为已订阅期刊，按“排架号”信息可以至五楼查找。"
                ),
                category="faq",
                source="manual",
            ),
            KnowledgeEntry(
                title="关于赔书",
                content=(
                    "1.我书丢了怎么办？\n"
                    "先请读者登录“我的图书馆”查询该书题名、责任者、出版社、ISBN号等详细信息，购买一本与以上信息均需一致的正版全新图书。书买到后（或无法买到）请于周一至周五8:00-17:00期间到总服务台找老师办理赔偿。\n\n"
                    "2.我喜欢这本书，想自己留着，可以赔等价的钱给图书馆吗？\n"
                    "不可以。\n\n"
                    "4.赔书可以找人代办吗？\n"
                    "可以。\n\n"
                    "5.可以买旧书来赔吗？\n"
                    "原则上不可以，赔偿正常需购买正版全新图书。如果该书籍不再出版，读者买来旧书的需要图书馆前台工作人员审核，审核通过可以用旧书赔偿，如果审核没有通过需按照图书馆相关赔书规定照价赔偿。"
                ),
                category="faq",
                source="manual",
            ),
            KnowledgeEntry(
                title="关于备考联盟",
                content=(
                    "1.我想查看我的备考联盟考勤记录情况？\n"
                    "登录备考联盟系统查询，或者在周一至周五8:00-17:00到一楼总服务台找老师查询。\n\n"
                    "2.我想备考联盟请假？\n"
                    "三天以内系统请假，超过三天到总服务台找老师请假。\n\n"
                    "3.我想申请备考联盟书包柜。\n"
                    "书包柜一般于学期初随备考联盟座位一同开放申请，若有剩余会开放给其他读者申领。可在周一至周五8:00-17:00到一楼总服务台咨询老师。\n\n"
                    "4.我的备考联盟座位取消东西被收了。\n"
                    "可领学生到后台103房间的黑色书架上对号领取，再到前台备考联盟文件夹上签字确认。"
                ),
                category="faq",
                source="manual",
            ),
            KnowledgeEntry(
                title="关于积分专座",
                content=(
                    "1.什么是积分专座？\n"
                    "为鼓励学生走进图书馆，多读书，读好书，通过参与图书馆的活动和管理，更加充分了解和使用图书馆，我们特在四楼西区、一楼南、北区开辟的专属区域。\n\n"
                    "2.积分专座有哪些优势？\n"
                    "申请到积分专座的同学，拥有某段时间内图书馆固定座位的使用权。\n\n"
                    "3.申请积分专座需要什么条件？\n"
                    "上学期借阅量排名前十、上学期入馆次数排名前十的读者可以获得固定座位的使用权，期限为一学期。未达到前十的读者，嘉庚系统积分达到400分也可申请一阶段专座。详细积分规则可在图书馆网站“读者服务”中的“读者积分制度”里查看。\n\n"
                    "4.如何申请积分专座？\n"
                    "关注学期初图书馆网站、微信、微博关于积分专座开放申领的信息。也可直接加积分QQ群（群号：292030384或901561616）关注群里通知。\n\n"
                    "5.我想查积分。\n"
                    "可自行登录嘉庚系统“我的图书馆”里查询积分；或在借书时，查看嘉庚系统上显示的积分。\n\n"
                    "6.借书时（或在“我的图书馆”里）查看到的积分就是吗？\n"
                    "不全是，只有嘉庚系统上的积分才是。厦大系统的积分可参与厦大图书馆的积分活动。"
                ),
                category="faq",
                source="manual",
            ),
            KnowledgeEntry(
                title="关于占座",
                content=(
                    "1.我放在图书馆的东西丢了怎么办？\n"
                    "如被工作人员收走，读者可前往图书馆前台，由值班老师或值班学生带领至后台103房间相应位置查找；如被其他读者移至附近区域，可请读者在座位附近查找，或到座位旁的黑色临时书架上查看。如再有疑问可以来前台咨询或者登记。\n\n"
                    "5.有图书馆馆藏的书被收怎么处理？\n"
                    "督导志愿者将馆藏书收回到前台，并全部处理为在馆状态。\n\n"
                    "6.占座的贵重物品怎么处理？\n"
                    "贵重物品一般不收，请读者自行妥善保管，以免丢失。若有丢失，先登记帮找，找不到的请读者报学校保卫部处理。\n\n"
                    "7.我进到座位预约系统黑名单里了，要怎么处理？\n"
                    "一般4天后系统会自动释放黑名单的，今后请注意不要违规。"
                ),
                category="faq",
                source="manual",
            ),
            KnowledgeEntry(
                title="关于中央空调",
                content=(
                    "1.夏(冬)季将至，最近天气很热(冷)，图书馆什么时候开(关)空调？\n"
                    "首先，学校对于中央空调开放（关闭）有统一的执行标准，达到条件就会开放（关闭）空调。在空调开放之前，学校需要安排空调滤网清洗、主机调试等工作，为中央空调制冷开机做准备。根据气候条件变化情况及往年经验，通常4月底至5月初会开放中央空调。在此之前，图书馆会采取开窗通风、风机送风的方式调节室温。最后，读者可以通过图书馆邮箱（jgxylib@xujc.com）、微信公众号等途径向图书馆具体反馈，我们将根据收集的综合情况酌情处理。\n\n"
                    "2.图书馆开空调了，我坐的位置很冷(热)，能把空调调高(低)些吗？\n"
                    "首先，图书馆与主 3#行政办公楼使用同一套水冷式中央空调系统，因系统特性，温度控制十分复杂，无法像家用空调般调控自如。其次，由于图书馆大开间挑高设计的建筑结构，楼层互通无法独立设置温度，同一栋楼内受楼层高低、离出风口远近、人数多寡、室外温度变化等因素影响，导致不同区域不同时段制冷效果、体感温度略有不同。然后，提醒读者自行增减衣物或调换至温度适宜的区域进行阅读。最后，因体感温度具有很强的时效性，电话沟通相对邮件、留言等反馈方式更加及时快捷，如读者发现个别区域温度显著异常，请致电总服务台（电话05966288357）反馈具体的楼层、桌号或书架号信息，以便我们及时检查处理。"
                ),
                category="faq",
                source="manual",
            ),
            KnowledgeEntry(
                title="开馆时间",
                content=(
                    """
                    开放时间
                    1. 平日开放时间：07:00-23:00

                    阅览区：周一至周日 07:00-23:00
                    图书借还：周一至周日 08:00-22:30
                    ※ 备注：周三 12:00-17:00 暂停借还及人工服务

                    前台其他业务（如密码修改、证明盖章等）：
                    周一至周五 08:00-12:00，13:00-17:00

                    2. 短时开放时间：08:00-17:00
                    （寒暑假及国家法定节假日短时开放，具体以图书馆公告为准）"""
                ),
                category="faq",
                source="manual",
            ),
            KnowledgeEntry(
                title="关于网络",
                content=(
                    "1.我无法登入手机微信的我的图书馆\n"
                    "查看网络问题或具体的提示内容。建议使用电脑（或检索机）登陆。\n\n"
                    "3.为什么手机可以登入电脑无法登入？\n"
                    "查看账号登陆是否超出上限。每个账号可以连3台无线和3台有线设备。\n\n"
                    "4.为什么我的WIFI现在无法登入？\n"
                    "查看账号登陆是否超出上限，每个账号可以连3台无线和3台有线设备。若依然不行，可联系学校网络中心，电话：0596-6288305。\n\n"
                    "5.我的图书馆的用户名和密码分别是什么？\n"
                    "厦大系统，用户名：学号（教工号），初始密码：身份证号(或护照号)后6位。\n"
                    "嘉庚系统，用户名：学号（教工号），初始密码：学号（教工号）注：嘉庚系统需使用校园网"
                ),
                category="faq",
                source="manual",
            ),
            KnowledgeEntry(
                title="参考咨询",
                content=(
                    "1.文件收录及被引用检索证明到哪开？\n"
                    "在图书馆网站下载《论文收录引用检索证明报告-委托单》，将填写好的委托单发送至信息咨询部邮箱：ckzxlib@xujc.com。学科馆员将在收到委托后，于3个工作日内出具报告，并邮件通知您前往图书馆领取纸质报告。如果有其他疑问可以致电信息咨询部0596-6288320。\n\n"
                    "2.想要推荐图书怎么办？\n"
                    "有多重渠道可以实现书籍荐购：\n"
                    "登录图书馆嘉庚书目检索系统，点击“读者荐购”提交信息，图书上架后系统将自动发送邮箱通知。\n"
                    "将图书题名、ISBN、作者、出版社等图书信息，发送信息资源建设部邮箱cblib@xujc.com。\n"
                    "微信小程序搜索【云田购】，点击菜单栏【我的】，选择【立即登录】。输入用户机构关键字【厦门大学嘉庚学院图书馆】，选择所属机构名，选择【验证码】登录。登录成功后，选择【完善信息】，填写【姓名】、【院系】、【班级】，点击【保存】。搜索需要荐购的图书，点击商品进入详情页，点击【荐购】及【确定】，提示完成荐购。\n\n"
                    "3.我要查看某篇论文，可以到哪去检索\n"
                    "中文可以去中国知网（CNKI）检索，外文需要看学科和文献需求，可以先去图书馆主页上查看数据库信息再做选择。如果有其他疑问可以问信息咨询部0596-6288320。\n\n"
                    "4.要的某篇论文没法下载\n"
                    "首先，确认读者是否使用校园网或连接了XMUnet+的 wifi 信号，未使用校园网无法下载学校购买的资源；其次，对于一些有很多子库的数据平台如知网、北大法宝，需确认我校是否已购买该子库。数据库可使用资源的信息可以在数据库介绍页面查询。\n\n"
                    "5.登入CNKI为什么需要用户名和密码？\n"
                    "使用校内网：确认读者的IP地址是否在校园网范围内，查看主页右上角是否有“厦门大学”用户名显示。如果没有，点击右上角的“登录”，选择“IP登录”。使用外网或流量：点击右上角“机构登录”-“校外访问”，在列表中选择“厦门大学”，通过统一身份认证之后即可使用。\n\n"
                    "6.知网论文下载时提示收费\n"
                    "用户先使用WebVPN服务访问图书馆数据库资源：https://webvpn.xmu.edu.cn，用户名为您的学号或者教工号，密码与校园Wifi或VPN密码相同（非统一身份认证密码）。如果已通过WebVPN访问，仅特定论文不能下载，提示收费或出现“产品不在有效期范围内”，表示资源厦大没有购买。\n\n"
                    "7.超星不能阅读全文\n"
                    "用户先使用WebVPN服务访问图书馆数据库资源。超星不是全库购买，如果使用汇雅电子书或读秀学术搜索会遇到没有购买的图书。\n\n"
                    "8.北大法宝数据库访问不了？\n"
                    "一般是IP认证的原因，建议读者使用WebVPN服务访问图书馆数据库资源，依次按照“中文数据库-B-北大法宝”进行点击访问。\n\n"
                    "11.数据库登录要求有EDU的邮箱，我们能访问吗？\n"
                    "由于暂无EDU的邮箱，无法登录使用该数据库。\n\n"
                    "12.如何查看文章的期刊分区？\n"
                    "用户先使用WebVPN服务访问图书馆数据库资源，依次按照“中文数据库-J-JCR期刊分区数据在线平台（中国科学院）”进行访问。\n\n"
                    "14.某期刊图书馆有没有订？现在到第几期了？\n"
                    "在厦门大学书目检索系统中可以检索订购的期刊，在厦门大学书目检索系统-期刊导航-年度订购期刊中可以查询年度订购的期刊清单。在检索结果的图书详细信息页面中，可以查询已到馆的刊期和期刊架位号。\n\n"
                    "15.期刊架上只有一本，如果我想看往期的期刊去哪里找？\n"
                    "图书馆期刊阅览区的位置在5楼北侧，当年的期刊全部放置在书柜内，读者可以自行取阅。往年的期刊提供合订本阅读，2014-2016年的期刊合订本放置在5楼西侧，2017年-今的合订本放置在5楼北侧。\n\n"
                    "16.期刊可以借阅吗？\n"
                    "过刊合订本借阅：过刊可以借阅，在一楼总服务台办理借还。现刊借阅：暂未向学生开放。教师有教学需求的可以借阅期刊，最多为5册，期刊借期7天，在图书馆一楼总服务台办理借还。\n\n"
                    "17.如何参加图书馆的信息素养培训？\n"
                    '图书馆信息讲座面向校内所有读者开放，主题包括数据库资源检索、数据调查与分析、论文撰写、软件培训等。除考试周外，每周开展3场日常讲座，均为线上+线下同步进行。线上参与：请提前加入"嘉庚图书馆iR-group讲堂"钉钉直播群（群号：33726996）；线下参与：周二、四、五图书馆四楼407室13:00-14:00。\n\n'
                    "18.图书馆提供哪些面向教师的信息服务？\n"
                    "根据教职工的科研需要，针对选定的主题进行文献检索和主题文献跟踪服务；期刊投稿信息咨询服务；文献检索嵌入式讲座、定制讲座服务；学科竞争力分析报告；专利分析查新服务等。详情请咨询ckzllib@xujc.com或6288320。"
                ),
                category="faq",
                source="manual",
            ),
            KnowledgeEntry(
                title="关于图书馆活动等其它问题",
                content=(
                    "1.什么是“走近图书馆，体验图书馆”志愿者活动？如何参加？\n"
                    "我馆每学期都有针对全校读者的志愿者服务活动，欢迎热心的同学积极参与。只要你有时间有兴趣，即可报名参加！每学期图书馆都会开展招募活动，可以关注图书馆网站、微信、微博、海报等宣传平台的招募信息。或加入志愿者QQ群945608783了解资讯。\n\n"
                    "2.读者协会是什么组织？我可以加入吗？\n"
                    "厦门大学嘉庚学院读者协会是隶属于厦门大学嘉庚学院图书馆的校级学生组织，参与图书馆的管理、服务、宣传、教育工作。读者协会每学期初都有纳新活动，可以关注“嘉庚读协”微信公众号。\n\n"
                    "3.图书馆有勤工助学岗位吗？\n"
                    "图书馆开设了前台、期刊两个勤工助学岗位，共12个勤工助学名额，由学工部统一发起招募。请关注学工部的相关招募资讯。\n\n"
                    "4.听说图书馆里有免费电影可以观看？\n"
                    "是的哦，周一至周四每晚19:00，图书馆407都会举办“嘉”学堂活动。每个月播放不同主题的纪录片和经典影片，免费向读者开放。具体放映安排可以关注图书馆网站、微信、微博。\n\n"
                    "5.我想赠书给图书馆\n"
                    "图书馆欢迎在校师生、校友及各界人士捐赠文献资料。捐赠类型：内容健康，适合大学水平以上的读者阅读。捐赠地点：图书馆总服务台、图书馆读者服务部（106）。联系人：林老师，联系电话：0596-6288455\n\n"
                    "7.我想知道图书馆正在举办哪些活动、讲座\n"
                    "可以关注图书馆网站“最新资讯”、“讲座信息”栏目。或关注图书馆微信公众号、图书馆新浪微博的最新消息。"
                ),
                category="faq",
                source="manual",
            ),
        ]
        session.add_all(knowledge_entries)

        await session.flush()

        # --- Borrowing Records (student1 = index 1, student2 = index 2 from users list) ---
        borrowing_records = [
            BorrowingRecord(
                user_id=users[1].id,  # student1 张三
                book_id=books[0].id,  # 三体
                borrowed_at=datetime(2026, 3, 1),
                returned_at=datetime(2026, 3, 20),
                due_date=date(2026, 3, 31),
                status="returned",
            ),
            BorrowingRecord(
                user_id=users[1].id,
                book_id=books[8].id,  # 算法导论
                borrowed_at=datetime(2026, 3, 10),
                returned_at=datetime(2026, 3, 28),
                due_date=date(2026, 4, 10),
                status="returned",
            ),
            BorrowingRecord(
                user_id=users[1].id,
                book_id=books[10].id,  # Python编程
                borrowed_at=datetime(2026, 4, 5),
                returned_at=None,
                due_date=date(2026, 5, 5),
                status="borrowed",
            ),
            BorrowingRecord(
                user_id=users[1].id,
                book_id=books[9].id,  # 深度学习
                borrowed_at=datetime(2026, 4, 12),
                returned_at=datetime(2026, 4, 25),
                due_date=date(2026, 5, 12),
                status="returned",
            ),
            BorrowingRecord(
                user_id=users[2].id,  # student2 李四
                book_id=books[4].id,  # 红楼梦
                borrowed_at=datetime(2026, 2, 15),
                returned_at=datetime(2026, 3, 10),
                due_date=date(2026, 3, 17),
                status="returned",
            ),
            BorrowingRecord(
                user_id=users[2].id,
                book_id=books[11].id,  # 史记
                borrowed_at=datetime(2026, 3, 20),
                returned_at=datetime(2026, 4, 15),
                due_date=date(2026, 4, 20),
                status="returned",
            ),
            BorrowingRecord(
                user_id=users[2].id,
                book_id=books[14].id,  # 论语译注
                borrowed_at=datetime(2026, 4, 1),
                returned_at=None,
                due_date=date(2026, 5, 1),
                status="borrowed",
            ),
        ]
        session.add_all(borrowing_records)

        # --- Preference Tags (learned from borrowing + chat) ---
        preference_tags = [
            UserPreferenceTag(user_id=users[1].id, tag="科幻", weight=5, source="borrowing"),
            UserPreferenceTag(user_id=users[1].id, tag="算法", weight=4, source="borrowing"),
            UserPreferenceTag(user_id=users[1].id, tag="Python", weight=4, source="borrowing"),
            UserPreferenceTag(user_id=users[1].id, tag="深度学习", weight=3, source="borrowing"),
            UserPreferenceTag(user_id=users[1].id, tag="人工智能", weight=3, source="explicit"),
            UserPreferenceTag(user_id=users[1].id, tag="刘慈欣", weight=3, source="chat"),
            UserPreferenceTag(user_id=users[2].id, tag="古典文学", weight=5, source="borrowing"),
            UserPreferenceTag(user_id=users[2].id, tag="历史", weight=4, source="borrowing"),
            UserPreferenceTag(user_id=users[2].id, tag="诗歌", weight=3, source="explicit"),
            UserPreferenceTag(user_id=users[2].id, tag="哲学", weight=2, source="borrowing"),
            UserPreferenceTag(user_id=users[2].id, tag="小说", weight=3, source="explicit"),
        ]
        session.add_all(preference_tags)

        # --- Recommendation Records ---
        recommendation_records = [
            RecommendationRecord(
                user_id=users[1].id,
                query_context="推荐本书",
                keywords_used=["科幻", "算法", "编程"],
                recommended_books=[
                    {"book_id": books[0].id, "title": "三体", "accepted": True},
                    {"book_id": books[8].id, "title": "算法导论", "accepted": False},
                ],
                accepted=True,
            ),
            RecommendationRecord(
                user_id=users[2].id,
                query_context="有什么好看的书吗",
                keywords_used=["古典文学", "历史", "小说"],
                recommended_books=[
                    {"book_id": books[4].id, "title": "红楼梦", "accepted": True},
                    {"book_id": books[11].id, "title": "史记", "accepted": True},
                ],
                accepted=True,
            ),
        ]
        session.add_all(recommendation_records)

        await session.commit()

        # Vectorize knowledge entries into ChromaDB
        print("Vectorizing knowledge entries...")
        vec_count = 0
        for entry in knowledge_entries:
            if entry.content.strip():
                try:
                    chunks = DocumentService.chunk_document(entry.content)
                    metadatas = [
                        {
                            "entry_id": str(entry.id),
                            "chunk_index": i,
                            "total_chunks": len(chunks),
                            "title": entry.title,
                            "source": entry.source,
                            "category": entry.category,
                        }
                        for i in range(len(chunks))
                    ]
                    RAGService.embed_and_store(chunks, metadatas, title=entry.title)
                    entry.is_vectorized = True
                    vec_count += 1
                except Exception as e:
                    print(f"  Warning: failed to vectorize '{entry.title}': {e}")
        await session.commit()

        # Vectorize regulations into ChromaDB
        print("Vectorizing regulations...")
        for reg in regulations:
            if reg.content.strip():
                try:
                    chunks = DocumentService.chunk_document(reg.content)
                    metadatas = [
                        {
                            "entry_id": str(reg.id),
                            "chunk_index": i,
                            "total_chunks": len(chunks),
                            "title": reg.title,
                            "source": "manual",
                            "category": reg.category,
                        }
                        for i in range(len(chunks))
                    ]
                    RAGService.embed_and_store(
                        chunks,
                        metadatas,
                        title=reg.title,
                        collection_name="regulations",
                    )
                    reg.is_vectorized = True
                except Exception as e:
                    print(f"  Warning: failed to vectorize regulation '{reg.title}': {e}")

        await session.commit()

        print("Seed data inserted successfully!")
        print(f"  - {len(users)} users")
        print(f"  - {len(locations)} locations")
        print(f"  - {len(books)} books")
        print(f"  - {len(regulations)} regulations")
        print(f"  - {len(knowledge_entries)} knowledge entries ({vec_count} vectorized)")
        print(f"  - {len(borrowing_records)} borrowing records")
        print(f"  - {len(preference_tags)} preference tags")
        print(f"  - {len(recommendation_records)} recommendation records")


async def main():
    try:
        await seed()
    finally:
        await close_database()


if __name__ == "__main__":
    kwargs = {}
    if sys.platform == "win32":
        kwargs["loop_factory"] = asyncio.SelectorEventLoop
    asyncio.run(main(), **kwargs)
