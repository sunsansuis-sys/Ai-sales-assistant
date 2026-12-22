"""离线检索指标。正例和应当空召回的问题使用不同分母。"""
import math
from statistics import fmean

import numpy as np


def score(ranking, relevant, k):
    """relevant 为 {来源: 相关等级}，未标注按零分处理。重复项不贡献增益。"""
    ranking = ranking[:k]
    if not relevant:
        return {'empty': int(not ranking)}
    seen = set()
    gains = []
    for key in ranking:
        gains.append(0 if key in seen else relevant.get(key, 0))
        seen.add(key)
    ranks = [i for i, grade in enumerate(gains, 1) if grade]

    def dcg(grades):
        return sum((2 ** grade - 1) / math.log2(i + 1) for i, grade in enumerate(grades, 1))

    ideal = sorted(relevant.values(), reverse=True)[:k]
    return dict(hit=int(bool(ranks)), recall=len(ranks) / len(relevant),
                precision=len(ranks) / k, mrr=1 / ranks[0] if ranks else 0.,
                ndcg=dcg(gains) / dcg(ideal))


def summarize(rows):
    """任一问题降级时整组不发布均值，避免把回退结果或删题后的结果当成实验成绩。"""
    issues = sum(bool(r['warnings']) for r in rows)
    positives = sum('ndcg' in r['scores'] for r in rows)
    result = dict(positive=positives, negative=len(rows) - positives, issues=issues)
    for metric in ('hit', 'recall', 'precision', 'mrr', 'ndcg', 'empty'):
        values = [r['scores'][metric] for r in rows if metric in r['scores']]
        result[metric] = round(fmean(values), 6) if values and not issues else None
    for p in (50, 95):
        times = sorted(r['retrieval_ms'] for r in rows)
        result[f'p{p}_ms'] = times[math.ceil(p * len(times) / 100) - 1] if not issues else None
    return result


def paired_delta(cases, baseline, target):
    """以问题为重采样单位，固定随机种子的配对 bootstrap 百分位区间。"""
    pairs = [(c['runs'][baseline], c['runs'][target]) for c in cases]
    if any(a['warnings'] or b['warnings'] for a, b in pairs):
        return None
    delta = np.array([b['scores']['ndcg'] - a['scores']['ndcg']
                      for a, b in pairs if 'ndcg' in a['scores']])
    if not len(delta):
        return None
    ci = None
    if len(delta) > 1:
        rng = np.random.default_rng(42)
        # 分批抽样，限制大评测集的临时内存。
        means = np.concatenate([rng.choice(delta, (50, len(delta))).mean(axis=1) for _ in range(20)])
        ci = np.quantile(means, [.025, .975]).round(6).tolist()
    return dict(baseline=baseline, target=target, delta=round(float(delta.mean()), 6), ci=ci,
                wins=int((delta > 0).sum()), ties=int((delta == 0).sum()), losses=int((delta < 0).sum()))
