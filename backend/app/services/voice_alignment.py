"""Preserve ASR segment bounds; never invent word timestamps or missing text."""
import re

def align(segments):
    result=[]
    for segment in segments:
        text=segment['text'].strip()
        pieces=[p.strip() for p in re.split(r'(?<=[。！!？?；;])\s*',text) if p.strip()]
        # Prefer a complete sentence. A pause inside the refund sentence is not a topic change.
        if len(pieces)==1 and re.search(r'退货|运费|邮费',text):
            boundary=re.search(r'(?<=[，,、 ])(?:审核[、，, ]?完成后|退款[、，, ]?(?:审核|将在))|(?<=运费)退款',text)
            if boundary:
                pieces=[text[:boundary.start()].strip(), text[boundary.start():].strip()]
        if len(pieces)<2 or any(len(p)<4 for p in pieces):
            result.append(segment)
        else:
            result.extend(dict(segment,text=p) for p in pieces)
    return result if len(result)<=120 else segments


def return_reason(text):
    """Extract explicit return causes without reading product metadata or guessing a missing cause."""
    text=re.sub(r'\s+', '', text)
    pattern=r'(?:因为|由于|如果是|(?<!原)因)[、，,]?([^、，,。；;]{2,16}?)[、，,]?(?:申请)?退货'
    match=re.search(pattern,text)
    if match:
        return match[1]
    # Recognise common verb phrases even if ASR omitted the pause after the item.
    match=re.search(r'((?:买错|选错|重复|误买|不想|不再|个人|尺码|规格|质量|尺寸|颜色|型号|外观|包裹)[^、，,。；;]{0,8}?)[、，,]?(?:需要|想要|申请)退货',text)
    if match:
        return match[1]
    return None
