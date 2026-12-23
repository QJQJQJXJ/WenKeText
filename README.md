# WenKeText｜文科拾引

**机器省钱，人省事。** 把知网 PDF 喂给 AI 之前，先用它处理一遍：双栏不串行、引用能对上原刊页码、脚注不混进正文——少烧模型额度，少对页码到眼花。

毕业神器：提取出的 AI 阅读包是纯文本 Markdown，任何 AI 工具都能秒读文献、句句可溯源；整包拷走就是可迁移的个人知识库，不绑定任何平台。

> **Windows 用户直接下载，双击即用，无需安装 Python，论文不上传、纯本地运行：**
>
> ### [⬇ 下载 WenKeText.exe（v0.6.0）](https://github.com/QJQJQJXJ/WenKeText/releases/tag/v0.6.0)
>
> macOS / Linux 用户：见下方「macOS / Linux」一节（源码运行，或下载 Actions 自动构建的版本）。


面向人文社科研究者的知网 PDF 批量提取与引文溯源工具。

把知网下载的 PDF 喂给大模型之前，先解决几个最容易出错的问题：双栏排版被读串行、页码对不上、脚注混进正文、引用回不到原文出处。WenKeText 批量提取 PDF 文本，并为每段内容保留引用锚点，方便核对引文、回查原文。

## macOS / Linux

源码运行（图形界面）：

```bash
python3 -m venv .venv
./.venv/bin/python -m pip install -r requirements.txt
./.venv/bin/python gui.py
```

只用命令行提取：把 PDF 放进 `papers/`，运行 `./.venv/bin/python extract.py`。

不想装 Python：仓库的 Actions 会自动构建 macOS / Linux 版（`Build desktop apps` 工作流的 Artifacts）。macOS 版未经 Apple 签名，首次打开需右键 → 打开，或在「系统设置 → 隐私与安全性」里允许。

## 功能特点

- 批量递归提取 PDF，纯本地离线运行
- 双栏自动重排、中文断行修复、脚注分区
- 原刊页码连续性校验 + 永久稳定文献编号（doc_registry.json）
- 自动去重、异常文件隔离、一键生成 AI 阅读包与引用索引
- 人类可读引用标签（如「（《论文简称》，第98页）」）+ 原句定位表，机器锚点保留供精确溯源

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

两个实测批次（口径分开标注，避免混淆）：

| 批次 | 项目 | 结果 |
| --- | --- | --- |
| 页码识别批次（v4.1） | 原刊页码直接识别 | 23/23 页 |
| 页码识别批次（v4.1） | 批量提取耗时 | 0.59 秒 |
| GUI 批次（v0.5.0） | 5 篇论文、55 页、2241 个文本块 | 耗时 1.16 秒 |

从 v1 到 v4.1 的主要迭代方向：双栏阅读顺序、页码锚点识别、脚注与正文分离、异常文档（空白、纯扫描、乱码）的识别与提示。

## 接下来计划

- v4.2 补丁已修复 4 个已知问题（原 Issues #1–#4）：空白/扫描/乱码文档区分、乱码控制字符检测、输出目录同秒冲突、8 万字符分包预算与超长单页切分，并配有自动化回归测试
- 桌面可视化版已发布（见 Releases 的 Windows .exe）；源码运行：`python gui.py`，打包配置见 `WenKeText.spec`

## 测试

```bash
python -m unittest discover -s tests -v
```

5 条回归测试覆盖空白/扫描/乱码分类、异常控制字符检测、输出目录防冲突、分包预算与超长单页切分。

## 开发复盘

三个真实案例记录了这个工具如何从一次性脚本演进为可观测、可维护的产品：原刊页码的可信度分层、1121 个正文字符误删的量化回归、1297 个异常字符漏报的质量预警。见 [docs/case-study.md](docs/case-study.md)。

![WenKeText GUI 实测截图](docs/gui-demo.png)

## 说明

本工具只处理使用者合法获取的文献，仅供个人研究使用；提取结果的引文核对请以原文为准。
