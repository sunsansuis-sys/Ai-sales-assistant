"""基于统一混合检索结果的问答。非流式、SSE 与调试检索共用同一排序。"""
from app.services import telemetry as obs, governance as policy
from app.services.capacity import Busy
import json
import re
from threading import Lock
import httpx
from openai import APIConnectionError, APIStatusError, OpenAIError
from typing import Generator

from app.config import get_settings
from app.services.filter import get_data_filter
from app.services.retrieval import HybridRetriever
from app.services import grounding, joint_evidence, standards, sales_reply

settings = get_settings()
NO_ANSWER = sales_reply.DEFAULT
LOCAL_URL = 'http://127.0.0.1:8016/v1'

REFUND_GUIDE = (
    "通用退款流程（了解流程无需提供订单号，具体以购买平台的售后页面为准）\n"
    "1. 打开购买平台的「我的订单」，找到商品，选择「申请售后」或「退款」。\n"
    "2. 根据页面选项选择「仅退款」或「退货退款」，填写原因，按提示上传凭证并提交。\n"
    "3. 如需退货，等页面确认寄回地址和方式后再寄出，保留并按提示填写物流单号。\n"
    "4. 在「售后详情」查看审核结果和退款去向。如需客服核查某笔退款，再通过平台私信提供订单信息。"
)
FREIGHT_GUIDE = (
    "通用退货运费说明：目前没有查到这笔交易适用的明确规则。\n"
    "商品有质量问题或发错货时，可上传凭证申请商家承担运费。个人原因退货时，先查看是否有运费险或包退服务。\n"
    "寄出前在「订单详情 → 申请售后」确认运费承担方、垫付方式和可报销额度。"
)


def after_sales_guide(question):
    # Only general questions qualify. Keep specific products, orders and eligibility on the evidence path.
    q = re.sub(r'[\s，,。？！?!]', '', question)
    q = re.sub(r'^(?:你好|请问|麻烦|我想|想|咨询一下|了解一下|了解|查询一下|查询|查一下|查看|一下|一般|通用的?)*', '', q)
    if re.fullmatch(
        r'(?:如何|怎么|怎样)?(?:申请|办理|操作)?(?:退货退款|退款|退钱|退货)'
        r'(?:的)?(?:申请)?(?:流程|步骤|手续|怎么申请|怎么办理|怎么操作|怎么走|怎么退|如何申请)?'
        r'(?:是什么|有哪些|是怎样的|怎么走|怎么操作|吗|呢)?', q
    ):
        return REFUND_GUIDE
    if re.fullmatch(r'(?:退货|寄回|退换货)(?:的)?(?:运费|邮费|快递费)(?:由)?谁(?:来)?(?:付|出|承担|支付)(?:呢)?', q):
        return FREIGHT_GUIDE
    return None


class IncompleteGeneration(Exception):
    """Discard even a plausible prefix when generation did not finish."""


def _client(api_key, base_url):
    from app.services.model_network import model_client
    if base_url == LOCAL_URL:
        # 本机请求绕过系统代理，禁止跳转和隐式重试。
        return model_client(api_key=api_key, base_url=base_url, max_retries=0, timeout=120,
                      http_client=httpx.Client(trust_env=False, follow_redirects=False))
    return model_client(api_key=api_key, base_url=base_url, max_retries=0,timeout=httpx.Timeout(20, connect=6))



_clients = {}
_client_lock = Lock()


def pooled_client(api_key,base_url):
    key=(api_key,base_url,settings.model_proxy_mode)
    with _client_lock:
        if key not in _clients:
            _clients[key]=_client(api_key,base_url)
        return _clients[key]


def close_clients():
    with _client_lock:
        for client in _clients.values():
            client.close()
        _clients.clear()


def source_info(doc):
    return {k: v for k, v in doc.items() if k not in ('text', 'fusion_norm', 'header_chars', 'verified_scene')}


class RAGService:
    def __init__(self, db_session):
        self.db = db_session
        self.retriever = HybridRetriever(db_session)

    @staticmethod
    def _question(question, trace):
        safe = get_data_filter().desensitize(question)
        hints = ' '.join(trace.get('rewrite_terms', []))
        return f'检索补充词 {hints}。{safe}' if hints else safe

    @obs.observed('rag.context')
    def _retrieve(self, query, session_id, top_k, mode, use_rerank, previous_question, history):
        docs, trace = self.retriever.search(query, session_id, top_k, mode, use_rerank, previous_question, history)
        tasks = joint_evidence.split(get_data_filter().desensitize(query), trace)
        if tasks:
            def search(part):
                return self.retriever.search(part, session_id, top_k, mode, use_rerank)
            local = not (settings.ark_api_key or settings.openai_api_key or
                                              settings.deepseek_api_key or settings.rag_local_adapter)
            docs = joint_evidence.candidates(tasks, docs, trace, search, top_k, local=local)
        context, sources, windows = '', [], []
        budget = min(settings.rag_context_max_chars, 1600) if settings.rag_local_adapter else settings.rag_context_max_chars
        for doc in docs:
            if grounding.UNSAFE.search(doc['text']) or policy.injection(doc['text']):
                policy.note('source_blocked')
                if 'unsafe_source' not in trace['warnings']:
                    trace['warnings'].append('unsafe_source')
                    obs.fallback('unsafe_source')
                continue
            rank = len(sources) + 1
            kind = '知识条目' if doc['type'] == 'article' else '对话片段'
            if doc.get('media'):
                kind = '已审核图片文字' if doc['media']['modality']=='image' else '已审核语音转写'
            prefix = ('\n\n' if context else '') + f"[来源 {rank}] {kind}\n"
            room = budget - len(context) - len(prefix)
            if room < min(32, len(doc['text'])):
                break
            body = doc['text'][:room]
            truncated = room < len(doc['text'])
            context += prefix + body
            sources.append(dict(source_info(doc), rank=rank, truncated=truncated))
            windows.append((rank, body, truncated, doc.get('header_chars', 0), doc.get('verified_scene', '')))
        trace['context_sources'] = len(sources)
        return context, sources, trace, windows

    def _respond(self, question, session_id, top_k, original_question, mode, use_rerank,
                 previous_question, use_tools, history, streaming):
        if use_tools:
            result = self._calculate(original_question or question)
            yield result['sources'], result['retrieval']
            yield result['answer'], None
            return
        query = original_question or question
        official = standards.match(self.db, query, mode)
        if official:
            source, trace = official
            yield [source], trace
            yield source['preview'] + ' [来源 1]', dict(status='standard', cited=[1])
            return
        context, sources, trace, windows = self._retrieve(
            query, session_id, top_k, mode, use_rerank, previous_question, history)
        if policy.state.get() and not (self.db.new or self.db.dirty or self.db.deleted):
            self.db.rollback()  # Release read connections before potentially slow generation.
        yield sources, trace
        # A historical chat cannot establish a live deal. Published FAQ wins above.
        continuation = sales_reply.offer_followup(query, history[-1] if history else previous_question)
        if continuation or sales_reply.needs_current_offer(query):
            yield continuation or sales_reply.follow_up(query), dict(status='offer_unconfirmed', cited=[])
            return
        guide = after_sales_guide(query)
        if guide == REFUND_GUIDE or (guide and not sources):
            yield guide, dict(status='general', cited=[])
            return
        if trace.get('ambiguous_model'):
            yield grounding.AMBIGUOUS, dict(status='ambiguous', cited=[])
            return
        if not sources:
            yield sales_reply.follow_up(query), dict(status='empty', cited=[])
            return
        safe = self._question(query, trace)
        parts = []
        if trace.get('subqueries'):
            tasks = joint_evidence.split(get_data_filter().desensitize(query), trace)
            parts, eligible, conflict = joint_evidence.collect(tasks, windows, trace['subqueries'])
        else:
            eligible, conflict = grounding.evidence(safe, windows)
        if guide and not eligible and not conflict:
            yield guide, dict(status='general', cited=[])
            return
        if trace.get('subqueries') or any(source.get('media') for source in sources):
            from app.services.media_gateway import decide, local_decision, Unavailable
            if parts and joint_evidence.ambiguous(safe, windows, eligible):
                yield grounding.AMBIGUOUS, dict(status='ambiguous', cited=[], decision='clarify')
                return
            fallback = 'disabled'
            if eligible and not conflict and settings.media_reason_enabled and settings.ark_api_key:
                try:
                    yield decide(self.db, safe, eligible, parts=parts)
                    return
                except Unavailable as exc:
                    fallback = str(exc)
            elif not settings.ark_api_key:
                fallback = 'configuration'
            answer, audit = local_decision(safe, eligible, conflict)
            if parts and audit['decision'] != 'human' and audit['status'] != 'ambiguous':
                answer, audit = joint_evidence.compose(parts)
            audit['model'] = 'local'
            if eligible and not conflict:
                audit['fallback'] = fallback
                if fallback != 'disabled':
                    obs.fallback('decision.'+fallback)
            if answer == grounding.UNCERTAIN:
                answer = sales_reply.follow_up(query)
            yield answer, audit
            return
        offline = not (settings.rag_local_adapter or (settings.ark_api_key and settings.ark_base_url)
                       or settings.deepseek_api_key or settings.openai_api_key)
        draft = ''
        recovery = None
        if not conflict and (eligible or offline):
            prompt = safe if not original_question else safe + '\n改写要求（不能作为事实依据）' + self._question(question, {})
            if not offline:
                # Keep the original ranks, but never send excluded customer messages as facts.
                context = '\n'.join(f'[来源 {rank}] ' + ' '.join(lines) for rank, lines in eligible.items())
            try:
                draft = (''.join(self._generate_answer_stream(prompt, context)) if streaming
                         else self._generate_answer(prompt, context))
                if not offline and (not draft or not draft.strip()):
                    recovery = 'empty_generation'
            except Busy as exc:
                obs.fallback('model.'+str(exc))
                policy.note('model_overloaded')
                recovery = 'overloaded'
            except IncompleteGeneration:
                recovery = 'length'
            except APIStatusError as exc:
                if exc.status_code not in (408, 429) and exc.status_code < 500:
                    yield sales_reply.follow_up(query), dict(status='blocked', cited=[], reason='provider_rejected')
                    return
                recovery = 'provider_error'
            except (APIConnectionError, httpx.TransportError, TimeoutError, ConnectionError):
                recovery = 'provider_error'

        if recovery:
            obs.fallback('rag.' + recovery)
            answer, audit = grounding.assess('', eligible, conflict, True, safe)
            audit.update(fallback=recovery, model='local')
            yield sales_reply.local_reply(query, answer, audit)
            return

        if policy.injection(draft) or policy.mask(draft) != draft:
            policy.note('output_blocked')
            yield sales_reply.follow_up(query), dict(status='blocked', cited=[], reason='unsafe_output')
            return
        answer, audit = grounding.assess(draft, eligible, conflict, offline, safe)
        if audit['status'] == 'extract':
            yield sales_reply.local_reply(query, answer, audit)
            return
        if audit['status'] == 'unsupported':
            checks = sales_reply.candidates(draft, eligible)
            if checks and self._verify_paraphrase(safe, checks):
                refs = sorted({c['rank'] for c in checks})
                yield draft.strip(), dict(status='paraphrased', cited=refs)
                return
        if answer == grounding.UNCERTAIN:
            if audit['status'] in ('unsupported', 'invalid_citation', 'missing_citation'):
                procedure = sales_reply.procedural_fallback(query, eligible)
                if procedure:
                    yield procedure
                    return
            answer = sales_reply.follow_up(query)
        elif answer == grounding.CONFLICT:
            answer += ' ' + sales_reply.follow_up(query)
        yield answer, audit

    @obs.observed('rag.verify_paraphrase')
    def _verify_paraphrase(self, question, checks):
        try:
            key, url, model = self._provider()
            result = obs.complete(pooled_client(key, url), model=model, temperature=0, max_tokens=64,
                messages=[{'role': 'system', 'content': sales_reply.CHECK_RULES},
                          {'role': 'user', 'content': json.dumps(dict(question=question, items=checks), ensure_ascii=False)}])
            if not result.choices:
                return False
            choice = result.choices[0]
            return (choice.finish_reason == 'stop' and not getattr(choice.message, 'refusal', None)
                    and sales_reply.verified(choice.message.content, checks))
        except (Busy, OpenAIError, httpx.TransportError, TimeoutError, ConnectionError):
            obs.fallback('rag.verifier_unavailable')
            return False

    @obs.observed('rag.answer')
    def answer(self, question, session_id=None, top_k=5, original_question=None,
               mode='hybrid', use_rerank=True, previous_question=None, use_tools=False, history=None):
        (sources, trace), (answer, audit) = self._respond(question, session_id, top_k, original_question,
            mode, use_rerank, previous_question, use_tools, history, False)
        if audit:
            trace['audit'] = audit
        return policy.review(dict(answer=answer, sources=sources, query=question, retrieval=trace))

    def answer_stream(self, question, session_id=None, top_k=5, original_question=None,
                      mode='hybrid', use_rerank=True, previous_question=None, use_tools=False, history=None):
        def event(kind, **data):
            return 'data: ' + json.dumps(policy.review(dict(type=kind, **data)), ensure_ascii=False) + '\n\n'

        try:
            response = self._respond(question, session_id, top_k, original_question, mode,
                                     use_rerank, previous_question, use_tools, history, True)
            sources, trace = next(response)
            yield event('sources', sources=sources, retrieval=trace)
            with obs.stage('rag.stream.answer'):
                answer, audit = next(response)
            if audit:
                yield event('audit', audit=audit)
            yield event('content', content=answer)
        except Exception:
            policy.note('stream_failed')
            obs.failure('stream_failed')
            yield event('error', content='检索或生成回答失败，请检查知识库和模型服务。')
        yield "data: [DONE]\n\n"

    def _calculate(self, question):
        from time import perf_counter
        from app.services.sales_tools import call, UNAVAILABLE
        started = perf_counter()
        answer, tool = UNAVAILABLE, dict(status='unavailable')
        for key,url,model in (
            ('local',LOCAL_URL,settings.rag_local_adapter),
            (settings.ark_api_key,settings.ark_base_url,settings.rag_qwen_model),
            (settings.deepseek_api_key,settings.deepseek_base_url,settings.deepseek_model),
            (settings.openai_api_key,settings.openai_base_url,settings.rag_openai_model),
        ):
            if key and url and model:
                try:
                    with _client(key,url) as client:
                        answer, tool = call(client.with_options(max_retries=0,timeout=120),model,question)
                except Exception:
                    pass
                break
        if tool.get('status')=='unavailable':
            obs.fallback('tool_unavailable')
        trace = dict(mode='tools',tool=tool,elapsed_ms=round((perf_counter()-started)*1000))
        return dict(answer=answer, query=question, sources=[], retrieval=trace)

    def _provider(self):
        if settings.rag_local_adapter:
            return 'local', LOCAL_URL, settings.rag_local_adapter
        if settings.ark_api_key and settings.ark_base_url:
            return settings.ark_api_key, settings.ark_base_url, settings.rag_qwen_model
        if settings.deepseek_api_key:
            return settings.deepseek_api_key, settings.deepseek_base_url, settings.deepseek_model
        return settings.openai_api_key, settings.openai_base_url, settings.rag_openai_model

    def _generate_answer(self, question: str, context: str) -> str:
        key, url, model = self._provider()
        return self._call_llm(question, context, api_key=key, base_url=url, model=model) if key else ''

    def _generate_answer_stream(self, question: str, context: str) -> Generator[str, None, None]:
        key, url, model = self._provider()
        if key:
            yield from self._call_llm_stream(question, context, api_key=key, base_url=url, model=model)

    def _get_system_prompt(self) -> str:
        return settings.rag_prompt

    def _get_user_prompt(self, question: str, context: str) -> str:
        return f"资料\n{context}\n\n问题\n{question}\n\n请用自然的对话语气回答，保留来源编号。"

    def _call_llm(self, question: str, context: str, *, api_key: str, base_url: str, model: str) -> str:
        client = pooled_client(api_key, base_url)
        response = obs.complete(client,
            model=model,
            messages=[
                {"role": "system", "content": self._get_system_prompt()},
                {"role": "user", "content": self._get_user_prompt(question, context)},
            ],
            temperature=0.1,
            max_tokens=min(256, settings.rag_llm_max_tokens) if base_url == LOCAL_URL else settings.rag_llm_max_tokens,
        )
        if not response.choices:
            return ''
        choice = response.choices[0]
        if getattr(choice, 'finish_reason', None) == 'length':
            raise IncompleteGeneration()
        if getattr(choice, 'finish_reason', None) == 'content_filter' or getattr(choice.message, 'refusal', None):
            return '需核实'
        return choice.message.content or ''

    def _call_llm_stream(self, question: str, context: str, *, api_key: str, base_url: str, model: str) -> Generator[str, None, None]:
        client = pooled_client(api_key, base_url)
        stream = obs.stream_chat(client,
            model=model,
            messages=[
                {"role": "system", "content": self._get_system_prompt()},
                {"role": "user", "content": self._get_user_prompt(question, context)},
            ],
            temperature=0.1,
            max_tokens=min(256, settings.rag_llm_max_tokens) if base_url == LOCAL_URL else settings.rag_llm_max_tokens,
            stream=True,
            **({'stream_options': {'include_usage':True}} if base_url != LOCAL_URL and settings.observability_enabled and settings.observability_stream_usage else {}),
        )
        for chunk in stream:
            if chunk.choices and getattr(chunk.choices[0], 'finish_reason', None) == 'length':
                raise IncompleteGeneration()
            if chunk.choices and (getattr(chunk.choices[0], 'finish_reason', None) == 'content_filter'
                                  or getattr(chunk.choices[0].delta, 'refusal', None)):
                yield '需核实'
                return
            if chunk.choices and chunk.choices[0].delta.content:
                yield chunk.choices[0].delta.content
