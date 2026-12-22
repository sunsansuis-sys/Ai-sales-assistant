"""从 backend 运行 python scripts/evaluate_retrieval.py --help。"""
import argparse
import json
import sys
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings
from app.services.embedding import get_embedding_service
from app.services.retrieval_demo import run_demo
from app.services.retrieval_eval import evaluate, read_questions


@contextmanager
def readonly_snapshot(url):
    """不创建业务表。SQLite 显式 BEGIN 确保各次 SELECT 读取同一快照。"""
    address = make_url(url)
    dialect = address.get_backend_name()
    if dialect == 'sqlite':
        path = Path(address.database or '')
        if not path.is_file():
            raise ValueError('找不到 SQLite 数据库，请在 backend 目录检查 DATABASE_URL')
        engine = create_engine(address)
    elif dialect == 'postgresql':
        engine = create_engine(address, isolation_level='REPEATABLE READ')
    else:
        raise ValueError('评测仅支持 SQLite 和 PostgreSQL')
    try:
        with engine.connect() as conn:
            if dialect == 'sqlite':
                conn.exec_driver_sql('PRAGMA query_only = ON')
                conn.exec_driver_sql('BEGIN')
            else:
                conn.exec_driver_sql('SET TRANSACTION READ ONLY')
            with Session(conn, autoflush=False) as db:
                yield db
    finally:
        engine.dispose()


def run_live(path, k):
    questions = read_questions(path)
    cfg = get_settings()
    embedder = get_embedding_service()
    if not embedder.configured:
        raise ValueError('请先配置与建库相同的向量服务')
    with readonly_snapshot(cfg.database_url) as db:
        return evaluate(db, questions, k, embedder, cfg, cfg.embedding_model or cfg.ark_embedding_model)


def print_summary(report):
    print('合成语料 · 离线演示' if report['demo'] else '业务知识库 · 只读快照')
    print(f"Top-{report['k']} | {report['count']} 题 | {report['vectors']}/{report['documents']} 条有向量")
    print('strategy    hit     recall  prec    mrr     ndcg    empty   p95(ms)')
    for name, row in report['summary'].items():
        if row['issues']:
            print(f"{name:<10}  不可比较，{row['issues']} 题存在降级或向量异常")
            continue
        metrics = (row[key] for key in ('hit', 'recall', 'precision', 'mrr', 'ndcg', 'empty', 'p95_ms'))
        print(f'{name:<10}', ' '.join(f'{v:7.4f}' if v is not None else '      —' for v in metrics))
    print('P95 不含共享查询向量化耗时。正例评排名，负例只评空召回。')
    for pair in report['comparisons']:
        print(f"{pair['baseline']} -> {pair['target']}  ΔnDCG {pair['delta']:+.4f}  "
              f"95% CI {pair['ci']}  胜/平/负 {pair['wins']}/{pair['ties']}/{pair['losses']}")


def main(argv=None):
    parser = argparse.ArgumentParser(description='默认使用合成数据和本地 LSA，比较四种检索策略')
    parser.add_argument('--dataset', type=Path, help='指定 JSONL 后改为读取当前业务知识库')
    parser.add_argument('--allow-models', action='store_true', help='允许向配置的向量和精排服务发送脱敏问题及候选')
    parser.add_argument('--k', type=int, default=5, choices=range(1, 21))
    parser.add_argument('--output', type=Path, help='保存新的 JSON 报告，可导入后台')
    parser.add_argument('--min-ndcg', type=float, help='混合精排的最低 nDCG，未达标返回 1')
    args = parser.parse_args(argv)
    if args.dataset and not args.allow_models:
        parser.error('业务库评测需要显式传入 --allow-models，服务可能计费')
    if args.min_ndcg is not None and not 0 <= args.min_ndcg <= 1:
        parser.error('--min-ndcg 应在 [0, 1] 内')
    if args.output and args.output.exists():
        parser.error('报告已存在，请选择新文件名')
    try:
        report = run_live(args.dataset, args.k) if args.dataset else run_demo(args.k)
        if args.output:
            with args.output.open('x', encoding='utf-8') as out:
                json.dump(report, out, ensure_ascii=False, indent=2, allow_nan=False)
    except SQLAlchemyError:
        parser.error('数据库读取失败，请确认连接、权限和知识表结构')
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print_summary(report)
    if any(row['issues'] for row in report['summary'].values()):
        return 1
    ndcg = report['summary']['rerank']['ndcg']
    if args.min_ndcg is not None and (ndcg is None or ndcg < args.min_ndcg):
        print('混合精排 nDCG 未达到阈值或缺少正例。')
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
