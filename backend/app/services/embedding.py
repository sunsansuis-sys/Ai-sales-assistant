# -*- coding: utf-8 -*-
"""
Embedding 服务
使用云端 DashScope API（text-embedding-v3）
"""
from app.services import telemetry as obs
import requests
from app.services.model_network import model_request
from typing import List, Optional

from app.config import get_settings

settings = get_settings()


class EmbeddingService:
    """Embedding 服务（云端 DashScope API）"""

    @property
    def configured(self) -> bool:
        return bool((settings.embedding_api_key or settings.ark_api_key)
                    and (settings.embedding_model or settings.ark_embedding_model)
                    and (settings.embedding_base_url or settings.ark_base_url))

    def embed_texts(self, texts: List[str]) -> List[List[float]]:
        """批量生成文本向量"""
        if not texts:
            return []

        # EMBEDDING_* 优先（本地/自建 OpenAI 兼容服务），未配置时回退 ark_*
        api_key = settings.embedding_api_key or settings.ark_api_key
        base_url = (settings.embedding_base_url or settings.ark_base_url).rstrip('/')
        model = settings.embedding_model or settings.ark_embedding_model

        if not api_key or not model:
            raise RuntimeError(
                "未配置 Embedding API，请设置 EMBEDDING_API_KEY 和 EMBEDDING_MODEL"
                "（或 ARK_API_KEY 和 ARK_EMBEDDING_MODEL）"
            )

        url = f"{base_url}/embeddings"
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }

        all_embeddings = []
        batch_size = 16
        for i in range(0, len(texts), batch_size):
            batch = texts[i:i + batch_size]
            payload = {
                "model": model,
                "input": batch,
            }

            with obs.model_call('gen_ai.embed',model) as capture:
                response = model_request('post',url, json=payload, headers=headers, timeout=30)

                if response.status_code != 200:
                    if response.status_code in (408, 429) or response.status_code >= 500:
                        raise requests.exceptions.HTTPError(f"Embedding HTTP {response.status_code}", response=response)
                    raise RuntimeError(f"Cloud Embedding API error: {response.status_code}")

                data = response.json()
                counts = data.get('usage')
                if isinstance(counts,dict):
                    capture['usage'] = dict(prompt_tokens=counts.get('prompt_tokens',counts.get('total_tokens')),
                                            completion_tokens=0)
                rows = data["data"]
                if len(rows) != len(batch):
                    raise ValueError("向量服务返回条数不符")
                if any("index" in row for row in rows):
                    if any(type(row.get("index")) is not int for row in rows):
                        raise ValueError("向量服务返回索引不完整")
                    rows = sorted(rows, key=lambda row: row["index"])
                    if any(row["index"] != idx for idx, row in enumerate(rows)):
                        raise ValueError("向量服务返回索引重复或越界")
                batch_embeddings = [item["embedding"] for item in rows]
            all_embeddings.extend(batch_embeddings)

        return all_embeddings

    def embed_text(self, text: str) -> List[float]:
        """生成单个文本向量"""
        results = self.embed_texts([text])
        return results[0] if results else []


# 单例
_embedding_service: Optional[EmbeddingService] = None


def get_embedding_service() -> EmbeddingService:
    """获取 Embedding 服务单例"""
    global _embedding_service
    if _embedding_service is None:
        _embedding_service = EmbeddingService()
    return _embedding_service
