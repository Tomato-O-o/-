import wave, math, array, random
from pathlib import Path
rng = random.Random(4)
sr=22050
out=array.array('f',[0])*(sr*12)
tau=math.tau
def add(t, note, amp, decay, kind='keys'):
    ix=int(t*sr)
    f=tau*440*2**((note-69)/12)
    for k in range(int(decay*sr*4)):
        u=k/sr
        phase=u*f
        if kind=='hat':
            a=rng.uniform(-1,1)
        elif kind=='kick':
            a=math.sin(tau*(54*u+1.25*(1-math.exp(-42*u))))
        else:
            a=math.sin(phase)+.3*math.sin(2*phase+.04)+.14*math.sin(3*phase)
        out[(ix+k)%len(out)]+=amp*a*min(u*240,1)*math.exp(-u/decay)
for j,chord in enumerate([(48,64,67,71,74),(45,60,64,67,71),(41,60,64,67,69),(43,59,62,69,71)]):
    bar=j*3
    for i in range(6):
        add(bar+i*.5,0,.2,.095,'kick')
        add(bar+i*.5+.25,0,.045,.029,'hat')
        if i%2:
            add(bar+i*.5,0,.057,.044,'hat')
    for offset in [0,1.5,2.25]:
        add(bar+offset,chord[0]-(12 if j==0 else 0),.17,.28)
    for offset in [.25,1.25,2.5]:
        for n in chord[1:4]:
            add(bar+offset,n,.062,.15)
    for offset,index in [(0,3),(.75,4),(1,3),(1.75,1),(2.5,2)]:
        add(bar+offset,chord[index]+12,.073,.14)
with wave.open(str(Path('demo/steps.wav')),'wb') as dest:
    dest.setparams((1,2,sr,0,'NONE',''))
    dest.writeframes(array.array('h',[int(x*32767) for x in out]).tobytes()*5)
