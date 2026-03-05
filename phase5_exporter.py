# -*- coding: utf-8 -*-
"""
Phase 5: 工业级 Markdown 终极清洗与语义切分
==========================================
功能说明:
1. Markdown 格式清洗（标题/表格/公式规范化）
2. 语义级智能切分（为 RAG 向量库准备 Chunk）
3. Chunk 质量评分
4. 元数据注入（来源追踪、质量评分）
5. 多格式导出（Markdown/JSON/CSV）
"""

import re
import os
import json
import csv
from typing import List, Dict, Any, Optional, Tuple
from datetime import datetime


# ==========================================
# 1. Markdown 清洗
# ==========================================

def clean_markdown_for_rag(raw_md: str) -> str:
    """
    工业级文本清洗 (V2 加强版)：专为下游 RAG 向量切块优化排版格式
    
    清洗步骤:
    1. 统一换行符
    2. 清除代码块外壳
    3. 标题规范化
    4. 表格隔离
    5. 公式块隔离
    6. 样式清洗
    7. 行尾空格清理
    8. 空行压缩
    """
    # 1. 统一操作系统换行符
    md = raw_md.replace('\r\n', '\n')

    # 2. 清除大模型可能遗留的代码块外壳
    md = re.sub(r'^```(?:markdown)?\s*\n', '', md, flags=re.MULTILINE|re.IGNORECASE)
    md = re.sub(r'^```\s*$', '', md, flags=re.MULTILINE)

    # 3. 标题规范化
    # 3.1 修复缺少空格的标题
    md = re.sub(r'^(#{1,6})([^#\s])', r'\1 \2', md, flags=re.MULTILINE)
    # 3.2 确保标题上方必须有空行
    md = re.sub(r'([^\n])\n(#{1,6}\s.*)', r'\1\n\n\2', md)

    # 4. 表格隔离
    md = re.sub(r'([^\n|])\n([ \t]*\|.*\|)', r'\1\n\n\2', md)
    md = re.sub(r'(\|.*\|)\n([^\n|])', r'\1\n\n\2', md)

    # 5. 公式块隔离
    md = re.sub(r'([^\n])\n(\$\$)', r'\1\n\n\2', md)
    md = re.sub(r'(\$\$)\n([^\n])', r'\1\n\n\2', md)

    # 6. 样式清洗
    md = re.sub(r'\*\*\s+(.*?)\s+\*\*', r'**\1**', md)

    # 7. 去除每行末尾的无用空格
    lines = [line.rstrip() for line in md.split('\n')]
    md = '\n'.join(lines)

    # 8. 全局空行压缩
    md = re.sub(r'\n{3,}', '\n\n', md)

    return md.strip()


# ==========================================
# 2. 语义切分
# ==========================================

def detect_heading_level(line: str) -> Optional[int]:
    """检测标题行并返回层级 (1-6)，非标题返回 None"""
    match = re.match(r'^(#{1,6})\s+', line)
    if match:
        return len(match.group(1))
    return None


def find_safe_split_points(markdown_text: str, chunk_size: int = 500) -> List[int]:
    """
    寻找安全的切分点（在段落边界处）
    
    Args:
        markdown_text: Markdown 文本
        chunk_size: 目标块大小
    
    Returns:
        安全切分点位置列表
    """
    split_points = []
    lines = markdown_text.split('\n')
    current_pos = 0
    
    for i, line in enumerate(lines):
        current_pos += len(line) + 1  # +1 for newline
        
        # 在以下位置可以安全切分：
        # 1. 标题前
        # 2. 表格前
        # 3. 空行后
        
        if detect_heading_level(line) is not None:
            split_points.append(current_pos - len(line) - 1)
        elif line.strip() == '':
            split_points.append(current_pos)
        elif line.startswith('|'):
            split_points.append(current_pos - len(line) - 1)
    
    return split_points


def semantic_chunking(
    markdown_text: str,
    chunk_size: int = 500,
    chunk_overlap: int = 50
) -> List[Dict[str, Any]]:
    """
    语义级智能切分
    
    切分策略:
    1. 优先按标题层级切分
    2. 保持表格完整性
    3. 使用重叠窗口防止信息丢失
    
    Args:
        markdown_text: Markdown 文本
        chunk_size: 目标块大小 (字符数)
        chunk_overlap: 重叠窗口大小
    
    Returns:
        Chunk 列表，每个 Chunk 包含 content 和 metadata
    """
    chunks = []
    lines = markdown_text.split('\n')
    
    current_chunk_lines = []
    current_chunk_size = 0
    current_heading_hierarchy = []
    chunk_id = 0
    
    for line in lines:
        line_len = len(line) + 1  # +1 for newline
        
        # 检测标题
        heading_level = detect_heading_level(line)
        if heading_level is not None:
            # 更新标题层级
            heading_text = line.lstrip('#').strip()
            current_heading_hierarchy = current_heading_hierarchy[:heading_level-1]
            current_heading_hierarchy.append(heading_text)
        
        # 如果当前块已足够大，在安全点切分
        if current_chunk_size + line_len > chunk_size and current_chunk_lines:
            # 保存当前块
            chunk_content = '\n'.join(current_chunk_lines)
            chunks.append({
                "id": f"chunk_{chunk_id:04d}",
                "content": chunk_content,
                "metadata": {
                    "heading_hierarchy": current_heading_hierarchy.copy(),
                    "char_count": len(chunk_content),
                    "line_count": len(current_chunk_lines)
                }
            })
            chunk_id += 1
            
            # 保留重叠部分
            overlap_lines = []
            overlap_size = 0
            for prev_line in reversed(current_chunk_lines):
                if overlap_size + len(prev_line) + 1 <= chunk_overlap:
                    overlap_lines.insert(0, prev_line)
                    overlap_size += len(prev_line) + 1
                else:
                    break
            current_chunk_lines = overlap_lines
            current_chunk_size = overlap_size
        
        # 添加当前行
        current_chunk_lines.append(line)
        current_chunk_size += line_len
    
    # 处理最后一块
    if current_chunk_lines:
        chunk_content = '\n'.join(current_chunk_lines)
        chunks.append({
            "id": f"chunk_{chunk_id:04d}",
            "content": chunk_content,
            "metadata": {
                "heading_hierarchy": current_heading_hierarchy.copy(),
                "char_count": len(chunk_content),
                "line_count": len(current_chunk_lines)
            }
        })
    
    return chunks


# ==========================================
# 3. 元数据注入
# ==========================================

def inject_metadata(
    chunks: List[Dict[str, Any]],
    phase2_results: List[Dict[str, Any]],
    source_pdf: str
) -> List[Dict[str, Any]]:
    """
    注入溯源元数据
    
    注入字段:
    - source_pdf: 原始 PDF 路径
    - source_pages: 来源页码范围
    - parse_tool: 使用的解析工具
    - human_corrected: 是否经过人工修正
    - table_alert: 是否有跨页表格警报
    - processing_timestamp: 处理时间戳
    """
    # 创建页码到解析工具的映射
    page_tool_map = {}
    page_human_corrected_map = {}
    page_table_alert_map = {}
    
    for fragment in phase2_results:
        page_num = extract_page_num(fragment.get("source", ""))
        if page_num:
            page_tool_map[page_num] = fragment.get("tool_used", "unknown")
            page_human_corrected_map[page_num] = fragment.get("route") == "human_corrected"
            
            meta = fragment.get("meta", {})
            page_table_alert_map[page_num] = meta.get("table_at_top", False) or meta.get("table_at_bottom", False)
    
    # 注入元数据
    for chunk in chunks:
        chunk["metadata"]["source_pdf"] = source_pdf
        chunk["metadata"]["processing_timestamp"] = datetime.now().isoformat()
        
        # 估算来源页码（基于 chunk 位置）
        # 简化处理：假设每页约 500 字符
        estimated_page = (chunk["metadata"]["char_count"] // 500) + 1
        chunk["metadata"]["source_pages"] = [estimated_page]
        
        # 解析工具（取第一页的工具）
        chunk["metadata"]["parse_tool"] = page_tool_map.get(estimated_page, "unknown")
        
        # 人工修正标记
        chunk["metadata"]["human_corrected"] = page_human_corrected_map.get(estimated_page, False)
        
        # 表格警报
        chunk["metadata"]["table_alert"] = page_table_alert_map.get(estimated_page, False)
    
    return chunks


def extract_page_num(fragment_path: str) -> Optional[int]:
    """从碎片路径提取页码"""
    try:
        basename = os.path.basename(fragment_path)
        page_str = basename.replace("page_", "").split("_")[0]
        return int(page_str)
    except (ValueError, IndexError):
        return None


# ==========================================
# 4. Chunk 质量评分
# ==========================================

def evaluate_chunk_quality(chunk: Dict[str, Any]) -> float:
    """
    Chunk 级质量评分 (0-100)
    
    评估维度:
    1. 内容完整性 (0-40 分)
    2. 元数据丰富度 (0-30 分)
    3. 格式规范性 (0-30 分)
    """
    score = 0
    
    # 1. 内容完整性 (0-40)
    content = chunk.get("content", "")
    content_len = len(content)
    
    if content_len >= 500:
        score += 40
    elif content_len >= 200:
        score += 30
    elif content_len >= 50:
        score += 20
    else:
        score += 10
    
    # 2. 元数据丰富度 (0-30)
    metadata = chunk.get("metadata", {})
    metadata_fields = [
        "source_pages",
        "parse_tool",
        "human_corrected",
        "quality_score",
        "heading_hierarchy",
        "source_pdf",
        "table_alert"
    ]
    filled_fields = sum(1 for field in metadata_fields if field in metadata and metadata[field])
    score += int((filled_fields / len(metadata_fields)) * 30)
    
    # 3. 格式规范性 (0-30)
    format_issues = 0
    
    # 检测未闭合的表格
    if content.count("|") % 2 != 0:
        format_issues += 1
    
    # 检测未闭合的代码块
    if content.count("```") % 2 != 0:
        format_issues += 1
    
    # 检测孤立标题
    if re.search(r'#{1,6}\s*$', content):
        format_issues += 1
    
    # 检测占位符残留
    if "CORRECTION_NEEDED" in content:
        format_issues += 3
    
    score += max(0, 30 - format_issues * 10)
    
    return score


def score_all_chunks(chunks: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], float]:
    """
    对所有 Chunk 进行评分
    
    Returns:
        (评分后的 chunks, 整体质量分数)
    """
    for chunk in chunks:
        chunk["metadata"]["chunk_quality_score"] = evaluate_chunk_quality(chunk)
    
    # 计算整体质量分数
    if chunks:
        overall_score = sum(c["metadata"]["chunk_quality_score"] for c in chunks) / len(chunks)
    else:
        overall_score = 0
    
    return chunks, overall_score


# ==========================================
# 5. 多格式导出
# ==========================================

def export_to_markdown(chunks: List[Dict[str, Any]], output_path: str) -> str:
    """导出为 Markdown 文件"""
    os.makedirs(os.path.dirname(output_path) or '.', exist_ok=True)
    
    with open(output_path, 'w', encoding='utf-8') as f:
        for chunk in chunks:
            f.write(f"<!-- Chunk ID: {chunk['id']} -->\n")
            f.write(chunk['content'])
            f.write("\n\n---\n\n")
    
    return output_path


def export_to_json(chunks: List[Dict[str, Any]], output_path: str) -> str:
    """导出为 JSON 文件（含完整元数据）"""
    os.makedirs(os.path.dirname(output_path) or '.', exist_ok=True)
    
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(chunks, f, ensure_ascii=False, indent=2)
    
    return output_path


def export_to_csv(chunks: List[Dict[str, Any]], output_path: str) -> str:
    """导出为 CSV 文件（简化版）"""
    os.makedirs(os.path.dirname(output_path) or '.', exist_ok=True)
    
    with open(output_path, 'w', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        writer.writerow(['id', 'content', 'source_pages', 'parse_tool', 'quality_score'])
        
        for chunk in chunks:
            metadata = chunk.get('metadata', {})
            writer.writerow([
                chunk['id'],
                chunk['content'].replace('\n', '\\n'),  # 转义换行
                str(metadata.get('source_pages', [])),
                metadata.get('parse_tool', 'unknown'),
                metadata.get('chunk_quality_score', 0)
            ])
    
    return output_path


def export_metadata_report(
    chunks: List[Dict[str, Any]],
    overall_score: float,
    source_pdf: str,
    output_path: str
) -> str:
    """导出元数据报告"""
    # 统计信息
    high_quality = sum(1 for c in chunks if c['metadata'].get('chunk_quality_score', 0) >= 90)
    medium_quality = sum(1 for c in chunks if 60 <= c['metadata'].get('chunk_quality_score', 0) < 90)
    low_quality = sum(1 for c in chunks if c['metadata'].get('chunk_quality_score', 0) < 60)
    
    # 解析工具统计
    tool_stats = {}
    for chunk in chunks:
        tool = chunk['metadata'].get('parse_tool', 'unknown')
        tool_stats[tool] = tool_stats.get(tool, 0) + 1
    
    report = {
        "source_pdf": source_pdf,
        "total_chunks": len(chunks),
        "processing_timestamp": datetime.now().isoformat(),
        "quality_scores": {
            "overall_score": round(overall_score, 2),
            "high_quality_chunks": high_quality,
            "medium_quality_chunks": medium_quality,
            "low_quality_chunks": low_quality
        },
        "parse_tool_stats": tool_stats
    }
    
    os.makedirs(os.path.dirname(output_path) or '.', exist_ok=True)
    
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    
    return output_path


# ==========================================
# 6. Phase 5 主函数
# ==========================================

def run_phase5_exporter(
    stitched_markdown: str,
    phase2_results: List[Dict[str, Any]],
    source_pdf: str,
    output_dir: str = "output"
) -> Dict[str, Any]:
    """
    Phase 5 主控台
    
    处理流程:
    1. Markdown 格式清洗
    2. 语义切分
    3. 元数据注入
    4. Chunk 质量评分
    5. 多格式导出
    
    Args:
        stitched_markdown: Phase 3 缝合后的 Markdown
        phase2_results: Phase 2 返回的解析结果列表
        source_pdf: 原始 PDF 路径
        output_dir: 输出目录
    
    Returns:
        {
            "chunks": [...],
            "overall_quality_score": 91.2,
            "output_files": {...}
        }
    """
    print("\n📦 [Phase 5] 工业级 Markdown 终极清洗与语义切分...")
    print("-" * 50)
    
    # 1. Markdown 清洗
    print("    步骤 1/5: Markdown 格式清洗...")
    cleaned_md = clean_markdown_for_rag(stitched_markdown)
    print(f"    ✅ 清洗完成，字符数：{len(cleaned_md)}")
    
    # 2. 语义切分
    print("    步骤 2/5: 语义切分...")
    chunks = semantic_chunking(cleaned_md, chunk_size=500, chunk_overlap=50)
    print(f"    ✅ 切分完成，共 {len(chunks)} 个 Chunk")
    
    # 3. 元数据注入
    print("    步骤 3/5: 元数据注入...")
    chunks = inject_metadata(chunks, phase2_results, source_pdf)
    print("    ✅ 元数据注入完成")
    
    # 4. Chunk 质量评分
    print("    步骤 4/5: Chunk 质量评分...")
    chunks, overall_score = score_all_chunks(chunks)
    print(f"    ✅ 评分完成，整体质量分：{overall_score:.1f}")
    
    # 5. 多格式导出
    print("    步骤 5/5: 多格式导出...")
    output_files = {}
    
    # 导出 Markdown
    md_path = os.path.join(output_dir, "final.md")
    export_to_markdown(chunks, md_path)
    output_files["markdown"] = md_path
    print(f"    ✅ Markdown: {md_path}")
    
    # 导出 JSON
    json_path = os.path.join(output_dir, "chunks.json")
    export_to_json(chunks, json_path)
    output_files["json"] = json_path
    print(f"    ✅ JSON: {json_path}")
    
    # 导出 CSV
    csv_path = os.path.join(output_dir, "chunks.csv")
    export_to_csv(chunks, csv_path)
    output_files["csv"] = csv_path
    print(f"    ✅ CSV: {csv_path}")
    
    # 导出元数据报告
    metadata_path = os.path.join(output_dir, "metadata.json")
    export_metadata_report(chunks, overall_score, source_pdf, metadata_path)
    output_files["metadata"] = metadata_path
    print(f"    ✅ 元数据报告：{metadata_path}")
    
    print("-" * 50)
    print(f"🎉 Phase 5 完成！共导出 {len(output_files)} 个文件")
    
    return {
        "chunks": chunks,
        "overall_quality_score": round(overall_score, 2),
        "output_files": output_files
    }


# ==========================================
# 本地测试入口
# ==========================================

if __name__ == "__main__":
    print("=" * 50)
    print("🧪 Phase 5 导出器测试")
    print("=" * 50)
    
    # 模拟缝合后的 Markdown
    mock_stitched_md = """
# 第一章 财务报表概述

## 1.1 营收情况

根据 2025 年财务报表，各核心区域营收情况如下：

| 区域 | 营业收入 | 净利润 |
|---|---|---|
| 华东大区 | 5,000,000 | 1,200,000 |
| 华北大区 | 3,500,000 | 850,000 |

## 1.2 利润分析

总体来看，公司的主营业务保持了强劲的增长势头。

### 1.2.1 毛利率分析
毛利率从去年的 25% 提升至 28%。
"""
    
    # 模拟 Phase 2 结果
    mock_phase2_results = [
        {
            "source": "temp_fragments/page_1_pypdf.pdf",
            "route": "pypdf",
            "tool_used": "PyMuPDF",
            "meta": {"table_at_top": False, "table_at_bottom": False}
        }
    ]
    
    # 运行 Phase 5
    result = run_phase5_exporter(
        stitched_markdown=mock_stitched_md,
        phase2_results=mock_phase2_results,
        source_pdf="test_main.pdf",
        output_dir="output"
    )
    
    # 显示结果
    print("\n🌟 Phase 5 输出结果:")
    print("-" * 50)
    print(f"Chunk 总数：{len(result['chunks'])}")
    print(f"整体质量分：{result['overall_quality_score']}")
    print(f"输出文件：{result['output_files']}")
    print("-" * 50)
    print("✅ 测试完成！")
