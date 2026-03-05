# -*- coding: utf-8 -*-
"""
Phase 4: 人工急诊室拦截器（占位符 + 问题包导出模式）
================================================
功能说明:
1. 检测 Phase 2 返回的乱码/待修复页面
2. 插入占位符标记问题页
3. 导出问题包（PDF 副本 + 任务清单 JSON）
4. 正常页继续流向 Phase 3，不阻塞流水线
"""

import os
import json
import shutil
from typing import List, Dict, Any, Optional
from datetime import datetime


# ==========================================
# Phase 4: 人工急诊室拦截器
# ==========================================

def extract_page_num(fragment_path: str) -> Optional[int]:
    """从碎片路径提取页码"""
    try:
        basename = os.path.basename(fragment_path)
        # 格式：page_X_route.pdf
        page_str = basename.replace("page_", "").split("_")[0]
        return int(page_str)
    except (ValueError, IndexError):
        return None


def create_placeholder(page_num: int) -> str:
    """生成占位符标记"""
    return f"<!-- AUTO-RAG-CORRECTION-NEEDED: page_{page_num} -->"


def scan_pending_pages(phase2_results: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    扫描待修正页面
    
    Args:
        phase2_results: Phase 2 返回的解析结果列表
    
    Returns:
        待修正页面信息列表
    """
    pending_pages = []
    
    for fragment in phase2_results:
        if fragment.get("route") == "human_ui":
            page_num = extract_page_num(fragment.get("source", ""))
            
            pending_pages.append({
                "page_num": page_num,
                "fragment_path": fragment.get("source"),
                "route": "human_ui",
                "reason": "乱码检测/解析失败",
                "tool_used": fragment.get("tool_used", "Human"),
                "status": "pending",
                "meta": fragment.get("meta", {})
            })
    
    return pending_pages


def export_correction_package(
    phase2_results: List[Dict[str, Any]],
    pending_pages: List[Dict[str, Any]],
    source_pdf: str,
    output_dir: str = "correction_tasks"
) -> Dict[str, Any]:
    """
    导出问题包（PDF 副本 + 任务清单 JSON）
    
    Args:
        phase2_results: Phase 2 返回的解析结果列表
        pending_pages: 待修正页面信息列表
        source_pdf: 原始 PDF 路径
        output_dir: 问题包输出目录
    
    Returns:
        任务元数据
    """
    # 生成唯一任务 ID
    task_id = f"task_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    task_dir = os.path.join(output_dir, task_id)
    fragments_dir = os.path.join(task_dir, "fragments")
    corrected_dir = os.path.join(task_dir, "corrected")
    
    # 创建目录
    os.makedirs(fragments_dir, exist_ok=True)
    os.makedirs(corrected_dir, exist_ok=True)
    
    # 复制问题页 PDF 到 fragments 目录
    copied_fragments = []
    for page_info in pending_pages:
        src_path = page_info["fragment_path"]
        if os.path.exists(src_path):
            dst_path = os.path.join(fragments_dir, os.path.basename(src_path))
            shutil.copy2(src_path, dst_path)
            copied_fragments.append({
                "page_num": page_info["page_num"],
                "fragment_path": dst_path,
                "status": "pending"
            })
    
    # 生成任务清单 JSON
    correction_tasks = {
        "task_id": task_id,
        "source_pdf": source_pdf,
        "created_at": datetime.now().isoformat(),
        "pending_pages": copied_fragments,
        "correction_template": corrected_dir,
        "instructions": """
========================================
人工修正操作指南
========================================

1. 查看待修正页面:
   - 打开 fragments/ 目录中的 PDF 文件
   - 使用 PDF 阅读器查看乱码内容

2. 修正方法 (选择一种):
   - 方法 A: 使用 MinerU 重新解析
     mineru parse fragments/page_X_human_ui.pdf -o corrected/page_X_corrected.md
   
   - 方法 B: 使用 Doc2x API 重新解析
     调用 Doc2x API 解析 fragments/中的 PDF
   
   - 方法 C: 手动输入修正内容
     直接编辑 corrected/page_X_corrected.md

3. 保存修正内容:
   - 将修正后的 .md 文件放入 corrected/ 目录
   - 命名格式：page_X_corrected.md (X 为页码)

4. 重新整合:
   - 运行：python main.py reintegrate --task-id {task_id}
   - 系统会自动读取 corrected/ 中的修正内容并重新缝合

========================================
        """.format(task_id=task_id)
    }
    
    # 保存任务清单
    tasks_json_path = os.path.join(task_dir, "correction_tasks.json")
    with open(tasks_json_path, 'w', encoding='utf-8') as f:
        json.dump(correction_tasks, f, ensure_ascii=False, indent=2)
    
    # 生成修正说明文档
    guide_path = os.path.join(task_dir, "README.txt")
    with open(guide_path, 'w', encoding='utf-8') as f:
        f.write(correction_tasks["instructions"])
    
    print(f"    ✅ 问题包已导出：{task_dir}")
    print(f"    - 待修正页面：{len(pending_pages)} 页")
    print(f"    - PDF 副本位置：{fragments_dir}")
    print(f"    - 修正后保存：{corrected_dir}")
    
    return {
        "task_id": task_id,
        "task_dir": task_dir,
        "pending_pages": pending_pages,
        "tasks_json_path": tasks_json_path
    }


def insert_placeholders(
    phase2_results: List[Dict[str, Any]],
    pending_pages: List[Dict[str, Any]]
) -> List[Dict[str, Any]]:
    """
    在问题页位置插入占位符
    
    Args:
        phase2_results: Phase 2 返回的解析结果列表
        pending_pages: 待修正页面信息列表
    
    Returns:
        带占位符的 Phase 2 结果
    """
    # 创建页码到占位符的映射
    pending_page_nums = {p["page_num"] for p in pending_pages}
    
    updated_results = []
    
    for fragment in phase2_results:
        page_num = extract_page_num(fragment.get("source", ""))
        
        if page_num in pending_page_nums:
            # 问题页：替换为占位符
            placeholder = create_placeholder(page_num)
            updated_fragment = fragment.copy()
            updated_fragment["content"] = placeholder
            updated_fragment["route"] = "human_ui_placeholder"
            updated_fragment["placeholder"] = True
            updated_results.append(updated_fragment)
        else:
            # 正常页：保持不变
            updated_results.append(fragment)
    
    return updated_results


def run_human_correction(
    phase2_results: List[Dict[str, Any]],
    source_pdf: str,
    output_dir: str = "correction_tasks"
) -> Dict[str, Any]:
    """
    Phase 4 主函数：问题页标记与导出（非阻塞式）
    
    Args:
        phase2_results: Phase 2 返回的解析结果列表
        source_pdf: 原始 PDF 路径
        output_dir: 问题包输出目录
    
    Returns:
        {
            "phase2_results_with_placeholders": [...],
            "correction_metadata": {...},
            "has_pending_pages": True/False
        }
    """
    print("\n🏥 [Phase 4] 人工急诊室拦截检查（占位符模式）...")
    print("-" * 50)
    
    # 1. 扫描待修正页面
    pending_pages = scan_pending_pages(phase2_results)
    
    if not pending_pages:
        print("    👌 扫描完毕，本批次所有碎片均健康，无需人工介入。")
        print("-" * 50)
        
        return {
            "phase2_results_with_placeholders": phase2_results,
            "correction_metadata": None,
            "has_pending_pages": False
        }
    
    # 2. 统计与告警
    total_count = len(phase2_results)
    pending_count = len(pending_pages)
    pending_rate = pending_count / total_count * 100
    
    print(f"    📊 统计报告：共 {total_count} 页，需修正 {pending_count} 页 ({pending_rate:.1f}%)")
    
    # 3. 插入占位符
    phase2_with_placeholders = insert_placeholders(phase2_results, pending_pages)
    
    # 4. 导出问题包
    correction_metadata = export_correction_package(
        phase2_results=phase2_results,
        pending_pages=pending_pages,
        source_pdf=source_pdf,
        output_dir=output_dir
    )
    
    # 5. 打印问题页清单
    print("\n    📋 待修正页面清单:")
    for page_info in pending_pages:
        print(f"      - 页码 {page_info['page_num']}: {page_info['reason']}")
    
    print("-" * 50)
    print("    💡 提示：修正完成后运行以下命令重新整合:")
    print(f"         python main.py reintegrate --task-id {correction_metadata['task_id']}")
    print("-" * 50)
    
    return {
        "phase2_results_with_placeholders": phase2_with_placeholders,
        "correction_metadata": correction_metadata,
        "has_pending_pages": True
    }


# ==========================================
# 本地测试入口
# ==========================================

if __name__ == "__main__":
    print("=" * 50)
    print("🧪 Phase 4 人工急诊室测试（占位符模式）")
    print("=" * 50)
    
    # 模拟 Phase 2 传过来的包含乱码页的数据
    mock_data = [
        {
            "source": "temp_fragments/page_1_pypdf.pdf",
            "route": "pypdf",
            "tool_used": "PyMuPDF",
            "content": "这是正常的第一页内容。",
            "meta": {"table_at_top": False, "table_at_bottom": False}
        },
        {
            "source": "temp_fragments/page_2_human_ui.pdf",
            "route": "human_ui",
            "tool_used": "Human",
            "content": "",
            "meta": {"table_at_top": False, "table_at_bottom": False}
        },
        {
            "source": "temp_fragments/page_3_pypdf.pdf",
            "route": "pypdf",
            "tool_used": "PyMuPDF",
            "content": "这是正常的第三页内容。",
            "meta": {"table_at_top": False, "table_at_bottom": False}
        },
        {
            "source": "temp_fragments/page_4_human_ui.pdf",
            "route": "human_ui",
            "tool_used": "Human",
            "content": "",
            "meta": {"table_at_top": False, "table_at_bottom": False}
        }
    ]
    
    print("\n模拟数据已准备，共 4 页，其中 2 页需要人工修正。\n")
    
    # 运行 Phase 4
    result = run_human_correction(
        phase2_results=mock_data,
        source_pdf="test_main.pdf",
        output_dir="correction_tasks"
    )
    
    # 显示结果
    print("\n🌟 Phase 4 输出结果:")
    print("-" * 50)
    print(f"带占位符的碎片数：{len(result['phase2_results_with_placeholders'])}")
    print(f"有待修正页面：{result['has_pending_pages']}")
    
    if result['correction_metadata']:
        print(f"任务 ID: {result['correction_metadata']['task_id']}")
        print(f"问题包位置：{result['correction_metadata']['task_dir']}")
    
    # 显示占位符内容
    print("\n带占位符的内容预览:")
    for fragment in result['phase2_results_with_placeholders']:
        content = fragment.get("content", "")
        if fragment.get("placeholder"):
            print(f"  {os.path.basename(fragment['source'])}: {content}")
    
    print("-" * 50)
    print("✅ 测试完成！")
