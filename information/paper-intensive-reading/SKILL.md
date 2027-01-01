---
name: paper-intensive-reading
description: Only trigger Mode A (Generate guides) when the user explicitly types the slash command `/paper-intensive-reading`. Trigger Mode B (Log memory) proactively and automatically when the user is in an active reading session and discusses key claims, insights, or conclusions that are worth remembering. The user does not need to type a command for Mode B.
metadata:
  origin: imported
---

# `paper-intensive-reading` Skill

本 Skill 旨在通过固定模板产出结构化精读文档，并维护阅读过程中的记忆账本。不包含任何盘问或质询逻辑。

## 模式A：生成精读引导版（GENERATE）
当用户提供装有PDF文献的文件夹并说明其研究目的（“灵魂”）时触发。
1. **检查“灵魂”完整性**：必须包含“研究目的与边界”、“各论文角色标签”、“验证标准/成功标志”。信息缺失时必须反问补全，严禁自行瞎猜。
2. **强制深读**：对每篇PDF必须阅读Methods和补充材料（Supplementary），严禁仅凭摘要编写内容。
3. **质检关（摘要翻译）**：在深读Methods前，完整翻译中英对照摘要。若发现论文与目的关联弱，须在输出中明确指出。
4. **真实性约束（最高优先级，不可妥协）**：所有具体细节（函数名、参数、阈值、出处等）必须有原文或参考链接依据。无依据的空白必须明确标注“原文未明确，需进一步确认”，绝不能用看似合理的内容编造填补。
5. **按模板产出**：严格依据 `guide-template.md` 生成 `<论文简称>_精读.md`（每篇必备），以及可选的 `_背景说明.md` 和 `_综合方案.md`。风格要求清晰准确深入浅出。

## 模式B：记录到阅读记忆账本（LOG）
当用户在阅读过程中提出关键论点并要求记录时触发。
1. **记录提取**：依据 `memory-schema.md` 规定的5个字段结构，将关键论点整理为标准记录。
2. **拒绝脑补性质**：对论点的性质若不确定，必须反问用户确认或标注“性质待确认”，不能随便认定。
3. **追加写入**：将记录追加写入研究动机对应的 `_记忆账本.md` 中，不要新建多个零散文件。

> 注：详细输出格式请严格参照本 Skill 目录下的配套文件 `guide-template.md` 与 `memory-schema.md`。
