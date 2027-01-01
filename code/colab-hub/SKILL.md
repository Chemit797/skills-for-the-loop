---
name: colab-hub
description: Remote ColabWatch Hub GPU job client. Activate when the user invokes /colab-hub or asks to check remote ColabWatch Hub CU balance, submit a script/project/notebook to the ColabWatch Hub server, check remote GPU job progress/logs, or download completed training results back to the local workspace.
metadata:
  origin: imported
---

# ColabWatch Hub — 远程 GPU 算力调度客户端技能

本技能通过零依赖 Python 3 客户端将本地脚本、项目目录或 Jupyter Notebook 提交至团队共享的 **ColabWatch Hub** 工作台，自动完成排队抢卡、GPU 运行、进度监控与结果拉回。

客户端脚本位于本 `SKILL.md` 同级的 `scripts/colab_hub_cli.py`（即 `<skillDir>/scripts/colab_hub_cli.py`），**无需安装任何第三方 Python 包**：

```bash
python "<skillDir>/scripts/colab_hub_cli.py" <command> [options]
```
*(macOS / Linux 若无 `python` 命令请使用 `python3`)*

---

## 首次配置（每个同事仅需执行一次）

如果运行 `overview` 提示缺少服务器地址或 API Key，请向用户询问其在 Web 工作台生成的个人 `API Key`（`cwh_...`），然后执行：

```bash
python "<skillDir>/scripts/colab_hub_cli.py" config \
  --url "http://$COLAB_HUB_HOST:8788" \
  --api-key "cwh_你的个人密钥"
```

配置会保存在本机 `~/.colab-hub/config.json`（也可通过环境变量 `COLAB_HUB_URL` 与 `COLAB_HUB_API_KEY` 覆盖）。**切勿在回复中回显完整 API Key。**

---

## 常用工作流

### 1. 查看账号剩余 CU、当前排队与运行状态
```bash
python "<skillDir>/scripts/colab_hub_cli.py" overview --json
```

### 2. 提交训练脚本 / 整个项目文件夹 / `.zip` / `.ipynb` Notebook
- 远程脚本把需要回传的模型权重、指标、图表等文件写入环境变量 `$COLAB_HUB_OUTPUT_DIR`（默认 `/content/outputs`），任务结束后会自动打包拉回服务器。
- 直接传本地**文件夹路径**会自动打成 `.zip`（自动忽略 `.git`、`__pycache__`、`.venv`、`node_modules`）。
- 在代码中打印 `PROGRESS: 45%` 或使用 `tqdm`，工作台网页会实时更新百分比进度条。

```bash
# 异步提交（立即返回 job_id，不阻塞对话）
python "<skillDir>/scripts/colab_hub_cli.py" submit "./train.py" \
  --project "my-project" \
  --name "exp-01" \
  --gpus "G4,H100,A100,L4,T4" \
  --entrypoint "python train.py --epochs 5" \
  --pip "transformers,datasets" \
  --json

# 提交整个目录并阻塞等待跑完，自动把结果下载解压到本地目录
python "<skillDir>/scripts/colab_hub_cli.py" submit "./my_project_dir" \
  --project "my-project" \
  --entrypoint "python main.py" \
  --gpus "A100,L4,T4" \
  --wait \
  --download "./results/exp-01"
```

### 3. 查询任务列表、进度、实时日志或取消任务
```bash
python "<skillDir>/scripts/colab_hub_cli.py" jobs --json
python "<skillDir>/scripts/colab_hub_cli.py" status <job_id> --json
python "<skillDir>/scripts/colab_hub_cli.py" logs <job_id>
python "<skillDir>/scripts/colab_hub_cli.py" cancel <job_id>
```

### 4. 下载已完成的结果到本地工作区
```bash
# 下载全部产物并自动解压到本地目录
python "<skillDir>/scripts/colab_hub_cli.py" download <job_id> --out "./results/<job_id>" --json

# 仅下载产物压缩包中的单个文件
python "<skillDir>/scripts/colab_hub_cli.py" download <job_id> --file "training_metrics.json" --out "./results"
```

---

## 安全与使用规范
1. **切勿泄露密钥**：绝不在聊天输出或提交代码中明文打印完整 `cwh_...` API Key。
2. **按需选卡省 CU**：调试与小实验优先指定 `--gpus L4,T4`；大模型训练再指定 `G4,H100,A100`。
3. **汇报清晰**：向用户简明总结剩余 CU、`job_id`、当前状态与进度、分配的 GPU 以及已下载到本地的结果文件路径。
