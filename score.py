"""Deterministic original arrangements generated locally from tempo, style and seed."""
import sys
from pathlib import Path
import wave
import math
sys.path.insert(0,str(Path(__file__).resolve().parent/'.vision'))
import numpy as np

SR = 44100
STYLES = {
    '星夜童话': [(48,55,60,64,71,74),(45,52,60,64,67,72),
             (41,48,57,60,64,69),(43,50,55,59,62,69)],
    '轻快上新': [(50,57,62,66,69,73),(47,54,59,62,66,69),
             (43,50,59,62,66,71),(45,52,57,61,64,69)],
    '温柔钢琴': [(45,52,60,64,69,71),(41,48,57,60,64,69),
             (48,55,60,64,67,72),(43,50,55,59,62,67)],
    '律动电子': [(45,52,57,60,64,67),(45,52,57,60,64,67),
             (41,48,57,60,64,67),(43,50,55,59,62,67)],
}
def read(path):
    with wave.open(str(path),'rb') as w:
        if w.getsampwidth()!=2 or w.getframerate()!=SR:
            raise ValueError('音频规格不匹配')
        return np.frombuffer(w.readframes(w.getnframes()),dtype='<i2').reshape(-1,w.getnchannels()).mean(1)/32768

def write(path,sound):
    with wave.open(str(path),'wb') as w:
        w.setparams((1,2,SR,0,'NONE',''))
        w.writeframes((np.clip(sound,-.993,.993)*32767).astype('<i2').tobytes())

class Music:
    def __init__(self,seconds,seed):
        self.track=np.zeros(round(SR*seconds),np.float32)
        self.rng=np.random.default_rng(seed)
    def add(self,start,signal):
        ix=round(start*SR)
        n=min(len(self.track)-ix,len(signal))
        if n>0:
            self.track[ix:ix+n]+=signal[:n]
    def note(self,start,midi,amp,decay=.28,kind='key'):
        t=np.arange(int(SR*decay*5))/SR
        f=2*math.pi*440*2**((midi-69)/12)
        a=t*f
        attack=.008
        if kind=='bell':
            x=np.sin(a)+.27*np.sin(a*2.014)+.11*np.sin(a*3.83)
        elif kind=='pad':
            attack=.35
            x=.53*np.sin(a)+.47*np.sin(a*1.003)+.085*np.sin(2.02*a)
        elif kind=='kick':
            attack=.002
            x=np.sin(2*math.pi*(54*t+1.16*(1-np.exp(-t*55))))
        elif kind=='noise':
            attack=.002
            x=self.rng.uniform(-1,1,len(t))
        elif kind=='bass':
            x=np.tanh(np.sin(a)*1.8)
        else:
            x=np.sin(a)+.31*np.sin(2.001*a)+.11*np.sin(2.998*a)+.06*np.sin(4.01*a)
        self.add(start,amp*x*np.minimum(t/attack,1)*np.exp(-t/decay))
    def arrange(self,style,bpm,story=False):
        changes=STYLES[style]
        beat=60/bpm
        energetic=style in ('轻快上新','律动电子')
        electronic=style=='律动电子'
        density=2 if energetic else 1
        n=len(self.track)/SR
        motif=self.rng.choice([2,3,4,5],size=8)
        for bar in range(math.ceil(n/beat/4)):
            chord=changes[bar%len(changes)]
            start=bar*4*beat
            if story and 12<=start<16:
                continue
            for i in range(4):
                t=start+i*beat
                if t>=n-.23:
                    break
                if i%2==0:
                    self.note(t,chord[0]-12,.118,beat*.82,'bass' if energetic else 'key')
                if not i:
                    for m in chord[1:4]:
                        self.note(t,m,.068,beat*1.57,'pad')
                if energetic or (story and 8<=t<12):
                    self.note(t,0,.213 if electronic else .155,.085,'kick')
                    self.note(t+beat*.5,0,.062,.028,'noise')
                    if i in (1,3):
                        self.note(t+.007,0,.055,.066,'noise')
                self.note(t+.025,chord[(i%3)+1],.066,beat*.56)
                for j in range(density):
                    k=motif[(i*density+j+4*(bar%2))%8]
                    if i!=3 or not j:
                        self.note(t+j*beat/density,chord[k]+(12 if style=='星夜童话' else 0),
                                  .085 if j else .12,beat*(.43 if energetic else .63),
                                  'bell' if style=='星夜童话' else 'key')
        if story:
            for t in [.92,1.065,1.27]:
                self.note(t,0,.214,.024,'noise')
            for t in [1.43,4.17,24.67,29.24,32.79]:
                for j,note in enumerate([72,79,84,88,91]):
                    self.note(t+j*.082,note,.144,.327,'bell')
            for j in range(12):
                self.note(4.17+j*.315,0,.1,.037,'kick')
            for t in [12.24,18.61,18.87]:
                self.note(t,0,.24,.047,'noise')
                self.note(t,0,.23,.123,'kick')
            for j in range(8):
                self.note(20+j*.49,83,.125,.021)
            for k in (48,60,64,67,72):
                self.note(34.04,k,.101,.72)
        for d,level in [(.159,.128),(.298,.09)]:
            lag=int(d*SR)
            self.track[lag:]+=self.track[:-lag]*level
        self.track[:SR//20]*=np.linspace(0,1,SR//20)
        self.track[-SR:]*=np.linspace(1,0,SR)
        self.track*=.8/max(.01,np.max(np.abs(self.track)))
        return self.track

def generate(path,seconds,style,bpm,seed):
    write(path,Music(seconds,seed).arrange(style,bpm))

def action_score(path,seconds,cuts,shots):
    """Keep the soundtrack quiet under speech. Mark the reveal and the payoff."""
    music=Music(seconds,328)
    music.arrange('轻快上新',120)
    # Synthesized foley only, kept below the narration.
    for start,shot in zip(cuts,shots):
        if shot.anchor is None:
            continue
        if any(word in shot.query for word in ('入锅','淋入','浇进','揭盖')):
            t=np.arange(int(.45*SR))/SR
            sound=music.rng.standard_normal(len(t))
            water=np.convolve(sound,np.ones(9)/9,mode='same')*np.exp(-6*t)*np.minimum(t*60,1)
            music.add(start+.05,water*.34)
        if '刀切' in shot.query:
            t=np.arange(int(.13*SR))/SR
            for shift in (.04,.38):
                music.add(start+shift,.28*np.exp(-36*t)*np.sin(2*np.pi*240*t))
    for i,(t,shot) in enumerate(zip(cuts,shots)):
        if i==1 or i==len(shots)-1:
            music.note(t,74 if i==1 else 81,.23,.18,'bell')
        if shot.anchor is None or '炒' not in shot.query:
            continue
        if '倒入' not in shot.query and '翻炒' not in shot.query:
            continue
        # Continue the sound slightly across the picture cut.
        x=np.arange(int(min(2.1,cuts[i+1]-t+.25)*SR))/SR
        noise=music.rng.standard_normal(len(x))
        hiss=(np.diff(noise,prepend=0)*.25+noise*.31)*np.minimum(1,x*45)*np.exp(-1.7*x)
        music.add(max(0,t-.04),hiss*.31)
        ring=np.arange(int(.19*SR))/SR
        tap=sum(np.cos(2*np.pi*f*ring) for f in (954,1652,3065))*np.exp(-ring*38)
        music.add(cuts[i+1]-.11,tap*.105)
    write(path,music.track)

