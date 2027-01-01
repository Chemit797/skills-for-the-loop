# logs/ — 实验与事件日志

原始回执与台账对账、多时区客观事件时间线与日报/周报摘编

```text
logs/
├── objective-timeline-digest        [自研]   +scripts 按产物时间戳对齐多时区事件线，输出客观日报/周报
└── receipt-and-run-reconciler       [自研]   +scripts 原始回执与台账对账，分离上传/盲评/出分/取消与本地分
```

## 按需安装

```bash
python scripts/install.py --module logs --target <your-project>/.agents/skills
# 或单装一个 Skill：
python scripts/install.py --skill objective-timeline-digest --target <your-project>/.agents/skills
```
