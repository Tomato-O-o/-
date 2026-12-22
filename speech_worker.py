"""Decode a bounded mono PCM stream with the local voice runtime in its own process."""
import json
import os
from pathlib import Path
import sys


def decode():
    root = Path(__file__).resolve().parent
    sys.path.insert(0, str(root/'.voice'))
    dll = root/'.tts-core/sherpa_onnx/lib'
    if dll.is_dir():
        handle = os.add_dll_directory(str(dll))
    import sherpa_onnx
    os.chdir(root)
    model = sherpa_onnx.OfflineRecognizer.from_sense_voice(
        model='models/sensevoice/model.int8.onnx', tokens='models/sensevoice/tokens.txt',
        language='zh', use_itn=True, num_threads=4)
    rate = 16000
    offset = 0
    chunks = []
    sizes = json.loads(sys.argv[1]) if len(sys.argv)>1 else [rate*2*24]*25
    for size in sizes:
        raw = sys.stdin.buffer.read(size)
        if not raw:
            break
        samples = memoryview(raw).cast('h')
        stream = model.create_stream()
        stream.accept_waveform(rate, [s/32768 for s in samples])
        model.decode_stream(stream)
        result = stream.result
        chunks.append(dict(start=offset,end=round(offset+len(samples)/rate,3),
                           text=result.text.strip(),event=getattr(result,'event','')))
        offset += len(samples)/rate
    print(json.dumps(chunks, ensure_ascii=True))


if __name__ == '__main__':
    decode()
