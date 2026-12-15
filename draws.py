"""Independent rolling evaluation; no data from the target draw enters the pick."""
import datetime as dt, json, re, math
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from urllib.request import urlopen
from pathlib import Path

RULES={'ssq':('双色球',6,33,16,'红球','蓝球',[1,3,6]),
       'dlt':('大乐透',5,35,12,'前区','后区',[0,2,5])}
SOURCES=['ahbencat/futurefortune','terry2010/china-lottery-caipiao-data']
def validate(code,rows,today):
    _,n,a,b,*_=RULES[code]
    valid={}
    for x in rows:
        day=dt.date.fromisoformat(x['date'])
        issue=str(x.get('issue_no') or x.get('issue'))
        if not re.fullmatch(r'\d{5}|\d{7}',issue) or day>today:continue
        f,t=[sorted(map(int,x[k])) for k in ('front','back')]
        if not all(len(v)==len(set(v))==size and 1<=min(v)<=max(v)<=cap
                   for v,size,cap in [(f,n,a),(t,7-n,b)]):continue
        key=day.isoformat()
        if key in valid and valid[key][1:]!=[issue,f,t]:raise ValueError('conflicting draw')
        valid[key]=[key,issue,f,t]
    result=sorted(valid.values())
    if len(result)<101 or len({r[1] for r in result})!=len(result):raise ValueError('incomplete archive')
    return result

def download(code,now,old):
    options=[old] if old else []
    for j,path in enumerate([f'master/datas/{code}_all_data.json',f'main/data/{code}.json']):
        try:
            with urlopen('https://raw.githubusercontent.com/'+SOURCES[j]+'/'+path,timeout=9) as f:
                raw=json.loads(f.read(8000000))
            rows=validate(code,raw if j==0 else raw['data'],now.date())
            options.append(dict(rows=rows,source=j,stamp=now.strftime('%Y-%m-%d %H:%M')))
        except Exception as e:print('Draw data',code,j,str(e)[:90])
    if options:
        return max(options,key=lambda d:(d['rows'][-1][0],len(d['rows']),d['stamp']))

def pick(code,rows):
    _,n,a,b,*_=RULES[code]
    out=[]
    for k,size,cap in [(2,n,a),(3,7-n,b)]:
        freq=Counter(v for row in rows[-100:] for v in row[k])
        out.append(sorted(sorted(range(1,cap+1),key=lambda v:(-freq[v],v))[:size]))
    return out

def test(code,rows):
    hits=front=back=0
    for i in range(100,len(rows)):
        f,t=pick(code,rows[i-100:i])
        x,y=len(set(f)&set(rows[i][2])),len(set(t)&set(rows[i][3]))
        hits+=x+y==7
        front+=x;back+=y
    return len(rows)-100,hits,front,back

def tabs(active):
    return '<nav class="tabs">'+''.join('<a '+('aria-current="page" ' if key==active else '')+
        f'href="{key}.html">{title}</a>' for key,title in [('index','足球'),('ssq','双色球'),('dlt','大乐透'),('history','历史预测')])+'</nav>'

CSS="""
.tabs{display:grid;grid-template-columns:repeat(4,1fr);gap:4px;padding:4px;border-radius:14px;background:#e2ece9}
.tabs a{padding:10px 0;text-align:center;text-decoration:none;border-radius:11px;font-weight:600;font-size:14px;color:#345653}
.tabs [aria-current]{background:white;color:#006952;box-shadow:0 2px 5px #133c3912}
.balls{display:grid;grid-template-columns:repeat(7,1fr);max-width:380px;gap:4px}
.balls b{border-radius:50%;aspect-ratio:1;display:grid;place-items:center;color:#aa3430;background:#ffe8e2;font:600 15px system-ui}
.balls .blue{color:#1856a3;background:#e0edff}
.draw{max-width:690px;margin:auto}.draw article{margin-bottom:12px}.draw strong{color:#00775d}
@media(max-width:400px){body{padding:10px}.tabs a{font-size:13px}header{padding:14px}select{min-width:0;max-width:100%}}
"""

def ssq_analysis(rows,now,balls):
    day,issue,*_=rows[-1]
    target=max(now.date(),dt.date.fromisoformat(day)+dt.timedelta(days=1))
    if target==now.date() and now.hour>=20:target+=dt.timedelta(days=1)
    while target.weekday() not in RULES['ssq'][-1]:target+=dt.timedelta(days=1)
    prev=target-dt.timedelta(days=1)
    while prev.weekday() not in RULES['ssq'][-1]:prev-=dt.timedelta(days=1)
    delayed=day<prev.isoformat()
    status='提前参考 · 上期开奖待同步，补齐后会重算' if delayed else '下期参考 · 按常规开奖日估算'
    s=f"""<article style="border-top:4px solid #00775d">
    <small id="notice">{status}</small><h2>双色球预测号码 · {target:%m月%d日}</h2>
    {balls(*pick('ssq',rows))}
    <small>红球 6 个 + 蓝球 1 个 · 数据截至 {day} 第 {issue} 期<br>
    近 100 期各区按出现次数取高频号，同频取小号。仅作统计参考，非开奖结果。</small>
    <script>
    function checkTime() {{
      if(Date.now()>=Date.parse("{target}T20:00:00+08:00"))
        document.getElementById("notice").textContent="往期参考 · 等待网站更新，请核对日期";
    }}
    checkTime(); setInterval(checkTime,60000);
    </script></article>"""
    stats=[[0,0,0,0] for _ in range(3)]
    review=''
    for i in range(100,len(rows)):
        d,num,red,blue=rows[i]
        past=rows[i-100:i]
        def cold(k,cap,n):
            counts=Counter(v for r in past for v in r[k])
            return sorted(sorted(range(1,cap+1),key=lambda x:(counts[x],x))[:n])
        for j,(f,t) in enumerate([pick('ssq',past),pick('ssq',past[-30:]),(cold(2,33,6),cold(3,16,1))]):
            x=len(set(f)&set(red));y=int(t==blue)
            for k,z in enumerate((x,y,x>=3,x+y==7)):stats[j][k]+=z
            if j==0 and i>=len(rows)-5:
                review=f'<p>第 {num} 期 · 红球中 {x} 个 · 蓝球'+('命中' if y else '未中')+'</p><small>历史模拟</small>'+balls(f,t)+'<small>实际开奖</small>'+balls(red,blue)+review
    n=len(rows)-100
    print('SSQ rolling',day,target,delayed,pick('ssq',rows),n,stats)
    panel=f'<article><h2>同场回测 · {n} 期</h2><small>每期每种方法只选一注，均从第 101 条开始，仅使用此前数据。</small>'
    panel+='<table style="width:100%;text-align:center;font-size:13px;margin:12px 0"><tr><th>选法</th><th>红球均中</th><th>蓝球命中</th><th>红球≥3</th></tr>'
    for label,(r,b,m,full) in zip(['100期热号','30期热号','100期冷号'],stats):
        panel+=f'<tr><td>{label}</td><td>{r/n:.2f}个</td><td>{b/n:.2%}</td><td>{m/n:.2%}</td></tr>'
    chance=sum(math.comb(6,i)*math.comb(27,6-i) for i in range(3,7))/math.comb(33,6)
    panel+=f'<tr><td>随机理论值</td><td>{36/33:.2f}个</td><td>6.25%</td><td>{chance:.2%}</td></tr></table>'
    panel+='<small>热号按频次从高到低，冷号相反。历史差异不代表下期优势。</small><details><summary>近 5 期模拟对照 · 100 期热号</summary>'+review+'</details></article>'
    return s,panel

def page(code,data,now,head):
    name,n,a,b,left,right,days=RULES[code]
    s=head.replace('赛数观察 · 足球','赛数观察 · '+name)+'</style><body class="draw"><header><h1>赛数观察</h1><small>'+name+' · 北京时间</small></header>'+tabs(code)
    if not data:return s+'<article>暂无可核实的开奖数据</article></body></html>'
    rows=data['rows']
    def balls(f,t):
        return '<div class="balls">'+''.join(f'<b class="{cls}">{i:02}</b>' for v,cls in [(f,'red'),(t,'blue')] for i in v)+'</div>'
    day,issue,f,t=rows[-1]
    if code=='ssq':
        prediction,panel=ssq_analysis(rows,now,balls)
        s+=prediction
    s+=f'<article><small>最近收录 · 第 {issue} 期　{day}</small>'+balls(f,t)+f'<small>{left} {n} 个 · {right} {7-n} 个</small></article>'
    cutoff=now.date() if now.hour>=20 else now.date()-dt.timedelta(days=1)
    while cutoff.weekday() not in days:cutoff-=dt.timedelta(days=1)
    if code=='ssq':s+=panel
    elif day<cutoff.isoformat():
        s+='<article>等待开奖数据更新，暂不展示新一期参考。</article>'
    else:
        s+='<article><h2>下期统计参考</h2>'+balls(*pick(code,rows))+'近 100 期各区出现次数最多的号码，同频取小号。历史频率不提高随机开奖的命中概率。</article>'
    count,hits,u,v=test(code,rows)
    print('Draw evaluation',code,day,issue,len(rows),count,hits,u,v,flush=True)
    s+=f"""<article><h2>100 期热号 · 逐期回测</h2><strong>整注全中 {hits} / {count} 期 · {hits/count:.3%}</strong>
    <p>平均每期命中：{left} {u/count:.2f} 个 · {right} {v/count:.2f} 个</p>
    <small>从第 101 条记录起，每次只取之前 100 期，按相同规则选一注。两区全部一致才算全中，不是任意奖级中奖率。公平独立开奖下，单注全中概率为 1 / {math.comb(a,n)*math.comb(b,7-n):,}。</small></article>"""
    s+='<article><details><summary>近 30 期开奖</summary>'+''.join(f'<small>{d} · {i} 期</small>'+balls(x,y) for d,i,x,y in reversed(rows[-30:]))+'</details>'
    source=SOURCES[data['source']]
    return s+f'<small>收录 {len(rows)} 期 · {data["stamp"]} 读取<br><a href="https://github.com/{source}">公开数据集 · {source}</a>，以官方开奖为准。</small></article></body></html>'

def render(now,head,saved):
    archive=saved.get('draws',{})
    with ThreadPoolExecutor(2) as pool:
        tasks={c:pool.submit(download,c,now,archive.get(c)) for c in RULES}
        for c,job in tasks.items():
            try:
                data=job.result()
                output=page(c,data,now,head)
                if data:archive[c]=data
            except Exception as e:
                print('Draw unavailable',c,str(e)[:120])
                output=page(c,None,now,head)
            Path('public',c+'.html').write_text(output,encoding='utf8')
    return archive
