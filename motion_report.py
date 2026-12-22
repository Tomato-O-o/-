"""Self-contained local review index. Links only to local media and the local editor."""
from html import escape
from pathlib import Path
import json
from urllib.parse import quote
import guanghe_stage as stage
from product_motion import copy_for


def read(path):
    return json.loads(path.read_text('utf8'))


def review_page(folder, report):
    scan = read(folder/'素材筛查.json')
    featured = folder/'本机待复核.json'
    saved = read(featured) if featured.is_file() else {}
    blocks = []
    files = []
    clips = 0
    kept = 0
    for group in report['groups']:
        subject = group['subject']
        job = group.get('trial',{})
        clips += job.get('candidates',0)
        kept += job.get('screen',{}).get('多帧支持',0)
        if not job.get('checks'):
            blocks.append('<section><h2>'+escape(subject)+'</h2><p>'+escape(group.get('error') or job.get('message','未导出'))+'</p></section>')
        for check in job.get('checks',[]):
            path = folder/group['folder']/check['file']
            record = read(path.with_suffix('.workflow.json'))
            sources = read(path.with_suffix('.sources.json'))
            name = quote(path.relative_to(folder).as_posix())
            poster = path.with_suffix('.cover.jpg')
            if not poster.exists():
                poster.write_bytes(stage.cover_image(path,'前段'))
            screen = quote(poster.relative_to(folder).as_posix())
            ok = group.get('eligible') and not check['blockers'] and not job['previewOnly']
            files.append((path,ok))
            url = ''
            if ok and saved.get('file')==path.name and saved.get('fingerprint')==check.get('fingerprint'):
                url = f'<a class="button" href="http://127.0.0.1:18733/guanghe?movie={path.stem.split("-")[-1]}">本机复核草稿</a>'
            status = '通过本机初检 · 尚未送审' if ok else '仅供试剪 · 不计入合格产量'
            text = job.get('suggestions',{}).get(path.name) if ok else None
            if ok and not text and not record['planning'].get('observedBatch'):
                text = copy_for(subject,record['export'])
            hint = escape(text['title'] if text else subject)
            details = ' → '.join(dict.fromkeys(x['description'] for x in record['export']))
            problem = '、'.join(x for x in record['quality']['blockers'] if not x.startswith('本次为试剪'))
            reason = problem or ('请核对商品规格、可关联状态、使用权及声明。' if ok else '待核对同款、规格与使用权。确认后需重新剪辑和质检。')
            candidates = ''.join('<li><b>'+escape(code)+'</b>　'+escape(scan['products'][code]['name'])+'</li>'
                                for code in group['candidates'])
            evidence = '<br>'.join(f"{s['start']:.1f} 秒　{escape(s['name'])}　{escape(x['description'])}　{escape(x['text'])}"
                                    for s,x in zip(sources,record['export'],strict=True))
            blocks.append(f"""<section><div class="row"><video preload="none" controls poster="{screen}" src="{name}"></video>
            <div><small class="{'pass' if ok else 'pending'}">{status}</small>
            <h2>{hint}</h2><p>{record['actualSeconds']} 秒　·　{len(sources)} 镜　·　{len(set(s['assetId'] for s in sources))} 条原片　·　历史重叠 {record['inspection']['overlap']}%</p>
            <p>{escape(details)}</p><p class="note">{escape(reason)}</p>{url}<a href="{name}">单独看视频</a>
            <details><summary>{'本店关联商品' if group['code'] else '待核商品候选'}（{len(group['candidates'])}）</summary><ul>{candidates}</ul></details>
            <details><summary>逐镜出处和文案</summary><p>{evidence}</p></details></div></div></section>""")
    stats = folder/'实物初筛.json'
    tally = read(stats) if stats.exists() else {}
    info = '　'.join(escape(k)+' '+str(v) for k,v in tally.items())
    corrected = escape(report.get('update',''))
    preview = len(files)-sum(bool(ok) for _,ok in files)
    page = f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>剪序 · 实物与动作复核</title><style>
    *{{box-sizing:border-box}}body{{margin:0;background:#f3f5f2;color:#132f26;font:15px/1.65 'Microsoft Yahei',sans-serif}}
    main{{width:min(960px,94%);margin:32px auto}}section,.stats{{background:white;border:1px solid #dce3db;margin:16px 0;padding:22px;border-radius:16px}}
    h1{{letter-spacing:-.04em;margin:10px 0}}h2{{margin:10px 0;font-size:21px}}.stats{{background:#153f36;color:#fff;display:flex;justify-content:space-around;flex-wrap:wrap;gap:18px}}
    strong{{display:block;font-size:30px}}.row{{display:grid;grid-template-columns:minmax(180px,30%) 1fr;align-items:center;gap:26px}}
    video{{aspect-ratio:3/4;background:#182e28;border-radius:8px;width:100%}}small{{font-size:13px;font-weight:bold}}.pass,a{{color:#006a4b}}.pending{{color:#865500}}
    .button{{display:inline-block;text-decoration:none;background:#156048;padding:8px 14px;color:white;border-radius:6px;margin-right:16px}}
    .note{{background:#f4f5ec;padding:10px;border-radius:6px}}details{{margin-top:12px;font-size:14px}}summary{{cursor:pointer;color:#466658}}
    @media(max-width:640px){{.row{{grid-template-columns:1fr}}video{{max-width:330px}}section{{padding:15px}}}}
    </style><main><small>剪序　/　{escape(scan['shop'])}　/　仅本机</small><h1>实物与动作复核</h1>
    <div class="stats"><div><strong>{clips}</strong>候选镜头</div><div><strong>{kept}</strong>有多帧支持</div>
    <div><strong>{len(files)-preview}</strong>本机初检通过</div><div><strong>{preview}</strong>仅供预览</div></div>
    <p>批剪用时 {report['elapsed']} 秒。未上传、未送审，光合通过率未知。{corrected}</p>
    {''.join(blocks)}<section><h2>素材库实物初筛</h2><p>{info}</p>
    <p>初筛使用素材库索引，判断品类。逐镜检查再用原声、原字幕和画面交叉验证。识别出品类不能证明具体商品、品牌或规格。</p>
    <a href="实物初筛.csv">实物初筛明细</a>　<a href="素材筛查.csv">取材清单</a>　<a href="同款选材缺口.txt">同款选材缺口</a></section></main></html>"""
    (folder/'打开批剪复核.html').write_text(page,encoding='utf8')
