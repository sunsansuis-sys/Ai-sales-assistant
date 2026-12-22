"""Shared 4-bit base and adapter for offline evaluation and localhost serving."""
from contextlib import nullcontext
from threading import Lock

from runtime import BASE, ROOT, name


def load_base():
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
    if not torch.cuda.is_available() or not torch.cuda.is_bf16_supported():
        raise RuntimeError('BF16 CUDA required')
    tokenizer = AutoTokenizer.from_pretrained(BASE, local_files_only=True, trust_remote_code=False)
    cfg = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type='nf4',
                             bnb_4bit_use_double_quant=True, bnb_4bit_compute_dtype=torch.bfloat16)
    base = AutoModelForCausalLM.from_pretrained(
        BASE, local_files_only=True, device_map={'': 0}, dtype=torch.bfloat16,
        quantization_config=cfg, attn_implementation='sdpa', trust_remote_code=False)
    return tokenizer, base.eval()


class LocalModel:
    def __init__(self, run):
        from peft import PeftModel
        self.lock = Lock()
        self.tokenizer, base = load_base()
        self.model = PeftModel.from_pretrained(base, str(ROOT / 'adapters' / name(run)),
                                               is_trainable=False, local_files_only=True).eval()

    def prompt(self, messages, tools=None):
        return self.tokenizer.apply_chat_template(messages, tools=tools, tokenize=True, add_generation_prompt=True)

    def generate(self, messages, limit, adapter=True, streamer=None, tools=None):
        import torch
        ids = self.prompt(messages,tools)
        if len(ids) > 3072:
            raise ValueError('prompt_too_long')
        x = torch.tensor([ids], device='cuda')
        with self.lock, torch.inference_mode(), (nullcontext() if adapter else self.model.disable_adapter()):
            output = self.model.generate(
                input_ids=x, attention_mask=torch.ones_like(x), use_cache=True,
                max_new_tokens=limit, do_sample=False, temperature=None, top_p=None, top_k=None,
                pad_token_id=self.tokenizer.pad_token_id, streamer=streamer)
        return self.tokenizer.decode(output[0, len(ids):], skip_special_tokens=True).strip()
