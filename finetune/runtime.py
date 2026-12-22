"""Process-local cache isolation. Import before any ML libraries."""
import os
from pathlib import Path
import re
import sys

ROOT = Path('D:/AI_Models')
PROJECT = Path(__file__).resolve().parents[1]
BASE = ROOT / 'models/Qwen2.5-3B-Instruct'


def configure():
    if os.name != 'nt':
        raise RuntimeError('This launcher targets the Windows D: training environment.')
    for key, sub in {
        'TEMP': 'tmp', 'TMP': 'tmp', 'TMPDIR': 'tmp', 'XDG_CACHE_HOME': 'cache',
        'HF_HOME': 'cache/hf', 'HF_HUB_CACHE': 'cache/hf/hub', 'HF_DATASETS_CACHE': 'cache/hf/datasets',
        'HF_XET_CACHE': 'cache/hf/xet', 'TORCH_HOME': 'cache/torch', 'CUDA_CACHE_PATH': 'cache/cuda',
        'TORCHINDUCTOR_CACHE_DIR': 'cache/inductor', 'TRITON_CACHE_DIR': 'cache/triton',
        'MODELSCOPE_CACHE': 'cache/modelscope', 'MPLCONFIGDIR': 'cache/mpl',
        'GRADIO_TEMP_DIR': 'tmp/gradio', 'PIP_CACHE_DIR': 'cache/pip', 'UV_CACHE_DIR': 'cache/uv',
    }.items():
        folder = ROOT / sub
        folder.mkdir(parents=True, exist_ok=True)
        os.environ[key] = str(folder)
    os.environ.update(HF_HUB_OFFLINE='1', HF_DATASETS_OFFLINE='1', HF_HUB_DISABLE_TELEMETRY='1',
                      TOKENIZERS_PARALLELISM='false', GRADIO_ANALYTICS_ENABLED='False',
                      PYTHONUTF8='1')
    sys.path.insert(0, str(PROJECT / 'backend'))


def name(value):
    if not re.fullmatch('[A-Za-z0-9][A-Za-z0-9_-]{0,63}', value):
        raise ValueError('Use letters, digits, underscore or hyphen for a run or dataset name.')
    return value
