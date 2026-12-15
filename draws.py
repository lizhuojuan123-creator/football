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

from itertools import combinations
from statistics import median

SPLIT='2024-01-01'
def profiles(past,k,cap,size):
    seq=[row[k] for row in past]
    freq=Counter(x for nums in seq for x in nums)
    recent=Counter(x for nums in seq[-20:] for x in nums)
    last={v:i for i,nums in enumerate(seq) for v in nums}
    gap={v:99-last.get(v,-1) for v in range(1,cap+1)}
    pairs=Counter(pair for nums in seq for pair in combinations(nums,2))
    features={}
    p=size/cap
    for v in gap:
        co=sum(pairs[min(v,u),max(v,u)] for u in seq[-1] if u!=v)
        features[v]=(1,(freq[v]-100*p)/5,(recent[v]-20*p)/3,
                     min(3,gap[v]*p)-1,int(v in seq[-1]),co/20,
                     int(v%2==seq[-1][0]%2) if k==3 else (v%2-.5)*(sum(x%2 for x in seq[-1])-3),
                     (v-17)*(sum(seq[-1])-102)/500 if k==2 else (v-8.5)/8,
                     (int(v<seq[-1][0] or v>seq[-1][-1])-.5)*(seq[-1][-1]-seq[-1][0]-24)/6 if k==2 else 0)
    return features,gap,pairs

def learn(rows):
    # Each batch is one completed draw. No fitting on or after SPLIT.
    weights=[[math.log(size/(cap-size))]+[0.]*8 for size,cap in [(6,33),(1,16)]]
    results=[]
    for i in range(100,len(rows)+1):
        past=rows[i-100:i]
        future=i==len(rows)
        train=not future and rows[i][0]<SPLIT
        prediction=[];errors=[]
        for k,cap,size in [(2,33,6),(3,16,1)]:
            X,gaps,pairs=profiles(past,k,cap,size)
            if k==2:redgap,assoc=gaps,pairs
            w=weights[k-2]
            scores={v:sum(a*b for a,b in zip(w,x)) for v,x in X.items()}
            # Calibrate marginal probabilities to the fixed count of balls.
            lo,hi=-20.,20.
            for _ in range(19):
                mid=(lo+hi)/2
                if sum(1/(1+math.exp(-z-mid)) for z in scores.values())>size:hi=mid
                else:lo=mid
            prob={v:1/(1+math.exp(-z-mid)) for v,z in scores.items()}
            prediction.append(sorted(sorted(scores,key=lambda v:(-scores[v],v))[:size]))
            if future:continue
            residual={v:int(v in rows[i][k])-prob[v] for v in X}
            errors.append(sum(e*e for e in residual.values())/cap)
            if train:
                for j in range(1,len(w)):
                    w[j]=.999*w[j]+.035*sum(residual[v]*X[v][j] for v in X)/cap
        if future:return prediction,results,redgap,gaps,assoc
        if not train:results.append((rows[i],prediction,pick('ssq',past),errors))

def evaluation(records,balls,live=False):
    if not records:return '<p>等待首期结算</p>'
    n=len(records)
    s=f'<p>{records[0][0][0]} 至 {records[-1][0][0]} · {n} 期</p>'
    s+='<table style="width:100%;font-size:13px;text-align:center"><tr><th>选法</th><th>红球均中</th><th>蓝球命中</th><th>整注全中</th></tr>'
    for j,label in [(1,'逻辑回归'),(2,'100期热号')]:
        hits=[(len(set(r[j][0])&set(r[0][2])),int(r[j][1]==r[0][3])) for r in records]
        s+=f'<tr><td>{label}</td><td>{sum(x for x,y in hits)/n:.3f}</td><td>{sum(y for x,y in hits)/n:.2%}</td><td>{sum(x+y==7 for x,y in hits)}/{n}</td></tr>'
    s+='<tr><td>随机理论值</td><td>1.091</td><td>6.25%</td><td>1/17721088</td></tr></table>'
    if not live:
        for k,p in enumerate([6/33,1/16]):
            error=sum(r[3][k] for r in records)/n
            s+=f'<p>{"红" if not k else "蓝"}球 Brier · 模型 {error:.6f} / 等概率 {p*(1-p):.6f}</p>'
        s+='<small>逐个号码比较出现概率与实际结果，平方误差越低越好。分数差异不能证明未来更准。</small>'
    else:
        for row,ml,hot,stamp in records[::-1][:10]:
            s+=f'<details><summary>{row[0]} · 第 {row[1]} 期</summary><small>记录于 {stamp}</small>'
            for label,(f,b) in [('热号',hot),('逻辑回归',ml)]:
                s+=f'<p>{label} · 红中 {len(set(f)&set(row[2]))} 个 · 蓝球{"命中" if b==row[3] else "未中"}</p>'+balls(f,b)
            s+='实际开奖'+balls(*row[2:])+'</details>'
    return s

def explore(rows,gaps,blue,assoc):
    red=[r[2] for r in rows[-100:]]
    odd=Counter(sum(v%2 for v in x) for x in red)
    sums=list(map(sum,red))
    spans=[x[-1]-x[0] for x in red]
    s='<article><h2>号码观察 · 近 100 期</h2>'
    s+='<details><summary>遗漏周期 · 红球和蓝球</summary><small>数字下方为连续未出现期数，0 表示最近一期出现。</small>'
    for name,d in [('红球',gaps),('蓝球',blue)]:
        s+=f'<p>{name}</p><div style="display:grid;grid-template-columns:repeat(6,1fr)">'+''.join(f'<span><b>{v:02}</b><br><small>{g if g<100 else "≥100"}</small></span>' for v,g in d.items())+'</div>'
    s+='</details><details><summary>红球关联 · 同期开出次数</summary>'
    for (a,b),n in sorted(assoc.items(),key=lambda item:(-item[1],item[0]))[:5]:
        s+=f'<p>{a:02} ＋ {b:02}　同出 {n} 次</p>'
    s+='反映历史共现，不表示下期更容易同时出现。</details>'
    s+='<details><summary>红球奇偶、和值与跨度</summary>'
    s+='<p>奇数 : 偶数</p>'+''.join(f'<p>{i} : {6-i}　{odd[i]} 期</p>' for i in range(7))
    for label,x in [('和值（六球之和）',sums),('跨度（最大减最小）',spans)]:
        s+=f'<p>{label}<br>最新 {x[-1]} · 中位 {median(x):g} · 范围 {min(x)}–{max(x)}</p>'
    return s+'</details></article>'

def tracking(rows,now,target,delayed,record,ml,balls):
    key=target.isoformat()
    if not delayed and key not in record:
        record[key]=dict(at=now.isoformat(),base=rows[-1][0],ml=ml,hot=pick('ssq',rows))
    actual={r[0]:r for r in rows}
    settled=[];waiting=0
    for day,item in sorted(record.items()):
        if not item['base']<day or item['at'][:16]>=day+'T20:00':continue
        if day not in actual:
            waiting+=1
            continue
        settled.append((actual[day],item['ml'],item['hot'],item['at'][:16].replace('T',' ')))
    s=f'<article><h2>上线后实测 · 已结算 {len(settled)} 期</h2><small>待核对 {waiting} 期 · 北京时间 20 点前、上期数据齐备时首次生成即锁定。提前参考不计入，按实际开奖日期匹配。</small>'
    s+=evaluation(settled,balls,True)+'</article>'
    return record.get(key),s

def ssq_analysis(rows,now,balls,record):
    day,issue,*_=rows[-1]
    target=max(now.date(),dt.date.fromisoformat(day)+dt.timedelta(days=1))
    if target==now.date() and now.hour>=20:target+=dt.timedelta(days=1)
    while target.weekday() not in RULES['ssq'][-1]:target+=dt.timedelta(days=1)
    prev=target-dt.timedelta(days=1)
    while prev.weekday() not in RULES['ssq'][-1]:prev-=dt.timedelta(days=1)
    delayed=day<prev.isoformat()
    ml,results,gaps,bluegap,assoc=learn(rows)
    locked,live=tracking(rows,now,target,delayed,record,ml,balls)
    hot=locked['hot'] if locked else pick('ssq',rows)
    ml=locked['ml'] if locked else ml
    print('SSQ validation',len(results),ml,len(record))
    status='提前参考 · 上期开奖待同步，补齐后会重算' if delayed else '下期参考 · 按常规开奖日估算'
    s=f"""<article style="border-top:4px solid #00775d">
    <small id="notice">{status}</small><h2>双色球预测号码 · {target:%m月%d日}</h2>
    <small>100 期热号</small>{balls(*hot)}
    <small>逻辑回归 · 实验组</small>{balls(*ml)}
    <small>红球 6 个 + 蓝球 1 个 · 数据截至 {day} 第 {issue} 期<br>
    两组独立比较，不合并计算命中率。仅作统计参考，非开奖结果。</small>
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
    panel=f'<article><h2>历史模拟 · {n} 期</h2><small>热号取高频、冷号取低频，同频取小号。每期每种方法只选一注，均从第 101 条开始，仅使用此前数据。</small>'
    panel+='<table style="width:100%;text-align:center;font-size:13px;margin:12px 0"><tr><th>选法</th><th>红球均中</th><th>蓝球命中</th><th>红球≥3</th></tr>'
    for label,(r,b,m,full) in zip(['100期热号','30期热号','100期冷号'],stats):
        panel+=f'<tr><td>{label}</td><td>{r/n:.2f}个</td><td>{b/n:.2%}</td><td>{m/n:.2%}</td></tr>'
    chance=sum(math.comb(6,i)*math.comb(27,6-i) for i in range(3,7))/math.comb(33,6)
    panel+=f'<tr><td>随机理论值</td><td>{36/33:.2f}个</td><td>6.25%</td><td>{chance:.2%}</td></tr></table>'
    panel+='<small>热号按频次从高到低，冷号相反。历史差异不代表下期优势。</small><details><summary>近 5 期模拟对照 · 100 期热号</summary>'+review+'</details></article>'
    hold='<article><h2>留出检验 · 2024 年起</h2>'+evaluation(results,balls)
    hold+='<details><summary>训练与验证方法</summary>前 100 期用于积累特征，使用 2024 年以前的数据分区训练逻辑回归，之后固定权重。每次仅从此前 100 期提取近期频次、遗漏和上期特征，红球另计共现、奇偶、和值与跨度。按分数分别取 6 红 1 蓝。此段历史曾用于其他回测，独立验证以上线后记录为准。</details></article>'
    return s,live+hold+explore(rows,gaps,bluegap,assoc)+panel

def page(code,data,now,head):
    name,n,a,b,left,right,days=RULES[code]
    s=head.replace('赛数观察 · 足球','赛数观察 · '+name)+'</style><body class="draw"><header><h1>赛数观察</h1><small>'+name+' · 北京时间</small></header>'+tabs(code)
    if not data:return s+'<article>暂无可核实的开奖数据</article></body></html>'
    rows=data['rows']
    def balls(f,t):
        return '<div class="balls">'+''.join(f'<b class="{cls}">{i:02}</b>' for v,cls in [(f,'red'),(t,'blue')] for i in v)+'</div>'
    day,issue,f,t=rows[-1]
    if code=='ssq':
        prediction,panel=ssq_analysis(rows,now,balls,data.setdefault('forward_v1',{}))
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
