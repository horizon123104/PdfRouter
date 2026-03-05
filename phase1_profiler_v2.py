# -*- coding: utf-8 -*-
import fitz  # PyMuPDF
import os
import re

# ==========================================
# 辅助工具：多栏排版启发式探测器
# ==========================================
def detect_multi_column(blocks, page_width):
    """通过文本块物理坐标判断是否为多栏排版"""
    text_blocks = [b for b in blocks if b[6] == 0 and b[4].strip()]
    if len(text_blocks) < 2:
        return False

    mid_x = page_width / 2
    has_left_col = any(b[2] < mid_x + 20 for b in text_blocks)
    has_right_col = any(b[0] > mid_x - 20 for b in text_blocks)

    return has_left_col and has_right_col


# ==========================================
# 核心主函数：Phase 1 探针与路由
# ==========================================
def run_profiler_and_slicer(pdf_path: str, output_dir: str = "temp_fragments"):
    """
    PdfRouter [Phase 1]: 极速探针、健康度检查与物理切片
    (含跨页 BBox 雷达、多栏排版检测、中文语言嗅探)
    """
    os.makedirs(output_dir, exist_ok=True)

    print(f"\n🚀 [Phase 1] 开始全量扫描与解构：{pdf_path}")
    print("-" * 50)

    try:
        doc = fitz.open(pdf_path)
    except Exception as e:
        raise ValueError(f"🛑 致命错误：无法打开 PDF 文件，详情：{e}")

    total_pages = len(doc)
    corrupt_page_count = 0
    routing_list = {}
    pdf_fragments = []

    for page_num in range(total_pages):
        # 初始化所有状态标志位
        route_to = ""
        is_corrupted = False
        table_at_top = False
        table_at_bottom = False
        is_multi_col = False
        has_chinese = False

        try:
            page = doc[page_num]
            page_height = page.rect.height
            page_width = page.rect.width
            text_content = page.get_text("text")
            text_length = len(text_content.strip())
            has_images = len(page.get_images(full=True)) > 0
            blocks = page.get_text("blocks")

            # 1. 物理坐标雷达嗅探跨页表格
            tables = page.find_tables().tables
            has_tables = len(tables) > 0

            if has_tables:
                for table in tables:
                    bbox = table.bbox
                    # 距离页面顶部小于 80 像素，认为是"触顶"表格 (可能承接上一页)
                    if bbox[1] < 80:
                        table_at_top = True
                    # 距离页面底部小于 80 像素，认为是"触底"表格 (可能延续到下一页)
                    if (page_height - bbox[3]) < 80:
                        table_at_bottom = True

            # 2. 高级排版与数学特征
            is_multi_col = detect_multi_column(blocks, page_width)
            has_math_symbols = any(s in text_content for s in ['∑', '∫', '±', '√', '≈', '≠'])

            # 3. 语言嗅探：检测中文字符
            has_chinese = bool(re.search(r'[\u4e00-\u9fff]', text_content))

            # 4. 修复版乱码判断
            if "\ufffd" in text_content and text_content.count("\ufffd") > 5:
                is_corrupted = True
            elif "(cid:" in text_content and text_content.count("(cid:") > 5:
                is_corrupted = True
            elif text_length > 0 and len(re.sub(r'\s', '', text_content)) == 0:
                is_corrupted = True

        except Exception as e:
            print(f"  ⚠️ 页码 {page_num + 1} 物理读取崩溃：{e}")
            is_corrupted = True

        # 5. 智能路由决策树 (加入中英分流)
        if is_corrupted:
            corrupt_page_count += 1
            route_to = "human_ui"
            print(f"  ❌ 页码 {page_num + 1}: 发现严重异常/乱码 -> [Human UI]")
        elif has_images and text_length < 50:
            route_to = "ocr"
            print(f"  🖼️ 页码 {page_num + 1}: 纯图无文本 -> [OCR 引擎]")
        elif has_math_symbols or is_multi_col:
            route_to = "doc2x"
            reason = "数学公式" if has_math_symbols else "双栏排版"
            print(f"  📑 页码 {page_num + 1}: 发现 {reason} -> [Doc2X]")
        elif has_tables and has_chinese:
            route_to = "textin"
            print(f"  📊 页码 {page_num + 1}: 中文复杂表格 -> [TextIn]")
        elif has_tables:
            route_to = "doc2x"
            print(f"  📊 页码 {page_num + 1}: 英文/通用表格 -> [Doc2X]")
        else:
            route_to = "pypdf"
            print(f"  📄 页码 {page_num + 1}: 普通文本 -> [PyMuPDF (极速)]")

        # 6. 物理切片引擎
        fragment_filename = f"page_{page_num + 1}_{route_to}.pdf"
        fragment_path = os.path.join(output_dir, fragment_filename)

        fragment_doc = fitz.open()
        fragment_doc.insert_pdf(doc, from_page=page_num, to_page=page_num)
        fragment_doc.save(fragment_path)
        fragment_doc.close()

        # 7. 记录多维元数据情报
        routing_list[fragment_path] = {
            "route": route_to,
            "table_at_top": table_at_top,
            "table_at_bottom": table_at_bottom,
            "is_multi_col": is_multi_col,
            "has_chinese": has_chinese
        }
        pdf_fragments.append(fragment_path)

    doc.close()

    # 全局熔断检查
    if total_pages > 0:
        corruption_rate = corrupt_page_count / total_pages
        if corruption_rate > 0.8:
            raise ValueError(
                f"🛑 熔断触发！该 PDF 有 {corruption_rate*100:.1f}% 的页面存在严重乱码，"
                "系统拒绝处理该脏数据。"
            )

    print("-" * 50)
    print(f"✅ Phase 1 探针扫描与切片圆满完成！共切分 {total_pages} 页，异常 {corrupt_page_count} 页。")
    return pdf_fragments, routing_list


# ==========================================
#  本地测试入口
# ==========================================
if __name__ == "__main__":
    test_pdf_file = "test_main.pdf"

    if os.path.exists(test_pdf_file):
        try:
            # 运行探针
            fragments, routing = run_profiler_and_slicer(test_pdf_file)

            # 打印带有物理警报的高维路由清单
            print("\n🌟 最终生成的【高维路由元数据清单】:")
            for path, meta in routing.items():
                alert = ""
                if meta['table_at_bottom']:
                    alert += " 🚨[👇底端表格切断警报]"
                if meta['table_at_top']:
                    alert += " 🚨[👆顶端表格延续警报]"
                if meta['is_multi_col']:
                    alert += " 💡[双栏排版检测]"
                if meta['has_chinese']:
                    alert += " 🇨🇳[中文文档]"

                print(f"  {path} ---> {meta['route']}{alert}")

        except Exception as e:
            print(f"\n流水线异常退出：{e}")
    else:
        print(f"⚠️ 找不到测试文件：请先在同级目录放一个名叫 '{test_pdf_file}' 的 PDF 文件进行测试。")
