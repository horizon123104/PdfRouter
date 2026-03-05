# -*- coding: utf-8 -*-
"""
PdfRouter 配置管理模块
============================
集中管理所有 API 密钥、模型配置、路径配置和评分阈值
"""

import os
from dotenv import load_dotenv
from typing import Optional

# 加载 .env 文件
load_dotenv()


# ==========================================
# 📡 LLM 配置
# ==========================================
class LLMConfig:
    """大模型客户端配置"""
    
    # API 配置
    API_KEY: str = os.getenv("LLM_API_KEY", "DASHSCOPE")
    BASE_URL: str = os.getenv("LLM_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1")
    MODEL_NAME: str = os.getenv("LLM_MODEL_NAME", "qwen-plus")
    
    # 请求参数
    TEMPERATURE: float = 0.0  # 缝合/评分时使用低温度保证稳定性
    MAX_TOKENS: int = 1500
    TIMEOUT: int = 30
    
    @classmethod
    def is_available(cls) -> bool:
        """检查 LLM 配置是否可用"""
        return bool(cls.API_KEY and cls.API_KEY != "YOUR_API_KEY")


# ==========================================
# 📡 第三方 API 配置
# ==========================================
class TextInConfig:
    """TextIn API 配置（中文表格解析）"""
    APP_ID: str = os.getenv("TEXTIN_APP_ID")
    SECRET_CODE: str = os.getenv("TEXTIN_SECRET_CODE")


class Doc2XConfig:
    """Doc2X API 配置（公式/双栏解析）"""
    API_KEY: str = os.getenv("DOC2X_API_KEY")


# ==========================================
# 📊 评分阈值配置
# ==========================================
class ScoreThreshold:
    """质量评分阈值配置"""
    
    # Phase 1: 健康度熔断阈值
    PHASE1_CORRUPTION_LIMIT: float = 0.8  # 80% 乱码率熔断
    
    # Phase 3: LLM 评分路由阈值
    PHASE3_EXCELLENT: float = 90.0  # 优秀，直接导出
    PHASE3_GOOD: float = 85.0       # 良好，可接受
    PHASE3_MEDIUM: float = 70.0     # 中等，建议复核
    PHASE3_POOR: float = 70.0       # 差，必须修正
    
    # Phase 5: Chunk 质量阈值
    CHUNK_HIGH_QUALITY: float = 90.0   # 高质量 Chunk
    CHUNK_LOW_QUALITY: float = 60.0    # 低质量 Chunk 警告


# ==========================================
# 📁 路径配置
# ==========================================
class PathConfig:
    """路径配置"""
    
    # 输入输出目录
    TEMP_FRAGMENTS_DIR: str = "temp_fragments"
    OUTPUT_DIR: str = "output"
    CORRECTION_TASKS_DIR: str = "correction_tasks"
    
    # 输出文件名
    OUTPUT_INTERMEDIATE: str = "intermediate.md"
    OUTPUT_FINAL: str = "final.md"
    OUTPUT_CHUNKS: str = "chunks.json"
    OUTPUT_METADATA: str = "metadata.json"
    OUTPUT_COMPARISON: str = "comparison.md"


# ==========================================
# ⚙️ 处理参数配置
# ==========================================
class ProcessConfig:
    """处理参数配置"""
    
    # Phase 2: 并发解析
    MAX_WORKERS: int = 3  # 避免触发 API 速率限制
    
    # Phase 3: 缝合
    MAX_LLM_FAILURES: int = 5  # LLM 失败次数上限
    
    # Phase 4: 问题页
    PLACEHOLDER_TEMPLATE: str = "<!-- AUTO-RAG-CORRECTION-NEEDED: page_{page_num} -->"
    
    # 表格检测
    TABLE_EDGE_THRESHOLD: int = 80  # 距离页面边缘 80 像素判定为跨页表格
    
    # 多栏检测
    MULTI_COL_BLOCK_THRESHOLD: int = 30  # 文本块数量阈值


# ==========================================
# 🛠️ 工具函数
# ==========================================

def get_llm_client():
    """获取 LLM 客户端（兼容 OpenAI 格式）"""
    if not LLMConfig.is_available():
        return None
    
    try:
        from openai import OpenAI
        return OpenAI(
            api_key=LLMConfig.API_KEY,
            base_url=LLMConfig.BASE_URL
        )
    except ImportError:
        print("    ⚠️ 未安装 openai 库：pip install openai")
        return None


def ensure_dirs():
    """确保所有必要的目录存在"""
    os.makedirs(PathConfig.TEMP_FRAGMENTS_DIR, exist_ok=True)
    os.makedirs(PathConfig.OUTPUT_DIR, exist_ok=True)
    os.makedirs(PathConfig.CORRECTION_TASKS_DIR, exist_ok=True)


def generate_task_id() -> str:
    """生成唯一的任务 ID"""
    from datetime import datetime
    return f"task_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
