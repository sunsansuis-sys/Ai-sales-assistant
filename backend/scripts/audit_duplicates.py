"""只读查重。默认完全离线，显式指定 --semantic 才会调用配置的向量服务。"""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.models.chat import StagingConversation as Staging
from app.models.database import get_session_local
from app.services.cleaning import RULE_VERSION
from app.services.duplicate_audit import audit_duplicates


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--limit', type=int, default=2000)
    parser.add_argument('--after-id', type=int, default=0)
    parser.add_argument('--semantic', action='store_true',
                        help='将本版清洗后的对话发送至已配置的 Embedding 服务，可能产生费用')
    args = parser.parse_args()
    if not 1 <= args.limit <= 10000:
        parser.error('每批请指定 1 到 10000 段对话')
    session_factory = get_session_local()
    with session_factory() as db:
        batch = db.query(Staging.id, Staging.cleaned_text, Staging.auto_flags).filter(
            Staging.id > args.after_id, Staging.status.in_(['pending', 'approved']),
        ).order_by(Staging.id).limit(args.limit).all()
    rows = [(i, text) for i, text, flags in batch
            if text and (flags or {}).get('rule_version') == RULE_VERSION]
    embed = None
    if args.semantic:
        from app.services.embedding import get_embedding_service
        embed = get_embedding_service().embed_texts
    matches = audit_duplicates(rows, embed=embed)
    print(json.dumps(dict(scanned=len(rows), skipped=len(batch)-len(rows),
                          last_id=batch[-1][0] if batch else None, matches=matches), indent=2))


if __name__ == '__main__':
    main()
