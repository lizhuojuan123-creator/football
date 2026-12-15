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

def page(code,data,now,head):
    name,n,a,b,left,right,days=RULES[code]
    s=head.replace('赛数观察 · 足球','赛数观察 · '+name)+'</style><body class="draw"><header><h1>赛数观察</h1><small>'+name+' · 北京时间</small></header>'+tabs(code)
    if not data:return s+'<article>暂无可核实的开奖数据</article></body></html>'
    rows=data['rows']
    def balls(f,t):
        return '<div class="balls">'+''.join(f'<b class="{cls}">{i:02}</b>' for v,cls in [(f,'red'),(t,'blue')] for i in v)+'</div>'
    day,issue,f,t=rows[-1]
    s+=f'<article><small>最近收录 · 第 {issue} 期　{day}</small>'+balls(f,t)+f'<small>{left} {n} 个 · {right} {7-n} 个</small></article>'
    cutoff=now.date() if now.hour>=20 else now.date()-dt.timedelta(days=1)
    while cutoff.weekday() not in days:cutoff-=dt.timedelta(days=1)
    if day<cutoff.isoformat():
        s+='<article>等待开奖数据更新，暂不展示新一期参考。</article>'
    else:
        s+='<article><h2>下期统计参考</h2>'+balls(*pick(code,rows))+'近 100 期各区出现次数最多的号码，同频取小号。历史频率不提高随机开奖的命中概率。</article>'
    count,hits,u,v=test(code,rows)
    print('Draw evaluation',code,day,issue,len(rows),count,hits,u,v,flush=True)
    s+=f"""<article><h2>逐期回测</h2><strong>整注全中 {hits} / {count} 期 · {hits/count:.3%}</strong>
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
