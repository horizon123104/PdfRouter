# -*- coding: utf-8 -*-
"""
Phase 4.5: 修正内容重新注入模块
===============================
功能说明:
1. 读取用户修正后的 .md 文件
2. 替换 Phase 2 结果中的占位符
3. 更新路由状态为 "human_corrected"
4. 为 Phase 3 二次缝合准备完整数据
"""

import os
import json
import re
from typing import List, Dict, Any, Optional
from datetime import datetime


# ==========================================
# Phase 4.5: 修正内容重新注入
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


def load_correction_tasks(task_dir: str) -> Optional[Dict[str, Any]]:
    """
    加载任务清单 JSON
    
    Args:
        task_dir: 任务目录
    
    Returns:
        任务清单字典，如果不存在则返回 None
    """
    tasks_path = os.path.join(task_dir, "correction_tasks.json")
    
    if not os.path.exists(tasks_path):
        return None
    
    with open(tasks_path, 'r', encoding='utf-8') as f:
        return json.load(f)


def scan_corrected_files(corrected_dir: str) -> Dict[int, str]:
    """
    扫描已修正的文件
    
    Args:
        corrected_dir: 修正文件目录
    
    Returns:
        {页码：文件路径} 的映射字典
    """
    corrected_files = {}
    
    if not os.path.exists(corrected_dir):
        return corrected_files
    
    for filename in os.listdir(corrected_dir):
        if filename.endswith("_corrected.md"):
            # 提取页码：page_X_corrected.md
            try:
                page_str = filename.replace("page_", "").replace("_corrected.md", "")
                page_num = int(page_str)
                file_path = os.path.join(corrected_dir, filename)
                corrected_files[page_num] = file_path
            except ValueError:
                continue
    
    return corrected_files


def load_corrected_content(file_path: str) -> str:
    """
    读取修正后的内容
    
    Args:
        file_path: 修正文件路径
    
    Returns:
        修正后的 Markdown 内容
    """
    with open(file_path, 'r', encoding='utf-8') as f:
        return f.read().strip()


def reintegrate_corrected_pages(
    phase2_results_with_placeholders: List[Dict[str, Any]],
    correction_metadata: Dict[str, Any]
) -> Dict[str, Any]:
    """
    Phase 4.5 主函数：将用户修正后的内容重新整合到流程中
    
    Args:
        phase2_results_with_placeholders: 带占位符的 Phase 2 结果
        correction_metadata: Phase 4 导出的任务元数据
    
    Returns:
        {
            "updated_phase2_results": [...],
            "correction_stats": {
                "total_pending": 3,
                "corrected": 2,
                "skipped": 1
            },
            "all_corrected": True/False
        }
    """
    print("\n🔄 [Phase 4.5] 修正内容重新注入...")
    print("-" * 50)
    
    # 1. 获取任务目录
    task_dir = correction_metadata.get("task_dir", "")
    corrected_dir = os.path.join(task_dir, "corrected")
    
    # 2. 扫描已修正的文件
    corrected_files = scan_corrected_files(corrected_dir)
    
    if not corrected_files:
        print("    ⚠️ 警告：corrected/ 目录中未找到任何修正文件")
        print(f"    请确保已将修正后的 .md 文件放入：{corrected_dir}")
        print("-" * 50)
        
        # 返回原始数据，不做修改
        return {
            "updated_phase2_results": phase2_results_with_placeholders,
            "correction_stats": {
                "total_pending": len(correction_metadata.get("pending_pages", [])),
                "corrected": 0,
                "skipped": 0
            },
            "all_corrected": False
        }
    
    # 3. 创建页码到修正内容的映射
    corrected_contents = {}
    for page_num, file_path in corrected_files.items():
        content = load_corrected_content(file_path)
        corrected_contents[page_num] = content
        print(f"    ✅ 已加载页码 {page_num} 的修正内容 ({len(content)} 字符)")
    
    # 4. 遍历 Phase 2 结果，替换占位符
    updated_results = []
    corrected_count = 0
    skipped_count = 0
    
    for fragment in phase2_results_with_placeholders:
        # 检查是否是占位符片段
        if fragment.get("placeholder", False):
            page_num = extract_page_num(fragment.get("source", ""))
            
            if page_num in corrected_contents:
                # 有修正内容：替换
                updated_fragment = fragment.copy()
                updated_fragment["content"] = corrected_contents[page_num]
                updated_fragment["route"] = "human_corrected"
                updated_fragment["placeholder"] = False
                updated_fragment["correction_status"] = "completed"
                updated_results.append(updated_fragment)
                corrected_count += 1
                print(f"    ✅ 页码 {page_num}: 占位符已替换为修正内容")
            else:
                # 无修正内容：保持占位符，记录为跳过
                updated_fragment = fragment.copy()
                updated_fragment["correction_status"] = "skipped"
                updated_results.append(updated_fragment)
                skipped_count += 1
                print(f"    ⏭️ 页码 {page_num}: 未找到修正内容，保持占位符")
        else:
            # 正常片段：保持不变
            updated_results.append(fragment)
    
    # 5. 统计结果
    total_pending = corrected_count + skipped_count
    all_corrected = skipped_count == 0
    
    print("-" * 50)
    print("📋 Phase 4.5 注入完成报告")
    print(f"    待修正页面总数：{total_pending}")
    print(f"    ✅ 已修正：{corrected_count} 页")
    print(f"    ⏭️ 已跳过：{skipped_count} 页")
    print(f"    全部完成：{'是 ✅' if all_corrected else '否 ⚠️'}")
    print("-" * 50)
    
    if not all_corrected:
        print("    ⚠️ 警告：仍有占位符未被替换，最终输出可能包含不完整内容")
        print("    请检查 corrected/ 目录是否包含所有待修正页面的文件")
        print("-" * 50)
    
    return {
        "updated_phase2_results": updated_results,
        "correction_stats": {
            "total_pending": total_pending,
            "corrected": corrected_count,
            "skipped": skipped_count
        },
        "all_corrected": all_corrected
    }


def load_task_for_reintegration(task_id: str) -> Optional[Dict[str, Any]]:
    """
    加载任务数据用于重新整合
    
    Args:
        task_id: 任务 ID
    
    Returns:
        包含任务元数据和 Phase 2 结果的字典
    """
    # 查找任务目录
    tasks_base_dir = "correction_tasks"
    task_dir = os.path.join(tasks_base_dir, task_id)
    
    if not os.path.exists(task_dir):
        print(f"    ❌ 任务目录不存在：{task_dir}")
        return None
    
    # 加载任务清单
    correction_metadata = load_correction_tasks(task_dir)
    
    if not correction_metadata:
        print("    ❌ 无法加载任务清单 JSON")
        return None
    
    # 尝试加载 Phase 2 结果（如果保存了）
    phase2_results_path = os.path.join(task_dir, "phase2_results.json")
    phase2_results = None
    
    if os.path.exists(phase2_results_path):
        with open(phase2_results_path, 'r', encoding='utf-8') as f:
            phase2_results = json.load(f)
    
    return {
        "task_id": task_id,
        "task_dir": task_dir,
        "correction_metadata": correction_metadata,
        "phase2_results": phase2_results
    }


def save_round1_data(
    task_id: str,
    phase2_results: List[Dict[str, Any]],
    stitched_markdown: str,
    eval_result: Dict[str, Any]
) -> str:
    """
    保存第 1 轮处理结果（用于第 2 轮整合）
    
    Args:
        task_id: 任务 ID
        phase2_results: Phase 2 结果
        stitched_markdown: 第 1 轮缝合输出
        eval_result: 评估结果
    
    Returns:
        保存路径
    """
    task_dir = os.path.join("correction_tasks", task_id)
    os.makedirs(task_dir, exist_ok=True)
    
    # 保存 Phase 2 结果
    phase2_path = os.path.join(task_dir, "phase2_results.json")
    with open(phase2_path, 'w', encoding='utf-8') as f:
        json.dump(phase2_results, f, ensure_ascii=False, indent=2)
    
    # 保存第 1 轮输出
    round1_path = os.path.join(task_dir, "round1_output.md")
    with open(round1_path, 'w', encoding='utf-8') as f:
        f.write(stitched_markdown)
    
    # 保存评估结果
    eval_path = os.path.join(task_dir, "eval_result.json")
    with open(eval_path, 'w', encoding='utf-8') as f:
        json.dump(eval_result, f, ensure_ascii=False, indent=2)
    
    print(f"    ✅ 第 1 轮数据已保存：{task_dir}")
    
    return task_dir


# ==========================================
# 本地测试入口
# ==========================================

if __name__ == "__main__":
    print("=" * 50)
    print("🧪 Phase 4.5 重新注入模块测试")
    print("=" * 50)
    
    # 模拟带占位符的 Phase 2 结果
    mock_phase2_with_placeholders = [
        {
            "source": "temp_fragments/page_1_pypdf.pdf",
            "route": "pypdf",
            "tool_used": "PyMuPDF",
            "content": "这是正常的第一页内容。",
            "placeholder": False
        },
        {
            "source": "temp_fragments/page_2_human_ui.pdf",
            "route": "human_ui_placeholder",
            "tool_used": "Human",
            "content": "<!-- AUTO-RAG-CORRECTION-NEEDED: page_2 -->",
            "placeholder": True
        },
        {
            "source": "temp_fragments/page_3_pypdf.pdf",
            "route": "pypdf",
            "tool_used": "PyMuPDF",
            "content": "这是正常的第三页内容。",
            "placeholder": False
        },
        {
            "source": "temp_fragments/page_4_human_ui.pdf",
            "route": "human_ui_placeholder",
            "tool_used": "Human",
            "content": "<!-- AUTO-RAG-CORRECTION-NEEDED: page_4 -->",
            "placeholder": True
        }
    ]
    
    # 模拟任务元数据
    mock_correction_metadata = {
        "task_id": "task_test_001",
        "task_dir": "correction_tasks/task_test_001",
        "pending_pages": [
            {"page_num": 2, "fragment_path": "page_2_human_ui.pdf"},
            {"page_num": 4, "fragment_path": "page_4_human_ui.pdf"}
        ]
    }
    
    # 创建测试用的修正文件
    test_corrected_dir = "correction_tasks/task_test_001/corrected"
    os.makedirs(test_corrected_dir, exist_ok=True)
    
    with open(os.path.join(test_corrected_dir, "page_2_corrected.md"), 'w', encoding='utf-8') as f:
        f.write("这是页码 2 的修正内容（已修复）。")
    
    # 注意：页码 4 没有提供修正文件，用于测试跳过逻辑
    
    print("\n模拟数据已准备:")
    print(f"  - 带占位符的碎片数：{len(mock_phase2_with_placeholders)}")
    print(f"  - 待修正页面：2 页 (页码 2 和 4)")
    print(f"  - 已修正文件：1 页 (仅页码 2)")
    print()
    
    # 运行重新注入
    result = reintegrate_corrected_pages(
        phase2_results_with_placeholders=mock_phase2_with_placeholders,
        correction_metadata=mock_correction_metadata
    )
    
    # 显示结果
    print("\n🌟 Phase 4.5 输出结果:")
    print("-" * 50)
    print(f"更新后的碎片数：{len(result['updated_phase2_results'])}")
    print(f"修正统计：{result['correction_stats']}")
    print(f"全部完成：{result['all_corrected']}")
    
    # 显示内容变化
    print("\n内容变化预览:")
    for fragment in result['updated_phase2_results']:
        content = fragment.get("content", "")[:50]
        status = fragment.get("correction_status", "unchanged")
        print(f"  {os.path.basename(fragment['source'])}: [{status}] {content}...")
    
    print("-" * 50)
    print("✅ 测试完成！")
