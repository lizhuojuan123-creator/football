import json,math,datetime as dt,urllib.request as net,concurrent.futures as cf,pathlib,html,time
P=pathlib.Path
BJ=dt.timezone(dt.timedelta(hours=8))
now=dt.datetime.now(BJ)
fmt=lambda t:t.strftime('%Y-%m-%d %H:%M')
parse=lambda t:dt.datetime.fromisoformat(t.replace('Z','+00:00')).astimezone(BJ)
leagues=dict(zip('eng.1 esp.1 ger.1 ita.1 fra.1 eng.2 uefa.champions uefa.europa'.split(),'英超 西甲 德甲 意甲 法甲 英冠 欧冠 欧联'.split()))
base='https://site.api.espn.com/apis/site/v2/sports/soccer/'
def get(url):
    import gzip
    with net.urlopen(base+url,timeout=10) as f:raw=f.read()
    return json.loads(gzip.decompress(raw) if raw[:2]==b'\x1f\x8b' else raw)
ledger=P('ledger.json')
saved=json.loads(ledger.read_text()) if ledger.exists() else {}
cache=saved.get('history',{})
missing=[ ]
def schedule(code):
    try:
        days=lambda n:(now+dt.timedelta(days=n)).strftime('%Y%m%d')
        rows=[]
        events={}
        today=get(code+'/scoreboard?dates='+days(0))
        calendar=today['leagues'][0].get('calendar',[])
        dates={v[:10].replace('-','') for v in calendar if isinstance(v,str)}
        if code.startswith('uefa.'):
            dates.update(days(i) for i in range(-125,0) if (now+dt.timedelta(days=i)).weekday() in [1,2,3])
        elif not dates:dates={days(i) for i in range(-125,9)}
        dates.update(days(i) for i in range(-2,9))
        for day in sorted(dates,reverse=True):
            if not days(-125)<=day<=days(8):continue
            key=code+day
            if key in cache:
                rows.extend(cache[key]);continue
            try:
                
                feed=today if day==days(0) else get(code+'/scoreboard?dates='+day)
                if not feed['events'] and day<days(-2):cache[key]=[]
                for e in feed['events']:events[e['id']]=e
            except Exception as ex:missing.append(code);print(code,day,str(ex))
        for e in events.values():
            c=e['competitions'][0]
            h,a=sorted(c['competitors'],key=lambda r:r['homeAway']!='home')
            st=e['status']['type']
            if st['name'] not in ('STATUS_FULL_TIME','STATUS_SCHEDULED','STATUS_FINAL','STATUS_IN_PROGRESS'):continue
            rows.append(dict(id=e['id'],date=e['date'],code=code,home=h['team']['displayName'],away=a['team']['displayName'],teams=[h['id'],a['id']],goals=[int(h['score']),int(a['score'])] if st['completed'] else None,pre=st['state']=='pre'))
        for r in rows:
            day=r['date'][:10].replace('-','')
            key=code+day
            if day<days(-2) and r['goals']:
                if r not in cache.setdefault(key,[]):cache[key].append(r)
        rows=list({r['id']:r for r in rows}.values())
        print(code,len(rows),sum(x['pre'] for x in rows))
        return rows
    except Exception as ex:print(code,str(ex),ex.read(250) if hasattr(ex,'read') else '');return None
def model(history,game):
    pool=[r for r in history if r['code']==game['code']]
    if len(pool)<15:return {}
    means=[(sum(r['goals'][i] for r in pool)+10*v)/(len(pool)+10) for i,v in enumerate([1.5,1.2])]
    factors=[];form=[]
    for team in game['teams']:
        sample=[r for r in history if team in r['teams']][-12:]
        if len(sample)<4:return {}
        stats=[4.,4.];total=4.
        recent=''
        for j,r in enumerate(reversed(sample)):
            i=r['teams'].index(team)
            a,b=r['goals'][i],r['goals'][1-i]
            if j<5:recent+='胜' if a>b else '平' if a==b else '负'
            w=.90**j*(1 if r['code']==game['code'] else .55)
            total+=w
            for k in [0,1]:stats[k]+=w*r['goals'][i^k]/means[i^k]
        factors.append([s/total for s in stats]);form.append(recent)
    mu=[max(.25,min(4,means[i]*factors[i][0]*factors[1-i][1])) for i in (0,1)]
    q=[[math.exp(-m)*m**j/math.factorial(j) for j in range(19)] for m in mu]
    grid=sorted([(x*y,a,b) for a,x in enumerate(q[0]) for b,y in enumerate(q[1])],reverse=True)
    probs=[sum(p for p,a,b in grid if (0 if a>b else 1 if a==b else 2)==k) for k in range(3)]
    assert abs(sum(probs)-1)<1e-6
    h2h=[fmt(parse(r['date']))[:10]+' '+r['home']+' %d:%d '%tuple(r['goals'])+r['away'] for r in history if set(r['teams'])==set(game['teams'])][-4:]
    return dict(p=probs,mu=mu,form=form,h2h=h2h,top=grid[:3],pick=probs.index(max(probs)),chosen=max(probs)>=.65)
def info(g):
    try:
        o=get(g['code']+'/summary?event='+g['id'])
        def name(r):return (r.get('athlete') or r).get('displayName','')
        news=[]
        for n in [o.get('article') or {}]+(o.get('news') or {}).get('articles',[]):
            title=n.get('headline','')
            if any(t.lower() in title.lower() for t in [g['home'],g['away']]):news.append(title)
        inj=[x.get('team',{}).get('displayName','')+' '+name(r)+' '+str(r.get('status','')) for x in o.get('injuries',[]) for r in x.get('injuries',[]) if name(r)]
        xi=[]
        for x in o.get('rosters',[]):
            names=[name(r) for r in x.get('roster',[]) if r.get('starter') and name(r)]
            if len(names)==11:xi.append(x['team']['displayName']+'：'+', '.join(names))
        g.update(infoChecked=True,news=news[:3],inj=inj,xi=xi)
    except Exception as e:print('summary',g['id'],str(e))
with cf.ThreadPoolExecutor(4) as pool:
    data=dict(zip(leagues,pool.map(schedule,leagues)))
if not any(data.values()):raise RuntimeError('No fixtures returned')
rows=sorted([r for group in data.values() for r in group or []],key=lambda r:r['date'])
history=[r for r in rows if r['goals'] and parse(r['date'])<now]
book=saved.get('games',{})
for r in history:
    old=book.get(r['id'])
    if old and old['date']==r['date'] and old['teams']==r['teams'] and parse(old['at'])<parse(r['date']):old['goals']=r['goals']
games=[];refresh=[]
for r in rows:
    delta=(parse(r['date'])-now).total_seconds()/60
    if not r['pre'] or not 0<delta<=10080:continue
    old=book.get(r['id'])
    phase=next((str(m) for m in [15,60,180] if delta<=m),now.strftime('%Y%m%d')+('pm' if now.hour>=15 else 'am' if now.hour>=9 else 'early'))
    if old and old['date']==r['date'] and old['phase']==phase and (delta>2160 or old.get('infoChecked')) and old['teams']==r['teams']:
        games.append(old);continue
    r.update(model(history,r),phase=phase,at=dt.datetime.now(BJ).isoformat())
    if 'p' in r and parse(r['at'])<parse(r['date']):book[r['id']]=r
    elif parse(r['at'])>=parse(r['date']):continue
    elif old and old['date']==r['date'] and old['teams']==r['teams']:r=old
    games.append(r)
    if delta<=2160:refresh.append(r)
with cf.ThreadPoolExecutor(4) as pool:list(pool.map(info,refresh))
done=sorted([r for r in book.values() if r['goals']],key=lambda r:r['date'],reverse=True)
print('Matches',len(games),'predictions',sum('p' in r for r in games),'settled',len(done))
ledger.write_text(json.dumps(dict(games=book,history={k:v for k,v in cache.items() if k[-8:]>= (now-dt.timedelta(days=126)).strftime('%Y%m%d')}),ensure_ascii=False))
names=dict(item.split('=') for item in 'Atalanta=亚特兰大;Genoa=热那亚;Juventus=尤文图斯;Monza=蒙扎;Hull City=赫尔城;Tottenham Hotspur=热刺;Espanyol=西班牙人;Celta Vigo=塞尔塔;Frosinone=弗罗西诺内;Lazio=拉齐奥;Bayern Munich=拜仁慕尼黑;Werder Bremen=云达不来梅;Lecce=莱切;Internazionale=国际米兰;West Bromwich Albion=西布朗;Sheffield United=谢菲尔德联;Brentford=布伦特福德;Newcastle United=纽卡斯尔联;Birmingham City=伯明翰;West Ham United=西汉姆联;Bristol City=布里斯托尔城;Cardiff City=卡迪夫城;Millwall=米尔沃尔;Charlton Athletic=查尔顿;Swansea City=斯旺西;Preston North End=普雷斯顿;Watford=沃特福德;Bolton Wanderers=博尔顿;Sevilla=塞维利亚;Racing Santander=桑坦德竞技;Sassuolo=萨索洛;Parma=帕尔马;Bayer Leverkusen=勒沃库森;Eintracht Frankfurt=法兰克福;FC Augsburg=奥格斯堡;SC Paderborn 07=帕德博恩;Mainz=美因茨;FC Cologne=科隆;SV Elversberg=埃尔弗斯贝格;Hamburg SV=汉堡;AFC Bournemouth=伯恩茅斯;Coventry City=考文垂;Leeds United=利兹联;Fulham=富勒姆;Manchester City=曼城;Burnley=伯恩利;Stoke City=斯托克城;Derby County=德比郡;Lincoln City=林肯城;Middlesbrough=米德尔斯堡;Portsmouth=朴茨茅斯;Norwich City=诺维奇;Wolverhampton Wanderers=狼队;Southampton=南安普顿;Blackburn Rovers=布莱克本;Wrexham=雷克瑟姆;Queens Park Rangers=女王公园巡游者;Valencia=瓦伦西亚;AC Milan=AC米兰;Como=科莫;Liverpool=利物浦;Osasuna=奥萨苏纳;Villarreal=比利亚雷亚尔;RB Leipzig=莱比锡;Borussia Dortmund=多特蒙德;AS Roma=罗马;Barcelona=巴塞罗那;Real Sociedad=皇家社会;Fiorentina=佛罗伦萨;Bologna=博洛尼亚;Rayo Vallecano=巴列卡诺;Málaga=马拉加;Brighton & Hove Albion=布莱顿;Ipswich Town=伊普斯维奇;Nottingham Forest=诺丁汉森林;Everton=埃弗顿;Sunderland=桑德兰;Crystal Palace=水晶宫;Torino=都灵;Cagliari=卡利亚里;Venezia=威尼斯;SC Freiburg=弗赖堡;VfB Stuttgart=斯图加特;Atlético Madrid=马德里竞技;Arsenal=阿森纳;Manchester United=曼联;1. FC Union Berlin=柏林联合;TSG Hoffenheim=霍芬海姆;Udinese=乌迪内斯;Alavés=阿拉维斯;Elche=埃尔切;Getafe=赫塔费;Levante=莱万特;Schalke 04=沙尔克04;Borussia Mönchengladbach=门兴;Napoli=那不勒斯;Deportivo=拉科鲁尼亚;Real Madrid=皇家马德里;Chelsea=切尔西;Paris Saint-Germain=巴黎圣日耳曼;Marseille=马赛;Lyon=里昂;AS Monaco=摩纳哥;Lille=里尔;Nice=尼斯;Rennes=雷恩;Lens=朗斯;Strasbourg=斯特拉斯堡'.split(';'))
esc=lambda s:html.escape(names.get(str(s),str(s)))
def verdict(g):
    a,b=g['goals']
    return 0 if a>b else 1 if a==b else 2
def stats(group):
    if not group:return '暂无样本'
    hits=sum(g['pick']==verdict(g) for g in group)
    return f'{hits}/{len(group)} · {hits/len(group):.1%}'
def card(g):
    t=fmt(parse(g['date']))
    league=leagues[g['code']]
    chosen='精选' if g.get('chosen') else ''
    title=esc(g['home'])+' <i>vs</i> '+esc(g['away'])
    s=f'<article data-l="{league}" data-day="{t[:10]}" data-pick="{chosen}"><small>{league}　{t}</small> <em>{chosen}</em><h2>{title}</h2>'
    if 'p' not in g:return s+'近期样本不足，暂不预测</article>'
    if g['goals']:
        a,b=g['goals']
        s+=f'<p>完场 {a}:{b} · '+('胜平负命中' if verdict(g)==g['pick'] else '胜平负未中')+' · '+('比分前三命中' if [a,b] in [list(x[1:]) for x in g['top']] else '比分前三未中')+'</p>'
    s+='<div>'+''.join(f'<span class="c{int(i==g["pick"])}">{label} {p:.1%}</span>' for i,(label,p) in enumerate(zip(['主胜','平局','客胜'],g['p'])))+'</div>'
    s+='<small>比分预测 · 主队在前</small><div>'+''.join(f'<b>{a}:{b} <small>{p:.1%}</small></b>' for p,a,b in g['top'])+'</div>'
    s+='<details><summary>近况、交锋与赛前消息</summary>'
    for team,f,m in zip([g['home'],g['away']],g['form'],g['mu']):s+=f'<p>{esc(team)} · {f} · 预计进球 {m:.2f}</p>'
    s+='<small>近况从左到右由近到远</small>'
    for k,label in [('h2h','近期交锋'),('news','相关新闻'),('inj','伤停'),('xi','首发')]:
        s+='<p>'+label+'：'+('<br>'.join(map(esc,g.get(k,[]))) or '暂无可核实记录')+'</p>'
    import urllib.parse as u
    for team in (g['home'],g['away']):
        s+=f'<a href="https://www.baidu.com/s?wd={u.quote(names.get(team,team)+" 足球 伤停 最新消息")}">{esc(team)} 新闻搜索 ↗</a> '
    return s+'</details><small>赛前计算 '+fmt(parse(g['at']))+'</small></article>'
out="""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>赛前 · 七日足球预测</title>
<style>
*{box-sizing:border-box}body{margin:auto;max-width:990px;background:#f2f5f4;color:#112d30;font:15px/1.6 system-ui;padding:18px}header{background:#103539;color:#fff;padding:22px;border-radius:18px}h1,h2{margin:6px 0}h2{font-size:18px}i,small{opacity:.75}header small{color:#a9ffe1}button,select{border:1px solid #d4dede;border-radius:10px;background:white;color:#174743;padding:10px;font:inherit;cursor:pointer}button{float:right}nav{display:flex;gap:6px;flex-wrap:wrap;margin:15px 0}main{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,355px),1fr));gap:13px;align-items:start}article{background:white;padding:17px;border-radius:16px;overflow-wrap:anywhere;border:1px solid #dce5e3}div{display:flex;justify-content:space-between;gap:4px;margin:9px 0}span{background:#f2f5f4;padding:8px 1px;text-align:center;flex:1;border-radius:8px;font-size:clamp(12px,3.6vw,15px)}.c1{color:white;background:#00775d}summary,a,em{color:#00775d;cursor:pointer}details{border-top:1px solid #eee;margin:12px 0;padding-top:9px}em{float:right}footer{margin:22px 0}
</style><header><button onclick="location.reload()">刷新</button><small>MATCHDAY　 /　北京时间</small><h1>七日足球预测</h1>"""
out+=fmt(now)+f' 同步 · {len(games)} 场赛程 · {len(done)} 场已结算</header>'
bad=[leagues[c] for c,v in data.items() if v is None or c in missing]
if bad:out+='<p>部分赛程读取失败：'+'、'.join(bad)+'</p>'
out+='<p>胜平负命中 '+stats(done)+'　近七日精选 '+stats([g for g in done if g['chosen'] and now-parse(g['date'])<=dt.timedelta(days=7)])+'</p>'
if done:
    exact=[next((i for i,x in enumerate(g['top']) if list(x[1:])==g['goals']),3) for g in done]
    out+=f'<p>首选比分命中 {exact.count(0)}/{len(done)}　前三比分命中 {sum(v<3 for v in exact)}/{len(done)}</p>'
out+='<nav><select id="mode" aria-label="视图"><option>全部赛程</option><option>赛前精选</option><option>赛后复盘</option></select>'
for k,options in [('league',['全部联赛',*leagues.values()]),('day',['全部日期',*sorted(set(fmt(parse(g['date']))[:10] for g in games))])]:
    out+=f'<select id="{k}" aria-label="{options[0]}">'+''.join('<option>'+v+'</option>' for v in options)+'</select>'
out+='</nav><p id="count"></p><main>'+''.join(map(card,games))+'</main><main hidden style="display:none">'+''.join(map(card,done))+'</main>'
out+="""<footer>数据来自 ESPN 公开赛程，常规时间胜平负。根据近125天内最近12场可用比赛加权估算攻防，泊松模型计算比分；不同赛事权重下调。精选为最高概率至少65%，并非实测命中率。赛前36小时内尝试读取消息，新闻及阵容仅供核对，未修正概率。独立版从上线起单独统计。刷新仅加载最新发布版本。</footer>
<script>
const [mode,league,day]=document.querySelectorAll('select');
function filter(){
 let n=0;day.hidden=mode.selectedIndex===2;
 document.querySelectorAll('main').forEach((m,i)=>{
 const active=i===Number(day.hidden);m.hidden=!active;m.style.display=active?'grid':'none';
 if(active)for(const a of m.children){
 a.hidden=!!((league.selectedIndex&&league.value!==a.dataset.l)||(!day.hidden&&day.selectedIndex&&day.value!==a.dataset.day)||(mode.selectedIndex===1&&!a.dataset.pick));if(!a.hidden)n++;
 }});
 document.querySelector('#count').textContent=n?'共 '+n+' 场':'当前条件下暂无记录';
}
document.onchange=filter;filter()
</script></html>"""
P('public').mkdir(exist_ok=True)
P('public/index.html').write_text(out)
