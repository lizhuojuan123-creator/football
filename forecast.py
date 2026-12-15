import json,math,datetime as dt,urllib.request as net,concurrent.futures as cf,pathlib,html,time
P=pathlib.Path
BJ=dt.timezone(dt.timedelta(hours=8))
now=dt.datetime.now(BJ)
fmt=lambda t:t.strftime('%Y-%m-%d %H:%M')
parse=lambda t:dt.datetime.fromisoformat(t.replace('Z','+00:00')).astimezone(BJ)
leagues=dict(zip('eng.1 esp.1 ger.1 ita.1 fra.1 eng.2 ger.2 uefa.champions uefa.europa'.split(),'英超 西甲 德甲 意甲 法甲 英冠 德乙 欧冠 欧联'.split()))
base='https://site.api.espn.com/apis/site/v2/sports/soccer/'
def get(url):
    import gzip
    with net.urlopen(base+url,timeout=10) as f:raw=f.read()
    return json.loads(gzip.decompress(raw) if raw[:2]==b'\x1f\x8b' else raw)
ledger=P('ledger.json')
def restore():
    if ledger.exists():return json.loads(ledger.read_text())
    # Public backup from this exact Pages origin. Do not replace an unavailable archive with empty results.
    import gzip
    with net.urlopen('https://lizhuojuan123-creator.github.io/football/ledger.json',timeout=25) as f:
        raw=f.read()
    backup=json.loads(gzip.decompress(raw) if raw[:2]==b'\x1f\x8b' else raw)
    if not isinstance(backup.get('games'),dict) or not isinstance(backup.get('history'),dict):raise ValueError('Invalid archive')
    print('Recovered public archive',len(backup['games']))
    return backup
saved=restore()
cache=saved.get('history',{})
missing=[ ]
def verified_ht(c,g):
    try:
        sides=sorted(c['competitors'],key=lambda x:x['homeAway']!='home')
        if [str(x['id']) for x in sides]!=list(map(str,g['teams'])):return
        ht=[]
        for side,total in zip(sides,g['goals']):
            lines=side['linescores']
            if len(lines)!=2:return
            values=[float(x['value'] if x.get('value') is not None else x['displayValue']) for x in lines]
            if any(not x.is_integer() or x<0 for x in values) or sum(values)!=total:return
            ht.append(int(values[0]))
        return ht
    except (KeyError,TypeError,ValueError,AttributeError):return

def settle_half(g):
    if g['goals']==[0,0]:
        g['ht']=[0,0]
        return
    try:
        data=get(g['code']+'/summary?event='+g['id'])
        c=data['header']['competitions'][0]
        if str(c['id'])!=str(g['id']) or not c['status']['type']['completed']:return
        ht=verified_ht(c,g)
        if ht is None:
            # Accept a complete goal log only when team totals match the final.
            ht=[0,0];ft=[0,0]
            for event in data.get('keyEvents') or []:
                if not event.get('scoringPlay'):continue
                half=int(event['period']['number'])
                if half not in (1,2) or event.get('ownGoal'):return
                team=list(map(str,g['teams'])).index(str(event['team']['id']))
                ft[team]+=1
                if half==1:ht[team]+=1
            if ft!=g['goals']:return
        g['ht']=ht
    except Exception as e:print('HT pending',g['id'],str(e)[:70])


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
            if st['completed'] and st['name'] not in ('STATUS_FULL_TIME','STATUS_FINAL'):continue
            if st['name'] not in ('STATUS_FULL_TIME','STATUS_SCHEDULED','STATUS_FINAL','STATUS_IN_PROGRESS'):continue
            rows.append(dict(city=(((c.get('venue') or {}).get('address') or {}).get('city')),odds=prices(c.get('odds')),id=e['id'],date=e['date'],code=code,home=h['team']['displayName'],away=a['team']['displayName'],teams=[h['id'],a['id']],goals=[int(h['score']),int(a['score'])] if st['completed'] else None,pre=st['state']=='pre'))
            if st['completed']:rows[-1]['ht']=verified_ht(c,rows[-1])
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
    return dict(p=probs,mu=mu,league_avg=means,form=form,h2h=h2h,top=grid[:3],pick=probs.index(max(probs)),chosen=max(probs)>=.65)

import re,unicodedata
from urllib.parse import urlencode
# Poisson regression fitted on 7,993 five-league matches, 2020/21–2024/25.
def score_mu(mu,avg,market):
    coefs=((-0.02924,0.11436,0.18172,0.2405,-0.03978,0.29045,-0.09249),
           (-0.13575,0.09789,0.08189,0.20393,0.08919,-0.28975,-0.19977))
    features=[1,*map(math.log,mu),*map(math.log,avg),math.log(market[0]/market[2]),math.log(market[1])]
    return [max(.25,min(4,math.exp(sum(x*y for x,y in zip(row,features))))) for row in coefs]

HALF_COUNTS={(8, 0): [2, 1, 0, 3, 0, 0], (1, 1): [355, 675, 351, 351, 675, 355], (2, 3): [65, 64, 130, 47, 83, 129], (1, 3): [38, 88, 205, 20, 75, 236], (1, 4): [2, 23, 105, 3, 20, 107], (3, 0): [370, 69, 0, 404, 35, 0], (3, 1): [310, 134, 51, 364, 106, 25], (0, 0): [0, 729, 0, 0, 729, 0], (2, 0): [534, 233, 0, 630, 137, 0], (1, 0): [446, 578, 0, 578, 446, 0], (4, 1): [156, 32, 10, 174, 18, 6], (4, 0): [212, 11, 0, 213, 10, 0], (2, 1): [447, 370, 152, 522, 338, 109], (4, 3): [30, 18, 15, 33, 15, 15], (0, 2): [0, 200, 400, 0, 102, 498], (0, 1): [0, 493, 324, 0, 324, 493], (5, 0): [73, 2, 0, 74, 1, 0], (1, 2): [145, 304, 351, 60, 291, 449], (2, 4): [10, 12, 54, 9, 20, 47], (0, 3): [0, 54, 235, 0, 23, 266], (2, 2): [191, 223, 215, 215, 223, 191], (3, 3): [44, 35, 45, 45, 35, 44], (2, 5): [1, 6, 22, 1, 6, 22], (5, 3): [9, 2, 1, 6, 3, 3], (1, 5): [1, 7, 32, 1, 1, 38], (0, 4): [0, 12, 92, 0, 2, 102], (5, 2): [39, 12, 2, 45, 6, 2], (3, 2): [134, 90, 75, 165, 79, 55], (4, 2): [64, 25, 18, 72, 28, 7], (5, 1): [73, 10, 1, 81, 3, 0], (6, 0): [27, 0, 0, 27, 0, 0], (1, 6): [0, 1, 11, 0, 1, 11], (7, 2): [3, 0, 0, 3, 0, 0], (3, 4): [14, 14, 19, 9, 10, 28], (0, 7): [0, 0, 5, 0, 0, 5], (6, 2): [4, 5, 0, 8, 1, 0], (0, 5): [0, 0, 39, 0, 2, 37], (9, 0): [2, 0, 0, 2, 0, 0], (6, 1): [23, 0, 1, 22, 2, 0], (4, 4): [6, 8, 3, 3, 8, 6], (7, 0): [10, 0, 0, 10, 0, 0], (3, 6): [0, 0, 3, 0, 1, 2], (7, 1): [6, 0, 0, 6, 0, 0], (0, 6): [0, 0, 11, 0, 1, 10], (6, 3): [2, 0, 1, 1, 0, 2], (2, 6): [0, 3, 3, 0, 0, 6], (1, 7): [0, 1, 1, 0, 0, 2], (5, 4): [0, 0, 2, 2, 0, 0], (8, 2): [1, 0, 0, 1, 0, 0], (3, 5): [0, 2, 2, 1, 0, 3], (8, 1): [3, 0, 0, 3, 0, 0], (0, 8): [0, 0, 1, 0, 0, 1], (4, 5): [1, 0, 1, 1, 0, 1], (4, 6): [0, 0, 1, 1, 0, 0], (5, 6): [1, 0, 0, 0, 0, 1]}
from functools import lru_cache

def outcome(h,a):
    return 0 if h>a else 1 if h==a else 2

@lru_cache(None)
def conditional(h,a):
    # Given the final score, distribute goals over the two halves.
    # Shrink rare scores toward a binomial time split.
    c=HALF_COUNTS.get((h,a),[0]*6)
    n=sum(c[:3])
    counts=list(c)
    for u in range(h+1):
        for v in range(a+1):
            w=120*math.comb(h,u)*math.comb(a,v)*.45**(u+v)*.55**(h+a-u-v)
            counts[outcome(u,v)]+=w
            counts[3+outcome(h-u,a-v)]+=w
    return [x/(120+n) for x in counts]

def periods(ranked):
    first,second,joint=[0.]*3,[0.]*3,[0.]*9
    for p,h,a in ranked:
        split=conditional(h,a)
        ft=outcome(h,a)
        for i in range(3):
            first[i]+=p*split[i]
            second[i]+=p*split[i+3]
            joint[3*i+ft]+=p*split[i]
    return [first,second,joint]

def dist(mu,market=None,weight=.10):
    q=[[math.exp(-m)*m**j/math.factorial(j) for j in range(24)] for m in mu]
    grid=[(x*y,a,b,0 if a>b else 1 if a==b else 2) for a,x in enumerate(q[0]) for b,y in enumerate(q[1])]
    mass=[sum(p for p,a,b,k in grid if k==i) for i in range(3)]
    weights=[1-weight+weight*market[i]/v if market else 1 for i,v in enumerate(mass)]
    z=sum(a*b for a,b in zip(mass,weights))
    probs=[a*b/z for a,b in zip(mass,weights)]
    ranked=sorted([(p*weights[k]/z,a,b) for p,a,b,k in grid],reverse=True)
    totals=[0.0]*8
    for prob,a,b in ranked:
        totals[min(a+b,7)]+=prob
    assert abs(sum(totals)-1)<1e-8
    top=ranked[:3]
    bold=next((r for r in ranked[3:] if max(r[1:])>=3 and r[0]>=.02),None)
    assert abs(sum(probs)-1)<1e-8 and min(probs)>0
    return dict(periods=periods(ranked),totals=totals,bold=bold,mu=mu,p=probs,pick=probs.index(max(probs)),top=top,chosen=max(probs)>=.65)
def rest(g,hist,changes,notes):
    prev=[]
    for i,team in enumerate(g['teams']):
        last=next((x for x in reversed(hist) if team in x['teams'] and x['date']<g['date']),None)
        prev.append(last)
        if not last:continue
        hours=(parse(g['date'])-parse(last['date'])).total_seconds()/3600
        side='主队' if i==0 else '客队'
        notes.append(side+'距上场已完赛的'+leagues[last['code']]+f'开球 {hours:.0f} 小时')
        if 0<hours<=84:
            changes.append((i,-.045 if hours<=72 else -.02,side+'赛程密集'))
    return prev
def norm(s):
    return ' '.join(re.sub('[^a-z0-9]+',' ',unicodedata.normalize('NFKD',s.lower()).encode('ascii','ignore').decode()).split())
def starting(o,team):
    for x in o.get('rosters') or []:
        if str(x.get('team',{}).get('id'))!=str(team):continue
        result={}
        for r in x.get('roster') or []:
            if r.get('starter') is not True:continue
            a=r.get('athlete') or r
            if a.get('displayName'):result[a['displayName']]=(r.get('position') or a.get('position') or {}).get('abbreviation','')
        if len(result)==11:return result
    return {}
def prices(odds):
    for item in odds or []:
        try:
            values=[float(item[k]['moneyLine']) for k in ('homeTeamOdds','drawOdds','awayTeamOdds')]
            if not all(100<=abs(v)<=100000 for v in values):continue
            p=[100/(v+100) if v>0 else -v/(100-v) for v in values]
            if .98<=sum(p)<=1.24:return dict(source=str((item.get('provider') or {}).get('name','ESPN')),p=[v/sum(p) for v in p],line=values)
        except (ValueError,KeyError,TypeError):continue
def headline_out(title,player,opponent):
    s=norm(title)
    if '?' in title or re.search(r'\b(may|could|might|not|unlikely|doubt|expected|reportedly|possible|likely|rumour|rumor|returns|back|boost|denies)\b',s):return False
    who,vs=norm(player),norm(opponent)
    if not who or not vs:return False
    if re.search(r'\b(nicht|vielleicht|fraglich|wohl|vermutlich|konnte|doch|angeblich)\b',s):return False
    if re.search(r'\b'+re.escape(who)+r' (?:fehlt|ist gesperrt|fallt aus) gegen (?:den |die |das )?'+re.escape(vs)+r'\b',s):return True
    return bool(re.search(r'\b'+re.escape(who)+r' (?:is |has been )?(?:ruled out (?:of |for |against )?|will miss |to miss |suspended for |out (?:against |for ))(?:the |vs |v |against ){0,3}'+re.escape(vs)+r'\b',s))
def read_extra(url):
    import gzip
    with net.urlopen(url,timeout=6) as f:b=f.read()
    return json.loads(gzip.decompress(b) if b[:2]==b'\x1f\x8b' else b)
def weather(g,city,changes):
    if not city:return
    geo=read_extra('https://geocoding-api.open-meteo.com/v1/search?'+urlencode(dict(name=city,count=10,language='en')))
    country={'eng.1':['GB'],'eng.2':['GB'],'esp.1':['ES'],'fra.1':['FR','MC'],'ger.1':['DE'],'ger.2':['DE'],'ita.1':['IT']}.get(g['code'],[])
    cities=[x for x in geo.get('results',[]) if x['country_code'] in country and norm(x['name'])==norm(city)]
    if len(cities)!=1:return
    x=cities[0]
    hour=(parse(g['date'])+dt.timedelta(minutes=30)).astimezone(dt.timezone.utc).strftime('%Y-%m-%dT%H:00')
    o=read_extra('https://api.open-meteo.com/v1/forecast?'+urlencode(dict(latitude=x['latitude'],longitude=x['longitude'],hourly='temperature_2m,precipitation,wind_speed_10m',forecast_days=3)))['hourly']
    idx=o['time'].index(hour)
    t,r,w=[o[k][idx] for k in ['temperature_2m','precipitation','wind_speed_10m']]
    g['weather']=f'{city} · {t}°C · 降水 {r} mm · 风速 {w} km/h'
    if r>=5 or w>=35 or t>=35 or t<=-8:
        for i in (0,1):changes.append((i,-.03,'极端天气'))

def bulletins(g):
    import xml.etree.ElementTree as ET
    import email.utils,gzip
    query='"'+g['home']+'" "'+g['away']+'" (injury OR lineup OR suspension OR preview OR team news) when:3d'
    if g['code']=='ger.2':
        query='"'+g['home']+'" "'+g['away']+'" (verletzt OR gesperrt OR fehlt OR Aufstellung OR Ausfall) when:3d'
        region=dict(hl='de',gl='DE',ceid='DE:de')
    else:region=dict(hl='en-GB',gl='GB',ceid='GB:en')
    url='https://news.google.com/rss/search?'+urlencode(dict(q=query,**region))
    with net.urlopen(url,timeout=8) as f:raw=f.read(2000000)
    root=ET.fromstring(gzip.decompress(raw) if raw[:2]==b'\x1f\x8b' else raw)
    news=[]
    for item in root.findall('./channel/item')[:20]:
        try:
            published=email.utils.parsedate_to_datetime(item.findtext('pubDate')).isoformat()
            title=item.findtext('title').rsplit(' - ',1)[0]
            source=item.findtext('source') or '聚合报道'
            news.append(dict(headline=title,published=published,source=source,url=item.findtext("link")))
        except (TypeError,ValueError,AttributeError):continue
    return news

def intel(g,prev,changes):
    def request(label,fn,default):
        try:return fn()
        except Exception as e:
            print(g['id'],label,str(e)[:80])
            g['issues'].append(label);return default
    def summary(x):return get(x['code']+'/summary?event='+x['id'])
    o=request('比赛详情',lambda:summary(g),{})
    odds=prices(o.get('pickcenter')) or g.get('odds')
    if odds:g['odds']=odds
    city=g.get('city') or (((o.get('gameInfo') or {}).get('venue') or {}).get('address') or {}).get('city')
    if city:request('天气',lambda:weather(g,city,changes),None)
    articles=[o.get('article') or {}]+((o.get('news') or {}).get('articles') or [])
    articles+=reports.get(g['code'],[])
    if g['code'] in news_errors:g['issues'].append('联赛新闻')
    articles+=request('聚合新闻',lambda:bulletins(g),[])
    headlines={};g['links']=[];g['trusted']=[]
    for n in articles:
        title=n.get('headline') or ''
        try:published=parse(n.get('published') or n.get('lastModified'))
        except Exception:continue
        if not 0<=(now-published).total_seconds()<=72*3600:continue
        if not any(' '+norm(t)+' ' in ' '+norm(title)+' ' for t in (g['home'],g['away'])):continue
        source=n.get('source') or 'ESPN'
        if not isinstance(source,str):source='ESPN'
        if norm(source) in ('espn','bbc','bbc sport','sky sports','reuters','the guardian','ap news','associated press','the athletic','kicker','sportschau','sky sport deutschland','bundesliga'):
            g['trusted'].append(norm(title))
        link=n.get('url') or (((n.get('links') or {}).get('web') or {}).get('href'))
        if safe_article(link) and norm(title) not in headlines:g['links'].append((title,link,source+' · '+fmt(published)))
        headlines.setdefault(norm(title),(title,fmt(published)+' · '+source))
    g['news']=[stamp+' '+t for t,stamp in headlines.values()][:6]
    for i,team in enumerate(g['teams']):
        side=['主队','客队'][i]
        current=starting(o,team)
        if current:g['xi'].append(side+'：'+', '.join(current))
        last=prev[i]
        if not last:continue
        baseline=starting(request(side+'上场阵容',lambda:summary(last),{}),team)
        if not baseline:g['notes'].append(side+'上场完整首发未取得，不使用缺阵与轮换系数')
        absent={}
        for x in o.get('injuries') or []:
            if str((x.get('team') or {}).get('id'))!=str(team):continue
            for r in x.get('injuries') or []:
                player=(r.get('athlete') or r).get('displayName')
                status=str(r.get('status',''))
                if not player:continue
                g['inj'].append(side+' '+player+' '+status)
                if norm(status) in ('out','suspended','ruled out'):absent[norm(player)]='伤停名单'
        if current and baseline:
            swaps=len(set(map(norm,baseline))-set(map(norm,current)))
            g['notes'].append(side+f'首发变动 {swaps} 人')
            if swaps>=5:changes.append((i,-.025,side+'大幅轮换'))
        for player,pos in baseline.items():
            if norm(player) in map(norm,current):continue
            source=absent.get(norm(player))
            opponent=[g['away'],g['home']][i]
            for title,stamp in headlines.values():
                if norm(title) in g['trusted'] and headline_out(title,player,opponent):
                    source='明确报道'
                    evidence=stamp+' '+title
                    if evidence not in g['news']:g['news'].append(evidence)
                    g['press']=True;break
            if not source:continue
            g['injury']=True
            defense=pos.upper().startswith(('G','D','CB','LB','RB'))
            changes.append((1-i if defense else i,.04 if defense else -.04,side+' '+player+' 缺阵 · '+source))
def verdict(g):
    a,b=g['goals']
    return 0 if a>b else 1 if a==b else 2
def eligible(g):
    score=g.get('goals')
    return (bool(g.get('p')) and g.get('at') and parse(g['at'])<parse(g['date'])<now
            and isinstance(score,list) and len(score)==2 and all(type(x)==int and x>=0 for x in score))

def calibrate(g,samples):
    # Only outcomes already known at forecast time; shrink league residuals toward zero.
    group=[x for x in samples if x['code']==g['code'] and x.get('a')][:100]
    n=len(group)
    if n<30:return
    shift=[sum(int(verdict(x)==i)-x.get('raw_p',x['p'])[i] for x in group)/(n+120) for i in range(3)]
    scale=min([1]+[.02/abs(x) for x in shift if x]+[.2*p/-x for p,x in zip(g['p'],shift) if x<0])
    target=[p+x*scale for p,x in zip(g['p'],shift)]
    g['raw_p']=g['p'][:]
    g.update(dist(g['mu'],target,1.0))
    g['notes'].append(f'同赛事已结算预测 {n} 场 · 历史偏差校准最多 2 个百分点')


# Test a small home/away split on earlier results of each second division.
def venue(mu,g,hist):
    result=list(mu)
    for i,team in enumerate(g['teams']):
        matches=[r for r in hist if r['code']==g['code'] and team in r['teams']][-20:]
        local=[r for r in matches if r['teams'][i]==team]
        if len(local)<4:continue
        for j in (0,1):
            avg=(sum(r['goals'][r['teams'].index(team)^j] for r in matches)+6)/(len(matches)+5)
            specific=(sum(r['goals'][i^j] for r in local)+10*avg)/(len(local)+10)
            result[i^j]*=min(1.07,max(.93,(specific/avg)**.35))
    return [min(4,max(.25,v)) for v in result]

def test_split(code):
    rows=[r for r in history if r['code']==code]
    loss=[0.,0.];hits=[0,0];n=0
    for g in rows[-120:]:
        cutoff=parse(g['date'])-dt.timedelta(hours=3)
        hist=[r for r in rows if parse(r['date'])<cutoff]
        m=model(hist,g)
        if not m:continue
        for i,mu in enumerate([m['mu'],venue(m['mu'],g,hist)]):
            pred=dist(mu)
            hits[i]+=pred['pick']==verdict(g)
            loss[i]+=sum((p-int(k==verdict(g)))**2 for k,p in enumerate(pred['p']))
        n+=1
    use=n>=80 and loss[1]+.002*n<loss[0] and hits[1]>=hits[0]
    print('Venue check',code,n,hits,loss,use)
    return use,n,loss

def compute(g):
    changes=[]
    g.update(notes=[],issues=[],news=[],inj=[],xi=[],injury=False,press=False)
    prev=rest(g,history,changes,g['notes'])
    if g['near']:
        try:intel(g,prev,changes)
        except Exception as e:g['issues'].append('部分情报解析');print(g['id'],str(e)[:100])
    if 'p' not in g:return
    weight=.50 if g['code'] in ('eng.1','esp.1','ita.1','fra.1','ger.1') else .10
    market=g.get('odds')
    if market:
        market['time']=fmt(now)
        if g.get('first',{}).get('source')!=market['source']:g['first']=market
        g['notes'].append(f'市场去水概率权重 {weight:.0%}')
    delta=[max(-.12,min(.12,sum(v for team,v,label in changes if team==i))) for i in (0,1)]
    g['reasons']=[label+' · '+['主','客'][team]+f'队进球均值 {v:+.1%}' for team,v,label in changes]
    g['a']={k:g[k] for k in ('mu','p','pick','top','chosen')}
    mu=g['mu']
    if g['code'] in checks:
        use,n,loss=checks[g['code']]
        if use:mu=venue(mu,g,history)
        g['notes'].append(('已采用' if use else '未采用')+f'主客场细分 · 历史检验 {n} 场'+(f' · Brier 基础 {loss[0]/n:.4f} / 细分 {loss[1]/n:.4f}' if n else ''))
    if market and weight==.50:
        mu=score_mu(mu,g['league_avg'],market['p'])
        g['notes'].append('比分模型 · 联赛进球水平、近期攻防与市场强弱联合估计')
    g.update(dist([m*(1+d) for m,d in zip(mu,delta)],market and market['p'],weight))
    calibrate(g,done)
    g['changed']=max(abs(a-b) for a,b in zip(g['a']['p'],g['p']))>1e-7
    g['at']=dt.datetime.now(BJ).isoformat()
    g['version']=9
reports={};news_errors=set()
def news_feed(code):
    try:reports[code]=get(code+'/news?limit=60').get('articles') or []
    except Exception:news_errors.add(code)
with cf.ThreadPoolExecutor(4) as pool:
    data=dict(zip(leagues,pool.map(schedule,leagues)))
if not any(data.values()):raise RuntimeError('No fixtures returned')
rows=sorted([r for group in data.values() for r in group or []],key=lambda r:r['date'])
history=[r for r in rows if r['goals'] and parse(r['date'])<now]
book=saved.get('games',{})
for r in history:
    old=book.get(r['id'])
    if (old and old['code']==r['code'] and parse(old['date'])==parse(r['date'])
        and old['teams']==r['teams'] and parse(old['at'])<parse(r['date'])):
        old['goals']=r['goals']
        if r.get('ht') is not None:old['ht']=r['ht']
done=sorted(filter(eligible,book.values()),key=lambda g:parse(g['date']),reverse=True)
pending=[g for g in done if g.get('periods') and g.get('ht') is None and now-parse(g['date'])<dt.timedelta(days=7)]
with cf.ThreadPoolExecutor(4) as pool:
    list(pool.map(settle_half,pending[:16]))

# Keep verified scores in form and head-to-head calculations even during feed gaps.
known={r['id']:r for r in history}
for g in done:
    if parse(g['date'])>=now-dt.timedelta(days=125):known.setdefault(g['id'],g)
history=sorted(known.values(),key=lambda r:parse(r['date']))
def snapshot(g):
    return {k:g.get(k) for k in ('at','p','pick','top','chosen','date','teams','bold','totals','periods')}
def remember(g):
    old=book.get(g['id'])
    if old and old.get('goals') is not None:return
    if old and old['teams']==g['teams'] and parse(old['at'])<parse(old['date']):
        g['versions']=list(old.get('versions',[]))
        if old['at']!=g['at'] and any(old.get(k)!=g.get(k) for k in ('date','pick','p','top','chosen','bold','totals','periods')):
            g['versions'].append(snapshot(old))
    book[g['id']]=g
checks={code:test_split(code) for code in ('eng.2','ger.2')}
games=[];refresh=[]
for r in rows:
    delta=(parse(r['date'])-now).total_seconds()/60
    if not r['pre'] or not 0<delta<=10080:continue
    old=book.get(r['id'])
    if old and (old['date']!=r['date'] or old['teams']!=r['teams'] or old['goals']):old=None
    phase=next((str(m) for m in [15,60,180] if delta<=m),now.strftime('%Y%m%d')+('pm' if now.hour>=15 else 'am' if now.hour>=9 else 'early'))
    if old and old.get('version')==9 and old['phase']==phase and old['near']==(delta<=2160) and (delta>2160 or (now-parse(old['at'])).total_seconds()<(900 if delta<=180 else 3600)):
        games.append(old);continue
    r.update(model(history,r),phase=phase,near=delta<=2160)
    if old and 'first' in old:r['first']=old['first']
    if old and ('p' not in r or r['code'] in missing):
        games.append(old);continue
    refresh.append(r)
with cf.ThreadPoolExecutor(4) as pool:
    list(pool.map(news_feed,{g['code'] for g in refresh if g['near']}))
with cf.ThreadPoolExecutor(8) as pool:
    list(pool.map(compute,refresh))
for g in refresh:
    if parse(g['date'])<=dt.datetime.now(BJ):continue
    if 'p' in g:remember(g)
    games.append(g)
games.sort(key=lambda r:r['date'])
print('B updates',len(refresh),'changed',sum(bool(g.get('changed')) for g in games),'injuries',sum(bool(g.get('injury')) for g in games),'news',sum(bool(g.get('press')) for g in games))

print('Matches',len(games),'predictions',sum('p' in r for r in games),'settled',len(done))
names=dict(item.split('=') for item in 'Atalanta=亚特兰大;Genoa=热那亚;Juventus=尤文图斯;Monza=蒙扎;Hull City=赫尔城;Tottenham Hotspur=热刺;Espanyol=西班牙人;Celta Vigo=塞尔塔;Frosinone=弗罗西诺内;Lazio=拉齐奥;Bayern Munich=拜仁慕尼黑;Werder Bremen=云达不来梅;Lecce=莱切;Internazionale=国际米兰;West Bromwich Albion=西布朗;Sheffield United=谢菲尔德联;Brentford=布伦特福德;Newcastle United=纽卡斯尔联;Birmingham City=伯明翰;West Ham United=西汉姆联;Bristol City=布里斯托尔城;Cardiff City=卡迪夫城;Millwall=米尔沃尔;Charlton Athletic=查尔顿;Swansea City=斯旺西;Preston North End=普雷斯顿;Watford=沃特福德;Bolton Wanderers=博尔顿;Sevilla=塞维利亚;Racing Santander=桑坦德竞技;Sassuolo=萨索洛;Parma=帕尔马;Bayer Leverkusen=勒沃库森;Eintracht Frankfurt=法兰克福;FC Augsburg=奥格斯堡;SC Paderborn 07=帕德博恩;Mainz=美因茨;FC Cologne=科隆;SV Elversberg=埃尔弗斯贝格;Hamburg SV=汉堡;AFC Bournemouth=伯恩茅斯;Coventry City=考文垂;Leeds United=利兹联;Fulham=富勒姆;Manchester City=曼城;Burnley=伯恩利;Stoke City=斯托克城;Derby County=德比郡;Lincoln City=林肯城;Middlesbrough=米德尔斯堡;Portsmouth=朴茨茅斯;Norwich City=诺维奇;Wolverhampton Wanderers=狼队;Southampton=南安普顿;Blackburn Rovers=布莱克本;Wrexham=雷克瑟姆;Queens Park Rangers=女王公园巡游者;Valencia=瓦伦西亚;AC Milan=AC米兰;Como=科莫;Liverpool=利物浦;Osasuna=奥萨苏纳;Villarreal=比利亚雷亚尔;RB Leipzig=莱比锡;Borussia Dortmund=多特蒙德;AS Roma=罗马;Barcelona=巴塞罗那;Real Sociedad=皇家社会;Fiorentina=佛罗伦萨;Bologna=博洛尼亚;Rayo Vallecano=巴列卡诺;Málaga=马拉加;Brighton & Hove Albion=布莱顿;Ipswich Town=伊普斯维奇;Nottingham Forest=诺丁汉森林;Everton=埃弗顿;Sunderland=桑德兰;Crystal Palace=水晶宫;Torino=都灵;Cagliari=卡利亚里;Venezia=威尼斯;SC Freiburg=弗赖堡;VfB Stuttgart=斯图加特;Atlético Madrid=马德里竞技;Arsenal=阿森纳;Manchester United=曼联;1. FC Union Berlin=柏林联合;TSG Hoffenheim=霍芬海姆;Udinese=乌迪内斯;Alavés=阿拉维斯;Elche=埃尔切;Getafe=赫塔费;Levante=莱万特;Schalke 04=沙尔克04;Borussia Mönchengladbach=门兴;Napoli=那不勒斯;Deportivo=拉科鲁尼亚;Real Madrid=皇家马德里;Chelsea=切尔西;Paris Saint-Germain=巴黎圣日耳曼;Marseille=马赛;Lyon=里昂;AS Monaco=摩纳哥;Lille=里尔;Nice=尼斯;Rennes=雷恩;Lens=朗斯;Strasbourg=斯特拉斯堡'.split(';'))
names.update(dict(pair.split('=') for pair in 'Schalke 04=沙尔克04;FC Schalke 04=沙尔克04;Hertha Berlin=柏林赫塔;Hertha BSC=柏林赫塔;Hannover 96=汉诺威96;Fortuna Düsseldorf=杜塞尔多夫;Karlsruher SC=卡尔斯鲁厄;SV Darmstadt 98=达姆施塔特;Darmstadt 98=达姆施塔特;1. FC Nürnberg=纽伦堡;Nürnberg=纽伦堡;SC Paderborn 07=帕德博恩;1. FC Kaiserslautern=凯泽斯劳滕;Kaiserslautern=凯泽斯劳滕;Holstein Kiel=荷尔斯泰因基尔;VfL Bochum=波鸿;Dynamo Dresden=德累斯顿;Eintracht Braunschweig=布伦瑞克;Arminia Bielefeld=比勒费尔德;SpVgg Greuther Fürth=菲尔特;Preußen Münster=明斯特;SV Elversberg=埃尔弗斯贝格;1. FC Magdeburg=马格德堡;1. FC Heidenheim 1846=海登海姆;FC St. Pauli=圣保利;Hansa Rostock=罗斯托克;VfL Osnabrück=奥斯纳布吕克;Energie Cottbus=科特布斯;Rot-Weiss Essen=埃森'.split(';')))
from urllib.parse import urljoin,urlsplit
def safe_article(url):
    try:
        u=urlsplit(url)
        return u.scheme=='https' and u.netloc in ('news.zhibo8.com','news.zhibo8.cc','www.espn.com','www.espn.co.uk','news.google.com') and u.path.startswith(('/zuqiu/','/soccer/','/rss/articles/','/articles/')) and '\\' not in url
    except Exception:return False
def chinese_feed():
    import gzip
    url='https://news.zhibo8.com/zuqiu/more.htm'
    articles={}
    try:
        with net.urlopen(url,timeout=12) as f:raw=f.read(8000000)
        if raw[:2]==b'\x1f\x8b':raw=gzip.decompress(raw)
        page=raw.decode('utf-8','replace')
        if page.count('�')>500:page=raw.decode('gb18030','replace')
        for link,body in re.findall(r"""<a\b[^>]*?href\s*=\s*["']([^"']+)["'][^>]*>(.*?)</a>""",page,re.S|re.I):
            href=urljoin(url,html.unescape(link)).replace('http://','https://',1)
            day=re.search(r'/zuqiu/(\d{4}-\d\d-\d\d)/',href)
            if not day or not safe_article(href) or not (now-dt.timedelta(days=2)).date().isoformat()<=day[1]<=now.date().isoformat():continue
            title=html.unescape(re.sub('<[^>]*>','',body)).strip()
            if 6<=len(title)<=110 and not re.search('竞彩|投注|推荐方案|足彩|博彩',title):articles[href]=(title,day[1][5:])
    except Exception as e:print('Chinese feed',str(e)[:100])
    print('Chinese articles',len(articles))
    return articles
cn=chinese_feed()
aliases={'皇家马德里':'皇马','巴塞罗那':'巴萨','国际米兰':'国米','马德里竞技':'马竞','尤文图斯':'尤文','拜仁慕尼黑':'拜仁','巴黎圣日耳曼':'巴黎圣日耳曼','多特蒙德':'多特','西汉姆联':'西汉姆','曼联':'曼联','亚特兰大':'亚特兰大','纽卡斯尔联':'纽卡'}
def articles_for(g):
    result=[]
    terms=[names.get(g[k],g[k]) for k in ('home','away')]
    for word in terms:
        for url,(title,day) in cn.items():
            if (word in title or aliases.get(word,word) in title) and not (word=='罗马' and '罗马诺' in title and '罗马' not in title.replace('罗马诺','')):
                result.append((title,url,'直播吧 · '+day));break
    for url,(title,day) in cn.items():
        if all(word in title or aliases.get(word,word) in title for word in terms):result.insert(0,(title,url,'直播吧 · '+day));break
    return list(dict.fromkeys(result))[:3]
def news_html(g):
    result=articles_for(g) if not g['goals'] else g.get('cn',[])
    extra=g.get('links',[])
    rows=[]
    for title,url,source in list(result)+extra[:max(0,3-len(result))]:
        if safe_article(url):
            rows.append(f'<a class="story" href="{html.escape(url,quote=True)}" target="_blank" rel="noopener noreferrer">{esc(title)} ↗<small>{esc(source)}</small></a>')
    query=' '.join(names.get(g[k],g[k]) for k in ('home','away'))+' 足球 赛前 新闻'
    search='https://www.baidu.com/s?'+urlencode(dict(wd=query))
    return '<details class="news"><summary>相关新闻'+(' · '+str(len(rows)) if rows else '')+'</summary>'+''.join(rows)+f'<a class="search" href="{html.escape(search)}" target="_blank" rel="noopener noreferrer">搜索双方中文报道 ↗</a></details>'

for g in games:
    if dt.datetime.now(BJ)<parse(g['date']):g['cn']=articles_for(g)
import draws
P("public").mkdir(exist_ok=True)
snapshot_data=dict(games=book,history={k:v for k,v in cache.items() if k[-8:]>= (now-dt.timedelta(days=126)).strftime('%Y%m%d')})

esc=lambda s:html.escape(names.get(str(s),str(s)))
def stats(group):
    if not group:return '暂无样本'
    hits=sum(g['pick']==verdict(g) for g in group)
    return f'{hits}/{len(group)} · {hits/len(group):.1%}'
def compare(group):
    s=''
    for label,key in [('全部配对',None),('概率调整','changed'),('伤停参与','injury'),('新闻参与','press')]:
        pairs=[g for g in group if g.get('a') and (not key or g.get(key))]
        n=len(pairs)
        s+=f'<p><b>{label} · {n} 场</b>'
        for tag in ['A','B'] if n else []:
            hits=one=three=0;brier=0
            for g in pairs:
                m=g['a'] if tag=='A' else g
                hits+=m['pick']==verdict(g)
                brier+=sum((p-(i==verdict(g)))**2 for i,p in enumerate(m['p']))
                exact=[list(x[1:]) for x in m['top']]
                one+=exact[0]==g['goals'];three+=g['goals'] in exact
            s+=f'<br>{tag}　胜平负 {hits}/{n} · Brier {brier/n:.4f} · 比分首选 {one}/{n} · 前三 {three}/{n}'
        s+='</p>'
    return s
def replay():
    pairs=[]
    for j,g in enumerate(history):
        if (now-parse(g['date'])).days>=30:continue
        hist=[x for x in history[:j] if parse(g['date'])-dt.timedelta(days=125)<=parse(x['date'])<parse(g['date'])-dt.timedelta(hours=3)]
        a=model(hist,g)
        if not a:continue
        changes=[];rest(g,hist,changes,[])
        mu=a['mu'][:]
        for i,v,_ in changes:mu[i]*=1+v
        pairs.append(dict(goals=g['goals'],a=a,changed=bool(changes),**dist(mu)))
    return compare(pairs).split('<p><b>伤停')[0]
HALF_LABELS=['主胜','平','客胜']
COMBOS=[a+' / '+b for a in '胜平负' for b in '胜平负']
MARKETS=['上半场','下半场','半全场']

def actual_halves(g):
    if g.get('ht') is None or not g.get('goals'):return
    u,v=g['ht']
    h,a=g['goals']
    return [outcome(u,v),outcome(h-u,a-v),3*outcome(u,v)+outcome(h,a)]

def half_view(g,brief=False):
    if not g.get('periods'):return ''
    actual=actual_halves(g)
    heads=[];body=''
    for j,probs in enumerate(g['periods']):
        labels=COMBOS if j==2 else HALF_LABELS
        i=probs.index(max(probs))
        result='' if not actual else ' · 实际 '+labels[actual[j]]+(' ✓ 命中' if i==actual[j] else ' 未中')
        heads.append(f'{MARKETS[j]} {labels[i]} {probs[i]:.1%}')
        cells=''.join(f'<span class="c{int(i==k)}">{label}<br>{p:.1%}</span>' for k,(label,p) in enumerate(zip(labels,probs)))
        body+=f'<small>{MARKETS[j]}{result}</small><div class="halves">{cells}</div>'
    if brief:return '<br>'+' · '.join(heads)
    note=''
    if actual:
        u,v=g['ht'];h,a=g['goals']
        note=f'<p>半场 {u}:{v} · 下半场 {h-u}:{a-v}</p>'
    elif g.get('goals'):note='<p>半场比分待核实，暂不计入分段成绩</p>'
    news='已计入明确缺阵报道' if g.get('press') else '未采用新闻修正'
    return '<details><summary>'+heads[0]+'　'+heads[1]+'<br>'+heads[2]+'</summary>'+note+body+f'<small>主队视角 · 下半场单独计分 · 半全场为半场 / 全场。{news}。<br>分段模型：五大联赛 11,390 场历史半场及终场比分（Football-Data，2020/21 至 2026/27 部分赛程），其他赛事借用该分布。</small></details>'

def half_stats(group):
    valid=[g for g in group if g.get('periods') and actual_halves(g)]
    if not valid:return ''
    items=[]
    for j,name in enumerate(MARKETS):
        hits=sum(g['periods'][j].index(max(g['periods'][j]))==actual_halves(g)[j] for g in valid)
        items.append(f'{name} {hits}/{len(valid)}')
    return '<p>分段首选命中：'+'　'.join(items)+'</p>'

def total_pick(g):
    p=g['totals']
    return p.index(max(p))

def total_hit(g):
    return total_pick(g)==min(7,sum(g['goals']))

def total_line(g,brief=False):
    p=g.get('totals')
    actual=g.get('goals')
    if not p:
        return f"<p>实际总进球 {sum(actual)} 球 · 无赛前总进球预测</p>" if actual else ''
    labels=['0','1','2','3','4','5','6','7+']
    best=total_pick(g)
    title=f'总进球预测 · {labels[best]} 球　{p[best]:.1%}'
    if brief:return '<br>'+title
    if actual:
        title+=f"<br>实际 {sum(actual)} 球 · "+('命中' if total_hit(g) else '未中')
    cells=''.join(f'<span class="c{int(i==best)}">{label} 球<br>{v:.1%}</span>' for i,(label,v) in enumerate(zip(labels,p)))
    return f'<details><summary>{title}</summary><div class="totals">{cells}</div><small>双方合计 · 7+ 含 7 球及以上 · 至少 3 球 {sum(p[3:]):.1%}</small></details>'

def total_stats(group):
    valid=[g for g in group if g.get('totals')]
    if not valid:return ''
    hits=sum(map(total_hit,valid))
    return f'<p>总进球首选命中 {hits}/{len(valid)} · {hits/len(valid):.1%}</p>'

def bold_line(g):
    if not g.get('bold'):return ''
    p,a,b=g['bold']
    result=(' · 命中' if [a,b]==g['goals'] else ' · 未中') if g.get('goals') else ''
    return f'<p class="boldscore">大胆比分　<strong>{a}:{b}</strong>　{p:.1%}{result}</p>'
def card(g):
    t=fmt(parse(g['date']))
    league=leagues[g['code']]
    chosen='精选' if g.get('chosen') else ''
    title=esc(g['home'])+' <i>vs</i> '+esc(g['away'])
    s=f'<article data-l="{league}" data-day="{t[:10]}" data-pick="{chosen}"><small>{league}　{t}</small> <em>{chosen}</em><h2>{title}</h2>'
    if 'p' not in g:return s+news_html(g)+'近期样本不足，暂不预测</article>'
    if g['goals']:
        a,b=g['goals']
        s+=f'<p>完场 {a}:{b} · '+('胜平负命中' if verdict(g)==g['pick'] else '胜平负未中')+' · '+('比分前三命中' if [a,b] in [list(x[1:]) for x in g['top']] else '比分前三未中')+'</p>'
    s+='<div>'+''.join(f'<span class="c{int(i==g["pick"])}">{label} {p:.1%}</span>' for i,(label,p) in enumerate(zip(['主胜','平局','客胜'],g['p'])))+'</div>'
    s+='<small>预测比分</small><div>'+''.join(f'<b>{a}:{b} <small>{p:.1%}</small></b>' for p,a,b in g['top'])+'</div>'
    s+=total_line(g)+half_view(g)+bold_line(g)
    if g.get('a'):
        a=g['a']
        s+=news_html(g)
        s+='<details><summary>预测依据</summary>'
        if a['pick']!=g['pick']:s+='<p>两版判断不同</p>'
        elif max(g['p'])-sorted(g['p'])[-2]<.08:s+='<p>前两项概率接近</p>'
        if g['issues']:s+='<p>未读取：'+esc('、'.join(g['issues']))+'</p>'
        if g['reasons'] or g.get('odds'):
            s+='<p>'+esc('；'.join(g['reasons']+(['市场三项概率'] if g.get('odds') else [])))+'</p>'
        s+='<p>基础版 → 情报版</p>'
        for label,x in [('主胜',0),('平局',1),('客胜',2)]:
            s+=f"<p>{label}　{a['p'][x]:.1%} → {g['p'][x]:.1%}　{100*(g['p'][x]-a['p'][x]):+.2f} 个百分点</p>"
        s+='<p>A 比分：'+' · '.join(f'{h}:{v} {p:.1%}' for p,h,v in a['top'])+'</p>'
        s+='<p>'+'<br>'.join(map(esc,g['notes']))+'</p>'
        if g.get('odds'):
            shifts=[100*(a-b) for a,b in zip(g['odds']['p'],g['first']['p'])]
            s+='<p>市场概率较首次采集变化（主 / 平 / 客）：'+' / '.join(f'{x:+.1f}' for x in shifts)+' 个百分点</p>'
            for label,o in [('首次采集',g['first']),('本次采集',g['odds'])]:
                s+='<p>'+label+' '+esc(o['source'])+' '+esc(o.get('time',''))+' · 美式主 / 平 / 客 '+esc(' / '.join(map(str,o['line'])))+'</p>'
        if g.get('weather'):s+='<p>天气：'+esc(g['weather'])+'</p>'
    else:s+=news_html(g)+'<details><summary>预测依据</summary>'
    for team,f,m in zip([g['home'],g['away']],g['form'],g['mu']):s+=f'<p>{esc(team)} · {f} · 预计进球 {m:.2f}</p>'
    s+='<small>近况从左到右由近到远</small>'
    for k,label in [('h2h','近期交锋'),('inj','伤停'),('xi','首发')]:
        if g.get(k):s+='<p>'+label+'：'+'<br>'.join(map(esc,g[k]))+'</p>'
    if str(g['id']).isdigit():s+=f'<p><a href="https://www.espn.com/soccer/match/_/gameId/{g["id"]}">ESPN 比赛资料 ↗</a></p>'
    return s+'<small>计算于 '+fmt(parse(g['at']))+'</small></details></article>'
out="""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>赛数观察 · 足球</title>
<style>
.halves{display:grid;grid-template-columns:repeat(3,minmax(0,1fr))}.totals{display:grid;grid-template-columns:repeat(4,minmax(0,1fr))}
*{box-sizing:border-box}body{margin:auto;max-width:990px;background:#f2f5f4;color:#112d30;font:15px/1.6 system-ui;padding:18px}header{background:#103539;color:#fff;padding:22px;border-radius:18px}h1,h2{margin:6px 0}h2{font-size:18px}i,small{opacity:.75}header small{color:#a9ffe1}button,select{border:1px solid #d4dede;border-radius:10px;background:white;color:#174743;padding:10px;font:inherit;cursor:pointer}button{float:right}nav{display:flex;gap:6px;flex-wrap:wrap;margin:15px 0}main{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,355px),1fr));gap:13px;align-items:start}article{background:white;padding:17px;border-radius:16px;overflow-wrap:anywhere;border:1px solid #dce5e3}div{display:flex;justify-content:space-between;gap:4px;margin:9px 0}span{background:#f2f5f4;padding:8px 1px;text-align:center;flex:1;border-radius:8px;font-size:clamp(12px,3.6vw,15px)}.c1{color:white;background:#00775d}summary,a,em{color:#00775d;cursor:pointer}details{border-top:1px solid #eee;margin:12px 0;padding-top:9px}em{float:right}footer{margin:22px 0}
header{padding:16px 20px}h1{font-size:23px}i{font:12px system-ui;color:#647977}details{margin:0;padding:9px 0}article{padding:15px 17px 6px}summary{font-size:14px;font-weight:600}em{font-style:normal;font-size:12px;background:#e0f6ec;padding:1px 8px;border-radius:6px}em:empty{display:none}.story,.search{display:block;text-decoration:none;padding:10px 0}.story{border-bottom:1px solid #edf2ef;color:#173d3b}.story small{display:block;color:#526e68}.search{font-size:13px}#count{font-size:13px;color:#56706d;margin:6px 0 10px}nav{margin:6px 0}select{flex:1;min-width:0;font-size:14px;padding:9px 4px}body>details{border:0}footer{font-size:13px}@media(max-width:500px){body{padding:10px}header{padding:13px}h2{font-size:17px}}
.boldscore{color:#83440c;background:#fff4e3;padding:5px 10px;border-radius:8px;font-size:14px}.boldscore strong{color:inherit}
@media(max-width:390px){header h1{font-size:18px}header button{padding:7px}header a{font-size:14px}}</style><header><button onclick="location.reload()">刷新</button><h1>赛数观察</h1><small>北京时间 · """
out=out.replace('</style>',draws.CSS+'</style>')
out+=fmt(now)[5:]+' 数据生成</small></header>'+draws.tabs('index')
archive=draws.render(now,out.split('</style>')[0],saved)
snapshot_data['draws']=archive
ledger.write_text(json.dumps(snapshot_data,ensure_ascii=False,separators=(',',':')))
bad=[leagues[c] for c,v in data.items() if v is None or c in missing]
if bad:out+='<p>部分赛程读取失败：'+'、'.join(bad)+'</p>'
out+='<details><summary>预测成绩与回测</summary><p>已调整 '+str(sum(bool(x.get('changed')) for x in games))+' 场　新闻参与 '+str(sum(bool(x.get('press')) for x in games))+' 场　伤停参与 '+str(sum(bool(x.get('injury')) for x in games))+' 场</p>'
out+='<p>胜平负命中 '+stats(done)+'　近七日精选 '+stats([g for g in done if g['chosen'] and now-parse(g['date'])<=dt.timedelta(days=7)])+'</p>'
if done:
    out+=total_stats(done)+half_stats(done)
    exact=[next((i for i,x in enumerate(g['top']) if list(x[1:])==g['goals']),3) for g in done]
    out+=f'<p>首选比分命中 {exact.count(0)}/{len(done)}　前三比分命中 {sum(v<3 for v in exact)}/{len(done)}</p>'
    extras=[g for g in done if g.get('bold')]
    if extras:
        hits=sum(list(g['bold'][1:])==g['goals'] for g in extras)
        out+=f'<p>大胆比分单独命中 {hits}/{len(extras)} · 不计入前三</p>'
out+='<details><summary>双模型实测 · 命中率与 Brier</summary><p>只统计开赛前同时保存的 A、B 两版。三项概率平方误差之和取平均，越低越好。样本少时不判断优劣。</p>'+compare(done)+'</details>'
out+='<details><summary>近30天历史回测 · 仅赛程负荷</summary><p>按开球顺序模拟，仅采用至少提前3小时开球的已完赛数据，受125天数据窗口限制。无历史新闻、天气和赔率快照，不等同于线上实测。</p>'+replay()+'</details>'
out+='<details><summary>预测概率校准 · 线上记录</summary><p>比较每档最高概率与实际命中率。同赛事累计满30场双模型实测后，按最近最多100场的预测偏差校准新预测，单项最多调整2个百分点。</p>'
for low,high in [(0,.45),(.45,.55),(.55,.65),(.65,1.01)]:
    group=[x for x in done if x.get('a') and low<=max(x['p'])<high]
    if group:
        out+=f'<p>{low:.0%} 至 {min(1,high):.0%} · 平均预测 {sum(max(x["p"]) for x in group)/len(group):.1%} · 实际 {stats(group)}</p>'
if not any(g.get('a') for g in done):out+='<p>等待首场结算</p>'
out+='</details>'
out+='</details><nav><select id="mode" aria-label="视图"><option>全部赛程</option><option>赛前精选</option><option>赛后复盘</option></select>'
for k,options in [('league',['全部联赛',*leagues.values()]),('day',['全部日期',*sorted(set(fmt(parse(g['date']))[:10] for g in games))])]:
    out+=f'<select id="{k}" aria-label="{options[0]}">'+''.join('<option>'+v+'</option>' for v in options)+'</select>'
out+='</nav><p id="count"></p><main>'+''.join(map(card,games))+'</main><main hidden style="display:none">'+''.join(map(card,done))+'</main>'
out+="""<footer><details><summary>数据来源与计算方法</summary>数据来自 ESPN 公开赛程，常规时间胜平负。已完赛的存档比分与赛程数据按场次去重，计入近期战绩。根据近125天内最近12场可用比赛加权估算攻防，泊松模型计算比分。五大联赛有三项赔率时，使用 Football-Data.co.uk 2020/21 至 2024/25 赛季数据拟合的进球模型，胜平负也会随之变化。大胆比分取前三之外概率最高且单队至少进3球的比分，概率低于2%时不显示，单独统计。不同赛事权重下调。精选为最高概率至少65%，并非实测命中率。展示 B 版。赛前36小时内核对 ESPN 和 Google 新闻聚合的 近72小时消息、首发、伤停及三项赔率。只采纳白名单媒体标题中明确指向本场的缺阵消息。仅上场首发的明确缺阵按位置计一次；首发变动、短休及极端天气按实验规则修正进球均值，每队合计上限 ±12%。可用时混合去水市场概率（五大联赛试用50%，其他赛事10%）。中文报道仅供阅读，未直接计权。未核实战意、传闻不计。<a href="https://open-meteo.com/">天气 Open-Meteo</a>。独立版从上线起单独统计。刷新仅加载最新发布版本。计划每小时第 08、23、38、53 分钟更新赛程，可能延迟。英冠、德乙在近 120 场中按赛前数据滚动检验主客场修正，至少 80 个有效样本、平均 Brier 降低超过 0.002 且命中数不降才使用。该筛选不代表未来收益。</details></footer>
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

def render_archive():
    labels=('主胜','平局','客胜')
    entries=done
    def line(v):
        p=v['p']
        return f"{fmt(parse(v['at']))} · {labels[v['pick']]}"+(' · 精选' if v['chosen'] else '')+'<br>'+ '　'.join(f'{k} {n:.1%}' for k,n in zip(labels,p))+'<br>比分　'+'　'.join(f'{a}:{b} {n:.1%}' for n,a,b in v['top'])+total_line(v,True)+half_view(v,True)
    def row(g):
        when=fmt(parse(g['date']))
        state='命中' if g['pick']==verdict(g) else '未中'
        teams=' '.join([g['home'],g['away'],names.get(g['home'],''),names.get(g['away'],'')])
        prior=[v for v in g.get('versions',[]) if parse(v['at'])<parse(v['date'])]
        s=f"""<article data-day="{when[:10]}" data-team="{html.escape(teams,quote=True)}" data-l="{leagues[g['code']]}" data-status="{state}" data-pick="{int(g['chosen'])}">
        <small>{leagues[g['code']]} · {when} 开赛</small><em>{'精选 · ' if g['chosen'] else ''}胜平负{state}</em>
        <h2>{esc(g['home'])} <i>vs</i> {esc(g['away'])}</h2>
        <strong>预测 {labels[g['pick']]} {max(g['p']):.1%}</strong>"""
        scores=[list(x[1:]) for x in g['top']]
        exact='首选比分命中' if g['goals']==scores[0] else '前三比分命中' if g['goals'] in scores else '比分未中'
        s+=f"<p><strong>实际 {labels[verdict(g)]} · {g['goals'][0]}:{g['goals'][1]}</strong>　{exact}</p>预测比分"
        s+='<div>'+''.join(f'<b>{a}:{b} <small>{n:.1%}</small></b>' for n,a,b in g['top'])+'</div>'
        s+=total_line(g)+half_view(g)+bold_line(g)
        s+='<small>预测于 '+fmt(parse(g['at']))+'</small><details><summary>预测详情'+(f' · {len(prior)} 次变化' if prior else '')+'</summary><p>'+line(g)+'</p>'
        for v in reversed(prior):
            s+='<p>'+line(v)+('<br>原定开球 '+fmt(parse(v['date'])) if v['date']!=g['date'] else '')+'</p>'
        return s+'</details></article>'
    page=out.split('</style>')[0].replace('赛数观察 · 足球','赛数观察 · 历史预测')+"""
    input{min-width:0;flex:2;font:inherit;padding:9px;border:1px solid #d4dede;border-radius:10px}
    article p{font-size:13px;line-height:2}article[data-status="未中"] em{background:#fff0e9;color:#954523}
    header a{float:right;color:white;padding:6px}strong{color:#00775d}#more{float:none;margin:16px auto}
    </style><header><a href="./">返回赛程</a><h1>历史预测</h1><small>北京时间 · 仅展示已完赛场次 · 以赛前最后一次预测为准</small></header>
    <nav><input type="search" placeholder="搜索球队" aria-label="搜索球队" id="q"><select id="status" aria-label="结算状态">
    <option>全部赛果</option><option>命中</option><option>未中</option></select></nav>
    <nav>"""
    page=page.replace('</header>','</header>'+draws.tabs('history'))
    page+='<select id="pick" aria-label="精选筛选"><option>全部预测</option><option>仅精选</option></select>'
    for key,items in [('lg',['全部联赛',*leagues.values()]),('dt',['开赛日期',*sorted({fmt(parse(g['date']))[:10] for g in entries},reverse=True)]),('pick',['全部场次','只看精选'])]:
        page+=f'<select id="{key}" aria-label="{items[0]}">'+''.join('<option>'+i+'</option>' for i in items)+'</select>'
    page+='</nav>'+total_stats(entries)+half_stats(entries)+'<p id="count" aria-live="polite"></p><main>'+''.join(map(row,entries))+'</main>'
    page+="""
    <button id="more" hidden>查看更多</button>
    <script>
    const [q,st,lg,dt,pick,count,more]=['q','status','lg','dt','pick','count','more'].map(k=>document.getElementById(k));
    const rows=Array.from(document.querySelectorAll('article'));
    let limit=20;
    function update(){
      let n=0,total=0,hits=0;
      const query=q.value.trim().toLowerCase();
      for(const el of rows){
        const d=el.dataset,settled=['命中','未中'].includes(d.status);
        const match=d.team.toLowerCase().includes(query)&&(!lg.selectedIndex||d.l===lg.value)&&
          (!dt.selectedIndex||d.day===dt.value)&&(!pick.selectedIndex||d.pick==='1')&&
          (!st.selectedIndex||(st.value==='已结算'?settled:d.status===st.value));
        if(match){n++;if(settled){total++;if(d.status==='命中')hits++}}
        el.hidden=!match||n>limit;
      }
      count.textContent=n?'共 '+n+' 场 · 已结算 '+total+' 场'+(total?' · 胜平负命中 '+hits+'/'+total+'（'+(100*hits/total).toFixed(1)+'%）':''):(rows.length?'没有符合条件的记录':'暂无已确认完赛的预测，赛果确认后自动显示');
      more.hidden=n<=limit;
    }
    document.oninput=document.onchange=()=>{limit=20;update()};
    more.onclick=()=>{limit+=20;update()};update();
    </script></html>"""
    P('public/history.html').write_text(page,encoding='utf8')
render_archive()
