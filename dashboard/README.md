# dashboard/ — 看板与科研可视化

零依赖离线项目看板、评估诊断出图与顶刊/LaTeX/学术统计绘图

```text
dashboard/
├── eval-diagnostic-plots            [自研]   +scripts 生成排序反转散点图、多指标涨跌热力图与消融瀑布图（SVG+HTML）
├── math-modeling-figure             [存量收编] +scripts 数学建模与统计分析图表模板与样式检查工具
├── nature-figure                    [存量收编]          顶刊级多面板科研图表布局、配色与导出规范
├── project-board-generator          [自研]   +scripts 扫描 Markdown/JSON 实验记录，生成零依赖离线 HTML 看板
├── sciplot                          [存量收编]          Python 学术统计与论文插图标准绘图工作流
└── tikz-scientific-figures          [存量收编] +scripts LaTeX / TikZ 矢量架构图与科研原理图绘制
```

## 按需安装

```bash
python scripts/install.py --module dashboard --target <your-project>/.agents/skills
# 或单装一个 Skill：
python scripts/install.py --skill eval-diagnostic-plots --target <your-project>/.agents/skills
```
