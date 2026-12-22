"""Estimate independent subject movement after removing global camera motion."""
from dataclasses import dataclass
from engine import np, cv2, ff, source

@dataclass(frozen=True)
class Action:
    strength: float
    peak: float
    start: float
    finish: float

def measure(a,b):
    points=cv2.goodFeaturesToTrack(a,120,.013,5)
    if points is None or len(points)<7:
        return 0.,.5
    tracked,valid,_=cv2.calcOpticalFlowPyrLK(a,b,points,None,winSize=(15,15),maxLevel=2)
    x=points[valid[:,0]==1]
    y=tracked[valid[:,0]==1]
    if len(x)<7:
        return 0.,.5
    affine,_=cv2.estimateAffinePartial2D(x,y,ransacReprojThreshold=1.6)
    if affine is None:
        return 0.,.5
    residual=np.linalg.norm(cv2.transform(x,affine)-y,axis=2).ravel()
    moving=residual>1.65
    amount=float(np.mean(moving))
    center=float(np.median(y[moving,0,1])/a.shape[0]) if amount>.1 else .5
    return amount,center

def proxy(path):
    data=ff(*source(path),'-an','-vf','fps=6,scale=192:144,format=gray','-f','rawvideo','pipe:1')
    return np.frombuffer(data,np.uint8).reshape(-1,144,192)

def inspect_window(frames,a,b,top,bottom):
    start=max(0,round(a*6))
    strip=frames[start:round(b*6),int(top*144):int(bottom*144),8:-8]
    measures=[measure(p,q) for p,q in zip(strip,strip[1:])]
    if not measures:
        return Action(0.,(a+b)/2,.5,.5)
    values,ys=np.array(measures).T
    width=min(5,len(values))
    peak=int(np.argmax(np.convolve(values,np.ones(width),'valid')))
    t=(start+peak+(width+1)/2)/6
    order=max(1,len(ys)//3)
    def center(part):
        return float(np.clip(np.median(part)*.8+.1,.32,.68))
    return Action(float(np.mean(values[peak:peak+width])),min(b-.05,max(a,t)),
                  center(ys[:order]),center(ys[-order:]))

def study(frames,paths):
    for i in sorted({f.index for f in frames if f.anchor is not None}):
        data=proxy(paths[i])
        for f in frames:
            if f.index==i:
                f.action=inspect_window(data,f.begin,f.end,f.safe_top,f.safe_bottom)

def motion_ratio(samples):
    # Ignore subtitle areas. Never count a cut itself as motion.
    area=samples[:,52:166,10:-10]
    gray=[cv2.cvtColor(im,cv2.COLOR_RGB2GRAY) for im in area]
    values=[measure(a,b)[0] for a,b in zip(gray,gray[1:])]
    return float(np.mean(np.array(values)>.19)) if values else 0.
