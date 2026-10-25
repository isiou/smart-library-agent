// 比赛演示 PPT 构建脚本 —— AI 智慧图书馆系统（16:9，深蓝学术风，17 页）
const pptxgen = require("pptxgenjs");

const P = new pptxgen();
P.layout = "LAYOUT_WIDE"; // 13.33 x 7.5
P.author = "AI Library Team";
P.title = "AI 智慧图书馆系统 · 比赛演示";

const W = 13.33, H = 7.5, M = 0.62;
const F = "微软雅黑";
const C = {
  navyDeep: "0E2240", navy: "1B3A66", navySoft: "2E5590",
  accent: "D9A441", accentDark: "B07E1F",
  bg: "FFFFFF", surface: "F3F6FA", surface2: "E9EFF6",
  text: "1F2A3D", muted: "5D6B80", line: "D8E0EA",
  onDark: "F5F8FD", onDarkMuted: "9FB2CC", onDarkSub: "C9D8EC",
};
const TOTAL = 17;
let pageNo = 0;

const shadow = () => ({ type: "outer", color: "1B3A66", blur: 7, offset: 2, angle: 90, opacity: 0.12 });
const bu = () => ({ code: "25AA", color: C.accent, indent: 10 });

function newSlide(dark = false) {
  const s = P.addSlide();
  s.background = { color: dark ? C.navyDeep : C.bg };
  pageNo += 1;
  if (!dark) {
    s.addText(`${String(pageNo).padStart(2, "0")} / ${TOTAL}`, {
      x: 11.6, y: 7.06, w: 1.1, h: 0.3, fontSize: 12, color: C.muted,
      align: "right", fontFace: F, margin: 0,
    });
  }
  return s;
}

function header(s, kicker, title) {
  s.addShape(P.shapes.RECTANGLE, { x: M, y: 0.53, w: 0.12, h: 0.12, fill: { color: C.accent } });
  s.addText(kicker, { x: M + 0.24, y: 0.44, w: 9, h: 0.3, fontSize: 12.5, bold: true, color: C.navySoft, charSpacing: 1, fontFace: F, margin: 0, valign: "middle" });
  s.addText(title, { x: M, y: 0.8, w: 12.1, h: 0.55, fontSize: 25, bold: true, color: C.navy, fontFace: F, margin: 0, valign: "middle" });
}

function footnote(s, text, y = 6.95, x = M, w = 12.1) {
  s.addText(text, { x, y, w, h: 0.35, fontSize: 12, color: C.muted, fontFace: F, margin: 0 });
}

// 「加粗引导 + 说明」行组：每段两段 run，段间由 breakLine 收口（构建后统一去重 pPr）
function rows(s, items, x, y, w, h, opt = {}) {
  const { leadFs = 14, restFs = 12.5, spaceAfter = 12, leadColor = C.navy, restColor = "3A4657" } = opt;
  const arr = [];
  items.forEach((it, i) => {
    const last = i === items.length - 1;
    if (typeof it === "string") {
      arr.push({ text: it, options: { fontSize: restFs, color: restColor, breakLine: !last } });
    } else {
      arr.push({ text: it.lead, options: { fontSize: leadFs, bold: true, color: leadColor } });
      arr.push({ text: " —— " + it.rest, options: { fontSize: restFs, color: restColor, breakLine: !last } });
    }
  });
  s.addText(arr, { x, y, w, h, fontFace: F, margin: 0, valign: "top", paraSpaceAfter: spaceAfter, lineSpacingMultiple: 1.18 });
}

function statBig(s, x, y, w, num, label, o = {}) {
  const { numFs = 36, numColor = C.navy, labelFs = 12.5, align = "left" } = o;
  s.addText(num, { x, y, w, h: numFs / 58, fontSize: numFs, bold: true, color: numColor, fontFace: F, margin: 0, align });
  s.addText(label, { x, y: y + numFs / 58 + 0.05, w, h: 0.62, fontSize: labelFs, color: C.muted, fontFace: F, margin: 0, align, lineSpacingMultiple: 1.12 });
}

function card(s, x, y, w, h, o = {}) {
  const { fill = C.bg, lineC = C.line, r = 0.09, shadowOn = true } = o;
  const opts = { x, y, w, h, fill: { color: fill }, rectRadius: r, line: { color: lineC, width: 0.75 } };
  if (shadowOn) opts.shadow = shadow();
  s.addShape(P.shapes.ROUNDED_RECTANGLE, opts);
}

function band(s, y, h, fill = C.surface2) {
  s.addShape(P.shapes.RECTANGLE, { x: 0, y, w: W, h, fill: { color: fill } });
}

function shot(s, x, y, w, h, suggest) {
  s.addShape(P.shapes.ROUNDED_RECTANGLE, { x, y, w, h, fill: { color: "FAFBFD" }, rectRadius: 0.08, line: { color: C.navySoft, width: 1.2, dashType: "dash" } });
  s.addText([
    { text: "界面截图占位", options: { fontSize: 16, bold: true, color: C.navySoft, breakLine: true } },
    { text: "演示前替换为系统真实截图", options: { fontSize: 12, color: C.muted, breakLine: true } },
    { text: "建议：" + suggest, options: { fontSize: 12, color: C.muted } },
  ], { x: x + 0.25, y: y + h / 2 - 0.62, w: w - 0.5, h: 1.3, align: "center", valign: "middle", fontFace: F, margin: 0, paraSpaceAfter: 6, lineSpacingMultiple: 1.2 });
}

function arrowH(s, x1, x2, y, color = "8FA3BD", width = 1.75) {
  s.addShape(P.shapes.LINE, { x: x1, y, w: x2 - x1, h: 0, line: { color, width, endArrowType: "triangle" } });
}
function arrowV(s, x, y1, y2, color = "8FA3BD", width = 1.75) {
  s.addShape(P.shapes.LINE, { x, y: y1, w: 0, h: y2 - y1, line: { color, width, endArrowType: "triangle" } });
}

function flowBox(s, x, y, w, h, title, sub, o = {}) {
  const { fill = "FFFFFF", lineColor = C.navy, titleColor = C.navy, subColor = C.muted, fs = 13 } = o;
  s.addShape(P.shapes.ROUNDED_RECTANGLE, { x, y, w, h, fill: { color: fill }, rectRadius: 0.06, line: { color: lineColor, width: 1 } });
  s.addText([
    { text: title, options: { bold: true, color: titleColor, fontSize: fs, breakLine: !!sub } },
    ...(sub ? [{ text: sub, options: { color: subColor, fontSize: fs - 1.5 } }] : []),
  ], { x, y, w, h, align: "center", valign: "middle", fontFace: F, margin: 0.03, lineSpacingMultiple: 1.1 });
}

function flowRow(s, y, h, boxes, o = {}) {
  const { x = M, total = 12.09, fs = 13 } = o;
  const n = boxes.length, gap = 0.42;
  const bw = (total - gap * (n - 1)) / n;
  boxes.forEach((b, i) => {
    const bx = x + i * (bw + gap);
    flowBox(s, bx, y, bw, h, b.t, b.sub, { fs, ...(b.o || {}) });
    if (i < n - 1) arrowH(s, bx + bw + 0.06, bx + bw + gap - 0.06, y + h / 2);
  });
}

// 知识图谱星座装饰（呼应图谱主题的品牌视觉）
function constellation(s, nodes, edges, o = {}) {
  const { lineColor = "34527E", nodeColor = "35597F", accentIdx = -1 } = o;
  edges.forEach(([a, b]) => {
    const [x1, y1] = nodes[a], [x2, y2] = nodes[b];
    s.addShape(P.shapes.LINE, {
      x: Math.min(x1, x2), y: Math.min(y1, y2),
      w: Math.abs(x2 - x1), h: Math.abs(y2 - y1),
      line: { color: lineColor, width: 1 },
      flipV: (x2 - x1) * (y2 - y1) < 0,
    });
  });
  nodes.forEach((n, i) => {
    const [x, y, r] = n;
    s.addShape(P.shapes.OVAL, { x: x - r / 2, y: y - r / 2, w: r, h: r, fill: { color: i === accentIdx ? C.accent : nodeColor } });
  });
}

/* ============================== S1 封面 ============================== */
(() => {
  const s = newSlide(true);
  constellation(s, [
    [9.0, 1.7, 0.22], [10.4, 1.2, 0.16], [11.8, 1.75, 0.2], [10.15, 2.55, 0.3],
    [11.6, 3.05, 0.18], [9.35, 3.4, 0.16], [12.35, 3.75, 0.14], [10.7, 4.3, 0.24],
    [12.1, 5.05, 0.16], [9.55, 4.85, 0.14], [11.3, 5.8, 0.2],
  ], [[0, 1], [1, 2], [0, 3], [2, 4], [3, 4], [3, 5], [4, 6], [3, 7], [7, 8], [5, 9], [7, 9], [8, 10], [6, 8]], { accentIdx: 3 });

  s.addText("「设计 2030 年的嘉庚学院图书馆」大赛参赛方案", { x: M, y: 0.6, w: 9, h: 0.32, fontSize: 12.5, color: C.onDarkMuted, charSpacing: 1.5, fontFace: F, margin: 0 });
  s.addText("AI 智慧图书馆系统", { x: M, y: 1.95, w: 8.2, h: 0.95, fontSize: 50, bold: true, color: C.onDark, fontFace: F, margin: 0 });
  s.addText("以真实数据为基座 · 以可溯源 AI 为引擎的图书馆知识服务系统", { x: M, y: 3.05, w: 8.0, h: 0.4, fontSize: 18, color: C.onDarkSub, fontFace: F, margin: 0 });
  s.addText("统计事实由确定性计算产出，AI 只承担检索、解读与表达 —— 每条结论可核查、可复核", { x: M, y: 3.62, w: 8.0, h: 0.32, fontSize: 13, color: C.onDarkMuted, fontFace: F, margin: 0 });

  const stats = [
    ["410 万+", "行真实开放数据导入"],
    ["40 万+", "条学人知识图谱三元组"],
    ["907 个", "离线测试全部通过"],
  ];
  stats.forEach((st, i) => {
    const x = M + i * 2.95;
    s.addText(st[0], { x, y: 4.62, w: 2.7, h: 0.45, fontSize: 26, bold: true, color: C.accent, fontFace: F, margin: 0 });
    s.addText(st[1], { x, y: 5.14, w: 2.7, h: 0.3, fontSize: 12, color: C.onDarkMuted, fontFace: F, margin: 0 });
  });
  // 分隔细线
  s.addShape(P.shapes.LINE, { x: M + 2.75, y: 4.68, w: 0, h: 0.62, line: { color: "27436E", width: 1 } });
  s.addShape(P.shapes.LINE, { x: M + 5.7, y: 4.68, w: 0, h: 0.62, line: { color: "27436E", width: 1 } });

  s.addText("参赛团队：________________　　汇报人：________________", { x: M, y: 6.5, w: 9, h: 0.35, fontSize: 13, color: C.onDarkMuted, fontFace: F, margin: 0 });
  s.addNotes("开场：一句话定位 —— 我们把图书馆从藏书与阅览空间，升级为一个每条结论都可核查的知识服务系统。三个数字先立住信任：410 万行真实开放数据、40 万条学人图谱三元组、907 个离线测试。");
})();

/* ============================== S2 提纲 ============================== */
(() => {
  const s = newSlide();
  header(s, "汇报提纲", "五个部分：从问题到系统的完整闭环");
  const agenda = [
    ["01", "愿景与定位", "2030 年的图书馆：从藏书与阅览空间，到可核查的知识服务系统"],
    ["02", "问题洞察", "用大赛开放数据定位三个真实问题：空间失衡 · 供需偏离 · 服务同质化"],
    ["03", "总体方案", "三层架构，与「事实与解读分离」的核心设计原则"],
    ["04", "核心技术", "Agent 对话 · RAG 检索 · 知识图谱 · 空间分析 · 馆藏与兴趣社群"],
    ["05", "可信与成效", "诚实的数据边界 · 工程质量 · 实施路线 · 社会价值"],
  ];
  agenda.forEach((a, i) => {
    const y = 1.62 + i * 0.99;
    s.addText(a[0], { x: M, y, w: 0.95, h: 0.95, fontSize: 28, bold: true, color: C.accent, fontFace: F, margin: 0, valign: "middle" });
    s.addText(a[1], { x: 1.72, y, w: 3.2, h: 0.95, fontSize: 16.5, bold: true, color: C.navy, fontFace: F, margin: 0, valign: "middle" });
    s.addText(a[2], { x: 5.05, y, w: 7.65, h: 0.95, fontSize: 13, color: C.muted, fontFace: F, margin: 0, valign: "middle" });
    if (i < agenda.length - 1) s.addShape(P.shapes.LINE, { x: M, y: y + 0.97, w: 12.09, h: 0, line: { color: C.line, width: 0.75 } });
  });
  footnote(s, "全程约 8–10 分钟 · 建议在「核心技术」部分穿插系统现场演示", 6.75);
  s.addNotes("提纲 30 秒带过。强调第 4 部分是重点（偏技术实现），第 5 部分回答评委会追问的可行性与数据可信度。");
})();

/* ============================== S3 愿景 ============================== */
(() => {
  const s = newSlide();
  header(s, "01 · 愿景与定位", "2030 年：回答的不是「有没有书」，而是「从哪里读起」");
  const steps = [
    ["1", "到馆 · 学习档案自动更新", "门禁到馆记录写入学习档案；连续使用六周的三楼北区座位，由智能分配系统继续保留"],
    ["2", "提问 · 一个真实的科研需求", "「我想做卢昌义教授红树林修复方向的课题，该从哪里读起？」—— 不是检索式，而是一个目标"],
    ["3", "得到 · 一条有出处的知识路径", "系统返回的不是链接列表，而是一条可核查的知识路径；她记下路径离馆，无需借走一册书"],
  ];
  steps.forEach((st, i) => {
    const y = 1.62 + i * 1.28;
    s.addShape(P.shapes.OVAL, { x: M, y: y + 0.04, w: 0.42, h: 0.42, fill: { color: C.navy } });
    s.addText(st[0], { x: M, y: y + 0.04, w: 0.42, h: 0.42, fontSize: 13, bold: true, color: "FFFFFF", align: "center", valign: "middle", fontFace: F, margin: 0 });
    s.addText(st[1], { x: M + 0.64, y, w: 5.9, h: 0.32, fontSize: 15, bold: true, color: C.navy, fontFace: F, margin: 0 });
    s.addText(st[2], { x: M + 0.64, y: y + 0.38, w: 5.9, h: 0.75, fontSize: 12.5, color: C.muted, fontFace: F, margin: 0, lineSpacingMultiple: 1.18 });
  });
  card(s, 7.42, 1.62, 5.29, 4.0, { fill: C.surface, shadowOn: false });
  s.addText("这条知识路径包含", { x: 7.72, y: 1.88, w: 4.7, h: 0.32, fontSize: 14.5, bold: true, color: C.navy, fontFace: F, margin: 0 });
  rows(s, [
    { lead: "馆藏专著", rest: "索书号与所在楼层" },
    { lead: "学人关键论文", rest: "题录与原文出处" },
    { lead: "学术关系", rest: "图谱关系与原文依据" },
    { lead: "兴趣小组", rest: "该方向同好小组尚有空位" },
  ], 7.72, 2.4, 4.7, 3.0, { leadFs: 13.5, restFs: 12.5, spaceAfter: 14 });
  band(s, 5.85, 1.0);
  s.addText("从「藏书与阅览空间」 → 「可核查依据的知识服务系统」", { x: M, y: 5.98, w: 12.09, h: 0.4, fontSize: 17, bold: true, color: C.navy, align: "center", fontFace: F, margin: 0 });
  s.addText("—— 本方案对 2030 年嘉庚学院图书馆的定位", { x: M, y: 6.42, w: 12.09, h: 0.3, fontSize: 12, color: C.muted, align: "center", fontFace: F, margin: 0 });
  footnote(s, "馆情基线：馆舍 37,792 ㎡ · 阅览座位 3,402 个 · 藏书 200 余万册 · 年到馆量数百万人次（来源：DESIGN.md）", 6.98, M, 10.6);
  s.addNotes("讲故事：孙同学的周三。重点不是科幻，而是每个环节今天都有真实数据支撑 —— 门禁、馆藏、学人库、兴趣图谱。最后一句定位是全场的题眼。");
})();

/* ============================== S4 问题洞察 ============================== */
(() => {
  const s = newSlide();
  header(s, "02 · 问题洞察", "三个真实问题：来自大赛开放数据的分析");
  const cards = [
    [">90%", "空间使用高度失衡", "北区与南区承担九成以上座位预约，西区占比不足 1%、近乎闲置；最热研讨室被预约数千次，「学习书屋」仅十余次。", "→ 不是总量不足，而是使用未被持续测量"],
    ["2.64×", "馆藏供需结构偏离", "交通运输类（U 类）借阅需求占比达其馆藏占比的 2.64 倍；大量馆藏长期零借阅，另有一批书名存在重复记录。", "→ 采购与编目缺少数据反馈"],
    ["8", "服务阶段跨度大", "在校本科生 21,000 余人、联培硕士 88 人、教师与持续增长的校友群体；八个阶段需求差异显著，却共用同一服务口径。", "→ 服务缺少阶段化与可追溯的知识路径"],
  ];
  cards.forEach((c, i) => {
    const x = M + i * 4.1, y = 1.62, w = 3.89, h = 4.5;
    card(s, x, y, w, h);
    statBig(s, x + 0.3, y + 0.32, w - 0.6, c[0], c[1], { numFs: 40, labelFs: 15.5 });
    s.addShape(P.shapes.LINE, { x: x + 0.3, y: y + 1.85, w: 0.55, h: 0, line: { color: C.accent, width: 2 } });
    s.addText(c[2], { x: x + 0.3, y: y + 2.05, w: w - 0.6, h: 1.75, fontSize: 12.5, color: C.muted, fontFace: F, margin: 0, lineSpacingMultiple: 1.25 });
    s.addText(c[3], { x: x + 0.3, y: y + 3.85, w: w - 0.6, h: 0.55, fontSize: 12.5, bold: true, color: C.navySoft, fontFace: F, margin: 0, lineSpacingMultiple: 1.15 });
  });
  footnote(s, "数据来源：大赛开放数据（座位预约 49,466 条 · 入馆刷卡 165,656 次 · 馆藏目录 453,233 册 · 借阅快照）；各数据集为不同时期快照，结论均为分布级。", 6.42);
  s.addNotes("三个问题全部出自开放数据实算，不是文献综述。强调口径诚实：座位是 2022 快照、门禁是 2024 快照，所以我们只做分布级结论 —— 这一点第 13 页还会展开。");
})();

/* ============================== S5 设计原则 ============================== */
(() => {
  const s = newSlide();
  header(s, "03 · 总体方案", "核心原则：事实与解读分离 —— AI 不生成任何数字");
  flowRow(s, 1.66, 1.05, [
    { t: "真实数据", sub: "开放数据 + 业务数据" },
    { t: "确定性聚合", sub: "SQL · 判定阈值", o: { fill: C.navy, titleColor: "FFFFFF", subColor: C.onDarkSub, lineColor: C.navy } },
    { t: "AI 解读层", sub: "只写解读 · 不产数字", o: { fill: C.navy, titleColor: "FFFFFF", subColor: C.onDarkSub, lineColor: C.navy } },
    { t: "智能体服务层", sub: "Agent 面向读者" },
    { t: "读者", sub: "对话·检索·图谱·社群·空间" },
  ], { fs: 13 });
  const prins = [
    ["01", "数字不出自模型", "统计数字全部来自数据库聚合计算；每条结论都可追溯至具体查询与判定阈值。"],
    ["02", "结论必附依据", "结构化结论给出数据查询与阈值；文本结论给出原文出处与可打开的链接。"],
    ["03", "隐私不流通", "读者标识匿名化处理；分析结论只到分布级，绝不针对具体个人。"],
  ];
  prins.forEach((p, i) => {
    const x = M + i * 4.1, y = 3.3, w = 3.89, h = 2.55;
    card(s, x, y, w, h, { fill: C.surface, shadowOn: false });
    s.addText(p[0], { x: x + 0.3, y: y + 0.25, w: 1.2, h: 0.45, fontSize: 24, bold: true, color: C.accent, fontFace: F, margin: 0 });
    s.addText(p[1], { x: x + 0.3, y: y + 0.82, w: w - 0.6, h: 0.35, fontSize: 15.5, bold: true, color: C.navy, fontFace: F, margin: 0 });
    s.addText(p[2], { x: x + 0.3, y: y + 1.28, w: w - 0.6, h: 1.1, fontSize: 12.5, color: C.muted, fontFace: F, margin: 0, lineSpacingMultiple: 1.25 });
  });
  band(s, 6.15, 0.8);
  s.addText("预防幻觉靠机制而非模型自觉 —— 依据的可追溯程度，决定系统属于辅助工具还是风险来源。", { x: M, y: 6.36, w: 12.09, h: 0.35, fontSize: 13, bold: true, color: C.navySoft, fontFace: F, margin: 0 });
  s.addNotes("这是全场最重要的差异化一页：所有统计数字由 SQL 产出，AI 只做检索、解读、表达。评委可逐条复核 —— 每条洞察都带阈值与数据依据。");
})();

/* ============================== S6 总体架构 ============================== */
(() => {
  const s = newSlide();
  header(s, "03 · 总体方案", "三层架构：数据 → 计算 → 服务");
  const layers = [
    ["数据层", [
      "开放数据：馆藏目录 45.3 万册 · 借阅记录 · 门禁刷卡 · 座位 / 研讨室预约 · 学人库 10,417 人",
      "业务数据：知识库 · 规章制度 · 活动中心 · 官网最新消息 · 读者与长期记忆",
    ]],
    ["计算层", [
      "SQL 聚合与阈值判定 · bge-m3 嵌入 · ChromaDB 向量检索（3 个 collection）",
      "bge-reranker-v2-m3 重排 · 三元组知识图谱 · 兴趣相似度计算",
    ]],
    ["服务层", [
      "LangGraph ReAct Agent —— 16 个工具 · 3 套人格 · 8 个生命周期阶段",
      "AI 解读层 · Vue 3 前端 16 个页面 · SSE 流式对话",
    ]],
  ];
  layers.forEach((L, i) => {
    const y = 1.62 + i * 1.78;
    s.addShape(P.shapes.ROUNDED_RECTANGLE, { x: M, y, w: 1.15, h: 1.52, fill: { color: i === 1 ? C.navySoft : C.navy }, rectRadius: 0.06 });
    s.addText(L[0], { x: M, y, w: 1.15, h: 1.52, fontSize: 14, bold: true, color: "FFFFFF", align: "center", valign: "middle", fontFace: F, margin: 0 });
    s.addShape(P.shapes.ROUNDED_RECTANGLE, { x: M + 1.15, y, w: 6.99, h: 1.52, fill: { color: C.surface }, rectRadius: 0.06 });
    s.addText([
      { text: L[1][0], options: { breakLine: true } },
      { text: L[1][1] },
    ], { x: M + 1.4, y: y + 0.12, w: 6.55, h: 1.28, fontSize: 12.5, color: "33415A", fontFace: F, margin: 0, valign: "middle", paraSpaceAfter: 8, lineSpacingMultiple: 1.2 });
    if (i < 2) arrowV(s, M + 4.2, y + 1.56, y + 1.74);
  });
  card(s, 9.0, 1.62, 3.7, 5.06, { fill: C.bg });
  s.addText("技术栈", { x: 9.3, y: 1.88, w: 3.1, h: 0.32, fontSize: 14.5, bold: true, color: C.navy, fontFace: F, margin: 0 });
  s.addText([
    { text: "后端 FastAPI · Python 3.12", options: { bullet: bu(), breakLine: true } },
    { text: "编排 LangChain / LangGraph", options: { bullet: bu(), breakLine: true } },
    { text: "模型 deepseek-flash / Ollama", options: { bullet: bu(), breakLine: true } },
    { text: "向量 ChromaDB · 嵌入式", options: { bullet: bu(), breakLine: true } },
    { text: "业务 SQLite · 30 张表", options: { bullet: bu(), breakLine: true } },
    { text: "前端 Vue 3 · Pinia · Vite", options: { bullet: bu(), breakLine: true } },
    { text: "认证 JWT · 分桶限流", options: { bullet: bu() } },
  ], { x: 9.3, y: 2.35, w: 3.15, h: 4.1, fontSize: 12.5, color: "33415A", fontFace: F, margin: 0, paraSpaceAfter: 12, valign: "top" });
  footnote(s, "907 个离线测试全部不联网、不依赖本地模型 —— 架构每一层都可离线验证；生产部署无需 Docker，单台服务器即可运行。", 6.9, M, 10.6);
  s.addNotes("架构一页讲透：数据层全是真实来源；计算层强调「确定性聚合 + 本地向量检索」；服务层是 Agent 与解读层。右侧技术栈留给评委快速定位。");
})();

/* ============================== S7 智能对话 ============================== */
(() => {
  const s = newSlide();
  header(s, "04 · 核心技术", "智能对话：LangGraph ReAct Agent × 16 个工具");
  rows(s, [
    { lead: "ReAct Agent 自主选路", rest: "16 个工具覆盖馆藏检索、规章问答、推荐、活动、最新消息、空间与馆藏分析；模型按「场景 → 工具速查表」路由" },
    { lead: "三人格 × 八阶段", rest: "厦小嘉（参考咨询）· 嘉小书（阅读陪伴）· 南扬（学术支持）；每轮按读者阶段注入服务重点，人格各自编译独立的 LangGraph 图" },
    { lead: "流式输出与过程可见", rest: "SSE 流式响应；思考与工具调用按发生顺序显示为时间线并随消息落库，刷新可回放；深度思考 / 联网搜索 / 附件三个提问开关" },
    { lead: "记忆闭环", rest: "偏好标签、推荐记录与反馈由工具在内部直接落库，跨会话生效；游客模式不持久化、回合即清理" },
  ], M, 1.66, 6.6, 4.3, { spaceAfter: 14 });
  shot(s, 7.5, 1.62, 5.2, 4.25, "对话页 —— 参考来源面板 + 工具调用过程时间线");
  footnote(s, "对话模型 deepseek-flash（在线 API），可整体切换 Ollama 本地离线运行；游客按 IP、登录用户按账号独立限流。", 6.2, M, 6.6);
  s.addNotes("演示引导：切到系统对话页，问一个需要多工具的问题（如「最近有什么讲座」触发活动 + 官网消息双源检索），展示过程时间线与参考来源面板。");
})();

/* ============================== S8 RAG 链路 ============================== */
(() => {
  const s = newSlide();
  header(s, "04 · 核心技术", "RAG 检索链路：分块 → 嵌入 → 召回 → 重排 → 引用溯源");
  s.addText("入库链路", { x: M, y: 1.52, w: 3, h: 0.28, fontSize: 12, bold: true, color: C.navySoft, fontFace: F, margin: 0 });
  flowRow(s, 1.84, 0.92, [
    { t: "文档入库", sub: "PDF · 公众号 · 人工" },
    { t: "递归分块", sub: "500 / 100 字" },
    { t: "bge-m3 嵌入", sub: "本地 · Ollama" },
    { t: "ChromaDB", sub: "3 个 collection" },
  ], { fs: 13 });
  s.addText("查询链路", { x: M, y: 3.0, w: 3, h: 0.28, fontSize: 12, bold: true, color: C.navySoft, fontFace: F, margin: 0 });
  flowRow(s, 3.32, 0.92, [
    { t: "读者提问", sub: "自然语言" },
    { t: "向量召回", sub: "Top 10" },
    { t: "bge-reranker 重排", sub: "本地 · 约 180ms/候选" },
    { t: "精选上下文", sub: "Top 5" },
    { t: "回答生成", sub: "带引用编号" },
  ], { fs: 12.5 });
  band(s, 4.6, 0.85, C.surface);
  s.addText([
    { text: "回答 + [参考 N] 引用面板", options: { bold: true, color: C.navy, fontSize: 13.5 } },
    { text: " —— 题名 / 所属集合 / 分类 / 来源随消息落库，刷新后仍可见；联网检索结果单独归入「网络来源」组并标注外链", options: { color: "33415A", fontSize: 12.5 } },
  ], { x: M + 0.25, y: 4.6, w: 11.6, h: 0.85, valign: "middle", fontFace: F, margin: 0 });
  card(s, M, 5.75, 5.92, 1.15, { fill: C.surface, shadowOn: false });
  rows(s, [{ lead: "本地化成本控制", rest: "嵌入与重排全部本地运行，仅对话走在线 API；重排实测约 180ms / 候选" }], M + 0.25, 5.95, 5.45, 0.85, { leadFs: 13.5, restFs: 12 });
  card(s, 6.79, 5.75, 5.92, 1.15, { fill: C.surface, shadowOn: false });
  rows(s, [{ lead: "降级设计", rest: "重排不可用时自动降级为向量分数排序并标注；嵌入调用设独立超时，不阻塞整体检索" }], 7.04, 5.95, 5.45, 0.85, { leadFs: 13.5, restFs: 12 });
  s.addNotes("讲链路顺序即可，重点是两件事：嵌入与重排都在本地（成本可控），以及引用面板随消息落库（可溯源）。降级设计说明系统不会因单点故障不可用。");
})();

/* ============================== S9 知识图谱 ============================== */
(() => {
  const s = newSlide();
  header(s, "04 · 核心技术", "知识图谱：40 万条三元组，条条可溯源");
  statBig(s, M, 1.58, 2.2, "10,417", "位学人档案", { numFs: 28 });
  statBig(s, M + 2.35, 1.58, 2.2, "40 万+", "条知识三元组", { numFs: 28 });
  statBig(s, M + 4.7, 1.58, 2.3, "6 类", "关系（发表 · 刊载于 …）", { numFs: 28 });
  rows(s, [
    { lead: "确定性生成，不调用 LLM", rest: "关系本就是学者库的数据列（发表 / 刊载于 / 任职于…），规则直出三元组，每条带精确原文出处" },
    { lead: "实体对齐", rest: "NFKC 归一 · 简繁与敬称转换 · 人工别名链；跨资料合并同一实体，查询沿别名链解析全部写法" },
    { lead: "关系融合", rest: "同一（源，谓词，目标）合并为一条边并保留全部出处 —— 重复数百次的论文—期刊边不再刷屏" },
    { lead: "规模工程", rest: "筛选下推 SQL 走索引，图统计聚合约 30ms；单次响应边数上限 1,000、默认 300，渲染上限即功能边界" },
  ], M, 2.85, 6.6, 3.5, { spaceAfter: 12 });
  shot(s, 7.5, 1.58, 5.2, 4.35, "特藏展厅 · 知识图谱 —— 实体聚焦 + 原文依据侧栏");
  footnote(s, "LLM 抽取仅用于非结构化语料（公众号文章 / PDF 正文）；学人档案一律确定性生成，杜绝抽取幻觉。", 6.5, M, 6.6);
  s.addNotes("演示引导：打开特藏知识图谱，聚焦「陈嘉庚」，展示跨资料合并的关系边与原文依据侧栏。强调：图谱不调 LLM、纯规则生成，所以敢说「条条可溯源」。");
})();

/* ============================== S10 空间分析 ============================== */
(() => {
  const s = newSlide();
  header(s, "04 · 核心技术", "空间分析：从一次性调研到持续测量");
  s.addText("大赛开放数据 · 空间类数据集规模", { x: M, y: 1.6, w: 6.4, h: 0.3, fontSize: 13, bold: true, color: C.navy, fontFace: F, margin: 0 });
  s.addChart(P.charts.BAR, [{
    name: "记录数",
    labels: ["研讨室预约（条）", "备考联盟登记（条）", "座位预约（条）", "门禁刷卡（次）"],
    values: [17429, 17670, 49466, 165656],
  }], {
    x: M, y: 2.0, w: 6.4, h: 3.85, barDir: "bar",
    chartColors: [C.navy],
    chartArea: { fill: { color: "FFFFFF" } },
    catAxisLabelColor: "4A5A72", catAxisLabelFontSize: 12, catAxisLabelFontFace: F,
    valAxisHidden: true, valGridLine: { style: "none" }, catGridLine: { style: "none" },
    catAxisLineShow: false, valAxisLineShow: false,
    showValue: true, dataLabelPosition: "outEnd", dataLabelColor: C.text, dataLabelFontSize: 12, dataLabelFontFace: F, dataLabelFormatCode: "#,##0",
    showLegend: false, showTitle: false,
  });
  s.addText("来源：import_lib_data.py 导入的空间类数据集（另有 40,000 名读者的到馆频次结构）", { x: M, y: 5.95, w: 6.4, h: 0.3, fontSize: 12, color: C.muted, fontFace: F, margin: 0 });
  rows(s, [
    { lead: "高峰识别", rest: "识别承载全天近半入馆量的高峰时段，给出排班与分时开放建议" },
    { lead: "峰值判定方法", rest: "相对最忙时段的比值判定，不用全天固定百分比 —— 避免真实峰值被静默丢弃" },
    { lead: "秩序损耗量化", rest: "超时签退率 5.8% · 预约未到率 4.5%；使用集中于少数重度读者（人均 94.8 次 / 中位数 24 次）" },
    { lead: "备考专区依据", rest: "17,670 条备考登记中超四成学生重复登记 —— 指向「按学期固定座位」而非时段制的需求缺口" },
  ], 7.35, 1.66, 5.35, 4.6, { spaceAfter: 13 });
  band(s, 6.4, 0.75);
  s.addText("每条洞察附判定阈值与数据依据，管理员可复核；结论为分布级，不针对具体个人。", { x: M, y: 6.58, w: 12.09, h: 0.35, fontSize: 12.5, bold: true, color: C.navySoft, fontFace: F, margin: 0 });
  s.addNotes("峰值判定方法值得展开：早期用「单小时占全天固定百分比」，实测最高峰只有 11.7%，整条洞察被静默丢弃 —— 改为相对最忙时段的比值才可靠。这是真实踩坑。");
})();

/* ============================== S11 馆藏 × 社群 ============================== */
(() => {
  const s = newSlide();
  header(s, "04 · 核心技术", "馆藏分析 × 兴趣社群：让供需与同好都可计算");
  s.addText("馆藏分析 · 管理员", { x: M, y: 1.62, w: 3.9, h: 0.32, fontSize: 14, bold: true, color: C.navy, fontFace: F, margin: 0 });
  statBig(s, M, 2.05, 3.9, "2.64×", "U 类借阅需求占比 ÷ 其馆藏占比（分类级结论）", { numFs: 40 });
  rows(s, [
    { lead: "三类自有洞察", rest: "采购建议 / 闲置盘点 / 编目重复，每条带 evidence 与判定阈值" },
    { lead: "需求侧缺口只读不重算", rest: "分类缺口与热门题名由开放数据导入拥有，页面标注来源" },
  ], M, 3.6, 3.9, 2.6, { leadFs: 13.5, spaceAfter: 12 });
  s.addText("兴趣图谱与学习社群", { x: 4.78, y: 1.62, w: 3.9, h: 0.32, fontSize: 14, bold: true, color: C.navy, fontFace: F, margin: 0 });
  rows(s, [
    { lead: "读者画像向量化", rest: "偏好标签 + 借阅类目 + 推荐关键词 → bge-m3 → 余弦相似度" },
    { lead: "可解释社群", rest: "每个社群锚定一个可命名主题，成员按到主题质心的相似度确定" },
    { lead: "同好边限流", rest: "按相似度降序连边、每人上限 3 条，防止数十人被连成完全图" },
    { lead: "学习伙伴撮合", rest: "阅读推广智能体基于真实馆藏与借阅热度产出荐书文案" },
  ], 4.78, 2.1, 3.9, 4.2, { leadFs: 13.5, spaceAfter: 13 });
  shot(s, 8.95, 1.62, 3.76, 4.65, "兴趣图谱 / 馆藏分析页");
  footnote(s, "借阅与馆藏目录的索书号交集仅 0.8%（不同时期快照）—— 供需结论严格限定在分类级，不断言单本需求。", 6.55);
  s.addNotes("两列各讲一点：馆藏侧强调「谁拥有的洞察谁重算」，需求侧缺口来自开放数据、只读；社群侧强调可解释 —— 每个社群有可命名的主题，不是黑盒聚类。");
})();

/* ============================== S12 AI 解读层 ============================== */
(() => {
  const s = newSlide();
  header(s, "04 · 核心技术", "AI 解读层：三条工程约束管住每一次生成");
  const cons = [
    ["01", "按钮触发 · 绝不自动调用", "一次生成 3–10 秒且真实计费：生成走 POST、读取走 GET；昂贵重算另设管理员门槛与独立配额桶。"],
    ["02", "落库缓存 · 指纹失效", "解读结果以输入事实的哈希为指纹落库；数据一变指纹失配，旧解读自动失效，不会张冠李戴。"],
    ["03", "回填校验 · 剥离编造", "收集输出中出现、而输入事实中不存在的数字并剥离；机制是绊线而非证明，界面明示「可能存在误差」。"],
  ];
  cons.forEach((c, i) => {
    const x = M + i * 4.1, y = 1.7, w = 3.89, h = 3.5;
    card(s, x, y, w, h);
    s.addText(c[0], { x: x + 0.3, y: y + 0.28, w: 1.2, h: 0.5, fontSize: 26, bold: true, color: C.accent, fontFace: F, margin: 0 });
    s.addText(c[1], { x: x + 0.3, y: y + 0.92, w: w - 0.6, h: 0.38, fontSize: 15.5, bold: true, color: C.navy, fontFace: F, margin: 0 });
    s.addText(c[2], { x: x + 0.3, y: y + 1.42, w: w - 0.6, h: 1.85, fontSize: 12.5, color: C.muted, fontFace: F, margin: 0, lineSpacingMultiple: 1.28 });
  });
  band(s, 5.55, 1.0);
  s.addText("适用范围：空间解读（管理员）· 个人阅读画像（读者本人，只用本人数据）—— 事实构建器预先算好常见百分比，供校验比对。", { x: M, y: 5.78, w: 12.09, h: 0.6, fontSize: 12.5, color: "33415A", fontFace: F, margin: 0, lineSpacingMultiple: 1.2 });
  s.addNotes("这一页回答「AI 会不会瞎说」：不让它碰数字；生成有成本所以按钮触发；缓存有指纹所以数据变了不会拿旧解读糊弄；回填校验是最后一道绊线。");
})();

/* ============================== S13 数据边界 ============================== */
(() => {
  const s = newSlide();
  header(s, "05 · 可信与质量", "诚实的数据边界：明确区分「能支持」与「不能支持」");
  rows(s, [
    { lead: "读者标识是匿名占位值", rest: "56,817 行读者数据仅 5,183 个唯一 ID、78% 跨院系复用 —— 个性化与兴趣图谱只能用真实登录用户验证；演示数据由脚本生成，页面如实标注" },
    { lead: "借阅 × 馆藏索书号交集仅 0.8%", rest: "两份数据来自不同时期快照 —— 采购缺口只做分类级结论（如 U 类 2.64×），不断言「某本书需求高」" },
    { lead: "数据为不同时期的历史快照", rest: "座位 2022 · 门禁 2024 · 研讨室 2018 起 —— 只做分布级与累计口径结论，不讨论趋势" },
  ], M, 1.75, 6.9, 4.4, { spaceAfter: 16 });
  card(s, 7.75, 1.75, 4.95, 4.4, { fill: C.surface, shadowOn: false });
  s.addText("对生成内容的三层拦截", { x: 8.05, y: 2.02, w: 4.35, h: 0.32, fontSize: 14.5, bold: true, color: C.navy, fontFace: F, margin: 0 });
  rows(s, [
    { lead: "事实出自数据库查询", rest: "模型不生成任何统计数字" },
    { lead: "输出数字二次校验", rest: "回填剥离输入中不存在的数字" },
    { lead: "引用挂载原文", rest: "每条依据逐字可查、可打开" },
  ], 8.05, 2.55, 4.35, 3.4, { leadFs: 13.5, spaceAfter: 14 });
  band(s, 6.35, 0.8);
  s.addText("降级状态显式标注：重排不可用、搜索 Provider 未配置、附件格式不支持时给出明确提示，绝不静默糊弄。", { x: M, y: 6.54, w: 12.09, h: 0.35, fontSize: 12.5, bold: true, color: C.navySoft, fontFace: F, margin: 0 });
  s.addNotes("这一页是给评委的「信任页」：我们不回避数据的局限，系统里也如实标注。能验证的（书、空间、时间、论文）用真实数据；不能验证的（个性化）明说用演示数据。");
})();

/* ============================== S14 工程质量 ============================== */
(() => {
  const s = newSlide();
  header(s, "05 · 可信与质量", "工程质量：可验证 · 可部署 · 可迁移");
  const stats = [
    ["907", "离线测试全部通过"], ["112", "API 端点"], ["17", "路由模块"],
    ["30", "数据表"], ["16", "前端页面"], ["395MB", "单文件业务库"],
  ];
  stats.forEach((st, i) => {
    statBig(s, M + i * 2.03, 1.68, 1.95, st[0], st[1], { numFs: 30 });
  });
  s.addShape(P.shapes.LINE, { x: M, y: 3.2, w: 12.09, h: 0, line: { color: C.line, width: 0.75 } });
  rows(s, [
    { lead: "幂等导入", rest: "410 万行开放数据可重复运行 —— 学者以规范化姓名、馆藏以 marc_no 为外部键，重跑是更新而非重复插入" },
    { lead: "单机原生部署", rest: "SQLite + 嵌入式 ChromaDB，无需 Docker 与容器；一台服务器承载全部功能，业务库可随规模迁移生产数据库" },
    { lead: "成本可控", rest: "对话走在线 API（deepseek-flash），嵌入与重排全部本地；可整体切换 Ollama 离线运行，零 API 成本" },
    { lead: "降级与防护", rest: "重排降级 · Provider 未配置明确提示 · 游客 IP / 账号分桶限流 · 抓取三层 SSRF 防护 · 未发布内容 404 不泄露存在性" },
  ], M, 3.5, 12.09, 3.3, { spaceAfter: 13 });
  s.addNotes("给技术评委的一页：907 个测试全离线可跑；幂等导入意味着数据管道可反复执行；单机部署 + 本地模型意味着落地成本极低。");
})();

/* ============================== S15 实施路线 ============================== */
(() => {
  const s = newSlide();
  header(s, "05 · 可行性与成效", "实施路线：由点到面的五个阶段");
  s.addText("由点到面、由数据接入到服务闭环 —— 每个阶段有明确交付物，可独立验收。", { x: M, y: 1.58, w: 12.09, h: 0.3, fontSize: 13, color: C.muted, fontFace: F, margin: 0 });
  s.addShape(P.shapes.LINE, { x: 1.0, y: 2.75, w: 11.3, h: 0, line: { color: C.line, width: 1.5 } });
  const phases = [
    ["1", "原型验证", "真实开放数据跑通全链路；离线测试全部通过（已完成）", true],
    ["2", "数据接入", "打通座位 / 研讨室 / 门禁实时数据；教务在籍状态只读同步", false],
    ["3", "试点运行", "知识图谱与空间分析单点深度落地；管理员审核流程常态化", false],
    ["4", "全院服务", "虚拟馆员接入移动端；八阶段服务全量启用", false],
    ["5", "空间闭环", "测量驱动的分时分区开放策略；数字孪生映射", false],
  ];
  phases.forEach((p, i) => {
    const colX = M + i * 2.46, w = 2.25, cx = colX + w / 2;
    s.addShape(P.shapes.OVAL, { x: cx - 0.23, y: 2.52, w: 0.46, h: 0.46, fill: { color: p[3] ? C.accent : C.navy } });
    s.addText(p[0], { x: cx - 0.23, y: 2.52, w: 0.46, h: 0.46, fontSize: 14, bold: true, color: "FFFFFF", align: "center", valign: "middle", fontFace: F, margin: 0 });
    card(s, colX, 3.2, w, 2.3, { fill: p[3] ? C.surface : C.bg });
    s.addText(`第${["一", "二", "三", "四", "五"][i]}阶段${p[3] ? " · 已完成" : ""}`, { x: colX + 0.18, y: 3.4, w: w - 0.36, h: 0.28, fontSize: 11.5, bold: true, color: p[3] ? C.accentDark : C.navySoft, fontFace: F, margin: 0 });
    s.addText(p[1], { x: colX + 0.18, y: 3.72, w: w - 0.36, h: 0.35, fontSize: 15, bold: true, color: C.navy, fontFace: F, margin: 0 });
    s.addText(p[2], { x: colX + 0.18, y: 4.14, w: w - 0.36, h: 1.2, fontSize: 11.5, color: C.muted, fontFace: F, margin: 0, lineSpacingMultiple: 1.22 });
  });
  band(s, 5.9, 0.9);
  s.addText("第一阶段已交付：主要数据集导入完成、分析结论可复核、907 个离线测试全部通过 —— 后续阶段沿既有架构扩展，不推翻重来。", { x: M, y: 6.13, w: 12.09, h: 0.5, fontSize: 12.5, bold: true, color: C.navySoft, fontFace: F, margin: 0, lineSpacingMultiple: 1.2 });
  s.addNotes("路线图强调风险最低：第一阶段已经完成且可验收；二到五阶段只是接数据、扩规模，不需要推翻架构。资源需求：试点期馆内技术人员即可，全院期纳入信息技术部与内容运营岗。");
})();

/* ============================== S16 成效与价值 ============================== */
(() => {
  const s = newSlide();
  header(s, "05 · 可行性与成效", "预期成效：把资源匹配给具体的读者");
  const th = { fill: { color: C.navy }, color: "FFFFFF", bold: true, fontSize: 12.5, valign: "middle" };
  const td = (t, alt) => ({ text: t, options: { fontSize: 12, color: C.text, fill: { color: alt ? C.surface : "FFFFFF" }, valign: "middle" } });
  s.addTable([
    [{ text: "现状问题", options: th }, { text: "目标改善", options: th }],
    [td("座位预约分配不均", 0), td("依据持续测量的分时分区分布，重估冷区功能定位", 0)],
    [td("大量馆藏长期零借阅", 1), td("阅读推广智能体定向荐读，提高闲置馆藏使用率", 1)],
    [td("知识分散在书目 / 规章 / 特藏", 0), td("智能对话 + RAG + 工具调用形成个性化知识路径", 0)],
    [td("兴趣相似读者难以发现", 1), td("兴趣分析支持学习伙伴撮合与个性化社群", 1)],
    [td("读者服务阶段不明确", 0), td("三人格 × 八阶段的全周期服务支持", 0)],
  ], { x: M, y: 1.75, w: 7.55, colW: [3.05, 4.5], rowH: [0.55, 0.72, 0.72, 0.72, 0.72, 0.72], border: { pt: 0.75, color: C.line }, fontFace: F, margin: 0.08 });
  card(s, 8.5, 1.75, 4.2, 4.15, { fill: C.surface, shadowOn: false });
  s.addText("社会价值", { x: 8.8, y: 2.02, w: 3.6, h: 0.32, fontSize: 14.5, bold: true, color: C.navy, fontFace: F, margin: 0 });
  rows(s, [
    { lead: "知识资产", rest: "学人关系可计算、可检索、可引用" },
    { lead: "校友延续", rest: "毕业由关系终止转变为服务关系转换" },
    { lead: "育人资源", rest: "学术脉络可检索、可追溯" },
  ], 8.8, 2.55, 3.6, 3.1, { leadFs: 13.5, spaceAfter: 14 });
  band(s, 6.2, 0.85);
  s.addText("可推广：不依赖特定厂商 API · 标准表结构对接 · 本地模型可整体离线 · 馆内已有服务仅增加数据接口与智能入口。", { x: M, y: 6.41, w: 12.09, h: 0.4, fontSize: 12.5, bold: true, color: C.navySoft, fontFace: F, margin: 0 });
  s.addNotes("成效表逐行对应第 4 页的三个问题 + 社群与阶段化 —— 首尾呼应。社会价值提炼三条：知识资产、校友延续、育人资源可追溯。");
})();

/* ============================== S17 结语 ============================== */
(() => {
  const s = newSlide(true);
  constellation(s, [
    [9.6, 4.9, 0.2], [10.8, 4.4, 0.15], [12.1, 4.95, 0.22], [10.5, 5.6, 0.26],
    [11.9, 6.1, 0.15], [9.9, 6.3, 0.14],
  ], [[0, 1], [1, 2], [0, 3], [2, 3], [3, 4], [3, 5], [2, 4]], { accentIdx: 3 });
  s.addShape(P.shapes.RECTANGLE, { x: M, y: 0.66, w: 0.12, h: 0.12, fill: { color: C.accent } });
  s.addText("结语", { x: M + 0.24, y: 0.57, w: 3, h: 0.3, fontSize: 12.5, bold: true, color: C.onDarkMuted, charSpacing: 1.5, fontFace: F, margin: 0, valign: "middle" });
  s.addText([
    { text: "图书馆的竞争力，正从「拥有多少资源」", options: { breakLine: true } },
    { text: "转向「为具体读者提供具体的服务」。", options: {} },
  ], { x: M, y: 2.15, w: 8.0, h: 1.7, fontSize: 27, bold: true, color: C.onDark, fontFace: F, margin: 0, lineSpacingMultiple: 1.35 });
  s.addText("让每一条结论有出处，让每一位读者被看见 —— 这是我们对 2030 年嘉庚学院图书馆的回答。", { x: M, y: 4.1, w: 7.6, h: 0.4, fontSize: 14.5, color: C.onDarkSub, fontFace: F, margin: 0 });
  s.addText("谢谢聆听 · 恳请指正", { x: M, y: 5.3, w: 7, h: 0.5, fontSize: 20, bold: true, color: C.accent, fontFace: F, margin: 0 });
  s.addText("附：系统现场演示 —— 智能对话 · 知识图谱 · 空间与馆藏分析", { x: M, y: 5.95, w: 7.6, h: 0.32, fontSize: 12.5, color: C.onDarkMuted, fontFace: F, margin: 0 });
  s.addNotes("收尾回到题眼：资源与读者的精确匹配能力。停顿一拍，致谢，然后进入现场演示环节。");
})();

P.writeFile({ fileName: "D:/03_Workspace/ai-library-ollama/presentation/AI智慧图书馆-比赛演示.pptx" }).then((f) => console.log("written:", f));
