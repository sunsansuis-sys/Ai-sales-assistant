"""Create a fresh local dataset. Only --approved reads the configured database."""
import argparse
from collections import Counter
import json
import os
from types import SimpleNamespace

from runtime import PROJECT, ROOT, configure, name


def demo_rows():
    corpus = json.loads((PROJECT / 'backend/evaluation/corpus.json').read_text(encoding='utf-8'))
    for i, (key, title, body) in enumerate(corpus, 1):
        yield SimpleNamespace(
            status='approved', id=i, session_id=key, auto_flags={}, human_category='qa',
            human_question='想问一下，' + title + '是怎么规定的？', human_answer=body)


def prepare(args):
    from app.services.sft_data import save_dataset
    path = ROOT / 'datasets' / args.dataset
    if not args.approved:
        if args.min_score is not None:
            raise ValueError('合成集不包含模型评分')
        return save_dataset(path, demo_rows(), synthetic=True, seed=args.seed)
    from app.config import get_settings
    from review_data import approved_rows
    from scripts.evaluate_retrieval import readonly_snapshot
    from sqlalchemy.exc import SQLAlchemyError
    try:
        with readonly_snapshot(get_settings().database_url) as db:
            stats = Counter()
            rows = approved_rows(db, stats, args.min_score)
            try:
                return save_dataset(path, rows, seed=args.seed, min_score=args.min_score)
            finally:
                print('审核与来源核查', dict(stats))
    except SQLAlchemyError:
        raise SystemExit('无法读取审核库，请检查本地数据库服务及 backend/.env。未使用合成数据替代。') from None


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('dataset', type=name)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--demo', action='store_true')
    source.add_argument('--approved', action='store_true')
    parser.add_argument('--min-score', type=float)
    parser.add_argument('--seed', type=int, default=42)
    args = parser.parse_args()
    if args.min_score is not None and not 0 <= args.min_score <= 10:
        parser.error('min-score 应在 0 到 10 之间')
    configure()
    if args.approved:
        os.chdir(PROJECT / 'backend')
    print(json.dumps(prepare(args), ensure_ascii=False, indent=2))
