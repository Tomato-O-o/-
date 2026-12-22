"""Download only the pinned model and data files; never send local media."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import requests, hashlib, time

base='https://huggingface.co/Xenova/chinese-clip-vit-base-patch16/resolve/f26904860903e70e050b8f48255e5f48401816e9/'
size=190842404
digest='a2c2849329eafb24100acec5a9421a39f8cb445296444c5c98855b69e5e7a751'
target=Path(__file__).resolve().parent/'models'
target.mkdir(exist_ok=True)
folder=target/'.parts'
folder.mkdir(exist_ok=True)
for name in ['preprocessor_config.json','tokenizer.json','config.json','README.md']:
    r=requests.get(base+name,timeout=30)
    r.raise_for_status()
    (target/name).write_bytes(r.content)
url=base+'onnx/model_quantized.onnx'
with requests.get(url,headers={'Range':'bytes=0-31'},timeout=25,stream=True) as r:
    temp_url=r.url
block=2*1024*1024
def read_part(i):
    path=folder/str(i)
    end=min(i+block,size)-1
    if path.is_file() and path.stat().st_size==end-i+1:
        return path
    for attempt in range(6):
        try:
            with requests.get(temp_url if attempt<2 else url,headers={'Range':f'bytes={i}-{end}'},timeout=38,stream=True) as response:
                if response.status_code==206 and response.headers.get('Content-Range','').startswith(f'bytes {i}-{end}/'):
                    data=response.content
                    if len(data)==end-i+1:
                        path.write_bytes(data)
                        return path
        except requests.RequestException:
            pass
        time.sleep(attempt+1)
    raise ValueError('Model part not available: '+str(i))
with ThreadPoolExecutor(7) as pool:
    paths=list(pool.map(read_part,range(0,size,block)))
out=target/'model.download'
hasher=hashlib.sha256()
with out.open('wb') as f:
    for path in paths:
        data=path.read_bytes()
        hasher.update(data)
        f.write(data)
if hasher.hexdigest()!=digest:
    raise ValueError('Model checksum mismatch')
out.replace(target/'model.onnx')
print('Verified',hasher.hexdigest())
for p in paths:
    p.unlink()
folder.rmdir()
