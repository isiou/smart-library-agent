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
                    department="图书馆信息部",
                    major="信息管理",
                    grade="教师",
                    preferences={"reading_level": "expert"},
                ),
                User(
                    username="student1",
                    password_hash=get_password_hash("123456"),
                    full_name="张三",
                    role="student",
                    department="计算机科学系",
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
                    "一、图书馆欢迎社会各界捐赠图书资料。\n"
                    "二、捐赠图书须为正式出版物，内容健康、品相良好。\n"
                    "三、教材和教辅类图书仅接收近3年内出版的版本。\n"
                    "四、图书馆有权对捐赠图书进行筛选和处置。\n"
                    "五、捐赠数量较大者可颁发捐赠证书。"
                ),
                category="conduct",
            ),
            Regulation(
                title="研讨室使用规则",
                content=(
                    "一、研讨室供读者进行学术讨论和小组学习使用。\n"
                    "二、使用人数须在3人以上，可通过线上预约系统提前3天预约。\n"
                    "三、每次使用时间不超过3小时，同一读者每日限预约一次。\n"
                    "四、使用完毕后请整理好室内卫生，关闭灯光空调。\n"
                    "五、预约成功但未按时到达且未取消的，计违规一次，月累计3次暂停预约权限1个月。"
                ),
                category="conduct",
            ),
            Regulation(
                title="馆际互借服务规定",
                content=(
                    "一、馆际互借服务面向本校教师和研究生开放。\n"
                    "二、每次可申请互借不超过3册图书。\n"
                    "三、互借图书借期一般为30天，不可续借。\n"
                    "四、如遗失或损坏互借图书，按出借馆规定赔偿。\n"
                    "五、申请处理周期一般为3-5个工作日。"
                ),
                category="borrowing",
            ),
            Regulation(
                title="图书馆会员注册与注销",
                content=(
                    "一、本校师生使用工号/学号自动注册为图书馆会员。\n"
                    "二、校外读者可凭身份证办理临时阅览证，有效期1年。\n"
                    "三、毕业生离校前须还清全部借阅图书并结清费用，方可办理离校手续。\n"
                    "四、教职工离职时由人事处统一通知注销借阅权限。\n"
                    "五、会员信息变更请及时到服务台更新。"
                ),
                category="membership",
            ),
            Regulation(
                title="视听室使用规则",
                content=(
                    "一、视听室提供多媒体资源浏览和听力练习服务。\n"
                    "二、读者凭借书证登记使用，每次使用不超过2小时。\n"
                    "三、请使用个人耳机，或到服务台借用馆内耳机。\n"
                    "四、严禁在视听室内玩游戏或浏览不良信息。\n"
                    "五、使用完毕后请关闭设备并通知工作人员检查。"
                ),
                category="conduct",
            ),
            Regulation(
                title="特殊群体服务规定",
                content=(
                    "一、图书馆为残障读者提供无障碍通道和专用阅览座位。\n"
                    "二、视障读者可申请有声读物服务和盲文书籍借阅。\n"
                    "三、老年读者（65岁以上）可享受送书上门服务（限校内）。\n"
                    "四、上述服务需提前1个工作日预约，联系电话：010-xxxx-xxxx。"
                ),
                category="membership",
            ),
        ]
        session.add_all(regulations)

        # --- Knowledge Entries ---
        knowledge_entries = [
            KnowledgeEntry(
                title="如何办理借书证？",
                content=(
                    "办理借书证需携带本人身份证（学生凭学生证）到图书馆一楼服务台办理。\n"
                    "办理时间：周一至周五 8:00-17:00。\n"
                    "工本费10元，押金100元（学生免押金）。\n"
                    "办理完成后即可凭借书证借阅图书。"
                ),
                category="faq",
                source="manual",
            ),
            KnowledgeEntry(
                title="图书馆有哪些服务？",
                content=(
                    "本馆提供以下服务：\n"
                    "1. 图书借阅：各楼层均设有自助借还机\n"
                    "2. 电子资源：提供知网、万方、Web of Science等数据库访问\n"
                    "3. 参考咨询：二楼设有信息咨询台\n"
                    "4. 文献传递与馆际互借\n"
                    "5. 自习空间：全馆共有1200个阅览座位\n"
                    "6. 研讨室：可预约使用\n"
                    "7. 打印复印：一楼文印中心\n"
                    "8. WiFi覆盖：SSID：Library-WiFi"
                ),
                category="faq",
                source="manual",
            ),
            KnowledgeEntry(
                title="书丢了怎么赔偿？",
                content=(
                    "遗失图书请按以下方式处理：\n"
                    "1. 购买同版本书籍赔偿（推荐），仅收取加工费5元/册。\n"
                    "2. 无法购买替代时，按以下标准赔偿：\n"
                    "   - 普通图书：原价的2-5倍\n"
                    "   - 1980年以前出版的图书：原价的10-20倍\n"
                    "   - 多卷书遗失一册：按整套书价格赔偿\n"
                    "3. 赔偿后可索要发票或收据。"
                ),
                category="faq",
                source="manual",
            ),
            KnowledgeEntry(
                title="图书馆免费WiFi使用方法",
                content=(
                    "1. 搜索并连接WiFi网络：Library-WiFi\n"
                    "2. 自动弹出认证页面，输入学号/工号和校园密码\n"
                    "3. 认证成功后即可上网\n"
                    "4. 如无法弹出认证页面，请手动访问：http://portal.lib.edu.cn\n"
                    "5. 每人最多同时连接2台设备\n"
                    "6. 有问题请到二楼信息技术部咨询"
                ),
                category="faq",
                source="manual",
            ),
            KnowledgeEntry(
                title="寒暑假期间借阅规定",
                content=(
                    "寒假和暑假期间借阅规定调整如下：\n"
                    "1. 假期前两周开始，借阅期限自动延长至开学后一周\n"
                    "2. 可借数量临时增加至10册\n"
                    "3. 假期期间可正常续借\n"
                    "4. 假期预约图书保留期为7天\n"
                    "5. 假期开放时间调整为 9:00-17:00\n"
                    "具体日期以图书馆主页公告为准。"
                ),
                category="faq",
                source="manual",
            ),
            KnowledgeEntry(
                title="AI图书馆助手使用指南",
                content=(
                    "欢迎使用AI图书馆助手! 你可以通过以下方式使用:\n\n"
                    "图书查询: 问我 找一下三体 搜索刘慈欣的书\n"
                    "位置查询: 问我 三体在哪里 高等数学在几楼\n"
                    "规章查询: 问我 借阅规则 图书馆开放时间\n"
                    "图书推荐: 问我 推荐一些科幻小说 有什么好看的文学书\n"
                    "常见问答: 问我 如何办借书证 书丢了怎么办\n\n"
                    "你还可以上传PDF文档将知识添加到系统中, 或在对话中咨询公众号文章."
                ),
                category="announcement",
                source="manual",
            ),
            KnowledgeEntry(
                title="自习室座位预约系统",
                content=(
                    "为方便读者使用自习座位，本馆已启用座位预约系统：\n"
                    "1. 预约方式：微信公众号「座位预约」菜单或馆内自助预约机\n"
                    "2. 可提前1天预约，最长使用8小时/次\n"
                    "3. 预约后30分钟内需到馆签到，扫码入座\n"
                    "4. 暂时离开不超过30分钟可保留座位\n"
                    "5. 预计超时请提前签退，方便他人使用"
                ),
                category="announcement",
                source="manual",
            ),
            KnowledgeEntry(
                title="新书上架通知 - 2026年4月",
                content=(
                    "2026年4月新到馆图书共217册，其中包括：\n"
                    "1. 计算机科学类 58册：人工智能、大语言模型、云原生等前沿技术\n"
                    "2. 文学类 62册：诺贝尔文学奖得主作品系列\n"
                    "3. 社科类 45册：社会学、心理学经典著作\n"
                    "4. 自然科学类 32册：数理化基础教材和科普读物\n"
                    "5. 艺术类 20册：中外艺术史、设计类图书\n\n"
                    "新书位于二楼大厅新书展示区，欢迎借阅！"
                ),
                category="announcement",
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
            UserPreferenceTag(
                user_id=users[1].id, tag="科幻", weight=5, source="borrowing"
            ),
            UserPreferenceTag(
                user_id=users[1].id, tag="算法", weight=4, source="borrowing"
            ),
            UserPreferenceTag(
                user_id=users[1].id, tag="Python", weight=4, source="borrowing"
            ),
            UserPreferenceTag(
                user_id=users[1].id, tag="深度学习", weight=3, source="borrowing"
            ),
            UserPreferenceTag(
                user_id=users[1].id, tag="人工智能", weight=3, source="explicit"
            ),
            UserPreferenceTag(
                user_id=users[1].id, tag="刘慈欣", weight=3, source="chat"
            ),
            UserPreferenceTag(
                user_id=users[2].id, tag="古典文学", weight=5, source="borrowing"
            ),
            UserPreferenceTag(
                user_id=users[2].id, tag="历史", weight=4, source="borrowing"
            ),
            UserPreferenceTag(
                user_id=users[2].id, tag="诗歌", weight=3, source="explicit"
            ),
            UserPreferenceTag(
                user_id=users[2].id, tag="哲学", weight=2, source="borrowing"
            ),
            UserPreferenceTag(
                user_id=users[2].id, tag="小说", weight=3, source="explicit"
            ),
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
                    print(
                        f"  Warning: failed to vectorize regulation '{reg.title}': {e}"
                    )

        await session.commit()

        print("Seed data inserted successfully!")
        print(f"  - {len(users)} users")
        print(f"  - {len(locations)} locations")
        print(f"  - {len(books)} books")
        print(f"  - {len(regulations)} regulations")
        print(
            f"  - {len(knowledge_entries)} knowledge entries ({vec_count} vectorized)"
        )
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
