# -*- coding: utf-8 -*-
import os
import re
import json
from openai import OpenAI

# ==========================================
# 1. 大模型缝合 (LLM 客户端)
# ==========================================

def _get_llm_client():
    """初始化大模型客户端 (兼容 OpenAI 格式，适用于 DeepSeek, Qwen 等)"""
    api_key = os.getenv("LLM_API_KEY", "")
    base_url = os.getenv("LLM_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1")
    
    if not api_key or api_key == "YOUR_API_KEY":
        print("    ⚠️ 未配置 LLM_API_KEY 环境变量，将使用物理拼接兜底")
        return None
    
    return OpenAI(api_key=api_key, base_url=base_url)

def call_llm_stitcher(tail_block: str, head_block: str, is_table_mode: bool) -> str:
    """
    专门负责缝合跨页断裂点的神级 Prompt
    
    Args:
        tail_block: 上一页尾部片段
        head_block: 下一页头部片段
        is_table_mode: 是否为表格缝合模式
    """
    client = _get_llm_client()
    
    # 降级兜底：如果没有配置 API Key
    if client is None:
        print("      ⚠️ LLM 未初始化，触发物理拼接兜底...")
        return f"{tail_block}\n\n{head_block}"
    
    model_name = os.getenv("LLM_MODEL_NAME", "qwen-plus")

    mode_instruction = ""
    if is_table_mode:
        mode_instruction = """
        【高优规则：表格缝合】
        1. 这两个片段是一个跨页被切断的 Markdown 表格。
        2. 请将它们合并为一个标准、对齐的 Markdown 表格。
        3. 🚨 极其重要：如果 [下一页头部] 包含了重复的表头（如 | 项目 | 金额 | 以及 |---|---|），请【坚决剔除】重复表头，只保留纯数据行拼接到上一个表格底部。
        4. 确保表格列数对齐，不要丢失任何数据行。
        """
    else:
        mode_instruction = """
        【高优规则：段落缝合】
        1. 这两个片段可能是被分页切断的段落/句子。
        2. 请将它们补齐成一段连贯的话，确保语义通顺。
        3. 🚨 极其重要：坚决剔除夹在中间的孤立数字（页码）、"某某年度报告"等页眉页脚噪声。
        4. 如果上一页结尾句子不完整，请根据下一页开头的内容进行合理补全。
        """

    system_prompt = f"""你是一个极其严谨的工业级数据清洗专家（AI 骨科医生）。
你的唯一任务是将两个因为物理分页而断裂的 Markdown 文本块完美缝合。

{mode_instruction}

【全局铁律】
1. 绝对不要输出任何多余的解释性文字（如"好的"、"缝合结果如下"）。
2. 绝对不要使用 ```markdown 等代码块包裹输出，直接输出原生文本！
3. 如果判断它们在逻辑上是完全独立的两个段落，请用两个换行符 \\n\\n 将它们正常连接输出。
4. 保持原始数据的准确性，严禁篡改数字、日期等关键信息。
"""

    user_prompt = f"""[上一页尾部片段 (Tail)]:
{tail_block}

====================

[下一页头部片段 (Head)]:
{head_block}"""

    try:
        response = client.chat.completions.create(
            model=model_name,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt}
            ],
            temperature=0.0,
            max_tokens=1500,
            timeout=30
        )
        result = response.choices[0].message.content.strip()

        # 工业级清洗：防止某些笨模型还是加上了 markdown 标记
        result = re.sub(r"^```markdown\n|```$", "", result, flags=re.MULTILINE).strip()
        return result

    except Exception as e:
        print(f"      ⚠️ LLM 缝合失败 ({e})，触发物理降级兜底...")
        return f"{tail_block}\n\n{head_block}"


# ==========================================
# 2. 结构化块提取器 (智能识别表格/列表/段落)
# ==========================================

def split_markdown_blocks(markdown_text: str):
    """
    智能切分 Markdown 为逻辑块，优先保护表格和列表的完整性
    
    返回：[(block_type, content), ...]
    block_type: "table", "list", "paragraph", "heading"
    """
    if not markdown_text.strip():
        return []
    
    blocks = []
    lines = markdown_text.split('\n')
    current_block = []
    current_type = None
    
    def finalize_block():
        nonlocal current_block, current_type
        if current_block:
            content = '\n'.join(current_block).strip()
            if content:
                blocks.append((current_type, content))
            current_block = []
            current_type = None
    
    in_table = False
    in_list = False
    
    for line in lines:
        stripped = line.strip()
        
        # 检测表格开始
        if re.match(r'^\|.*\|', stripped) and not in_list:
            if current_type and current_type != "table":
                finalize_block()
            current_type = "table"
            current_block.append(line)
            in_table = True
            continue
        
        # 检测表格分隔行 |---|---|
        if re.match(r'^\|[\s\-:|]+\|', stripped) and in_table:
            current_block.append(line)
            continue
        
        # 检测表格结束
        if in_table and not re.match(r'^\|.*\|', stripped):
            finalize_block()
            in_table = False
        
        # 检测列表项
        if re.match(r'^[\s]*[-*+]\s+', stripped) or re.match(r'^[\s]*\d+\.\s+', stripped):
            if current_type and current_type not in ["list"]:
                finalize_block()
            current_type = "list"
            current_block.append(line)
            in_list = True
            continue
        
        # 检测标题
        if re.match(r'^#{1,6}\s+', stripped):
            finalize_block()
            current_type = "heading"
            current_block.append(line)
            in_list = False
            continue
        
        # 普通段落
        if stripped:
            if current_type and current_type not in ["paragraph"]:
                finalize_block()
            current_type = "paragraph"
            current_block.append(line)
            in_list = False
        else:
            # 空行
            finalize_block()
    
    finalize_block()
    return blocks


def extract_tail_blocks(blocks: list, n: int = 1):
    """提取最后 N 个逻辑块的内容"""
    if not blocks:
        return ""
    tail_blocks = blocks[-n:]
    return '\n\n'.join([content for _, content in tail_blocks])


def extract_head_blocks(blocks: list, n: int = 1):
    """提取最前 N 个逻辑块的内容"""
    if not blocks:
        return ""
    head_blocks = blocks[:n]
    return '\n\n'.join([content for _, content in head_blocks])


# ==========================================
# 3. 页眉页脚过滤器
# ==========================================

def remove_header_footer(text: str) -> str:
    """
    预处理过滤页眉页脚噪声
    
    过滤模式:
    - 页码：- 3 - , 第 3 页，Page 3
    - 年度报告：2025 年度报告，2025 Annual Report
    - 公司名称 + 报告字样
    """
    if not text:
        return text
    
    lines = text.split('\n')
    filtered_lines = []
    
    for line in lines:
        stripped = line.strip()
        
        # 跳过典型页眉页脚模式
        if re.match(r'^-\s*\d+\s*-$', stripped):  # - 3 -
            continue
        if re.match(r'^第\s*\d+\s*页$', stripped):  # 第 3 页
            continue
        if re.match(r'^Page\s*\d+$', stripped, re.IGNORECASE):  # Page 3
            continue
        if re.match(r'^\d{4}年度报告$', stripped):  # 2025 年度报告
            continue
        if re.match(r'^\d{4}\s*Annual\s*Report$', stripped, re.IGNORECASE):  # 2025 Annual Report
            continue
        if re.match(r'^[\u4e00-\u9fa5]+股份有限公司\s*$', stripped):  # XX 股份有限公司
            continue
        
        filtered_lines.append(line)
    
    return '\n'.join(filtered_lines)


# ==========================================
# 4. Phase 3 核心流水线
# ==========================================

def run_phase3_stitcher(phase2_results: list, max_llm_failures: int = 5) -> str:
    """
    PdfRouter [Phase 3]: 遍历解析碎片，结构化提取边界，LLM 精准缝合

    Args:
        phase2_results: Phase 2 返回的解析结果列表
        max_llm_failures: 最大 LLM 失败次数，超过则降级为纯物理拼接
    """
    print(f"\n🪡 [Phase 3] 启动工业级 LLM 智能跨页缝合引擎...")
    print("-" * 50)

    if not phase2_results:
        return ""

    # 用第一页的文本初始化全局长文
    final_document = phase2_results[0]["content"]
    llm_failure_count = 0

    for i in range(1, len(phase2_results)):
        prev_meta = phase2_results[i-1]["meta"]
        curr_meta = phase2_results[i]["meta"]
        curr_content = phase2_results[i]["content"]

        prev_name = os.path.basename(phase2_results[i-1]["source"])
        curr_name = os.path.basename(phase2_results[i]["source"])

        # 1. 结构化块提取 (智能识别表格/列表/段落)
        doc_blocks = split_markdown_blocks(final_document)
        curr_blocks = split_markdown_blocks(curr_content)

        if not doc_blocks or not curr_blocks:
            final_document += "\n\n" + curr_content
            continue

        # 提取边界块
        tail_block = extract_tail_blocks(doc_blocks, n=1)
        head_block = extract_head_blocks(curr_blocks, n=1)

        # 2. 🌟 预处理：过滤页眉页脚
        head_block_clean = remove_header_footer(head_block)
        tail_block_clean = remove_header_footer(tail_block)

        # 3. 🌟 智能决策树 (优先级：表格 > 多栏 > 句子)
        
        # 优先级 1: 物理雷达检测跨页表格
        is_table_fracture = prev_meta.get("table_at_bottom") and curr_meta.get("table_at_top")
        
        # 优先级 2: 检测是否为表格内容 (即使没有物理标记)
        is_table_content = False
        if not is_table_fracture:
            # 如果头尾都包含表格特征
            tail_is_table = tail_block_clean.count('|') >= 3 and '\n' in tail_block_clean
            head_is_table = head_block_clean.count('|') >= 3 and '\n' in head_block_clean
            if tail_is_table and head_is_table:
                is_table_content = True
                print(f"  🔍 提示：[{prev_name}] -> [{curr_name}] 检测到表格内容连续性")

        # 优先级 3: 检测双栏排版 (利用 Phase 1 的 is_multi_col)
        is_multi_col_transition = prev_meta.get("is_multi_col") or curr_meta.get("is_multi_col")
        
        # 优先级 4: 句子断裂检测 (仅在非表格模式下触发)
        is_sentence_fracture = False
        if not is_table_fracture and not is_table_content and tail_block_clean:
            # 清理后的尾部最后一个字符
            last_char = tail_block_clean.rstrip()[-1] if tail_block_clean.rstrip() else ''
            if last_char not in ['.', '。', '!', '?', '！', '？', ':', '：', '\n']:
                is_sentence_fracture = True

        # 4. 扣动缝合扳机
        healed_block = None
        
        if is_table_fracture or is_table_content:
            print(f"  🚨 警报：[{prev_name}] -> [{curr_name}] 发现【跨页表格断裂】！执行骨科手术...")
            healed_block = call_llm_stitcher(tail_block_clean, head_block_clean, is_table_mode=True)

        elif is_multi_col_transition:
            print(f"  💡 提示：[{prev_name}] -> [{curr_name}] 检测到双栏排版过渡，谨慎处理...")
            # 双栏排版通常不需要特殊缝合，直接拼接即可
            healed_block = None

        elif is_sentence_fracture:
            if llm_failure_count >= max_llm_failures:
                print(f"  ⚠️ 降级：[{prev_name}] -> [{curr_name}] LLM 失败次数过多，使用物理拼接")
                healed_block = None
            else:
                print(f"  ⚠️ 提示：[{prev_name}] -> [{curr_name}] 发现【跨页段落阻断】！执行语意缝合...")
                healed_block = call_llm_stitcher(tail_block_clean, head_block_clean, is_table_mode=False)
                if healed_block == f"{tail_block_clean}\n\n{head_block_clean}":
                    llm_failure_count += 1

        # 5. 重新组装文档
        if healed_block and healed_block != f"{tail_block_clean}\n\n{head_block_clean}":
            # 成功缝合：替换边界块
            doc_contents = [content for _, content in doc_blocks[:-1]]
            curr_contents = [content for _, content in curr_blocks[1:]]
            final_document = "\n\n".join(doc_contents + [healed_block] + curr_contents)
            print(f"      ✅ 缝合成功！")
        else:
            # 无需缝合或缝合失败：直接拼接
            final_document += "\n\n" + curr_content

    print("-" * 50)
    print(f"🎉 Phase 3 缝合完毕！生成了完美闭合的长篇 Markdown 文档。总字符数：{len(final_document)}")
    if llm_failure_count > 0:
        print(f"⚠️ 注：LLM 缝合失败 {llm_failure_count} 次，已自动降级为物理拼接。")
    return final_document


# ==========================================
# 4. LLM 裁判质量评分
# ==========================================

def _rule_based_eval(stitched_markdown: str) -> dict:
    """
    基于规则的快速评分（LLM 不可用时的降级方案）
    
    评分维度：
    - 占位符检测
    - 乱码检测
    - 短段落检测
    """
    score = 100
    
    # 检测占位符
    placeholder_count = stitched_markdown.count("<!-- CORRECTION_NEEDED -->")
    score -= placeholder_count * 10
    
    # 检测乱码
    if "\ufffd" in stitched_markdown:
        score -= 20
    
    # 检测过短段落（可能断裂）
    short_paragraphs = len(re.findall(r'\n[^\n]{1,20}\n', stitched_markdown))
    score -= min(short_paragraphs * 2, 20)
    
    total_score = max(0, score)
    
    return {
        "total_score": total_score,
        "dimensions": {
            "rule_based": True,
            "placeholder_count": placeholder_count
        },
        "feedback": "规则评分，建议使用 LLM 评分获得更准确结果",
        "need_human_intervention": total_score < 85
    }


def call_llm_evaluator(stitched_markdown: str, max_length: int = 5000) -> dict:
    """
    Phase 3 LLM 裁判质量评分
    
    评估维度：
    1. 语义连贯性 (0-30 分)
    2. 表格完整性 (0-30 分)
    3. 格式规范性 (0-20 分)
    4. 无乱码/占位符 (0-20 分)
    
    Args:
        stitched_markdown: 缝合后的 Markdown 文本
        max_length: 最大评估长度（避免 token 超限）
    
    Returns:
        {
            "total_score": 87.5,
            "dimensions": {...},
            "feedback": "改进建议",
            "need_human_intervention": False
        }
    """
    client = _get_llm_client()
    
    if client is None:
        print("    ⚠️ LLM 未初始化，使用规则评分降级方案...")
        return _rule_based_eval(stitched_markdown)
    
    model_name = os.getenv("LLM_MODEL_NAME", "qwen-plus")
    
    system_prompt = """
    你是一个专业的文档质量评估专家。
    请对以下 Markdown 文档进行质量评分（0-100 分）。
    
    评分维度：
    1. 语义连贯性 (0-30 分)：段落之间是否连贯，有无语义断裂
    2. 表格完整性 (0-30 分)：表格是否完整，有无被切断
    3. 格式规范性 (0-20 分)：Markdown 格式是否规范
    4. 无噪声 (0-20 分)：有无乱码、占位符、页眉页脚残留
    
    【强制要求】：
    1. 只输出 JSON 对象，不要包含 ```json 或其他 Markdown 格式。
    2. 不要输出任何 JSON 之外的解释性文字。
    3. 确保 JSON 格式完全正确。
    
    JSON 示例：
    {
        "total_score": 85.5,
        "dimensions": {
            "coherence": 28,
            "table_integrity": 25,
            "format": 18,
            "cleanliness": 19
        },
        "feedback": "具体改进建议",
        "need_human_intervention": false
    }
    """
    
    # 截取部分内容进行评估（避免 token 超限）
    eval_content = stitched_markdown[:max_length]
    
    user_prompt = f"""请评估以下 Markdown 文档的质量：

{eval_content}
"""
    
    try:
        response = client.chat.completions.create(
            model=model_name,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt}
            ],
            temperature=0.1,
            max_tokens=500,
            timeout=30
        )
        
        raw_content = response.choices[0].message.content.strip()
        
        # 🌟 稳健的 JSON 提取逻辑：处理 Markdown 代码块和冗余文本
        json_str = raw_content
        if "```json" in raw_content:
            json_str = raw_content.split("```json")[1].split("```")[0].strip()
        elif "```" in raw_content:
            json_str = raw_content.split("```")[1].split("```")[0].strip()
            
        # 尝试解析
        try:
            result = json.loads(json_str)
        except json.JSONDecodeError:
            # 如果还是失败，尝试正则提取最外层的 {}
            import re
            match = re.search(r'\{.*\}', json_str, re.DOTALL)
            if match:
                result = json.loads(match.group())
            else:
                raise ValueError(f"无法从响应中提取有效的 JSON: {raw_content[:100]}...")
        
        # 确保包含 need_human_intervention 字段
        if "need_human_intervention" not in result:
            result["need_human_intervention"] = result.get("total_score", 100) < 85
        
        return result
        
    except Exception as e:
        print(f"    ⚠️ LLM 评分失败 ({e})，降级为规则评分...")
        return _rule_based_eval(stitched_markdown)


def run_phase3_with_eval(phase2_results: list, max_llm_failures: int = 5) -> dict:
    """
    Phase 3 增强版：缝合 + 质量评估
    
    Args:
        phase2_results: Phase 2 返回的解析结果列表
        max_llm_failures: 最大 LLM 失败次数
    
    Returns:
        {
            "stitched_markdown": "完整文档",
            "eval_score": 87.5,
            "eval_details": {...},
            "need_human_intervention": False
        }
    """
    # 1. 执行缝合
    stitched_markdown = run_phase3_stitcher(phase2_results, max_llm_failures)
    
    # 2. 质量评分
    print("\n⚖️ [Phase 3 质量评估] 开始 LLM 裁判评分...")
    eval_result = call_llm_evaluator(stitched_markdown)
    
    print(f"    评分结果：{eval_result['total_score']} 分")
    if eval_result.get("feedback"):
        print(f"    评估反馈：{eval_result['feedback']}")
    
    return {
        "stitched_markdown": stitched_markdown,
        "eval_score": eval_result["total_score"],
        "eval_details": eval_result,
        "need_human_intervention": eval_result.get("need_human_intervention", False)
    }


# ==========================================
# 本地测试入口
# ==========================================
if __name__ == "__main__":
    import json
    
    # 模拟 Phase 2 传过来的完整数据 (包含 Phase 1 的 5 字段元数据)
    mock_phase2_data = [
        {
            "source": "report_page_1.pdf",
            "route": "textin",
            "meta": {
                "table_at_bottom": True,
                "table_at_top": False,
                "is_multi_col": False,
                "has_chinese": True
            },
            "content": "根据 2025 年财务报表，各核心区域营收情况如下：\n\n| 区域 | 营业收入 | 净利润 |\n|---|---|---|\n| 华东大区 | 5,000,000 | 1,200,000 |\n| 华北大区 | 3,500,000 | 850,000 |"
        },
        {
            "source": "report_page_2.pdf",
            "route": "textin",
            "meta": {
                "table_at_bottom": False,
                "table_at_top": True,
                "is_multi_col": False,
                "has_chinese": True
            },
            "content": "| 区域 | 营业收入 | 净利润 |\n|---|---|---|\n| 华南大区 | 4,200,000 | 900,000 |\n| 西北大区 | 1,100,000 | 200,000 |\n\n总体来看，公司的主营业务保持了强劲的增长势头，特别是在新产品线投向市场后，我们观察到客户的复购率有了显著的提"
        },
        {
            "source": "report_page_3.pdf",
            "route": "pypdf",
            "meta": {
                "table_at_bottom": False,
                "table_at_top": False,
                "is_multi_col": False,
                "has_chinese": True
            },
            "content": "- 3 -\n2025 年度报告\n\n升。这为明年的战略布局打下了坚实基础。"
        }
    ]

    print("🧪 Phase 3 缝合引擎测试（含质量评分）")
    print("⚠️ 请确保配置了 LLM_API_KEY 环境变量，否则将触发物理拼接兜底")
    print("-" * 50)

    result = run_phase3_with_eval(mock_phase2_data)

    print("\n" + "=" * 50)
    print("🌟 【缝合结果 + 质量评分】 🌟\n")
    print(f"缝合文档字符数：{len(result['stitched_markdown'])}")
    print(f"质量评分：{result['eval_score']} 分")
    print(f"需要人工介入：{result['need_human_intervention']}")
    print(f"评估详情：{json.dumps(result['eval_details'], indent=2, ensure_ascii=False)}")
    print("\n" + "=" * 50)
