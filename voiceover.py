"""Separate process to keep the TTS and CLIP DLL versions independent."""
import sys,os,json
from pathlib import Path
from score import write,SR
root=Path(__file__).resolve().parent
sys.path.insert(0,str(root/'.voice'))
dll=root/'.tts-core/sherpa_onnx/lib'
if dll.is_dir():
    handle=os.add_dll_directory(str(dll))
import sherpa_onnx as s

def voice():
    os.chdir(root)
    folder=Path('models/melo')
    model=s.OfflineTtsVitsModelConfig(model=str(folder/'model.int8.onnx'),
            tokens=str(folder/'tokens.txt'),lexicon=str(folder/'lexicon.txt'))
    return s.OfflineTts(s.OfflineTtsConfig(model=s.OfflineTtsModelConfig(vits=model,num_threads=4)))

if __name__=='__main__':
    job=json.load(sys.stdin)
    tts=voice()
    for i,text in enumerate(job['lines']):
        audio=tts.generate(text.translate(str.maketrans('，。？！',',.?!')),sid=0,speed=job['speed'])
        if audio.sample_rate!=SR or not len(audio.samples):
            raise ValueError('无可用配音')
        write(Path(sys.argv[1])/f'line{i}.wav',audio.samples)
        print(i,len(audio.samples)/audio.sample_rate,flush=True)


