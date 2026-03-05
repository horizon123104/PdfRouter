# -*- coding: utf-8 -*-
import fitz  # PyMuPDF
import requests
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# 引入您写好的统一配置中心
from config import Doc2XConfig, TextInConfig 

# ==========================================
# 1. 真实解析器工具箱 (API 接入层)
# ==========================================

def _create_session_with_retry():
    """创建带自动重试的 requests Session"""
    session = requests.Session()
    # 彻底关闭系统 HTTP 代理读取，防止 ProxyError 10054 报错
    session.trust_env = False 
    
    retry = Retry(
        total=3,
        backoff_factor=1,
        status_forcelist=[429, 500, 502, 503, 504]
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    return session

api_session = _create_session_with_retry()

def parse_with_pypdf(pdf_path: str) -> str:
    """【极速通道】处理单栏纯文本，0 成本秒出"""
    text = ""
    try:
        doc = fitz.open(pdf_path)
        for page in doc:
            text += page.get_text("text")
        doc.close()
        return text.strip()
    except Exception as e:
        print(f"    ⚠️ PyPDF 解析失败：{e}")
        return ""

def call_textin_api(pdf_path: str) -> str:
    """
    【真实 API】调用 TextIn 解析复杂的中文财务报表
    """
    # 直接从您的 config.py 中读取凭证
    APP_ID = TextInConfig.APP_ID
    SECRET_CODE = TextInConfig.SECRET_CODE

    # 替换为 TextIn 官方版的 API 路径
    url = "https://api.textin.com/ai/service/v1/pdf_to_markdown"
    headers = {
        "x-ti-app-id": APP_ID,
        "x-ti-secret-code": SECRET_CODE
    }

    with open(pdf_path, 'rb') as f:
        file_data = f.read()

    response = api_session.post(url, headers=headers, data=file_data, timeout=120)
    response.raise_for_status()

    result = response.json()
    
    if result.get("code") != 200:
        error_msg = result.get("message", f"TextIn 返回错误码：{result.get('code')}")
        raise ValueError(f"TextIn API 失败：{error_msg}")
    
    return result.get("result", {}).get("markdown", "")


def call_doc2x_api(pdf_path: str) -> str:
    """
    【官方库接入】调用 Doc2X 解析复杂排版文档
    需要先安装依赖: pip install pdfdeal
    """
    # 🌟 杀手锏：强制关闭本次 Python 运行时的系统代理
    os.environ['http_proxy'] = ''
    os.environ['https_proxy'] = ''
    os.environ['HTTP_PROXY'] = ''
    os.environ['HTTPS_PROXY'] = ''

    try:
        from pdfdeal import Doc2X
    except ImportError:
        raise ImportError("请先在终端运行: pip install pdfdeal")

    # 1.  直接从您的 config.py 读取密钥
    API_KEY = Doc2XConfig.API_KEY
    
    # 明确打印出当前到底使用的是哪个 Key 的尾号，帮您确认充值的账号是否匹配
    print(f"\n👉 [Doc2X 节点] 准备就绪，正在使用的 Key: {API_KEY[:8]}...{API_KEY[-4:]}")
    
    # 2. 初始化客户端
    client = Doc2X(apikey=API_KEY)
    
    output_dir = "temp_doc2x_output"
    os.makedirs(output_dir, exist_ok=True)
    
    # 3. 发起官方一键解析（使用截图里的 v3-2026 最新模型）
    success, failed, flag = client.pdf2file(
        pdf_file=pdf_path,
        output_path=output_dir,
        output_format="md"
    )
    
    # 4. 读取解析结果
    if success:
        md_filename = os.path.basename(pdf_path).replace('.pdf', '.md')
        md_file_path = os.path.join(output_dir, md_filename)
        
        with open(md_file_path, 'r', encoding='utf-8') as f:
            content = f.read()
            
        return content
    else:
        raise ValueError("Doc2X 官方库解析失败，请检查网络或额度。")

def call_ocr_with_paddle(pdf_path: str) -> str:
    """【真实 OCR】使用 PaddleOCR 识别纯图片扫描件"""
    try:
        from paddleocr import PaddleOCR
        
        # 初始化 OCR 模型
        ocr = PaddleOCR(use_angle_cls=True, lang="ch", show_log=False)
        
        doc = fitz.open(pdf_path)
        full_text = ""
        
        for page in doc:
            pix = page.get_pixmap(matrix=fitz.Matrix(2, 2))
            img_data = pix.tobytes("png")
            
            result = ocr.ocr(img_data, cls=True)
            if result and result[0]:
                for line in result[0]:
                    full_text += line[1][0] + "\n"
        
        doc.close()
        return full_text.strip()
        
    except ImportError:
        print("    ⚠️ PaddleOCR 未安装 (pip install paddlepaddle paddleocr)，降级为 PyMuPDF")
        return parse_with_pypdf(pdf_path)
    except Exception as e:
        print(f"    ⚠️ PaddleOCR 识别失败：{e}，降级为 PyMuPDF")
        return parse_with_pypdf(pdf_path)

def call_ocr_api(pdf_path: str) -> str:
    """【视觉通道】纯图片扫描件 - 调用 PaddleOCR"""
    return call_ocr_with_paddle(pdf_path)

# ==========================================
# 2. 独立工作节点 (Worker)
# ==========================================

def _process_single_fragment(fragment_path: str, meta_info: dict) -> dict:
    route_target = meta_info.get("route", "pypdf")
    start_time = time.time()

    try:
        if route_target == "pypdf":
            md_content = parse_with_pypdf(fragment_path)
            tool_used = "PyMuPDF"
        elif route_target == "textin":
            md_content = call_textin_api(fragment_path)
            tool_used = "TextIn_API"
        elif route_target == "doc2x":
            md_content = call_doc2x_api(fragment_path)
            tool_used = "Doc2X_API"
        elif route_target == "ocr":
            md_content = call_ocr_api(fragment_path)
            tool_used = "OCR_Paddle"
        elif route_target == "human_ui":
            md_content = "【🚨 乱码严重，等待修复】"
            tool_used = "Human"
        else:
            md_content = parse_with_pypdf(fragment_path)
            tool_used = "PyMuPDF_Fallback"

    except Exception as e:
        print(f"    ⚠️ [降级告警] {route_target} API 失败，原因：{e}。强制降级为 PyMuPDF。")
        md_content = parse_with_pypdf(fragment_path)
        tool_used = f"PyMuPDF_Fallback_from_{route_target}"

    cost_time = round(time.time() - start_time, 2)

    return {
        "source": fragment_path,
        "tool_used": tool_used,
        "cost_time": cost_time,
        "content": md_content,
        "meta": meta_info
    }

# ==========================================
# 3. 主控并发引擎 (Orchestrator)
# ==========================================

def run_parallel_parsers(routing_list: dict, max_workers: int = 3) -> list:
    """
    Phase 2 主控台：遍历高维清单，分发任务，并【完整保留元数据】
    """
    print(f"\n⚡ [Phase 2] 启动真实并发解析引擎 (线程数：{max_workers})...")
    print("-" * 50)

    results_dict = {}

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        future_to_path = {
            executor.submit(_process_single_fragment, path, meta): path
            for path, meta in routing_list.items()
        }

        for future in as_completed(future_to_path):
            path = future_to_path[future]
            try:
                res = future.result()
                results_dict[path] = res
                print(f"  ✅ 完成 [{res['tool_used']:<20}]: {os.path.basename(path)} (耗时 {res['cost_time']}s)")
            except Exception as exc:
                print(f"  ❌ {os.path.basename(path)} 任务彻底崩溃：{exc}")

    # 强制重新按原物理顺序排队
    ordered_results = []
    for path in routing_list.keys():
        if path in results_dict:
            ordered_results.append(results_dict[path])

    print("-" * 50)
    print(f"🎉 Phase 2 真实解析完毕！成功获取 {len(ordered_results)} 份 Markdown 碎片。")
    return ordered_results

# ==========================================
# 本地测试入口
# ==========================================
if __name__ == "__main__":
    # 模拟 Phase 1 传过来的高维字典格式
    mock_routing = {
        "temp_fragments/page_1_pypdf.pdf": {
            "route": "pypdf",
            "table_at_top": False,
            "table_at_bottom": True,
            "is_multi_col": False,
            "has_chinese": True
        },
        "temp_fragments/page_2_doc2x.pdf": {
            "route": "doc2x",
            "table_at_top": True,
            "table_at_bottom": False,
            "is_multi_col": True,
            "has_chinese": False
        }
    }
    
    print("🧪 Phase 2 解析器测试 (Mock 模式)")
    results = run_parallel_parsers(mock_routing, max_workers=2)
    
    print("\n🌟 Phase 2 输出数据结构抽查:")
    for res in results:
        print(f"\n[{res['source']}] (工具：{res['tool_used']}, 耗时：{res['cost_time']}s)")
        print(f"情报：{res['meta']}")
        print(f"内容预览：{res['content'][:50]}...")