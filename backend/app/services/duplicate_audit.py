"""跨会话的重复候选审计。只输出暂存 ID，不改变审核结果。"""
from collections import defaultdict
from hashlib import blake2b
import re
import unicodedata

from app.services.cleaning import fingerprint
from app.services.filter import get_data_filter


def _bands(grams):
    # 48 个固定哈希函数，12 组，每组 4 行。只对召回的候选计算真实 Jaccard。
    signature = [2**32] * 48
    for gram in grams:
        data = gram.encode()
        for group in range(3):
            digest = blake2b(data, person=bytes([group]), digest_size=64).digest()
            for offset in range(16):
                value = int.from_bytes(digest[offset*4:offset*4+4], 'little')
                i = group * 16 + offset
                if value < signature[i]:
                    signature[i] = value
    return [(i, *signature[i:i+4]) for i in range(0, 48, 4)]


def audit_duplicates(rows, *, embed=None, jaccard=0.82, cosine=0.96):
    """按 ID 升序传入 (id, cleaned_text)。每条最多推荐一个较早的对照样本。"""
    exact = {}
    buckets = defaultdict(list)
    grams_by_id = {}
    texts = {}
    matches = {}
    data_filter = get_data_filter()
    for row_id, text in rows:
        text = unicodedata.normalize('NFKC', text or '').strip()
        text = re.sub(r'[ \t]+', ' ', text)
        if not text:
            continue
        text = data_filter.desensitize(text)
        key = fingerprint(text)
        if key in exact:
            matches[row_id] = (exact[key], 'exact', 1.0)
            continue
        exact[key] = row_id
        grams = {text[i:i+3] for i in range(len(text)-2)}
        if len(grams) >= 12:
            bands = _bands(grams)
            candidates = {other for band in bands for other in buckets[band]}
            best = jaccard
            for other in sorted(candidates):
                other_grams = grams_by_id[other]
                score = len(grams & other_grams) / len(grams | other_grams)
                if score >= best:
                    matches[row_id] = (other, 'minhash', score)
                    best = score
            if row_id in matches:
                continue
            for band in bands:
                buckets[band].append(row_id)
            grams_by_id[row_id] = grams
        if embed:
            texts[row_id] = text

    if embed and len(texts) > 1:
        import numpy as np
        ids = list(texts)
        vectors = np.asarray(embed(list(texts.values())), dtype=np.float32)
        if vectors.ndim != 2 or len(vectors) != len(ids) or not np.isfinite(vectors).all():
            raise ValueError('向量数量、维度或数值异常')
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        if np.any(norms == 0):
            raise ValueError('无法比较零向量')
        vectors = vectors / norms
        # 分块计算避免分配 N×N 矩阵。时间复杂度仍为 O(N²)，适用于小批量复核。
        for start in range(0, len(ids), 128):
            scores = vectors[start:start+128] @ vectors[:start+128].T
            for i, row in enumerate(scores, start):
                if i:
                    j = int(row[:i].argmax())
                    if row[j] >= cosine:
                        matches[ids[i]] = (ids[j], 'semantic', min(float(row[j]), 1.0))

    return [dict(id=i, compare_with=j, method=kind, similarity=round(score, 5))
            for i, (j, kind, score) in sorted(matches.items())]
