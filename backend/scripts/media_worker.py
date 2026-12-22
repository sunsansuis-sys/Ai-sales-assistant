"""Single local inference job. Read bytes from stdin, write JSON only, no remote inference."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import sys
import tempfile

RATE = 16000
SECONDS = 180


def ocr(data, prepare=False):
    import numpy as np
    from PIL import Image, ImageOps


    with Image.open(io.BytesIO(data), formats=['JPEG','PNG','WEBP']) as image:
        if image.width * image.height > 12_000_000 or getattr(image,'n_frames',1) != 1:
            raise ValueError('image_size')
        clean = ImageOps.exif_transpose(image).convert('RGB')
        if prepare:
            clean.info.clear()
            buffer = io.BytesIO()
            clean.save(buffer, format='PNG')
            return buffer.getvalue()
        pixels = np.asarray(clean)
    from rapidocr_onnxruntime import RapidOCR
    rows, _ = RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)(pixels[:,:,::-1].copy())
    h,w = pixels.shape[:2]
    return dict(engine='rapidocr', width=w, height=h, segments=[
        dict(text=text,confidence=round(float(score),4),
             box=[[int(x),int(y)] for x,y in points]) for points,text,score in (rows or [])
    ])


def pcm(data, fmt):
    import numpy as np
    if fmt=='silk':
        import pilk
        with tempfile.TemporaryDirectory() as folder:
            src, dst = Path(folder)/'source.silk', Path(folder)/'audio.pcm'
            src.write_bytes(data)
            pilk.decode(str(src),str(dst),pcm_rate=RATE)
            if dst.stat().st_size > SECONDS * RATE * 2:
                raise ValueError('duration')
            return np.frombuffer(dst.read_bytes(),dtype='<i2').astype(np.float32)/32768
    import av
    parts, size = [], 0
    with av.open(io.BytesIO(data),format=fmt,options={'protocol_whitelist':'pipe'}) as container:
        resampler=av.AudioResampler(format='s16',layout='mono',rate=RATE)
        for frame in container.decode(audio=0):
            frame.pts=None
            for sample in resampler.resample(frame):
                size+=sample.samples
                if size>SECONDS*RATE:
                    raise ValueError('duration')
                parts.append(sample.to_ndarray().ravel())
        parts.extend(sample.to_ndarray().ravel() for sample in resampler.resample(None))
    return np.concatenate(parts).astype(np.float32)/32768


def asr(data, fmt, model_path):
    from faster_whisper import WhisperModel
    samples=pcm(data,fmt)
    if not 0 < len(samples) <= SECONDS*RATE:
        raise ValueError('duration')
    model=WhisperModel(model_path, device='cpu', compute_type='int8', cpu_threads=4,local_files_only=True)
    segments,_=model.transcribe(samples,language='zh',beam_size=5,vad_filter=True,
                                initial_prompt='以下是简体中文普通话的售后咨询。常用词：退货、退款、运费、商家、买家、承担、审核、工作日、原路到账、账户、保修、订单。', condition_on_previous_text=False)
    return dict(engine='faster-whisper',duration=round(len(samples)/RATE,3), segments=[
        dict(text=s.text.strip(),start=round(s.start,3),end=round(s.end,3))
        for s in segments if s.text.strip()
    ])


if __name__ == '__main__':
    fmt, model = sys.argv[1:]
    data=sys.stdin.buffer.read()
    try:
        with redirect_stdout(sys.stderr):
            if fmt=='clean_image':
                sys.__stdout__.buffer.write(ocr(data, prepare=True))
                sys.exit(0)
            if fmt=='preview' or fmt.startswith('wav_'):
                import wave
                buffer=io.BytesIO()
                with wave.open(buffer,'wb') as audio:
                    audio.setparams((1,2,RATE,0,'NONE','NONE'))
                    audio.writeframes((pcm(data,'silk' if fmt=='preview' else fmt[4:])*32768).astype('<i2').tobytes())
                sys.__stdout__.buffer.write(buffer.getvalue())
                sys.exit(0)
            result=ocr(data) if fmt=='image' else asr(data,fmt,model)
        print(json.dumps(result, allow_nan=False))
    except Exception as exc:
        code=str(exc) if str(exc) in ('duration','image_size') else 'decode'
        print(json.dumps(dict(error=code)))
        sys.exit(1)
