"""Shared embedding operations for indexing and desktop retrieval."""
import numpy as np
import matching

def unit(v):
    v=np.asarray(v,np.float32)
    if v.shape!=(512,) or not np.isfinite(v).all() or np.linalg.norm(v)<1e-5: raise ValueError('特征无效')
    return v/np.linalg.norm(v)
def pack(v):
    return unit(v).astype('<f2').tobytes()
def unpack(blob):
    return unit(np.frombuffer(blob,dtype='<f2'))
def text_vec(lines):
    if not lines:return []
    import onnxruntime as ort
    s,tokenizer=matching.runtime()
    opts=ort.RunOptions()
    opts.only_execute_path_to_fetches=True
    out=[]
    for i in range(0,len(lines),32):
        ids=tokenizer.encode_batch(lines[i:i+32])
        inputs={'input_ids':np.array([t.ids for t in ids],np.int64),
                'attention_mask':np.array([t.attention_mask for t in ids],np.int64),
                'pixel_values':np.zeros((1,3,224,224),np.float32)}
        out.extend(s.run(['text_embeds'],inputs,opts)[0])
    return out

