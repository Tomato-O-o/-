"""Install pinned SenseVoice data for offline use. No user files leave the machine."""
from pathlib import Path
import hashlib
import requests
import tempfile
from concurrent.futures import ThreadPoolExecutor

BASE = ('https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/'
        'resolve/2365baeacb507f821a0c8120fcee3d484dba7a07/')
TARGET = Path(__file__).resolve().parent / 'models/sensevoice'
SIZE = 239233841
DIGEST = 'c71f0ce00bec95b07744e116345e33d8cbbe08cef896382cf907bf4b51a2cd51'


def install():
    TARGET.mkdir(parents=True, exist_ok=True)
    installed=TARGET/'model.int8.onnx'
    vocab=TARGET/'tokens.txt'
    if installed.is_file() and vocab.is_file():
        with installed.open('rb') as stream:
            if (hashlib.file_digest(stream,'sha256').hexdigest()==DIGEST and
                    hashlib.sha1(b'blob 315894\0'+vocab.read_bytes()).hexdigest()=='2cfc92fc2ff26aaa690b7c01fd96b41109413881'):
                print('Already installed, SHA-256 OK',DIGEST)
                return
    with tempfile.TemporaryDirectory(dir=TARGET) as tmp:
        stage = Path(tmp)
        tokens = requests.get(BASE+'tokens.txt', timeout=35)
        tokens.raise_for_status()
        if hashlib.sha1(b'blob 315894\0'+tokens.content).hexdigest() != '2cfc92fc2ff26aaa690b7c01fd96b41109413881':
            raise ValueError('词表校验失败')
        (stage/'tokens.txt').write_bytes(tokens.content)
        url = BASE+'model.int8.onnx'
        step = 1024*1024
        parts = TARGET/'.parts'
        parts.mkdir(exist_ok=True)

        def block(start):
            stop = min(SIZE, start+step)-1
            path = parts/str(start)
            if path.is_file() and path.stat().st_size==stop-start+1:
                return path
            for _ in range(5):
                try:
                    with requests.get(url, headers={'Range':f'bytes={start}-{stop}'}, timeout=32, stream=True) as r:
                        if (r.status_code == 206 and r.headers.get('Content-Range') == f'bytes {start}-{stop}/{SIZE}'
                                and len(r.content) == stop-start+1):
                            chunk = stage/str(start)
                            chunk.write_bytes(r.content)
                            chunk.replace(path)
                            return path
                except requests.RequestException:
                    continue
            raise ValueError(f'下载未完成，分段起点 {start}')

        model = stage/'model.int8.onnx'
        with ThreadPoolExecutor(10) as pool, model.open('wb') as out:
            for part in pool.map(block, range(0,SIZE,step)):
                out.write(part.read_bytes())
        with model.open('rb') as data:
            if hashlib.file_digest(data,'sha256').hexdigest() != DIGEST:
                raise ValueError('语音模型校验失败')
        (stage/'tokens.txt').replace(TARGET/'tokens.txt')
        model.replace(TARGET/model.name)
        for start in range(0,SIZE,step):
            (parts/str(start)).unlink(missing_ok=True)
        print('SHA-256 OK',DIGEST)


if __name__ == '__main__':
    install()
