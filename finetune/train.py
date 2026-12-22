"""Single-GPU Qwen2.5 QLoRA training. Run via run.ps1 in the isolated D: environment."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import time

from runtime import BASE, ROOT, configure, name
from download_model import REV


def validate_data(path, *, include_test=False):
    manifest = json.loads((path / 'manifest.json').read_text(encoding='utf-8'))
    files = ['train.jsonl', 'validation.jsonl', 'dataset_info.json']
    if include_test:
        files.append('test.jsonl')
    for file in files:
        data = (path / file).read_bytes()
        if hashlib.sha256(data).hexdigest() != manifest['files'][file]:
            raise ValueError('Dataset changed: ' + file)
    return manifest


def build_config(dataset, output, smoke=False):
    return dict(
        model_name_or_path=str(BASE), template='qwen', trust_remote_code=False,
        stage='sft', do_train=True, do_eval=True, finetuning_type='lora',
        quantization_bit=4, quantization_method='bnb', quantization_type='nf4',
        double_quantization=True, bf16=True, flash_attn='sdpa', upcast_layernorm=True,
        lora_target='q_proj,v_proj', lora_rank=8, lora_alpha=16, lora_dropout=0.05,
        dataset_dir=str(dataset), dataset='train', eval_dataset='validation',
        cutoff_len=512, train_on_prompt=False, packing=False, dataloader_num_workers=0,
        per_device_train_batch_size=1, per_device_eval_batch_size=1,
        gradient_accumulation_steps=1 if smoke else 16,
        gradient_checkpointing=True, learning_rate=1e-4, lr_scheduler_type='cosine',
        warmup_ratio=0.05, num_train_epochs=3.0, max_steps=2 if smoke else -1,
        optim='adamw_torch', max_grad_norm=1.0, seed=42, data_seed=42,
        output_dir=str(output), overwrite_output_dir=False, report_to='none',
        logging_steps=1, save_strategy='steps', save_steps=1 if smoke else 50,
        eval_strategy='steps' if smoke else 'epoch', eval_steps=2 if smoke else None,
        save_total_limit=2, save_safetensors=True, include_tokens_per_second=True,
        push_to_hub=False, disable_tqdm=True,
    )


def run(args):
    dataset = ROOT / 'datasets' / args.dataset
    manifest = validate_data(dataset)
    output = ROOT / 'checkpoints' / args.run
    adapter = ROOT / 'adapters' / args.run
    if adapter.exists():
        raise FileExistsError('已存在同名适配器，请使用新实验名。')
    options = build_config(dataset, output, args.smoke)
    if not args.smoke and manifest['counts']['train'] < 800:
        options['save_strategy'] = 'epoch'
    metadata = dict(dataset=args.dataset, manifest=manifest, revision=REV, settings=options)
    if not args.resume and output.exists():
        raise FileExistsError('实验目录已存在。请用新实验名或 --resume。')
    if json.loads((BASE / 'verified.json').read_text(encoding='utf-8'))['revision'] != REV:
        raise ValueError('请重新验证本地基座模型。')
    if shutil.disk_usage(ROOT).free < (5 << 30):
        raise OSError('D 盘剩余空间不足 5 GiB，未启动训练。')

    import torch
    if not torch.cuda.is_available() or not torch.cuda.is_bf16_supported():
        raise RuntimeError('训练需要支持 BF16 的 CUDA 显卡，请运行 doctor。')
    import yaml
    from llamafactory.train.tuner import run_exp
    from transformers.trainer_utils import get_last_checkpoint
    output.mkdir(parents=True, exist_ok=True)
    info = output / 'run.json'
    if args.resume:
        if json.loads(info.read_text(encoding='utf-8')) != metadata:
            raise ValueError('训练参数或数据指纹发生变化，不可续训。')
        checkpoint = get_last_checkpoint(str(output))
        if not checkpoint:
            raise ValueError('没有已保存的训练检查点。')
        options['resume_from_checkpoint'] = checkpoint
    else:
        info.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding='utf-8')
        (output / 'train.yaml').write_text(yaml.safe_dump(options, allow_unicode=True), encoding='utf-8')
    start = time.perf_counter()
    torch.cuda.reset_peak_memory_stats()
    run_exp(args=options.copy())
    files = ['adapter_config.json', 'adapter_model.safetensors', 'run.json', 'all_results.json']
    if not all((output / f).is_file() for f in files):
        raise RuntimeError('训练产物不完整，未发布适配器。')
    metrics = json.loads((output / 'all_results.json').read_text(encoding='utf-8'))
    import math
    if not all(math.isfinite(metrics[key]) for key in ['eval_loss', 'train_loss']):
        raise RuntimeError('损失值无效，未发布适配器。')
    metrics.update(peak_allocated_mib=round(torch.cuda.max_memory_allocated()/2**20),
                   peak_reserved_mib=round(torch.cuda.max_memory_reserved()/2**20),
                   elapsed_seconds=round(time.perf_counter() - start, 2),
                   synthetic=manifest['synthetic'], smoke=args.smoke, device=torch.cuda.get_device_name())
    pending = ROOT / 'adapters' / (args.run + '.pending')
    pending.mkdir(parents=True)
    for f in files:
        shutil.copyfile(output / f, pending / f)
    (pending / 'metrics.json').write_text(json.dumps(metrics, indent=2), encoding='utf-8')
    pending.rename(adapter)
    print(json.dumps(metrics, ensure_ascii=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('dataset', type=name)
    parser.add_argument('run', type=name)
    parser.add_argument('--smoke', action='store_true')
    parser.add_argument('--resume', action='store_true')
    args = parser.parse_args()
    configure()
    run(args)
