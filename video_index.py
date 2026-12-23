"""Build a local, resumable content index without copying or modifying source videos."""
import csv
import hashlib
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import os
from engine import ROOT,cv2,np,Image,VIDEOS,media_path
import library,matching

CACHE=library.BASE/'index'
POOL=ROOT/'视频素材库'

def sample(path):
    path=media_path(path,extended=True)
    relative=path.relative_to(media_path(POOL,extended=True).resolve()).as_posix()
    stat=path.stat()
    with path.open('rb') as f:
        key=hashlib.file_digest(f,'sha256').hexdigest()
    cached=CACHE/key/'info.json'
    if cached.is_file():
        previous=json.loads(cached.read_text('utf8'))
        previous.update(name=path.name,relative=relative,modified=stat.st_mtime_ns)
        return path,key,previous,None
    meta,images=sample_video(path)
    meta.update(id=key,name=path.name,extension=path.suffix.lower(),bytes=stat.st_size,
                modified=stat.st_mtime_ns,video=True,archived=False,revision=1,tags='',
                linked=True,relative=relative)
    return path,key,meta,images


def sample_video(path):
    path=media_path(path)
    stat=path.stat()
    cap=cv2.VideoCapture(str(path),cv2.CAP_FFMPEG,[cv2.CAP_PROP_N_THREADS,1])
    try:
        fps=cap.get(cv2.CAP_PROP_FPS)
        length=int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        if not fps or not 0.12<=length/fps<=600:
            raise ValueError('无法解码或时长不在编辑器支持范围')
        images=[]
        times=[]
        for pos in (.1,.36,.62,.86):
            target=int(length*pos)
            cap.set(cv2.CAP_PROP_POS_FRAMES,target)
            ok,frame=cap.read()
            if not ok:
                continue
            h,w=frame.shape[:2]
            pixels=cv2.resize(frame,(224,224),interpolation=cv2.INTER_AREA)
            images.append(cv2.cvtColor(pixels,cv2.COLOR_BGR2RGB))
            times.append(round(target/fps,2))
        if not images:
            raise ValueError('没有读到有效视频帧')
        if path.stat().st_mtime_ns!=stat.st_mtime_ns:
            raise ValueError('扫描时文件发生改变')
        return dict(seconds=round(length/fps,2),fps=round(fps,3),width=w,height=h,
                    times=times,samples=len(images)),images
    except (cv2.error,OverflowError) as exc:
        raise ValueError('视频解码失败，请检查格式') from exc
    finally:
        cap.release()

def build(folder):
    folder=media_path(folder,extended=True).resolve(strict=True)
    if not folder.is_relative_to(media_path(POOL,extended=True).resolve()) or not folder.is_dir():
        raise ValueError('仅扫描项目视频素材库子目录')
    CACHE.mkdir(exist_ok=True)
    paths=[p for p in sorted(folder.rglob('*')) if p.suffix.lower() in VIDEOS and p.is_file()
           and not p.is_symlink() and p.resolve().is_relative_to(folder)]
    start=time.time()
    seen={}
    failures=[]
    cv2.setNumThreads(1)
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs={}
        for i in range(len(paths)+8):
            if i<len(paths):
                jobs[i]=pool.submit(sample,paths[i])
            if i<8:
                continue
            path=paths[i-8]
            try:
                path,key,meta,images=jobs.pop(i-8).result()
                if key in seen:
                    seen[key].append(path.name)
                    continue
                seen[key]=[path.name]
                if images is None:
                    save(CACHE/key/'info.json',meta)
                else:
                    frames=[matching.Candidate(0,0,None,0,pixels) for pixels in images]
                    _,vectors,_=matching.similarities(['商品'],frames,features=True)
                    with tempfile.TemporaryDirectory(dir=CACHE) as work:
                        dest=Path(work)/key
                        dest.mkdir()
                        for n,im in enumerate(images):
                            Image.fromarray(im).save(dest/f'{n}.jpg',quality=87)
                        np.save(dest/'vectors.npy',vectors.astype(np.float32))
                        (dest/'info.json').write_text(json.dumps(meta,ensure_ascii=False),encoding='utf8')
                        dest.rename(CACHE/key)
            except (OSError,ValueError,cv2.error) as exc:
                failures.append([path.name,str(exc)[:110]])
            if (i-7)%25==0 or i==8 or i-7==len(paths):
                print(i-7,len(paths),len(seen),len(failures),round(time.time()-start,1),flush=True)
    report=dict(folder=folder.name,files=len(paths),unique=len(seen),failed=failures,
                duplicates=[names for names in seen.values() if len(names)>1])
    save(CACHE/'scan.json',report)

def save(path,value):
    with tempfile.NamedTemporaryFile(dir=path.parent,mode='w',encoding='utf8',delete=False) as f:
        json.dump(value,f,ensure_ascii=False)
    os.replace(f.name,path)

# Broad scene estimates for search only. Never write these into verified product tags.
LABELS={
    '爆米花':'一锅金黄色的爆米花',
    '杯具':'带盖的随行杯保温杯水杯运动水壶','餐具':'碗筷餐具餐盘','茶具':'泡茶用的茶壶茶杯茶具',
    '收纳':'收纳箱收纳盒','鞋靴':'一双鞋子运动鞋','箱包':'手提包背包',
    '护肤品':'面霜护肤品洗面奶瓶装化妆品','饮料':'瓶装饮料汽水果汁',
    '甘草金桔':'一颗颗金黄色的甘草金桔干蜜饯果脯','商品标识':'商品表面的英文字母商标标志特写',
    '腊肠':'红白相间的广式腊肠切片或腊肠煲仔饭','腊肉':'肥瘦分层的腊肉切片炒蒜苗',
    '面条':'细长的面条挂面或一碗煮好的面条','米粉':'米线米粉凉粉粉丝','馒头':'馒头包子花卷蒸笼',
    '面食':'饺子面皮馄饨','大米':'大米饭或一把白米','小米':'金黄小米和小米粥','杂粮':'糙米燕麦杂粮',
    '黑豆':'黑色的黑豆豆子','豆浆':'杯中倒入豆浆牛奶','豆类':'一堆黄豆绿豆红豆豆子',
    '地皮菜':'地皮菜地木耳干货食材','蔬菜':'新鲜绿色叶子蔬菜','海带':'海带丝海藻','蘑菇':'菌菇香菇蘑菇',
    '花生':'一堆花生米','核桃':'带壳核桃或去壳核桃仁','红枣':'新疆大红枣干枣','坚果':'腰果杏仁干果坚果',
    '芝麻':'黑芝麻或白芝麻','水果':'水果新鲜果肉','果干':'蜜饯果干零食葡萄干','糖果':'糖果甜点',
    '辣椒':'干辣椒或者辣椒酱','酱料':'酱汁拌饭酱调味品','调料':'香料调味粉','茶饮':'茶叶或者泡茶茶水',
    '冲调':'冲调饮品谷物粉糊','黄油':'浅黄色块状黄油牛油','蛋挞':'葡式蛋挞酥皮蛋挞','皮蛋':'切开的皮蛋松花蛋','糕点':'面包饼干蛋糕糕点','鱼虾':'鱼虾海鲜水产','肉食':'鸡肉猪肉或牛肉',
    '炒蛋':'金色的炒鸡蛋','食用油':'食用油瓶装油','炖煮':'汤锅煲汤炖菜','主菜':'盘子里做好的菜肴',
    '服装':'衣服穿搭服装','洗护':'洗发水洗头头发','家居':'家用电器厨房用品','日用':'日用品清洁工具',
    '包装':'商品包装袋瓶罐标签','原料':'手指捏着原材料局部细节','粉末':'勺子里的白色粉末面粉',
    '人物':'一个人面对镜头介绍商品','户外':'田地自然风景植物','其他':'其他物品或文字广告'}
ACTIONS=['人物出镜','手持商品','食材特写','锅中翻炒','下锅煮沸','筷子夹起','勺子舀起','倒入液体','开袋展示','品尝食物']
ALIASES={'黄油':'黄油|奶油块','蛋挞':'蛋挞|蛋撻|蛋塔','皮蛋':'皮蛋(?!挞|撻|塔)|松花蛋','爆米花':r'爆玉米花|爆米花|爆米華|爆谷|(?i:\bpop\s*corn\b)','杯具':'保温杯|随行杯|水杯|咖啡杯|玻璃杯|杯具|杯身|杯盖',
         '茶具':'茶壶|茶具','收纳':'收纳盒|收纳箱','鞋靴':'鞋靴|运动鞋|休闲鞋',
         '护肤品':'面霜|护肤品|洗面奶','腊肠':'腊肠|臘腸|广式香肠','腊肉':'腊肉|臘肉','面条':'面条|面食细面|挂面|煮面|拌面|拉面|炒面|面线|手擀面|鸡蛋面|竹升面|龙须面|汤面|细面|银丝面',
         '黑豆':'黑豆|绿芯豆','豆浆':'豆浆|豆奶','红枣':'红枣|大枣','地皮菜':'地皮菜|地木耳|地耳',
         '核桃':'核桃','小米':'小米粥|小米米粒','辣椒':'辣椒|辣酱','花生':'花生','芝麻':'芝麻'}

def text_vectors(terms):
    empty=matching.Candidate(0,0,None,0,np.zeros((224,224,3),dtype=np.uint8))
    vectors,_,_=matching.similarities(terms,[empty],features=True)
    return vectors

def match(goal,features):
    import re
    focus=re.sub(r'\d+\s*秒|\d+\s*[:：]\s*\d+|推荐|竖屏|横屏|视频|生成|一条|商品|剪辑','',goal).strip()
    names=[k for k,p in ALIASES.items() if re.search(p,goal)]
    terms=[focus or goal]+[LABELS[k] for k in names]
    scores=text_vectors(terms)@features.reshape(-1,512).T*100
    scores=scores.reshape(len(terms),len(features),-1)
    combined=scores[0] if not names else scores[0]*.36+scores[1:].max(axis=0)*.64
    return .7*combined.max(axis=1)+.3*combined.mean(axis=1)

def export_catalog(rows):
    def cell(value):
        return "'"+value if value.lstrip().startswith(('=', '+', '-', '@')) else value
    with tempfile.NamedTemporaryFile(dir=POOL,mode='w',encoding='utf-8-sig',newline='',delete=False) as f:
        writer=csv.writer(f)
        writer.writerow(['一级目录','品类估计','文件名','动作估计','抽样位置（秒）','时长（秒）','分辨率','相对路径'])
        for row in sorted(rows,key=lambda r:(r['group'],r['category'],r['name'])):
            points='、'.join(str(p['time'])+' '+p['action'] for p in row['points'])
            writer.writerow([row['group'],row['category'],cell(row['name']),'、'.join(row['actions']),
                             points,row['seconds'],f"{row['width']}×{row['height']}",cell(row['relative'])])
    try:
        os.replace(f.name,POOL/'剪序素材索引.csv')
    finally:
        Path(f.name).unlink(missing_ok=True)

def publish():
    import categories
    rows=[]
    all_vectors=[]
    for path in sorted(CACHE.glob('*/info.json')):
        item=json.loads(path.read_text('utf8'))
        try:
            library._linked_path(item)
        except ValueError:
            continue
        item['offset']=len(rows)
        rows.append(item)
        vec=np.load(path.parent/'vectors.npy',allow_pickle=False)
        all_vectors.append(vec[np.arange(4)%len(vec)])
    if not rows:
        raise ValueError('目录中没有有效视频')
    features=np.stack(all_vectors)
    categories.classify(rows,features)
    library.reviewed_categories(rows)
    with tempfile.NamedTemporaryFile(dir=CACHE,delete=False) as f:
        np.savez(f,metadata=json.dumps(rows,ensure_ascii=False),features=features)
    os.replace(f.name,CACHE/'catalog.npz')
    try:
        export_catalog(rows)
    except OSError as exc:
        print('索引已更新，但无法写入 CSV，请检查文件占用或磁盘空间',exc.errno)
    print(len(rows),sum(i['samples'] for i in rows),round(sum(i['seconds'] for i in rows)/3600,2))
    if CACHE == library.BASE / 'index':
        import material_match
        print(material_match.after_scan())

if __name__=='__main__':
    build(Path(sys.argv[1]))
    publish()
