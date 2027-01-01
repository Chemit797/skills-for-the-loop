# code/ — 代码工程与执行

陌生仓库接手、可复现清单、长作业续跑、并发防冲突锁、提交终检与远端执行

```text
code/
├── agentic-kaggle-skill             [存量收编] +scripts Kaggle 原生赛事 CLI、Notebook、Dataset 与提交流程
├── colab-hub                        [存量收编] +scripts 远程 ColabWatch Hub GPU 作业提交、监控与产物回收
├── long-job-recovery                [自研]   +scripts 长作业验活、盘点完好分片、记录停止来源并生成增量续跑清单
├── multi-agent-workspace-guard      [自研]   +scripts 多 Agent 原子预占 ID、文件读写租约与单一收尾锁
├── remote-codex-account-reconnect   [存量收编]          诊断与重连远端 SSH 上切换账号后的 Codex 服务
├── remote-codex-provider-switch     [存量收编] +scripts 无损切换本地或远端 Agent 的供应商与 API 配置
├── repo-quickstart-onboard          [自研]   +scripts 扫描陌生开源/基线仓库真实入口、依赖与废弃脚本并冒烟
├── repro-and-run-manifest           [自研]   +scripts 将产物绑定到代码树 SHA-256、配置/种子与输入摘要并校验漂移
├── review-agent                     [存量收编]          只读、缺陷优先的代码变更审查
└── submission-preflight-packer      [自研]   +scripts 提交包格式/NaN/轴序/零真值终检与独立备份恢复核验
```

## 按需安装

```bash
python scripts/install.py --module code --target <your-project>/.agents/skills
# 或单装一个 Skill：
python scripts/install.py --skill agentic-kaggle-skill --target <your-project>/.agents/skills
```
