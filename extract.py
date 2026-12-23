import fitz  # PyMuPDF
import hashlib
import json
import re
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

# 每个合集包的最大字符数（默认 80,000 字符）
MAX_BUNDLE_CHARS = 80_000


def compute_file_hash(file_path: Path) -> str:
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def load_or_update_registry(registry_path: Path, pdf_files: list[Path], base_dir: Path):
    """持久化文献编号表 + 自动去重（支持子目录相对路径展示）"""
    if registry_path.exists():
        registry = json.loads(registry_path.read_text(encoding="utf-8"))
    else:
        registry = {"next_id": 1, "by_hash": {}}

    seen_hashes = {}
    unique_items = []
    duplicates = []
    failed_hash = []

    for pdf in pdf_files:
        rel_name = str(pdf.relative_to(base_dir))
        try:
            f_hash = compute_file_hash(pdf)
        except Exception as e:
            failed_hash.append({"file": rel_name, "reason": f"读取文件失败: {e}"})
            continue

        if f_hash not in registry["by_hash"]:
            doc_id = f"D{registry['next_id']:03d}"
            registry["next_id"] += 1
            registry["by_hash"][f_hash] = {
                "doc_id": doc_id,
                "first_seen_name": rel_name,
            }
        doc_id = registry["by_hash"][f_hash]["doc_id"]

        if f_hash in seen_hashes:
            duplicates.append({
                "doc_id": doc_id,
                "skipped_file": rel_name,
                "kept_file": seen_hashes[f_hash],
            })
            continue

        seen_hashes[f_hash] = rel_name
        unique_items.append((pdf, doc_id, rel_name))

    registry_path.parent.mkdir(parents=True, exist_ok=True)
    registry_path.write_text(
        json.dumps(registry, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return unique_items, duplicates, failed_hash


def clean_text(text: str) -> str:
    text = re.sub(r"(?<=[\u4e00-\u9fa5])\s+(?=[\u4e00-\u9fa5])", "", text)
    text = re.sub(r"(?<![。！？；：”’）】])\n(?=[\u4e00-\u9fa5a-zA-Z“（【])", "", text)
    return text.strip()


CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
GARBLED_CHAR_RE = re.compile(r"[\ufffd\ue000-\uf8ff]")


def detect_garbled_ratio(text: str) -> tuple[int, float]:
    """检测疑似乱码字符数量与占比：替换符、私有区字符与异常控制字符（Issue #2，
    排除正常制表符 \t、换行 \n、回车 \r）。"""
    if not text:
        return 0, 0.0
    garbled = len(GARBLED_CHAR_RE.findall(text)) + len(CONTROL_CHAR_RE.findall(text))
    return garbled, garbled / len(text)


def detect_neighbor_article_warnings(page_texts: list[str], pdf_pages: int) -> list[str]:
    """针对首尾页检测疑似混入相邻论文的具体页面"""
    warnings = []
    if pdf_pages < 2:
        return warnings

    last_page_markers = ["摘 要", "摘要：", "关键词：", "中图分类号", "收稿日期", "作者简介"]
    last_text = page_texts[-1]
    hit_last = [m for m in last_page_markers if m in last_text]
    if len(hit_last) >= 2:
        warnings.append(
            f"PDF 第 {pdf_pages} 页（末页）疑似混入下一篇论文开头（命中特征词：{'、'.join(hit_last)}）"
        )
    elif len(hit_last) == 1 and "作者简介" not in hit_last:
        warnings.append(
            f"PDF 第 {pdf_pages} 页（末页）存在疑似新论文特征词「{hit_last[0]}」，建议核对"
        )

    first_text = page_texts[0]
    if "（责任编辑" in first_text or "责任编辑：" in first_text:
        if "摘要" in first_text or "关键词" in first_text:
            warnings.append("PDF 第 1 页同时出现「责任编辑」与「摘要/关键词」，疑似夹带上一篇论文结尾")

    return warnings


def extract_pure_page_candidates(lines: list, page_height: float) -> list:
    candidates = []
    for x0, y0, x1, y1, text in lines:
        t = text.strip()
        if not t or len(t) > 12:
            continue
        if not (y0 < page_height * 0.10 or y1 > page_height * 0.90):
            continue
        cleaned = re.sub(r"^[·•—\-–\[\]\(\)\s]+|[·•—\-–\[\]\(\)\s]+$", "", t)
        if re.fullmatch(r"\d{1,4}", cleaned):
            num = int(cleaned)
            if not (1900 <= num <= 2035):
                candidates.append((num, round(y0, 1), round(x0, 1), t))
    return candidates


def solve_journal_pages(all_page_candidates: list[list]) -> list[dict]:
    offsets = Counter()
    for idx, cands in enumerate(all_page_candidates):
        seen_nums = set()
        for num, _, _, _ in cands:
            if num not in seen_nums:
                offsets[num - idx] += 1
                seen_nums.add(num)

    total_pages = len(all_page_candidates)
    best_offset, best_count = offsets.most_common(1)[0] if offsets else (None, 0)
    reliable = best_offset is not None and best_count >= max(2, int(total_pages * 0.4))

    results = []
    for idx, cands in enumerate(all_page_candidates):
        if reliable:
            expected = best_offset + idx
            exact_hit = any(num == expected for num, _, _, _ in cands)
            results.append({
                "journal_page": str(expected),
                "status": "verified" if exact_hit else "inferred",
            })
        else:
            results.append({
                "journal_page": None,
                "status": "needs_review",
            })
    return results


def parse_page_once(page):
    flags = fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES
    data = page.get_text("dict", flags=flags)

    parsed_blocks = []
    edge_lines = []
    page_font_counter = Counter()

    for b in data.get("blocks", []):
        if b.get("type") != 0:
            continue
        block_lines_text = []
        block_font_counter = Counter()

        for line in b.get("lines", []):
            span_texts = []
            for span in line.get("spans", []):
                st = span.get("text", "")
                span_texts.append(st)
                slen = len(st.strip())
                if slen > 0:
                    fsize = round(span.get("size", 0), 1)
                    block_font_counter[fsize] += slen
                    page_font_counter[fsize] += slen
            line_text = "".join(span_texts)
            block_lines_text.append(line_text)
            lx0, ly0, lx1, ly1 = line["bbox"]
            edge_lines.append((lx0, ly0, lx1, ly1, line_text))

        full_block_text = "\n".join(block_lines_text).strip()
        if not full_block_text:
            continue

        dominant_size = (
            block_font_counter.most_common(1)[0][0] if block_font_counter else 0.0
        )
        parsed_blocks.append({
            "bbox": [round(v, 1) for v in b["bbox"]],
            "raw_text": full_block_text,
            "font_size": dominant_size,
        })

    return parsed_blocks, edge_lines, page_font_counter


def is_footnote_block(text: str, y0: float, page_h: float, font_size: float, body_size: float) -> bool:
    if y0 < page_h * 0.45:
        return False
    smaller_font = body_size > 0 and font_size > 0 and font_size <= body_size - 0.8
    note_prefix = bool(
        re.match(r"^([①②③④⑤⑥⑦⑧⑨⑩]|\[\d+\]|（\d+）|\(\d+\))\s*", text.strip())
    )
    return smaller_font and note_prefix


def sort_two_column(blocks, page_w):
    mid_x = page_w / 2
    left_col = [
        b for b in blocks if (b["bbox"][0] + b["bbox"][2]) / 2 < mid_x and b["bbox"][2] < page_w * 0.58
    ]
    right_col = [
        b for b in blocks if (b["bbox"][0] + b["bbox"][2]) / 2 >= mid_x and b["bbox"][0] > page_w * 0.42
    ]
    full_width = [b for b in blocks if b not in left_col and b not in right_col]

    if len(left_col) >= 2 and len(right_col) >= 2:
        full_width.sort(key=lambda b: b["bbox"][1])
        left_col.sort(key=lambda b: b["bbox"][1])
        right_col.sort(key=lambda b: b["bbox"][1])
        return full_width + left_col + right_col
    return sorted(blocks, key=lambda b: b["bbox"][1])



def short_title(title: str, max_len: int = 18) -> str:
    """生成人类可读的文献简称：取标题主干并截断（v4.3）。"""
    t = re.sub(r"[《》]", "", title).strip()
    t = re.split(r"[_\-—:：]", t)[0].strip() or t
    return t if len(t) <= max_len else t[:max_len] + "…"


def human_citation(title: str, journal_page, pdf_page: int, status: str) -> str:
    """把机器锚点翻译成研究者一眼能懂的引用标签（v4.3）。

    例：（《Transculturalism溯源…》，第98页）；未识别原刊页码时明确标注 PDF 页。
    """
    short = short_title(title)
    if journal_page and status == "verified":
        return f"（《{short}》，第{journal_page}页）"
    if journal_page and status == "inferred":
        return f"（《{short}》，第{journal_page}页·推断，引用前核验）"
    return f"（《{short}》，PDF第{pdf_page}页·原刊页码待核）"

def process_single_pdf(pdf_path: Path, doc_id: str, rel_name: str):
    doc = fitz.open(pdf_path)

    if doc.is_encrypted:
        doc.close()
        raise ValueError("PDF 已加密，无法提取")
    if len(doc) == 0:
        doc.close()
        raise ValueError("PDF 为空白文件（0 页）")

    all_blocks_per_page = []
    all_page_candidates = []
    image_count = 0
    global_font_counter = Counter()
    page_dims = []

    for page in doc:
        h, w = page.rect.height, page.rect.width
        page_dims.append((h, w))
        image_count += len(page.get_images(full=True))
        p_blocks, edge_lines, f_counter = parse_page_once(page)
        all_blocks_per_page.append(p_blocks)
        all_page_candidates.append(extract_pure_page_candidates(edge_lines, h))
        global_font_counter.update(f_counter)

    doc.close()

    body_size = global_font_counter.most_common(1)[0][0] if global_font_counter else 10.5
    page_info_list = solve_journal_pages(all_page_candidates)

    page_md_sections = []
    raw_page_texts = []
    index_records = []
    footnote_count = 0

    for page_idx, p_blocks in enumerate(all_blocks_per_page):
        pdf_p = page_idx + 1
        h, w = page_dims[page_idx]
        p_info = page_info_list[page_idx]
        j_page = p_info["journal_page"]
        p_status = p_info["status"]

        if p_status == "verified":
            page_label = j_page
            heading = f"## [{doc_id} | 原刊{j_page} | PDF{pdf_p}]"
        elif p_status == "inferred":
            page_label = j_page
            heading = f"## [{doc_id} | 原刊{j_page}（推断·引用前核验） | PDF{pdf_p}]"
        else:
            page_label = f"PDF{pdf_p}"
            heading = f"## [{doc_id} | PDF{pdf_p}（仅PDF页码）]"

        lines = [f"\n---\n{heading}\n"]
        body_blocks = []
        note_blocks = []
        page_raw_join = []

        for item in p_blocks:
            x0, y0, x1, y1 = item["bbox"]
            raw_t = item["raw_text"]
            page_raw_join.append(raw_t)

            is_edge = y0 < h * 0.10 or y1 > h * 0.90
            cleaned_num = re.sub(r"^[·•—\-–\[\]\(\)\s]+|[·•—\-–\[\]\(\)\s]+$", "", raw_t)
            if is_edge and j_page and cleaned_num == j_page and len(raw_t) <= 12:
                continue

            record = {
                "bbox": item["bbox"],
                "text": clean_text(raw_t),
                "font_size": item["font_size"],
            }
            if is_footnote_block(raw_t, y0, h, item["font_size"], body_size):
                note_blocks.append(record)
            else:
                body_blocks.append(record)

        raw_page_texts.append("\n".join(page_raw_join))
        ordered_body = sort_two_column(body_blocks, w)
        note_blocks.sort(key=lambda b: b["bbox"][1])

        for i, item in enumerate(ordered_body, start=1):
            anchor = f"{doc_id}-{page_label}-{i:03d}"
            cite = human_citation(pdf_path.stem, j_page, pdf_p, p_status)
            lines.append(f"{cite} [{anchor}] {item['text']}\n")
            index_records.append({
                "anchor": anchor,
                "doc_id": doc_id,
                "file": rel_name,
                "pdf_page": pdf_p,
                "journal_page": j_page,
                "page_status": p_status,
                "type": "body",
                "human_citation": human_citation(pdf_path.stem, j_page, pdf_p, p_status),
                "excerpt": item["text"][:15],
                "bbox": item["bbox"],
                "font_size": item["font_size"],
            })

        if note_blocks:
            lines.append("\n### 本页脚注\n")
            footnote_count += len(note_blocks)
            for i, item in enumerate(note_blocks, start=1):
                anchor = f"{doc_id}-{page_label}-N{i:02d}"
                cite = human_citation(pdf_path.stem, j_page, pdf_p, p_status)
                lines.append(f"{cite} [{anchor}] {item['text']}\n")
                index_records.append({
                    "anchor": anchor,
                    "doc_id": doc_id,
                    "file": rel_name,
                    "pdf_page": pdf_p,
                    "journal_page": j_page,
                    "page_status": p_status,
                    "type": "footnote",
                    "human_citation": human_citation(pdf_path.stem, j_page, pdf_p, p_status),
                    "excerpt": item["text"][:15],
                    "bbox": item["bbox"],
                    "font_size": item["font_size"],
                })

        page_md_sections.append("\n".join(lines))

    all_raw_text = "\n".join(raw_page_texts)
    doc_class = classify_document(all_raw_text, image_count)
    if doc_class == "blank":
        raise ValueError("空白文档：无文本层且无图片内容（Issue #1 分类）")
    if doc_class == "scanned":
        raise ValueError("纯扫描件：无文本层、仅有图片，需 OCR 处理（Issue #1 分类）")
    full_md = f"# {doc_id} {pdf_path.stem}\n" + "\n".join(page_md_sections)
    garbled_cnt, garbled_ratio = detect_garbled_ratio(all_raw_text)
    neighbor_warnings = detect_neighbor_article_warnings(raw_page_texts, len(page_info_list))

    verified_pages = sum(1 for p in page_info_list if p["status"] == "verified")
    j_nums = [int(p["journal_page"]) for p in page_info_list if p["journal_page"]]
    page_range_str = f"{min(j_nums)}–{max(j_nums)}" if j_nums else "仅PDF页码（待核）"

    meta = {
        "doc_id": doc_id,
        "title": pdf_path.stem,
        "file_name": rel_name,
        "pdf_pages": len(page_info_list),
        "verified_pages": verified_pages,
        "journal_range": page_range_str,
        "total_blocks": len(index_records),
        "footnotes": footnote_count,
        "garbled_cnt": garbled_cnt,
        "garbled_ratio": garbled_ratio,
        "neighbor_warnings": neighbor_warnings,
        "doc_class": doc_class,
    }
    return full_md, page_md_sections, index_records, meta


def write_bundles(bundle_dir: Path, docs_payload: list[tuple[str, str, str, list[str]]]):
    """分包策略（Issue #4）：8 万字符预算计入标题与分隔符；超长单页自动切分。"""
    sections = []
    for doc_id, title, full_md, page_sections in docs_payload:
        if len(full_md) <= MAX_BUNDLE_CHARS:
            sections.append((f"{doc_id} 《{title}》", full_md))
        else:
            for p_md in page_sections:
                sections.append((f"{doc_id} 《{title}》", p_md))

    # 预留文件头注释的预算，确保落盘文件整体不超上限
    batches = pack_sections_into_batches(sections, budget=MAX_BUNDLE_CHARS - 512)
    bundle_files = []
    for idx, text in enumerate(batches, start=1):
        fname = f"文献合集_{idx:03d}.md"
        label_list = re.findall(r"^# (D\d+) ", text, flags=re.M)
        header = f"<!-- 包含文献：{', '.join(dict.fromkeys(label_list))} -->\n\n"
        (bundle_dir / fname).write_text(header + text, encoding="utf-8")
        bundle_files.append((fname, list(dict.fromkeys(label_list)), len(header) + len(text)))
    return bundle_files


# ==================== v4.2 质量与分包补丁 (Issues #1-#4) ====================



def analyze_text_quality(text: str) -> dict:
    """统计异常控制字符与乱码字符数量及占比（Issue #2）。"""
    total = len(text)
    if total == 0:
        return {"total": 0, "control_count": 0, "garbled_count": 0, "bad_ratio": 0.0}

    control_count = len(CONTROL_CHAR_RE.findall(text))
    garbled_count = len(GARBLED_CHAR_RE.findall(text))
    bad_ratio = (control_count + garbled_count) / total
    return {
        "total": total,
        "control_count": control_count,
        "garbled_count": garbled_count,
        "bad_ratio": bad_ratio,
    }


def classify_document(text: str, image_count: int, bad_ratio_threshold: float = 0.05) -> str:
    """区分空白文档、纯扫描件、乱码文档与正常文档（Issue #1）。"""
    stripped = text.strip()
    if not stripped:
        return "scanned" if image_count > 0 else "blank"

    stats = analyze_text_quality(stripped)
    if stats["bad_ratio"] >= bad_ratio_threshold:
        return "garbled"
    return "normal"


def create_unique_output_dir(base_dir: str | Path, prefix: str = "AI阅读包") -> Path:
    """使用微秒级时间戳 + exist_ok=False 独占创建目录，防止同秒冲突（Issue #3）。"""
    base_path = Path(base_dir)
    base_path.mkdir(parents=True, exist_ok=True)

    while True:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        target = base_path / f"{prefix}_{ts}"
        try:
            target.mkdir(parents=False, exist_ok=False)
            return target
        except FileExistsError:
            continue


def split_text_chunks(text: str, max_len: int) -> list[str]:
    """把超长单页文本安全切分为不超过 max_len 的片段。"""
    if max_len <= 0:
        raise ValueError("max_len 必须大于 0")
    return [text[i : i + max_len] for i in range(0, len(text), max_len)]


def pack_sections_into_batches(
    sections: list[tuple[str, str]],
    budget: int = 80000,
    separator: str = "\n\n---\n\n",
) -> list[str]:
    """按 8 万字符预算严格打包（计入标题与分隔符，支持超长单页切分）（Issue #4）。"""
    batches: list[str] = []
    current_parts: list[str] = []
    current_len = 0
    sep_len = len(separator)

    for title, body in sections:
        header = f"{title}\n"
        if len(header) + len(body) > budget:
            reserved_header_len = len(f"{title}（续999）\n")
            available_for_single = budget - reserved_header_len
        else:
            available_for_single = budget - len(header)

        if available_for_single <= 0:
            raise ValueError(f"标题长度超过分包预算: {len(header)} >= {budget}")

        body_chunks = (
            split_text_chunks(body, available_for_single)
            if len(body) > available_for_single
            else [body]
        )

        for idx, chunk in enumerate(body_chunks, start=1):
            part_header = header if len(body_chunks) == 1 else f"{title}（续{idx}）\n"
            part = f"{part_header}{chunk}"
            part_len = len(part)

            extra_sep = sep_len if current_parts else 0
            if current_parts and current_len + extra_sep + part_len > budget:
                batches.append(separator.join(current_parts))
                current_parts = [part]
                current_len = part_len
            else:
                current_parts.append(part)
                current_len += extra_sep + part_len

    if current_parts:
        batches.append(separator.join(current_parts))

    return batches


def batch_process(input_dir="papers", output_dir="outputs"):
    t0 = time.perf_counter()

    in_path = Path(input_dir)
    out_path = Path(output_dir)
    pack_dir = create_unique_output_dir(out_path, prefix="AI阅读包")
    single_dir = pack_dir / "单篇文献"
    single_dir.mkdir(parents=True, exist_ok=True)

    pdfs = sorted(in_path.rglob("*.pdf"))
    if not pdfs:
        print("papers 文件夹（含子目录）里没有找到 PDF 文件。")
        return

    unique_items, duplicates, failed_files = load_or_update_registry(
        out_path / "doc_registry.json", pdfs, in_path
    )

    all_index = []
    all_metas = []
    docs_payload = []

    for pdf, doc_id, rel_name in unique_items:
        try:
            full_md, page_sections, records, meta = process_single_pdf(pdf, doc_id, rel_name)
            (single_dir / f"{doc_id}_{pdf.stem}.md").write_text(full_md, encoding="utf-8")
            all_index.extend(records)
            all_metas.append(meta)
            docs_payload.append((doc_id, pdf.stem, full_md, page_sections))
            print(f"[完成] {doc_id} | {rel_name} ({meta['pdf_pages']}页, {meta['total_blocks']}块)")
        except Exception as e:
            failed_files.append({"file": rel_name, "reason": str(e)})
            print(f"[跳过/失败] {rel_name} -> {e}")

    for d in duplicates:
        print(f"[去重跳过] {d['skipped_file']} (与 {d['doc_id']} {d['kept_file']} 内容相同)")

    (pack_dir / "引用溯源索引.json").write_text(
        json.dumps(all_index, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    bundle_files = write_bundles(pack_dir, docs_payload)

    locator_lines = [
        "# 原句定位表\n",
        "拿「原刊页码 + 原句开头」在 PDF 阅读器里 Ctrl+F 即可一秒定位原文。\n",
        "| 人类引用 | 机器锚点 | 原句开头（前15字） |",
        "| :--- | :--- | :--- |",
    ]
    for r in all_index:
        excerpt = r.get("excerpt", "").replace("|", "｜").replace("\n", " ")
        locator_lines.append(
            f"| {r.get('human_citation', '')} | `{r['anchor']}` | {excerpt} |"
        )
    (pack_dir / "原句定位表.md").write_text("\n".join(locator_lines), encoding="utf-8")

    catalog_lines = [
        "# 全部文献目录\n",
        "| 编号 | 文献标题 | PDF页数 | 原刊页码范围 | 文本块 | 识别脚注 |",
        "| :--- | :--- | :---: | :---: | :---: | :---: |",
    ]
    for m in all_metas:
        catalog_lines.append(
            f"| {m['doc_id']} | 《{m['title']}》 | {m['pdf_pages']} | {m['journal_range']} | {m['total_blocks']} | {m['footnotes']} |"
        )
    (pack_dir / "全部文献目录.md").write_text("\n".join(catalog_lines), encoding="utf-8")

    elapsed = time.perf_counter() - t0
    total_pages = sum(m["pdf_pages"] for m in all_metas)
    total_verified = sum(m["verified_pages"] for m in all_metas)
    report_lines = [
        "# 提取质量报告\n",
        f"- **阅读包目录**：`{pack_dir.name}`",
        f"- **成功处理唯一文献**：{len(all_metas)} 篇（共 {total_pages} 页）",
        f"- **自动去重跳过**：{len(duplicates)} 份",
        f"- **失败/异常隔离**：{len(failed_files)} 份",
        f"- **生成引用锚点**：{len(all_index)} 个",
        f"- **原刊页码直接识别**：{total_verified} / {total_pages} 页",
        f"- **生成合集包**：{len(bundle_files)} 个（单包上限 {MAX_BUNDLE_CHARS:,} 字符）",
        f"- **总耗时**：{elapsed:.2f} 秒\n",
        "## 合集包清单\n",
    ]
    for fname, label_list, clen in bundle_files:
        report_lines.append(f"- `{fname}`（约 {clen:,} 字符）：{', '.join(label_list)}")

    if failed_files:
        report_lines.append("\n## 失败与异常隔离清单\n")
        for f in failed_files:
            report_lines.append(f"- `{f['file']}`：{f['reason']}")

    if duplicates:
        report_lines.append("\n## 自动去重记录\n")
        for d in duplicates:
            report_lines.append(
                f"- 跳过 `{d['skipped_file']}`（内容与 `{d['doc_id']}` `{d['kept_file']}` 相同）"
            )

    garbled_docs = [m for m in all_metas if m["garbled_cnt"] > 5 or m["garbled_ratio"] > 0.005]
    if garbled_docs:
        report_lines.append("\n## 疑似乱码预警\n")
        for m in garbled_docs:
            report_lines.append(
                f"- `{m['doc_id']}` 《{m['title']}》：检测到 {m['garbled_cnt']} 个疑似乱码字符（占比 {m['garbled_ratio']:.2%}），建议对照原 PDF 或改用 OCR 处理。"
            )

    neighbor_docs = [m for m in all_metas if m["neighbor_warnings"]]
    if neighbor_docs:
        report_lines.append("\n## 疑似混入相邻论文预警\n")
        for m in neighbor_docs:
            for w in m["neighbor_warnings"]:
                report_lines.append(f"- `{m['doc_id']}` 《{m['title']}》：{w}")

    needs_review = [m for m in all_metas if m["verified_pages"] == 0]
    if needs_review:
        report_lines.append("\n## 原刊页码待核提醒\n")
        for m in needs_review:
            report_lines.append(
                f"- `{m['doc_id']}` 《{m['title']}》：未能识别出连续原刊页码，已安全回退为仅 PDF 页码。"
            )

    (pack_dir / "提取质量报告.md").write_text("\n".join(report_lines), encoding="utf-8")

    prompt_text = (
        "你现在是一位严谨的人文社科学术研究助手。请严格基于我上传的文献合集内容进行总结、对比与回答。\n\n"
        "【硬性引用规范】\n"
        "1. 每一个观点、论据或原话引用，句末必须使用人类可读引用格式（例如（《论文简称》，第98页）），严禁只写 [D003-097-001] 这类机器内部编号；机器锚点可附在人类引用之后供精确溯源。\n"
        "2. 严禁自行修改、拼接或编造任何文献编号、页码或脚注。\n"
        "3. 如果某段内容标注为「仅PDF页码」或「推断·引用前核验」，请在回答中如实提示我核对原刊。\n"
        "4. 若文献合集中未提及某问题，请直接回答“所提供文献中未提及”，不要用你的外部知识擅自补充。\n"
        "5. 回答结尾附一份原文核对清单：每条引用列出人类引用格式、机器锚点与原句前15个字，方便 Ctrl+F 回查。\n"
    )
    (pack_dir / "AI阅读提示词.txt").write_text(prompt_text, encoding="utf-8")

    print(f"\n[全部完成] AI 阅读包已生成至: {pack_dir} （耗时 {elapsed:.2f} 秒）")


if __name__ == "__main__":
    batch_process()
