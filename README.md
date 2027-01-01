# Skills for the Loop

按 10 个科研工作流模块分类的独立 Skill 库：共 **71 个独立 Skill**（自研 31 · 外部精选 11 · 存量收编 29）。
每个 Skill 可单独安装到任意科研项目，不绑定特定赛题、目录或看板。

```text
skills-for-the-loop/
├── information/ (9)  信息获取与核验
│   ├── alphaxiv                         [存量收编] 检索与阅读 alphaXiv 论文讨论与摘要
│   ├── deepxiv                          [存量收编] 抓取与整理 arXiv/deepXiv 论文结构化内容
│   ├── literature-download              [存量收编] 按 DOI / BibTeX / 书单批量下载论文 PDF
│   ├── multi-source-intel-harvester     [自研] 多源搜集 GitHub/博客/榜单说明/讨论贴并去重初筛
│   ├── openalex                         [存量收编] 通过 OpenAlex 检索论文元数据、引用与作者
│   ├── paper-intensive-reading          [存量收编] 生成论文精读导读并沉淀关键结论卡片
│   ├── research-roundup                 [存量收编] 多源资料逐条核实说法、评证据等级与团队分工交接
│   ├── source-watch-diff                [自研] 对比两版来源快照，识别真改动与临时不可达
│   └── task-rule-extractor              [自研] 从赛题或课题规则提取目标、公式、时区截止与禁区
├── data/ (6)  数据治理与探查
│   ├── anndata-ops                      [外部精选] AnnData (.h5ad/Zarr) 读写、backed 模式与基因轴对齐规范
│   ├── dataset-profiler-catalog         [自研] 盘点目录与表格，生成字段字典、SHA-256 清单与别名消歧
│   ├── h5ad-web-explorer                [自研] 流式读取 .h5ad/.npz/.csv，生成零后端单文件交互探查网页
│   ├── leakage-and-split-auditor        [自研] 审计训练/验证切分的实体重叠、派生泄漏与双向配对伪重复
│   ├── measurement-sanity-check         [自研] 开训前体检单位/尺度/掩码，跑零效应、打乱与均值基线
│   └── scanpy-qc-workflow               [外部精选] 单细胞 QC、归一化、HVG、PCA/UMAP 与去伪重复 pseudobulk
├── logs/ (2)  实验与事件日志
│   ├── objective-timeline-digest        [自研] 按产物时间戳对齐多时区事件线，输出客观日报/周报
│   └── receipt-and-run-reconciler       [自研] 原始回执与台账对账，分离上传/盲评/出分/取消与本地分
├── memory/ (6)  记忆沉淀与接力
│   ├── compound-knowledge               [外部精选] 按「症状→根因→否决→规则→反例」沉淀复用知识卡
│   ├── context-handoff                  [自研] 生成一页有界跨会话/跨模型接力单，禁止倾倒原始长对话
│   ├── experiment-lineage               [自研] 通用实验谱系 JSONL 账本（父子改动、同口径涨跌与防重）
│   ├── kaggle-experience                [存量收编] 只读检索本地竞赛案例库（支持环境变量配置路径）
│   ├── memory-bank                      [外部精选] 初始化零数据库分层 Markdown Memory Bank 持久状态
│   └── research-wiki                    [存量收编] 持续维护课题领域 Markdown 知识库与增量词条
├── analysis/ (12)  问题分析与质询
│   ├── failure-and-bottleneck-triage    [自研] 分诊未启动/阻塞/测量伪影/bug/欠拟合/真阴性与最小对照
│   ├── first-principles                 [外部精选] 第一性原理拆解：质疑前提、剥离类比、隔离硬约束并重构方案
│   ├── kill-argument                    [存量收编] 定向攻击核心论点，寻找致命反驳与脆弱前提
│   ├── math-research                    [存量收编] 复杂数学命题证明发现、修复、反例构造与简化
│   ├── math-research-activator          [存量收编] 从数学原理、证明思路与反例启发新 AI 算子与架构
│   ├── ml-math                          [存量收编] ML 公式推导、梯度/损失审计与公式-代码对齐检查
│   ├── paper-claim-audit                [存量收编] 逐条核验论文主张与实验表格、图表证据是否闭环
│   ├── peer-review                      [外部精选] 按顶刊标准核查主张-证据一致、方法统计与可复现缺陷
│   ├── red-team-audit                   [自研] 结论红队打假：抓整包差冒充单组件因果、时间线倒推与偷换口径
│   ├── scientific-critical-thinking     [外部精选] 筛查混杂偏倚、伪重复、选择偏差与过度因果外推
│   ├── statistical-analysis             [外部精选] 假设检验前提核查、效应量、bootstrap CI 与多重检验校正
│   └── sympy                            [存量收编] SymPy 精确符号计算、方程求解与 LaTeX/代码转换
├── decision/ (9)  创意构思与决策
│   ├── ablation-planner                 [存量收编] 审稿人视角设计组件/超参/替代方案消融矩阵与优先级
│   ├── creative-thinking-for-research   [存量收编] 用组合创新、类比迁移与约束反转启发新思路
│   ├── dse-loop                         [存量收编] 有界预算下的设计空间探索与收敛循环
│   ├── grill-me                         [外部精选] 开跑前苏格拉底式逐题拷问隐含假设、边界与退路
│   ├── hypothesis-generation            [外部精选] 构建可证伪竞争假说、正负对照与 Anti-HARKing 预注册
│   ├── ideation                         [存量收编] 多角色发散与收敛式长程研究方案构思
│   ├── novelty-assessment               [存量收编] 多轮文献检索与严苛审稿视角评估研究想法创新性
│   ├── pre-mortem                       [外部精选] Gary Klein 事前验尸：假设失败倒推数据/指标/算力死因
│   └── quota-and-endgame-planner        [自研] 倒排剩余完整实验轮数、配额分配、终盘冻结线与五门授权解耦
├── code/ (10)  代码工程与执行
│   ├── agentic-kaggle-skill             [存量收编] Kaggle 原生赛事 CLI、Notebook、Dataset 与提交流程
│   ├── colab-hub                        [存量收编] 远程 ColabWatch Hub GPU 作业提交、监控与产物回收
│   ├── long-job-recovery                [自研] 长作业验活、盘点完好分片、记录停止来源并生成增量续跑清单
│   ├── multi-agent-workspace-guard      [自研] 多 Agent 原子预占 ID、文件读写租约与单一收尾锁
│   ├── remote-codex-account-reconnect   [存量收编] 诊断与重连远端 SSH 上切换账号后的 Codex 服务
│   ├── remote-codex-provider-switch     [存量收编] 无损切换本地或远端 Agent 的供应商与 API 配置
│   ├── repo-quickstart-onboard          [自研] 扫描陌生开源/基线仓库真实入口、依赖与废弃脚本并冒烟
│   ├── repro-and-run-manifest           [自研] 将产物绑定到代码树 SHA-256、配置/种子与输入摘要并校验漂移
│   ├── review-agent                     [存量收编] 只读、缺陷优先的代码变更审查
│   └── submission-preflight-packer      [自研] 提交包格式/NaN/轴序/零真值终检与独立备份恢复核验
├── evaluation/ (7)  评估校准与复盘
│   ├── evaluator-noise-calibrator       [自研] 测多随机种子噪声底线，校准筛错/头部排序/增量 MAE（A-D 分级）
│   ├── isolated-eval-runner             [自研] public_blind 闭卷推理、访问审计盖章 GREEN/RED 与接口文档生成
│   ├── leaderboard-score-reconciler     [自研] 从原始快照重算未舍入分差、并列排名与多板加权总分
│   ├── leakfree-vault-splitter          [自研] 按实体/研究血缘切分 Dev/OOD/Locked 真值库与 12 项隔离审计
│   ├── official-metric-parity           [自研] 1:1 复刻官方指标，跑手算样例、锚点与无定义边界测试
│   ├── paired-slice-decomposer          [自研] 配对四象限「救回/丢失/共命中升降」分解、表达式切片与最差组报警
│   └── project-retrospective            [自研] 隔离事后视角对照事前决策，按事实/解释/建议提炼带反例复盘
├── file-structure/ (4)  项目目录与卫生
│   ├── doc-and-context-trimmer          [自研] 检测臃肿 AGENTS/RUNBOOK，将动态状态剥离到 CURRENT.md
│   ├── research-project-scaffold        [自研] 一键生成 minimal/competition/paper 三档标准目录与精简 AGENTS.md
│   ├── skill-creator                    [存量收编] 创建、修改与校验标准 Agent Skill 的元工具
│   └── workspace-lint-auditor           [自研] 巡检 Markdown 重号、断链、缺字段、超大文件与保护文件摘要
└── dashboard/ (6)  看板与科研可视化
    ├── eval-diagnostic-plots            [自研] 生成排序反转散点图、多指标涨跌热力图与消融瀑布图（SVG+HTML）
    ├── math-modeling-figure             [存量收编] 数学建模与统计分析图表模板与样式检查工具
    ├── nature-figure                    [存量收编] 顶刊级多面板科研图表布局、配色与导出规范
    ├── project-board-generator          [自研] 扫描 Markdown/JSON 实验记录，生成零依赖离线 HTML 看板
    ├── sciplot                          [存量收编] Python 学术统计与论文插图标准绘图工作流
    └── tikz-scientific-figures          [存量收编] LaTeX / TikZ 矢量架构图与科研原理图绘制
```

## 快速使用

```bash
# 查看全部模块与 Skill
python scripts/install.py --list

# 按模块安装到任意项目
python scripts/install.py --module evaluation --target <project>/.agents/skills

# 按需单装几个 Skill
python scripts/install.py --skill h5ad-web-explorer --skill leakfree-vault-splitter --target <project>/.agents/skills

# 运行全库结构、脱敏与脚本校验
python scripts/verify_library.py
```

## 说明

- 目录名直接对应工作流 10 个模块，后续有新 Skill 直接放入对应 `<module>/<skill-name>/` 即可。
- 本仓库采用 [MIT 许可](LICENSE)，外部精选与存量收编来源见 [NOTICE.md](NOTICE.md)。
- 旧版 4 模块档案已通过 Git 标签 `legacy-v1-archive` 留档。
