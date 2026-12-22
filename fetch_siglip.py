"""Reproducible offline model install. No input media is ever sent."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import time
import hashlib

BASE='https://huggingface.co/onnx-community/siglip2-base-patch16-224-ONNX/resolve/'
REV='dedd1e35000301332db9d8d769b3c0f9d5af72ad'
TARGET=Path(__file__).resolve().parent/'models'/'siglip2'
FILES={
    'onnx/vision_model_fp16.onnx':(186039516,'a1959f7bd3993a607e48839f6d01e25b876fe76afda301b028b78eef68aabd95'),
    'onnx/text_model_fp16.onnx':(564862230,'711da56ada0a4aa11c7dd3320df741081a3cae4f0ae1b5e5c6d5b294738d0eb0'),
    'tokenizer.json':(34363039,'cb9140fae3ac5122c972d37adf83e1248471a38147ad76f8215c8872c6fd8322'),
}


def verified(filename):
    path=TARGET/Path(filename).name
    size,digest=FILES[filename]
    with path.open('rb') as f:
        if path.stat().st_size!=size or hashlib.file_digest(f,'sha256').hexdigest()!=digest:
            raise ValueError('SigLIP2 校验失败，请重新安装模型')
    return path


def install(name):
    import requests
    target=TARGET/Path(name).name
    if target.exists():
        return verified(name)
    size,digest=FILES[name]
    chunk=2*1024*1024
    def part(start):
        end=min(start+chunk,size)-1
        path=TARGET/(target.name+'.'+str(start))
        if path.is_file() and path.stat().st_size==end-start+1:
            return path
        for attempt in range(5):
            try:
                ref=REV if attempt%2==0 else 'main'
                with requests.get(BASE+ref+'/'+name,headers={'Range':f'bytes={start}-{end}'},stream=True,timeout=25) as r:
                    if r.status_code==206 and r.headers.get('Content-Range')==f'bytes {start}-{end}/{size}':
                        data=r.content
                        if len(data)==end-start+1:
                            path.write_bytes(data)
                            return path
                    if start==0: print(name,r.status_code,r.headers.get('Content-Range'))
            except requests.RequestException as e:
                if start==0:print(name,type(e).__name__)
            time.sleep(attempt+1)
        raise ValueError(f'未下载完整 {name} 第 {start} 字节')
    with ThreadPoolExecutor(6) as pool:
        paths=list(pool.map(part,range(0,size,chunk)))
    tmp=target.with_suffix('.download')
    with tmp.open('wb') as out:
        for p in paths:
            out.write(p.read_bytes())
    with tmp.open('rb') as f:
        if hashlib.file_digest(f,'sha256').hexdigest()!=digest:
            raise ValueError('文件验证失败')
    tmp.replace(target)
    for p in paths:
        p.unlink()
    print('verified',target.name)
    return target


if __name__=='__main__':
    TARGET.mkdir(exist_ok=True,parents=True)
    for file in FILES:
        install(file)
