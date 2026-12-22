"""Published business answers shared by authorized knowledge users."""
import re
from time import perf_counter
from unicodedata import normalize
from sqlalchemy import inspect
from app.models.standard import Standard, StandardQuestion
from app.services import governance as policy


def phrase(text):
    text = normalize('NFKC', text).casefold().strip()
    text = re.sub(r'^(?:你好[,， ]*)?(?:请问[,， ]*)?', '', text)
    return re.sub(r'\s+', ' ', text.strip(' 。?!'))


def match(db, query, mode):
    start = perf_counter()
    key = phrase(query)
    if not key or len(key) > 200:
        return None
    # Standalone SQLite evaluation sets may contain only articles and chunks.
    if db.get_bind().dialect.name == 'sqlite' and not inspect(db.connection()).has_table('standard_questions'):
        return None
    row = db.query(Standard.id, Standard.live).join(StandardQuestion).filter(
        StandardQuestion.phrase == key).first()
    if not row or not row.live:
        return None
    answer = row.live['answer']
    if policy.injection(answer) or policy.mask(answer) != answer:
        return None
    source = dict(type='standard', id=row.id, summary=row.live['title'], source='standard',
                  verified=True, session_id=None, similarity=None, rank=1, preview=answer)
    trace = dict(mode=mode, standard=True, bm25_hits=0, vector_hits=0, fused=0, eligible=1,
                 returned=1, context_sources=1, reranker='off', reranked=0, warnings=[],
                 elapsed_ms=round((perf_counter() - start) * 1000, 2))
    return source, trace
