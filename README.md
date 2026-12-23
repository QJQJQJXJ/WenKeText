# WenKeText

面向人文社科研究者的知网 PDF 批量提取与引文溯源工具。

把知网下载的 PDF 喂给大模型之前，先解决几个最容易出错的问题：双栏排版被读串行、页码对不上、脚注混进正文、引用回不到原文出处。WenKeText 批量提取 PDF 文本，并为每段内容保留引用锚点，方便核对引文、回查原文。

## 功能特点

- 批量递归提取 PDF，纯本地离线运行
- 双栏自动重排、中文断行修复、脚注分区
- 原刊页码连续性校验 + 永久稳定文献编号（doc_registry.json）
- 自动去重、异常文件隔离、一键生成 AI 阅读包与引用索引

## 快速开始

把待处理的 PDF 放进 `papers/`（可含子目录），提取结果输出到 `outputs/`。这两个目录已被 `.gitignore` 排除，论文原文和提取结果不会被提交到仓库。

Windows（PowerShell）：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe extract.py
```

macOS / Linux：

```bash
python3 -m venv .venv
./.venv/bin/python -m pip install -r requirements.txt
./.venv/bin/python extract.py
```

## 迭代记录

当前版本 v4.1，实测数据：

| 项目 | 结果 |
| --- | --- |
| 批量提取耗时 | 0.59 秒 |
| 页码识别 | 23/23 |

从 v1 到 v4.1 的主要迭代方向：双栏阅读顺序、页码锚点识别、脚注与正文分离、异常文档（空白、纯扫描、乱码）的识别与提示。

## 接下来计划

- v4.1 补丁：修复已知的 4 个隐藏问题（见 Issues）——空白/扫描/乱码文档区分、乱码控制字符检测、输出目录同秒冲突、8 万字符分包预算与超长单页切分
- v5：可视化界面

## 开发复盘

三个真实案例记录了这个工具如何从一次性脚本演进为可观测、可维护的产品：原刊页码的可信度分层、1121 个正文字符误删的量化回归、1297 个异常字符漏报的质量预警。见 [docs/case-study.md](docs/case-study.md)。

![WenKeText GUI 实测截图](docs/gui-demo.png)

## 说明

本工具只处理使用者合法获取的文献，仅供个人研究使用；提取结果的引文核对请以原文为准。
