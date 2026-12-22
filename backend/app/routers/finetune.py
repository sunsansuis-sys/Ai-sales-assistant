"""Read-only admin dashboard. No client-supplied paths, training commands or sample text."""
import json
import math
from pathlib import Path
import re

from fastapi import APIRouter, Depends

from app.config import get_settings
from app.deps import require_admin

router = APIRouter(prefix='/api/admin/finetune', tags=['Fine-tuning'], dependencies=[Depends(require_admin)])
ROOT = Path('D:/AI_Models')
MODES = ('base', 'base_rag', 'adapter', 'adapter_rag')


def _load(path):
    try:
        if not path.resolve().is_relative_to(ROOT.resolve()) or path.stat().st_size > 10_000_000:
            return {}
        data = json.loads(path.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _numbers(data, keys):
    if not isinstance(data, dict):
        return {}
    return {k: data[k] for k in keys if type(data.get(k)) in (int, float) and math.isfinite(data[k])}


def _valid(s):
    return isinstance(s, str) and re.fullmatch('[A-Za-z0-9][A-Za-z0-9_-]{0,63}', s)


def _latest(run):
    for path in sorted((ROOT / 'logs').glob(run + '-eval-*.json'), reverse=True):
        result = _load(path)
        summary = result.get('summary')
        if result.get('run') == run and isinstance(summary, dict):
            return dict(**_numbers(result, ['count', 'skipped']),
                        scores={m: _numbers(summary.get(m), ['char_f1', 'exact', 'generated_ms']) for m in MODES})
    return None


def _scale_reports():
    for path in sorted((ROOT / 'experiments').glob('*/summary.json')):
        report = _load(path)
        suite = path.parent.name
        if not _valid(suite) or report.get('suite') != suite or report.get('synthetic') is not True:
            continue
        cells = report.get('samples')
        if not isinstance(cells, list):
            continue
        fields = ['seed', 'steps', 'eval_loss', 'preference', 'paired', 'delta', 'lower', 'upper']
        samples = []
        for cell in cells:
            values = _numbers(cell, fields)
            if len(values) == len(fields) and cell.get('group') in (
                    '0', '100', '100-repeat', '300', '500', '1000', '2000', '3000',
                    '100-matched', '100-matched-repeat'):
                samples.append(dict(group=cell['group'], **values))
        counts = _numbers(report, ['count', 'pairs', 'families'])
        if samples and len(counts) == 3:
            yield dict(suite=suite, samples=samples, **counts)


def _blind_reports():
    for path in sorted((ROOT / 'experiments').glob('*/blind_summary.json')):
        report = _load(path)
        version = path.parent.name
        if not _valid(version) or report.get('version') != version or report.get('synthetic') is not True:
            continue
        groups, contrasts = report.get('groups'), report.get('contrasts')
        if not isinstance(groups, list) or len(groups) != 5 or not isinstance(contrasts, dict):
            continue
        primary = contrasts.get('C-D')
        if not isinstance(primary, dict):
            continue
        numbers = _numbers(primary.get('preference'), ['delta', 'lower', 'upper'])
        counts = _numbers(report, ['count', 'pairs'])
        fields = ['size', 'hard', 'steps', 'eval_loss', 'preference', 'paired']
        cells = []
        for label, item in zip('ABCDE', groups):
            stats = _numbers(item, fields)
            if len(stats) == len(fields) and item.get('group') == label:
                cells.append(dict(group=label, **stats))
        if len(cells) == 5 and len(numbers) == 3 and len(counts) == 2:
            yield dict(version=version, groups=cells, primary=numbers, **counts)


def _judge_reports(blind):
    for experiment in blind:
        suite = experiment['version']
        report = _load(ROOT / 'experiments' / suite / 'qwen-judge-v3' / 'summary.json')
        if report.get('version') != 'qwen-judge-v3' or type(report.get('qualified')) is not bool:
            continue
        groups = report.get('groups')
        counts = _numbers(report, ['count', 'controls', 'review_count', 'sensitivity', 'specificity', 'stability'])
        if len(counts) != 6 or not isinstance(groups, list) or len(groups) != 5:
            continue
        cells = []
        for label, group in zip('ABCDE', groups):
            metrics = _numbers(group, ['count', 'score', 'stable', 'needs_review'])
            if len(metrics) == 4 and group.get('group') == label:
                cells.append(dict(group=label, **metrics))
        if len(cells) == 5 and sum(g['count'] for g in cells) == counts['count']:
            yield dict(suite=suite, qualified=report['qualified'], groups=cells, **counts)


@router.get('')
def overview():
    data = dict(available=ROOT.is_absolute() and ROOT.is_dir(), datasets=[], runs=[], scales=[],
                configured=get_settings().rag_local_adapter or None)
    if not data['available']:
        return data
    source = _load(ROOT / 'experiments' / 'provenance' / 'audit.json')
    counts = _numbers(source, ['messages', 'demo_messages', 'approved', 'pending', 'eligible'])
    stamp = source.get('checked_at')
    if len(counts) == 5 and isinstance(stamp, str) and re.fullmatch(r'[0-9T.:+\-Z]{19,40}', stamp):
        data['provenance'] = dict(**counts, checked_at=stamp)
    data['supplements'] = []
    for path in sorted((ROOT / 'supplements').glob('*/manifest.json')):
        m = _load(path)
        stats = _numbers(m, ['examples', 'pairs', 'rules'])
        if (len(stats) == 3 and _valid(path.parent.name) and m.get('synthetic') is True
                and m.get('training_only') is True and m.get('version') == path.parent.name):
            data['supplements'].append(dict(name=path.parent.name, **stats))
    data['scales'] = list(_scale_reports())
    data['blind'] = list(_blind_reports())
    data['judges'] = list(_judge_reports(data['blind']))
    for path in sorted((ROOT / 'datasets').glob('*/manifest.json')):
        manifest = _load(path)
        counts = _numbers(manifest.get('counts'), ['train', 'validation', 'test'])
        if _valid(path.parent.name) and len(counts) == 3:
            data['datasets'].append(dict(name=path.parent.name, synthetic=manifest.get('synthetic') is True, **counts))
    for path in sorted((ROOT / 'checkpoints').glob('*/run.json')):
        run = path.parent.name
        meta = _load(path)
        if not _valid(run) or not _valid(meta.get('dataset')):
            continue
        output = ROOT / 'adapters' / run
        metrics = _load(output / 'metrics.json')
        ready = bool(metrics and (output / 'adapter_model.safetensors').is_file())
        data['runs'].append(dict(
            name=run, dataset=meta['dataset'], ready=ready,
            smoke=metrics.get('smoke') is True,
            metrics=_numbers(metrics, ['train_loss', 'eval_loss', 'peak_reserved_mib', 'elapsed_seconds']),
            evaluation=_latest(run) if ready else None,
        ))
    return data
