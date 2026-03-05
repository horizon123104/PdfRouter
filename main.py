# -*- coding: utf-8 -*-
"""
PdfRouter 文档解析Pipeline
===================================
一个专门为RAG场景设计的，旨在为使用者降低pdf解析成本的智能流水线

功能特性:
- 智能探针扫描与路由决策
- 多工具并行解析 (PyMuPDF/TextIn/Doc2X/OCR)
- LLM 智能跨页缝合
- Human-in-the-Loop 人工介入机制
- 质量评分与语义切分
- 多格式导出 (Markdown/JSON/CSV)

使用方法:
    python main.py process your_document.pdf
"""

import os
import sys
import json
import argparse
from typing import Dict, Any, Optional
from datetime import datetime

# 修复 Windows 控制台编码问题
if sys.platform == 'win32':
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

# 导入配置
from config import (
    LLMConfig,
    PathConfig,
    ScoreThreshold,
    ensure_dirs,
    generate_task_id
)

# 导入 Phase 模块
from phase1_profiler_v2 import run_profiler_and_slicer
from phase2_parsers import run_parallel_parsers
from phase3_stitcher import run_phase3_with_eval
from phase4_human_ui import run_human_correction
from phase4_5_reinject import (
    reintegrate_corrected_pages,
    load_task_for_reintegration,
    save_round1_data
)
from phase5_exporter import run_phase5_exporter


# ==========================================
# 第 1 轮：自动处理 + 问题检测
# ==========================================

def run_round1_process(pdf_path: str) -> Dict[str, Any]:
    """
    第 1 轮处理：自动处理 + 问题检测
    流程：
    Phase 1 → Phase 2 → Phase 4 → Phase 3 → Phase 5(中间结果)
    
    Args:
        pdf_path: PDF 文件路径
    
    Returns:
        第 1 轮处理结果
    """
    print("\n" + "=" * 60)
    print("🌟 PdfRouter 第 1 轮处理")
    print("=" * 60)
    print(f"输入文件：{pdf_path}")
    print(f"开始时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 60)
    
    # 确保目录存在
    ensure_dirs()
    
    # ==================== Phase 1: 探针扫描 ====================
    pdf_fragments, routing_list = run_profiler_and_slicer(
        pdf_path=pdf_path,
        output_dir=PathConfig.TEMP_FRAGMENTS_DIR
    )
    
    # ==================== Phase 2: 并行解析 ====================
    phase2_results = run_parallel_parsers(
        routing_list=routing_list,
        max_workers=3
    )
    
    # ==================== Phase 4: 问题页标记 ====================
    phase4_result = run_human_correction(
        phase2_results=phase2_results,
        source_pdf=pdf_path,
        output_dir=PathConfig.CORRECTION_TASKS_DIR
    )
    
    phase2_with_placeholders = phase4_result["phase2_results_with_placeholders"]
    correction_metadata = phase4_result["correction_metadata"]
    has_pending_pages = phase4_result["has_pending_pages"]
    
    # ==================== Phase 3: 缝合 + 评分 ====================
    phase3_result = run_phase3_with_eval(
        phase2_results=phase2_with_placeholders,
        max_llm_failures=5
    )
    
    stitched_markdown = phase3_result["stitched_markdown"]
    eval_score = phase3_result["eval_score"]
    eval_details = phase3_result["eval_details"]
    need_human = phase3_result["need_human_intervention"]
    
    # ==================== Phase 5: 中间结果导出 ====================
    # 如果有待修正页面，先导出中间结果
    if has_pending_pages:
        # 导出带占位符的中间结果
        intermediate_path = os.path.join(
            PathConfig.OUTPUT_DIR,
            PathConfig.OUTPUT_INTERMEDIATE
        )
        with open(intermediate_path, 'w', encoding='utf-8') as f:
            f.write(stitched_markdown)
        
        print(f"\n    📄 中间结果已导出：{intermediate_path}")
    
    # ==================== 保存第 1 轮数据 ====================
    task_id = correction_metadata["task_id"] if correction_metadata else generate_task_id()
    
    save_round1_data(
        task_id=task_id,
        phase2_results=phase2_with_placeholders,
        stitched_markdown=stitched_markdown,
        eval_result={
            "score": eval_score,
            "details": eval_details,
            "need_human_intervention": need_human
        }
    )
    
    # ==================== 结果汇总 ====================
    result = {
        "round": 1,
        "task_id": task_id,
        "source_pdf": pdf_path,
        "total_pages": len(pdf_fragments),
        "has_pending_pages": has_pending_pages,
        "correction_metadata": correction_metadata,
        "eval_score": eval_score,
        "stitched_markdown": stitched_markdown,
        "phase2_results": phase2_with_placeholders
    }
    
    # ==================== 打印报告 ====================
    print("\n" + "=" * 60)
    print("📋 第 1 轮处理完成报告")
    print("=" * 60)
    print(f"任务 ID: {task_id}")
    print(f"总页数：{result['total_pages']}")
    print(f"有待修正页面：{'是' if has_pending_pages else '否'}")
    print(f"质量评分：{eval_score} 分")
    print(f"需要人工介入：{'是' if need_human else '否'}")
    
    if has_pending_pages:
        print("\n⚠️ 有待修正页面，请执行以下操作:")
        print(f"   1. 打开问题包：{correction_metadata['task_dir']}")
        print(f"   2. 修正问题页 PDF")
        print(f"   3. 运行：python main.py reintegrate --task-id {task_id}")
    else:
        print("\n✅ 无需人工介入，继续执行 Phase 5 最终导出...")
        
        # 如果没有待修正页面，直接执行 Phase 5
        phase5_result = run_phase5_exporter(
            stitched_markdown=stitched_markdown,
            phase2_results=phase2_results,
            source_pdf=pdf_path,
            output_dir=PathConfig.OUTPUT_DIR
        )
        
        result["phase5_result"] = phase5_result
        result["round"] = 2  # 直接完成
    
    print("=" * 60)
    
    return result


# ==========================================
# 第 2 轮：修正内容重新注入 + 二次缝合
# ==========================================

def run_round2_reintegrate(task_id: str) -> Dict[str, Any]:
    """
    第 2 轮处理：修正内容重新注入 + 二次缝合
    
    流程：
    Phase 4.5 → Phase 3(二次缝合) → Phase 5(最终导出)
    
    Args:
        task_id: 任务 ID
    
    Returns:
        第 2 轮处理结果
    """
    print("\n" + "=" * 60)
    print("🌟 PdfRouter 第 2 轮处理：修正内容重新注入")
    print("=" * 60)
    print(f"任务 ID: {task_id}")
    print(f"开始时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 60)
    
    # 确保目录存在
    ensure_dirs()
    
    # ==================== 加载第 1 轮数据 ====================
    print("\n📂 加载第 1 轮数据...")
    task_data = load_task_for_reintegration(task_id)
    
    if not task_data:
        print(f"    ❌ 无法加载任务 {task_id} 的数据")
        print("    请确认任务 ID 正确且第 1 轮处理已完成")
        return {"error": "无法加载任务数据"}
    
    correction_metadata = task_data["correction_metadata"]
    phase2_results = task_data.get("phase2_results")
    
    if not phase2_results:
        print("    ❌ 第 1 轮数据中未找到 Phase 2 结果")
        return {"error": "缺少 Phase 2 结果"}
    
    print(f"    ✅ 任务数据加载成功")
    print(f"    - 待修正页面：{len(correction_metadata.get('pending_pages', []))} 页")
    
    # ==================== Phase 4.5: 重新注入 ====================
    phase4_5_result = reintegrate_corrected_pages(
        phase2_results_with_placeholders=phase2_results,
        correction_metadata=correction_metadata
    )
    
    updated_phase2_results = phase4_5_result["updated_phase2_results"]
    correction_stats = phase4_5_result["correction_stats"]
    all_corrected = phase4_5_result["all_corrected"]
    
    if not all_corrected:
        print("\n⚠️ 警告：仍有未修正的页面，最终输出可能包含占位符")
        print("    是否继续执行？(y/n): ", end="")
        choice = input().strip().lower()
        if choice != 'y':
            print("    已取消处理")
            return {"error": "用户取消处理"}
    
    # ==================== Phase 3: 二次缝合 ====================
    phase3_result = run_phase3_with_eval(
        phase2_results=updated_phase2_results,
        max_llm_failures=5
    )
    
    final_stitched_markdown = phase3_result["stitched_markdown"]
    final_eval_score = phase3_result["eval_score"]
    
    # ==================== Phase 5: 最终导出 ====================
    source_pdf = correction_metadata.get("source_pdf", "unknown.pdf")
    
    phase5_result = run_phase5_exporter(
        stitched_markdown=final_stitched_markdown,
        phase2_results=updated_phase2_results,
        source_pdf=source_pdf,
        output_dir=PathConfig.OUTPUT_DIR
    )
    
    # ==================== 生成对比报告 ====================
    comparison_path = generate_comparison_report(
        task_id=task_id,
        round1_markdown=task_data.get("round1_output", ""),
        round2_markdown=final_stitched_markdown,
        output_dir=PathConfig.OUTPUT_DIR
    )
    
    # ==================== 结果汇总 ====================
    result = {
        "round": 2,
        "task_id": task_id,
        "source_pdf": source_pdf,
        "correction_stats": correction_stats,
        "all_corrected": all_corrected,
        "final_eval_score": final_eval_score,
        "phase5_result": phase5_result,
        "comparison_report": comparison_path
    }
    
    # ==================== 打印报告 ====================
    print("\n" + "=" * 60)
    print("📋 第 2 轮处理完成报告")
    print("=" * 60)
    print(f"任务 ID: {task_id}")
    print(f"修正统计：{correction_stats}")
    print(f"全部完成：{'是 ✅' if all_corrected else '否 ⚠️'}")
    print(f"最终质量评分：{final_eval_score} 分")
    print(f"输出文件：{list(phase5_result['output_files'].values())}")
    print(f"对比报告：{comparison_path}")
    print("=" * 60)
    
    return result


# ==========================================
# 📊 对比报告生成
# ==========================================

def generate_comparison_report(
    task_id: str,
    round1_markdown: str,
    round2_markdown: str,
    output_dir: str
) -> str:
    """生成第 1 轮和第 2 轮的对比报告"""
    
    # 计算简单统计
    round1_chars = len(round1_markdown)
    round2_chars = len(round2_markdown)
    round1_placeholders = round1_markdown.count("CORRECTION_NEEDED")
    round2_placeholders = round2_markdown.count("CORRECTION_NEEDED")
    
    report = f"""# PdfRouter 处理对比报告

**任务 ID**: {task_id}
**生成时间**: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}

## 统计对比

| 指标 | 第 1 轮 | 第 2 轮 | 变化 |
|------|-------|-------|------|
| 字符数 | {round1_chars} | {round2_chars} | {round2_chars - round1_chars:+d} |
| 占位符数量 | {round1_placeholders} | {round2_placeholders} | {round2_placeholders - round1_placeholders:+d} |

## 第 1 轮输出（带占位符）

```markdown
{round1_markdown[:1000]}...
```

## 第 2 轮输出（完整）

```markdown
{round2_markdown[:1000]}...
```

---
*报告由 PdfRouter 自动生成*
"""
    
    comparison_path = os.path.join(output_dir, f"comparison_{task_id}.md")
    os.makedirs(os.path.dirname(comparison_path) or '.', exist_ok=True)
    
    with open(comparison_path, 'w', encoding='utf-8') as f:
        f.write(report)
    
    return comparison_path


# ==========================================
# 🎯 一键处理（自动检测修正）
# ==========================================

def run_process_with_human(pdf_path: str) -> Dict[str, Any]:
    """
    一键处理：自动完成第 1 轮 → 等待用户修正 → 第 2 轮
    
    Args:
        pdf_path: PDF 文件路径
    
    Returns:
        最终处理结果
    """
    print("\n" + "=" * 60)
    print("🌟 PdfRouter 一键处理模式")
    print("=" * 60)
    
    # 第 1 轮处理
    round1_result = run_round1_process(pdf_path)
    
    if round1_result.get("round") == 2:
        # 第 1 轮已完成（无需人工介入）
        return round1_result
    
    # 检查是否有待修正页面
    if not round1_result.get("has_pending_pages"):
        return round1_result
    
    # 等待用户修正
    task_id = round1_result["task_id"]
    
    print("\n" + "=" * 60)
    print("⏳ 等待用户修正问题页...")
    print("=" * 60)
    print(f"\n问题包位置：{round1_result['correction_metadata']['task_dir']}")
    print("\n修正完成后请输入 'done' 继续处理，或输入 'quit' 退出:")
    
    while True:
        user_input = input("\n>> ").strip().lower()
        
        if user_input == 'done':
            print("\n继续执行第 2 轮处理...")
            round2_result = run_round2_reintegrate(task_id)
            return {
                "round1": round1_result,
                "round2": round2_result
            }
        elif user_input == 'quit':
            print("已退出处理流程")
            print(f"\n💡 提示：稍后可运行以下命令继续处理:")
            print(f"   python main.py reintegrate --task-id {task_id}")
            return {"error": "用户退出"}
        else:
            print("无效输入，请输入 'done' 或 'quit'")


# ==========================================
# CLI 命令行入口
# ==========================================

def main():
    parser = argparse.ArgumentParser(
        description="PdfRouter 智能文档解析流水线",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
使用示例:
  # 第 1 轮处理
  python main.py process your_document.pdf
  
  # 第 2 轮重新注入（修正完成后）
  python main.py reintegrate --task-id task_20260302_103000
  
  # 一键处理（自动等待用户修正）
  python main.py process_with_human your_document.pdf
        """
    )
    
    subparsers = parser.add_subparsers(dest='command', help='可用命令')
    
    # process 命令
    process_parser = subparsers.add_parser('process', help='第 1 轮处理')
    process_parser.add_argument('pdf_path', help='PDF 文件路径')
    
    # reintegrate 命令
    reintegrate_parser = subparsers.add_parser('reintegrate', help='第 2 轮重新注入')
    reintegrate_parser.add_argument('--task-id', required=True, help='任务 ID')
    reintegrate_parser.add_argument('--all', action='store_true', help='处理所有未完成的任务')
    
    # process_with_human 命令
    process_human_parser = subparsers.add_parser('process_with_human', help='一键处理')
    process_human_parser.add_argument('pdf_path', help='PDF 文件路径')
    
    args = parser.parse_args()
    
    if args.command == 'process':
        run_round1_process(args.pdf_path)
    
    elif args.command == 'reintegrate':
        if args.all:
            print("⚠️ 批量处理功能尚未实现")
        else:
            run_round2_reintegrate(args.task_id)
    
    elif args.command == 'process_with_human':
        run_process_with_human(args.pdf_path)
    
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
