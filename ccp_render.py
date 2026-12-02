#!/usr/bin/env python3
"""ccp 메뉴 렌더러 — 계정별 사용량을 카드/표로 그리고 대화형으로 하나를 고르게 한다.

claude 프로필(CLAUDE_CONFIG_DIR)과 codex 프로필(CODEX_HOME)을 한 화면에 같이 세운다.
입력은 tmp 디렉터리에 계정 순서대로 놓인 TSV 12칸 (claude-profiles.zsh 의 파서 / ccp_codex.py 가 만든다):
  0 주간%  1 주간리셋(분)  2 세션%  3 세션리셋(분)  4 모델명  5 모델%
  6 상태(ok/nologin/fail)  7 주간리셋시각  8 세션리셋시각  9 주간창(분)  10 세션창(분)  11 메모

  argv: <tmpdir> <num|-> <현재프로필 tool:이름> <tool:이름>...
  결과: <tmpdir>/_meta 에 'i\tgrp' 줄들 + 'rec\tN' + (대화형이면) 'sel\tN' (-1 = 취소)
"""
import os,sys,unicodedata,shutil
from ccp_i18n import t, left as i18n_left, weekday   # 표시 문구는 전부 ccp_i18n.py 에서
from ccp_usage import normalize, model_reset, display_note, note_parts, no_session

tmp=sys.argv[1]; numbered=(sys.argv[2]=='num'); cur_raw=sys.argv[3]; specs=sys.argv[4:]
# 인자는 'tool:이름' 꼴 — claude 프로필과 codex 프로필을 한 화면에 같이 세운다.
def split_spec(s):
    t,_,nm=s.partition(':')
    return (t,nm) if nm else ('claude',s)
cur_tool,cur=split_spec(cur_raw) if cur_raw else ('','')
names=[split_spec(s)[1] for s in specs]
tools=[split_spec(s)[0] for s in specs]
TOOLS=['claude','codex']
TOOLNAME={'claude':'Claude','codex':'Codex'}
tty=sys.stdout.isatty()
def C(s,code): return f'\033[{code}m{s}\033[0m' if (tty and code) else s
def dw(s): return sum(2 if unicodedata.east_asian_width(c) in 'WF' else 1 for c in s)
def pad(s,n): return s+' '*max(0,n-dw(s))
def rpad(s,n): return ' '*max(0,n-dw(s))+s
def cut(s,n):
    # 표시 폭 n 안으로 자른다(끝에 …).
    if n<=0: return ''
    if dw(s)<=n: return s
    out=''
    for c in s:
        if dw(out+c)>n-1: break
        out+=c
    return out+'…'

def gi(x): return int(x) if x.strip().lstrip('-').isdigit() else None

rows=[]
for i,nm in enumerate(names):
    try: raw=open(os.path.join(tmp,str(i))).read().strip('\n')
    except Exception: raw=''
    p=(raw.split('\t')+['']*12)[:12]
    if tools[i]=='claude': p=normalize(p)
    mm,mt=model_reset(p)
    # <i>.id = 계정 식별자의 해시(ccp_usage.py ident / ccp_codex.py ident 가 만든다). 없으면 빈 칸 — 합치지 않는다.
    try: ident=open(os.path.join(tmp,f'{i}.id')).read().strip()
    except Exception: ident=''
    rows.append(dict(ident=ident,i=i,name=nm,tool=tools[i],w=gi(p[0]),wm=gi(p[1]),s=gi(p[2]),sm=gi(p[3]),
                     mn=p[4] or '',mp=gi(p[5]),st=p[6] or 'fail',wt=p[7],stt=p[8],
                     ww=gi(p[9]) or 7*1440,sw=gi(p[10]) or 5*60,extra=display_note(p,show_age=True) if tools[i]=='claude' else p[11],
                     mm=mm,mt=mt,estimated=bool(note_parts(p)[1].get('estimated')),
                     # est = 리셋이 지나 추정한 한도 이름(weekly·session·model). 그 한도에는 시간 눈금을 그리지 않는다.
                     est=set(note_parts(p)[1].get('estimated') or []) if tools[i]=='claude' else set(),
                     # sg = 세션 칸이 빈칸(API 미보고)인 claude 줄. **표시만** '0% 추정'으로 바꾼다 — r['s'] 는 None 그대로라
                     # 아래 그룹·추천 판단과 저장된 TSV 는 그대로다(쓰는 계정에도 API 가 세션을 안 준 적이 있어 확정 0 이 아니다).
                     # ns = 빈칸 중에서도 API 가 세션 한도 항목 자체를 주지 않는 계정으로 확정된 줄('5시간 한도 없음').
                     #      추정(0%)으로 꾸미지 않고 숫자 자리에 '-' 를 둔다. 판단은 sg 와 같이 빈칸 그대로(제한 없음).
                     # codex 에도 5시간 한도가 있다 — 조회값이 없으면 '한도 없음'(확정)이 아니라 미보고(추정)다(2026-12-02 리뷰).
                     sg=(p[6] in ('ok','stale') and gi(p[2]) is None and (tools[i]!='claude' or not no_session(p))),
                     ns=(tools[i]=='claude' and p[6] in ('ok','stale') and no_session(p)),
                     tl=nm if tools[i]=='claude' else 'cx·'+nm))

# grp 0=지금 사용 가능 1=세션만 소진(곧 풀림) 2=주간 소진 3=미로그인/실패
# slack = 지금 실제로 쓸 수 있는 양 = min(주간, 세션, 모델 남음). 세션 미보고는 제한 없음(100).
# rate  = slack / 리셋까지 남은 시간 (%/시간). 추천 순서의 기준.
#         리셋이 가까운 계정의 남은 양은 안 쓰면 사라지므로 먼저 쓰는 게 이득이지만,
#         분자를 '쓸 수 있는 양'으로 둬야 세션·Fable 이 빠듯한 계정이 앞에 서지 않는다.
# LOW   = 한 칸이라도 이만큼(%) 이하로 남으면 추천에서 뺀다. 리셋이 가까워도 — 2026-11-18
#         주간 22%·Fable 10% 남은 계정이 리셋 임박이라 추천돼 '남은 한도가 안 나온다'는 보고가 있었다.
LOW=15
mlabel=next((r['mn'] for r in rows if r['mn']),t('model'))
WEEKLY=t('weekly'); SESSION=t('session')
for r in rows:
    if r['st'] not in ('ok','stale'):
        r['grp']=3; r['slack']=-1; r['rate']=-1; r['remain']=None; r['lowk']=None; r['bk']=None; r['bind']=WEEKLY; r['bindp']=None; r['flag']=False; continue
    w=r['w'] if r['w'] is not None else 0
    s=r['s'] if r['s'] is not None else 0
    # bk = 막는 한도의 종류(w 주간 · s 5시간 · m 모델) — 기본 화면이 '무엇이 막는지' 를 말할 때 쓴다
    cands=[(100-w,WEEKLY,'w'),(100-s,SESSION,'s')]
    if r['mp'] is not None: cands.append((100-r['mp'],mlabel,'m'))
    r['slack'],r['lowk'],r['bk']=min(cands,key=lambda c:c[0])
    mrem=100-r['mp'] if r['mp'] is not None else 100
    r['remain']=min(100-w, mrem)
    # bind = 주간·모델 중 먼저 막는 한도. 주간 50%인데 Fable 97%면 실제 남은 건 Fable 3%다.
    r['bind']=mlabel if mrem<100-w else WEEKLY
    r['bindp']=r['mp'] if r['bind']==mlabel else w
    r['flag']=r['bind']==mlabel and r['bindp']>=70     # 모델 한도가 먼저 막고 이미 빠듯할 때만 표식
    r['bm']=r['mm'] if r['bind']==mlabel else r['wm']
    hours=(r['bm'] if r['bm'] is not None else 7*1440)/60.0
    r['rate']=max(r['slack'],0)/max(hours,1.0)
    r['grp']=2 if w>=100 else (1 if s>=100 else 0)

BIG=10**9
def key(r):
    g=r['grp']
    if g==0:
        s=r['s'] if r['s'] is not None else 0
        return (0, 1 if r['st']=='stale' else 0, 1 if r['slack']<=LOW else 0, 1 if s>=90 else 0, -r['rate'], -r['slack'], r['i'])
    if g==1: return (1,0,r['sm'] if r['sm'] is not None else BIG,0,r['i'])
    if g==2: return (2,0,r['wm'] if r['wm'] is not None else BIG,0,r['i'])
    return (3,0,0,0,r['i'])
rows.sort(key=lambda r:(TOOLS.index(r['tool']) if r['tool'] in TOOLS else 9,)+key(r))

# 추천: 쓸 수 있는 계정 중 첫 번째. 한 칸이라도 LOW% 이하로 남은 계정은 빼고, 다 빠지면 추천 없음.
# claude 와 codex 는 한도 개념이 달라 섞어서 1등을 뽑는 게 의미가 없다 — 도구마다 따로 뽑는다.
def _pick(pool):
    return next((r for r in pool if r['grp']==0 and r['slack']>LOW),None)
RECS={t:_pick([r for r in rows if r['tool']==t]) for t in TOOLS}
for r in rows: r['is_rec']=any(r is x for x in RECS.values() if x is not None)
HASTOOL=[t for t in TOOLS if any(r['tool']==t for r in rows)]

# 같은 계정을 가리키는 프로필(예: codex 기본과 같은 로그인을 쓰는 프로필)은 기본 화면에서 한 줄로 합친다.
# 근거는 계정 식별자(<i>.id)뿐이다 — 숫자가 우연히 같다고 합치지 않는다. 정렬상 먼저 오는 줄이 대표.
_first={}
for r in rows:
    r['aliases']=[]; r['alias_of']=None
    if not r['ident']: continue
    k=(r['tool'],r['ident'])
    if k in _first: r['alias_of']=_first[k]; _first[k]['aliases'].append(r)
    else: _first[k]=r
# 메뉴에서 엔터를 눌렀을 때의 기본값. ccp 의 본체는 claude 라 그쪽을 먼저 본다.
rec=RECS.get('claude') or RECS.get('codex')

def left(m): return i18n_left(m)
def clock(ts,m):
    # ts='09/08 01:19'. 하루 안이면 시각만, 그 뒤면 날짜만(남은 시간이 시각을 대신한다).
    if not ts: return ''
    d,tm=ts.split(' ')
    if m is not None and m<1440: return tm
    mo,da=d.split('/'); return f'{int(mo)}/{int(da)}'
def sess_guess(room):
    # 세션 미보고를 '리셋됨 · 0% 추정'으로 적는다. 칸에 맞는 첫 후보.
    cands=(t('sess_guess_full'),t('sess_guess_short'),t('sess_guess_tiny'))
    return next((c for c in cands if dw(c)<=room), cut(cands[-1],room))
def sess_none(room):
    # 5시간 한도가 없는 계정. 칸에 맞는 첫 후보(sess_guess 와 같은 방식).
    cands=(t('sess_none_full'),t('sess_none_short'),t('sess_none_tiny'))
    return next((c for c in cands if dw(c)<=room), cut(cands[-1],room))
def rst(m,ts,pct,guess=False,room=None):
    # 리셋 칸: '3일14시간 뒤 · 11/9(월) 15:00' — 남은 시간과 풀리는 시각을 같이 둬야 Claude 화면과 바로 대조된다.
    # room = 이 칸이 화면에서 실제로 차지할 수 있는 폭. 두 줄 배치는 줄 끝이 잘려 RSTW 보다 좁을 수 있다 —
    #        추정 문구는 그 폭에 맞춰 골라야 줄 자르기에 '추정'이 잘려 나가지 않는다.
    if guess: return sess_guess(RSTW if room is None else min(RSTW,room)) if m is None else '~'+rst(m,ts,pct)
    if m is None:
        if pct==0: return t('new_window_full')               # API 가 0% 라고 준 것 — 세션 창이 아직 안 열렸으면 리셋 시각도 없다
        return t('sess_unreported_short') if pct is None else '-'   # API 가 세션 항목을 아예 안 줌(2026-11-07) — 0% 로 꾸미지 않는다
    if m<=0: return t('soon')
    if not SHOWCLOCK: return left(m)
    return t('rst_in',t=left(m),w=when(m,ts))
def leftpct(p): return None if p is None else max(0,100-p)
def bar(p,n=5):
    if p is None: return '·'*n
    f=max(0,min(n,int(round(p/100*n))))
    if p>0 and f==0: f=1
    return '█'*f+'░'*(n-f)
def pctstr(v): return rpad(f'{v}%',4) if v is not None else rpad('-',4)

NUMW=4 if numbered else 0
NAMEW=14
BARW=5; PCTW=4; RSTW=31   # '3일14시간 뒤 · 11/10(화) 08:00' 이 29폭이다(한글 2폭) — 30이면 옆 칸과 한 칸 띈다
LEAD=2+2+NUMW+NAMEW               # 이름 칸까지의 폭
COLS=shutil.get_terminal_size((160,40)).columns if tty else 10**6

# ── 화면 폭에 따라 세 가지 배치 ──────────────────────────────────────────────
#   wide  (≥120열): 막대 + % + 리셋, 메모 전문
#   nobar (≥ 90열): 막대 없이 % + 리셋, 메모 축약(리셋 칸이 같은 정보를 이미 준다)
#   two   (< 90열): 계정마다 두 줄 — 1줄 이름·상태, 2줄 주간·세션·모델
NOTEW=36
if COLS>=LEAD+(BARW+1+PCTW+1+RSTW)*2+6+2+NOTEW: LAYOUT='wide'
elif COLS>=LEAD+(PCTW+1+RSTW)*2+6+2+18:          LAYOUT='nobar'
else:                                             LAYOUT='two'
SHOWCLOCK=True
if LAYOUT=='two' and COLS<80: RSTW=10; SHOWCLOCK=False   # 아주 좁으면 남은 시간만
CELLW=(BARW+1 if LAYOUT=='wide' else 0)+PCTW+1+RSTW
LINEW=min(COLS-1,(LEAD+CELLW*2+6) if LAYOUT!='two' else 78)

GHEAD={0:(t('g0'),'32'), 1:(t('g1'),'1;33'), 2:(t('g2'),'1;31'), 3:(t('g3'),'2')}

def rec_summary():
    # 도구가 둘 다 있을 때만. 어느 도구를 지금 어느 계정으로 써야 하는지 한 줄로.
    if len(HASTOOL)<2: return None
    parts=[]
    for tool in HASTOOL:
        r=RECS.get(tool)
        parts.append(f'{TOOLNAME[tool]} → '+(f'{r["i"]}) {r["name"]}' if r else t('rec_none')))
    return C(cut(t('rec_summary',parts=' · '.join(parts)),COLS-1),'1;32')

def no_rec_lines():
    # 추천이 없는 도구마다 이유 한 줄. 도구가 둘이면 어느 쪽 얘기인지 이름을 붙인다.
    out=[]
    for tool in HASTOOL:
        if RECS.get(tool) is not None: continue
        pool=[r for r in rows if r['tool']==tool]
        low=max((r for r in pool if r['grp']==0),key=lambda r:r['slack'],default=None)
        soon=next((r for r in pool if r['grp'] in (1,2)),None)
        if low is not None:
            msg,code=t('warn_all_low',low=LOW,i=low["i"],name=low["name"],which=low['lowk'],n=max(low['slack'],0)),'1;33'
        elif soon is not None:
            when_=left(free_minutes(soon))      # 둘 이상 바닥나면 늦게 풀리는 쪽
            kind=SESSION if soon['grp']==1 else WEEKLY
            msg,code=t('warn_none_soon',i=soon["i"],name=soon["name"],kind=kind,when=when_),'1;33'
        else:
            msg,code=t('warn_none'),'1;31'
        if len(HASTOOL)>1: msg=msg.replace('⚠ ','⚠ '+TOOLNAME[tool]+' · ',1)
        out.append(C(cut(msg,COLS-1),code))
    return out

def row_style(r):
    g=r['grp']; is_rec = r['is_rec']
    if r['st']=='stale': return '2', True, is_rec
    if   is_rec: base='1;32'
    elif g==0:   base=''
    elif g==1:   base='33'
    elif g==2:   base='2;31'
    else:        base='2'
    return base, g>=2, is_rec
def hot(v,base,dim):
    # 막고 있는 숫자를 튀게 한다 — 어느 쪽이 문제인지 한눈에 보이도록.
    if dim or v is None: return base
    if v>=100: return '1;31'
    if v>=90:  return '31'
    if v>=70:  return '33'
    return base
def note_col(r,base):
    # 메모 색: 실제 남은 양이 적으면 붉게 — 추천이 아닌 이유가 메모에서 바로 보이게
    if r['st']=='stale' or r['grp']!=0 or r['is_rec'] or r['remain'] is None: return base
    if r['remain']<=10: return '31'
    if r['remain']<=30: return '33'
    return base
def note_of(r,short,full=False):
    g=r['grp']; is_rec = r['is_rec']
    if g==0:
        # 어느 한도가 먼저 막는지 이름을 붙인다(주간 50%인데 Fable 97%면 실제 남은 건 Fable 3%)
        which=r['bind']
        why=t('note_left',which=which,n=r["remain"])
        if which==mlabel and full: why+=t('note_weekly_is',w=100-(r["w"] or 0))   # 카드에서만 — 표는 칸이 좁다
        if r['remain']<=10 and r['remain']>0: why+=t('note_almost')
        why+=t('note_reset_in',t=left(r['bm']) or t('seven_days'))
    if is_rec: note=t('note_rec')+' · '+why if g==0 else t('note_rec')
    elif g==0: note=why
    elif g==1: note=t('note_sess_out') + ('' if short else t('note_frees_in',t=left(free_minutes(r)) or '?'))   # 함께 바닥난 한도 중 늦게 풀리는 쪽
    elif g==2: note=t('note_week_out') + ('' if short else t('note_frees_in',t=left(free_minutes(r)) or '?'))
    elif r['extra']=='keychain-locked': note='— '+t('keychain_locked'); r['extra']=''
    else:      note='— '+(t('nologin') if r['st']=='nologin' else t('query_fail'))
    if g==0 and r['mp'] is not None and r['mp']>=100:
        note+=t('note_model_out',m=mlabel)
    if r['extra']: note=r['extra']+' · '+note
    if cur and r['name']==cur and r['tool']==cur_tool: note+=t('note_current')
    return note
def name_cell(r,is_rec):
    head='▸ ' if is_rec else '  '
    numc=(f'{r["i"]})'.rjust(NUMW-1)+' ') if numbered else ''
    return '  '+head+numc+pad(r['name'],NAMEW)

def usage_segs(r,base,dim,with_bar,sroom=None):
    # sroom = 세션 리셋 칸에 실제로 남은 폭(두 줄 배치에서만 준다). 추정 줄은 그 폭 안에서 문구를 고르고 그만큼만 채운다.
    # 숫자·막대는 '남은 양'(100-사용). 색은 사용량 기준(70% 노랑, 90% 빨강)이라 막는 쪽이 튄다.
    segs=[]
    for pct,m,ts,g,ns in ((r['w'],r['wm'],r['wt'],False,False),(r['s'],r['sm'],r['stt'],r['sg'],r['ns'])):
        if g: pct=0                      # 표시만 0% — 흐리게 + 리셋 칸의 '추정' 글로 확정값과 구분한다
        g2=g or ns                       # 한도 없음도 흐리게. 숫자는 '-'(pct None), 리셋 칸은 '5시간 한도 없음'
        cb='2' if g2 else base
        rem=leftpct(pct)
        if with_bar: segs.append((bar(rem,BARW)+' ',cb))
        segs.append((pctstr(rem),'2' if g2 else hot(pct,base,dim)))
        w=min(RSTW,sroom) if (g2 and sroom is not None) else RSTW
        segs.append((' '+pad(sess_none(w) if ns else rst(m,ts,pct,g,w),w),cb))
    segs.append((pad(pctstr(leftpct(r['mp'])),6),hot(r['mp'],base,dim)))
    return segs

import re as _re
_ANSI=_re.compile('\033\\[[0-9;]*m')
def vw(s): return dw(_ANSI.sub('',s))   # 표시 폭(이스케이프 제외) — 차트 막대는 색이 미리 입혀져 온다
def finish(segs,hl):
    # 터미널 폭을 넘으면 마지막 칸(메모)을 자른다 — 줄바꿈되면 화살표 재그리기가 어긋난다.
    for k in range(len(segs)-1,-1,-1):
        fixed=sum(vw(t) for t,_ in segs[:k])
        if fixed+vw(segs[k][0])<=COLS-1: break
        if '\033' in segs[k][0]: segs[k]=('',segs[k][1]); continue   # 색 입힌 칸은 자르지 않고 통째로 뺀다
        segs[k]=(cut(segs[k][0],max(0,COLS-1-fixed)),segs[k][1])
    if hl: return C(''.join(t for t,_ in segs),'7')       # 선택 행: 반전
    return ''.join(C(t,c) for t,c in segs)

def render_row(r,hl):
    base,dim,is_rec=row_style(r)
    if LAYOUT=='two':
        l1=[(name_cell(r,is_rec),base),(note_of(r,False),note_col(r,base))]
        if r['st'] not in ('ok','stale'): return [finish(l1,hl)]          # 조회 못 한 계정은 수치 줄이 없다
        # 세션 리셋 칸 앞까지의 폭: 주간 라벨 + % + 주간 리셋 칸 + 세션 라벨 + % + 칸 앞 공백 1
        sroom=max(0,COLS-1-(dw(' '*8+WEEKLY+' ')+PCTW+1+RSTW+dw(' · '+SESSION+' ')+PCTW+1))
        l2=[(' '*8+WEEKLY+' ',base)]+usage_segs(r,base,dim,False,sroom)
        # 2줄째 마지막 칸이 잘리지 않게 세션 라벨을 끼운다
        l2=[l2[0],l2[1],l2[2],(' · '+SESSION+' ',base),l2[3],l2[4],(' · '+mlabel+' ',base),l2[5]]
        return [finish(l1,hl),finish(l2,hl)]
    segs=[(name_cell(r,is_rec),base)]+usage_segs(r,base,dim,LAYOUT=='wide')+[(note_of(r,LAYOUT=='nobar'),note_col(r,base))]
    return [finish(segs,hl)]

def header_lines():
    if LAYOUT=='two':
        out=[t('tbl_legend1_narrow'),
             (t('tbl_legend2_clock',m=mlabel) if SHOWCLOCK else t('tbl_legend2_noclock',m=mlabel))]
    else:
        out=[t('tbl_legend1_left'), t('tbl_legend2_left',m=mlabel)]
    out=[C(cut(x,COLS-1),'2') for x in out]
    if LAYOUT!='two':
        # 칸 구조를 그대로 따른다: [막대 ](wide만) + %(4) + ' '+리셋(16)
        barw=(BARW+1 if LAYOUT=='wide' else 0)
        lab=(t('col_weekly_left'),t('col_sess_left'))
        out.append(C(' '*LEAD
            +pad(lab[0],barw+PCTW)+pad(t('col_reset_in'),1+RSTW)
            +pad(lab[1],barw+PCTW)+pad(t('col_reset_in'),1+RSTW)
            +pad(t('col_model_left',m=mlabel),6),'2'))
    return out

def build_table(hl_idx):
    # hl_idx: rows 안 인덱스(정렬 후) 또는 None
    lines=['']+header_lines()
    seen=set(); curtool=None
    for k,r in enumerate(rows):
        g=r['grp']
        if len(HASTOOL)>1 and r['tool']!=curtool:
            curtool=r['tool']; seen=set()
            if k: lines.append('')
            lines.append(C('  '+TOOLNAME.get(curtool,curtool),'1;36'))
        if g not in seen:
            seen.add(g)
            txt,gc=GHEAD[g]
            if len(seen)>1: lines.append('')
            lines.append(C('  '+txt+'─'*max(0,LINEW-dw(txt)-2),gc))
        lines+=render_row(r, hl_idx is not None and k==hl_idx)
        # 좁은 화면에서 독립 모델 리셋 안내까지 들어갈 자리를 확보한다.
        if LAYOUT=='two' and len(rows)*3+8<=ROWS_H and k+1<len(rows) and rows[k+1]['grp']==g:
            lines.append('')
    lines.append('')
    rs=rec_summary()
    if rs: lines.append(rs)
    lines+=no_rec_lines()
    return lines


# ── 그래프 보기(기본): 비교 차트 ─────────────────────────────────────────────
# 계정마다 한 줄. 주간·세션·모델의 "남은 양"을 같은 폭의 긴 막대로 나란히 세워 계정끼리 바로 비교되게 한다.
# 막대 옆에 남은 %와 "N시간 뒤 · 풀리는 시각"을 붙여 "얼마나 남았고 언제 다시 차는지"를 한 줄에서 읽는다.
import datetime as _dt
ROWS_H=shutil.get_terminal_size((160,40)).lines if tty else 10**6
VIEWF=os.path.join(os.environ.get('CCP_CONFIG_DIR') or os.path.expanduser('~/.config/ccp'),'view')
try: VIEW=open(VIEWF).read().strip() or 'graph'
except Exception: VIEW='graph'
if VIEW not in ('graph','table'): VIEW='graph'

def when(m,ts):
    # 리셋 시각을 말로: '오늘 23:59' / '내일 02:40' / '9/14(일) 14:59'
    if m is None or not ts: return ''
    d,tm=ts.split(' '); mo,da=int(d[:2]),int(d[3:])
    now=_dt.datetime.now()
    yr=now.year+1 if mo<now.month-6 else now.year
    try: dd=_dt.date(yr,mo,da)
    except ValueError: return tm
    delta=(dd-now.date()).days
    if delta==0: return t('today',t=tm)
    if delta==1: return t('tomorrow',t=tm)
    return t('when_date',mo=mo,da=da,wd=weekday(dd.weekday()),t=tm)

TICK,TICKC='┃','1;36'   # 남은 시간 눈금: 굵은 세로선 + 밝은 청록(막대의 초록·노랑·빨강과 겹치지 않는 색)
def left_frac(m,window):
    # 창에서 남은 시간의 비율(1=방금 시작, 0=리셋 직전). 남은 양 막대와 같은 방향이라 길이를 바로 견준다.
    if m is None: return None
    return max(0.0,min(1.0,m/window))
def remcol(rem):
    # 남은 양 기준 색: 50%↑ 초록, 20~49 노랑, 1~19 빨강, 0 굵은 빨강
    if rem is None: return '2'
    if rem<=0: return '1;31'
    if rem<20: return '31'
    if rem<50: return '33'
    return '32'
def cbar(rem,n,frac=None,dim=False):
    # 남은 양만큼 채운 막대. frac 자리에 ┃(남은 시간)를 겹친다 — 막대가 ┃보다 길면 페이스보다 여유, 짧으면 빠듯.
    if rem is None: return C('·'*n,'2')
    f=max(0,min(n,int(round(rem/100*n))))
    if rem>0 and f==0: f=1
    col='2' if dim else remcol(rem)
    cells=[('█',col)]*f+[('░','2')]*(n-f)
    if frac is not None and not dim:
        k=max(0,min(n-1,int(round(frac*n))-1))
        cells[k]=(TICK,TICKC)
    out=''; run=''; rc=None
    for ch,c in cells+[(None,None)]:
        if c!=rc and run: out+=C(run,rc); run=''
        if ch is None: break
        run+=ch; rc=c
    return out
def ruler(n):
    # 막대 위 눈금: 0 … 50 … 100 (좁으면 0 … 100, 더 좁으면 0 만)
    r=[' ']*n; r[0]='0'
    if n>=14:
        mid=n//2-1
        for k,ch in enumerate('50'): r[mid+k]=ch
    if n>=8:
        for k,ch in enumerate('100'): r[n-3+k]=ch
    return ''.join(r)
def pbar(rem,n,frac=None):
    # 색 없는 막대(선택 행은 통째로 반전되므로) — 눈금 ┃ 은 그대로 둔다
    if rem is None: return '·'*n
    b=list(bar(rem,n))
    if frac is not None: b[max(0,min(n-1,int(round(frac*n))-1))]=TICK
    return ''.join(b)

# 폭 계획: 이름 | 주간 막대 % 리셋 | 세션 막대 % 리셋 | 모델 막대 % | 메모.  넓을수록 막대와 리셋 설명이 길어진다.
GAP=2
def chart_plan():
    for wb,sb,mb,rw1,rw2,note in ((20,12,12,31,20,14),(16,10,10,31,16,14),(14,8,8,14,12,14),(10,6,6,14,8,12),(8,5,5,12,6,8)):
        need=LEAD+(wb+1+PCTW+1+rw1)+GAP+(sb+1+PCTW+1+rw2)+GAP+(mb+1+PCTW)+GAP+note
        if need<=COLS-1: return dict(wb=wb,sb=sb,mb=mb,rw1=rw1,rw2=rw2)
    return None
PLAN=chart_plan()

def rst_in(m,ts,pct,room,guess=False):
    # 리셋 칸: 넓으면 '3일14시간 뒤 · 11/9(월) 15:00', 좁으면 '3일14시간 뒤'. 칸에 맞는 첫 후보를 쓴다.
    if guess and m is None: return sess_guess(room)
    if guess: cands=('~'+t('rst_in',t=left(m),w=when(m,ts)), '~'+t('rst_short',t=left(m)), '~'+left(m))
    elif m is None: cands=(t('new_window_full'),t('new_window_short'),t('new_window_tiny')) if pct==0 else ((t('sess_unreported_full'),t('sess_unreported_short'),t('sess_unreported_tiny')) if pct is None else ('-',))
    elif m<=0: cands=(t('soon'),)
    else: cands=(t('rst_in',t=left(m),w=when(m,ts)), t('rst_short',t=left(m)), left(m))
    return next((c for c in cands if dw(c)<=room), cut(cands[-1],room))

def chart_note(r):
    # 차트의 메모는 짧게 — 수치는 막대가 이미 말한다. 추천 · 모델 한도가 먼저 막음 · 모델 소진 · 낡은 값 · 현재 계정만.
    if r['grp']!=0: return note_of(r,True)
    parts=[r['extra']] if r['extra'] else []
    if r['is_rec']: parts.append(t('note_rec'))
    if r['mp'] is not None and r['mp']>=100: parts.append(t('note_model_out',m=mlabel).strip(' ·()（）'))
    elif r['flag']: parts.append(t('ch_binds',m=mlabel))
    if cur and r['name']==cur and r['tool']==cur_tool: parts.append(t('note_current').lstrip(' ·'))
    return ' · '.join(p for p in parts if p)

def chart_row(r,hl):
    base,dim,is_rec=row_style(r)
    P=PLAN
    segs=[(name_cell(r,is_rec),base)]
    if r['st'] not in ('ok','stale'):
        segs.append((note_of(r,False),note_col(r,base)))
        return finish(segs,hl)
    codex=r['tool']!='claude'
    # 주간
    rem=leftpct(r['w'])
    segs.append((cbar(rem,P['wb'],left_frac(r['wm'],r['ww']),dim)+' ','') if not hl else (pbar(rem,P['wb'],left_frac(r['wm'],r['ww']))+' ',''))
    segs.append((pctstr(rem),hot(r['w'],base,dim)))
    segs.append((' '+pad(rst_in(r['wm'],r['wt'],r['w'],P['rw1']),P['rw1'])+' '*GAP,base))
    # 세션 (codex 는 요금제에 따라 없다) — 세션도 모델도 없는 codex 행은 빈 칸을 두지 않고 메모를 바로 붙인다
    if codex and r['s'] is None:
        segs.append((chart_note(r),note_col(r,base)))
        return finish(segs,hl)
    else:
        g=r['sg']; sp=0 if g else r['s']   # 세션 미보고는 표시만 0% 추정 — 흐린 막대·숫자 + 리셋 칸의 '추정'
        ns=r['ns']; g2=g or ns             # 5시간 한도 없음: 빈 막대(·)·'-' 를 흐리게 + 리셋 칸에 '5시간 한도 없음'
        rem=leftpct(sp)
        segs.append((cbar(rem,P['sb'],left_frac(r['sm'],r['sw']),dim or g)+' ','') if not hl else (pbar(rem,P['sb'],left_frac(r['sm'],r['sw']))+' ',''))
        segs.append((pctstr(rem),'2' if g2 else hot(sp,base,dim)))
        segs.append((' '+pad(sess_none(P['rw2']) if ns else rst_in(r['sm'],r['stt'],sp,P['rw2'],g),P['rw2'])+' '*GAP,'2' if g2 else base))
    # 모델(Fable)은 자기 리셋 시각으로 눈금을 그린다.
    if codex or r['mp'] is None:
        segs.append((' '*(P['mb']+1+PCTW+GAP),''))
    else:
        rem=leftpct(r['mp'])
        segs.append((cbar(rem,P['mb'],left_frac(r['mm'],r['ww']),dim)+' ','') if not hl else (pbar(rem,P['mb'],left_frac(r['mm'],r['ww']))+' ',''))
        segs.append((pctstr(rem)+' '*GAP,hot(r['mp'],base,dim)))
    segs.append((chart_note(r),note_col(r,base)))
    return finish(segs,hl)

def chart_header():
    P=PLAN
    out=[C(cut(t('ch_legend1'),COLS-1),'2'), C(cut(t('ch_legend2',tick=TICK,m=mlabel),COLS-1),'2')]
    if 'codex' in HASTOOL: out.append(C(cut(t('gr_legend_codex'),COLS-1),'2'))
    w1=P['wb']+1+PCTW+1+P['rw1']+GAP; w2=P['sb']+1+PCTW+1+P['rw2']+GAP; w3=P['mb']+1+PCTW+GAP
    lab=lambda x,w: pad(cut(x,w-1),w)   # 열 제목이 열보다 길면 자른다(좁은 화면)
    out.append(C(' '*LEAD+lab(t('col_weekly_left')+t('col_reset_in'),w1)+lab(t('col_sess_left')+t('col_reset_in'),w2)+lab(t('col_model_left',m=mlabel),w3),'2'))
    out.append(C(' '*LEAD+pad(ruler(P['wb']),w1)+pad(ruler(P['sb']),w2)+pad(ruler(P['mb']),w3),'2'))
    return out

def build_chart(hl_idx):
    lines=['']+chart_header()
    seen=set(); curtool=None
    for k,r in enumerate(rows):
        g=r['grp']
        if len(HASTOOL)>1 and r['tool']!=curtool:
            curtool=r['tool']; seen=set()
            if k: lines.append('')
            lines.append(C('  '+TOOLNAME.get(curtool,curtool),'1;36'))
        if g not in seen:
            seen.add(g)
            txt,gc=GHEAD[g]
            if len(seen)>1: lines.append('')
            lines.append(C('  '+txt+'─'*max(0,min(COLS-1,LINEW)-dw(txt)-2),gc))
        lines.append(chart_row(r, hl_idx is not None and k==hl_idx))
    lines.append('')
    rs=rec_summary()
    if rs: lines.append(rs)
    lines+=no_rec_lines()
    return lines


# ── 주간 리셋 타임라인 ────────────────────────────────────────────────────────
# 계정끼리 "주간이 언제 풀리는지"를 한 축에서 비교한다: 지금부터 7일, 자정마다 요일 눈금, 계정별 ● 표시.
def timeline_lines():
    data=[r for r in rows if r['st'] in ('ok','stale')]
    if not data: return []
    now=_dt.datetime.now()
    TLW=max(21,min(63,COLS-1-(4+NAMEW+2+2+30)))
    # 좁은 터미널(40열 등): 축이 줄을 넘으면 줄바꿈돼 다시 그리기(커서 이동량)가 어긋난다 — 이름 뒤 남는 폭에 맞춘다.
    TLW=max(7,min(TLW,COLS-1-(4+NAMEW+2)))
    SPAN=7*1440
    def pos(m): return max(0,min(TLW-1,int(m/SPAN*TLW)))
    # 자정 눈금
    first=1440-(now.hour*60+now.minute)
    ticks=[]; m=first; k=1
    while m<SPAN:
        ticks.append((pos(m),weekday(now.weekday()+k))); m+=1440; k+=1
    hdr=[' ']*TLW
    for p_,lab in ticks:
        if p_+1<TLW: hdr[p_]=lab; hdr[p_+1]=''
    out=[C(cut(t('tl_header'),COLS-1),'2'),
         C(cut(' '*(4+NAMEW+2)+''.join(hdr),COLS-1),'2')]
    data.sort(key=lambda r:(r['wm'] is None, r['wm'] if r['wm'] is not None else 0, r['i']))
    for r in data:
        base,dim,_=row_style(r)
        axis=['─']*TLW
        for p_,_l in ticks: axis[p_]='┼'
        w=r['w'] if r['w'] is not None else 0
        bp=r['bindp'] if r['bindp'] is not None else w
        col='2' if r['st']=='stale' else '1;31' if bp>=100 else '31' if bp>=90 else '33' if bp>=70 else '32'
        if r['wm'] is None:
            line=finish([(' '*4+pad(cut(r['tl'],NAMEW),NAMEW)+'  ',base),(''.join(axis),'2'),('  '+(t('rd_new') if w==0 else '-'),base)],False)
        else:
            p_=pos(r['wm']); axis[p_]='●'
            room=max(0,COLS-1-(4+NAMEW+2+TLW+2))
            wh=when(r['wm'],r['wt'])
            desc=t('rd_soon')
            if r['wm']>0:
                cands=((t('tl_weekly_model_left',wh=wh,w=leftpct(w),m=mlabel,mp=leftpct(r["mp"])), f'{wh} · {mlabel} {leftpct(r["mp"])}% ◀', wh)
                       if r['flag'] else (t('tl_weekly_left',wh=wh,w=leftpct(w)), f'{wh} · {leftpct(w)}%', wh))
                for cand in cands:
                    desc=cand
                    if dw(cand)<=room: break
            segs=[(' '*4+pad(cut(r['tl'],NAMEW),NAMEW)+'  ',base),(''.join(axis[:p_]),'2'),('●',col),(''.join(axis[p_+1:]),'2')]
            if room>0: segs.append(('  '+cut(desc,room),note_col(r,base)))
            line=finish(segs,False)
        out.append(line)
    out.append('')
    return out

# ── 기본 화면: 계정마다 '쓸 수 있음' 큰 숫자 + 한도 셋 작은 막대 (배치는 아래 '기본 화면 표') ─────────
# 큰 숫자 = 지금 실제로 쓸 수 있는 양 = min(주간, 5시간, 모델) 남은 양(slack). 막는 한도는 그 칸에 ◀.
# 리셋 칸 = 막는 한도가 언제 차는지 하나(24시간 안이면 'N시간 뒤', 넘으면 '요일 HH:MM').
# 추천 이유는 도구 묶음 아래 한 줄. 추천 기준(rate)은 그대로 — 표시만 한다.
# 리셋 시각·남은 시간 눈금이 있는 큰 막대는 'd'(자세히), 7일 리셋 달력은 't' 로 연다.
MODE=os.environ.get('CCP_RENDER_VIEW') or 'simple'
if MODE not in ('simple','detail','cal'): MODE='simple'

def lim_label(k): return {'w':t('lim_weekly'),'s':t('lim_session'),'m':mlabel}[k]
def lim_reset(r,k): return {'w':(r['wm'],r['wt']),'s':(r['sm'],r['stt']),'m':(r['mm'],r['mt'])}[k]
def short_when(m,ts):
    # 24시간 안: '↻4시간' / '↻40분'(상대 시간).  넘으면: '목 17:00'(요일이 날짜보다 짧고, 7일 창 안에서는 겹치지 않는다).
    if m is None: return ''
    if m<=0: return t('soon')
    if m<60: return t('sv_in_m',m=m)
    if m<1440: return t('sv_in_h',h=max(1,int(round(m/60))))
    at=_dt.datetime.now()+_dt.timedelta(minutes=m)
    tm=ts.split(' ')[1] if ts and ' ' in ts else at.strftime('%H:%M')
    return t('sv_wd',wd=weekday(at.weekday()),t=tm)
def num_name(r): return f'{r["i"]}) {r["name"]}' if numbered else r['name']

def rec_why(r):
    # 추천 이유. 기준은 rate=쓸 수 있는 양/리셋까지 시간 — 그중 사람이 바로 납득하는 쪽을 말로 고른다.
    pool=[x for x in rows if x['tool']==r['tool'] and x['grp']==0 and x['slack']>LOW and x['alias_of'] is None]
    if len(pool)<=1: return t('why_only')
    bm=lambda x: x['bm'] if x['bm'] is not None else BIG
    if bm(r)<=min(bm(x) for x in pool) and any(bm(x)>bm(r) for x in pool): return t('why_soonest')
    if r['slack']>=max(x['slack'] for x in pool): return t('why_most')
    return t('why_rate')

def used_up(r):
    # 바닥난 한도들(w·s·m). 둘 이상 바닥나면 가장 늦게 풀리는 것이 지나야 쓸 수 있다.
    return [k for k,v in (('w',r['w']),('s',r['s']),('m',r['mp'])) if v is not None and v>=100]
def freed_at(r,ks):
    # 바닥난 한도들 중 가장 늦은 리셋 (분, 시각).  리셋을 모르는 한도는 셈에서 뺀다.
    known=[lim_reset(r,k) for k in ks if lim_reset(r,k)[0] is not None]
    return max(known,key=lambda x:x[0]) if known else (None,'')
def free_minutes(r):
    # 못 쓰는 계정이 다시 쓸 수 있게 되는 데 남은 분(추천 없음 안내에도 쓴다)
    return freed_at(r,used_up(r) or [r['bk'] or 'w'])[0]
def sess_unreported(r):
    # 5시간 사용량을 모른 채 낸 숫자 = sg(빈칸·추정, claude·codex 모두). '5시간 한도 없음'(ns, API 가 세션 항목을 안 주는
    # claude 계정으로 확정)만 표식을 붙이지 않는다 — 9df3e1b 의 추정/확정 구분을 기본 화면에서도 지킨다.
    return bool(r.get('sg'))

def simple_parts(r):
    """(쓸 수 있는 %, 리셋 칸 글, 덧말 [(글, 색)]).  %가 None 이면 ✕ 줄(조회 못 함) — 그때 리셋 칸 글은 이유."""
    more=[]
    if r['st'] not in ('ok','stale'):
        why=t('keychain_locked') if r['extra']=='keychain-locked' else (t('nologin') if r['st']=='nologin' else t('query_fail'))
        return None,why,more
    if r['slack']<=0:
        # 바닥난 한도가 둘 이상이면 늦게 풀리는 쪽(그때가 돼야 쓸 수 있다)
        out=used_up(r) or [r['bk']]
        m,ts=freed_at(r,out)
        if out==['m']:   # 모델 한도만 바닥 — 다른 모델로는 쓸 수 있다
            other=min(100-(r['w'] or 0),100-(r['s'] or 0))
            if other>0: more.append((t('sv_other_models',n=other),''))
        return 0,short_when(m,ts),more
    m,ts=lim_reset(r,r['bk'])
    return r['slack'],short_when(m,ts),more

def simple_tail(r):
    out=[]
    # 추천 이유는 줄 끝이 아니라 도구 묶음 아래 한 줄(rec_lines) — 줄 끝에 두면 좁은 화면에서 잘려 사라졌다(2026-12-02)
    if not r['is_rec'] and r['grp']==0 and 0<r['slack']<=LOW: out.append((t('sv_low',low=LOW),'33'))
    if cur and r['tool']==cur_tool and (r['name']==cur or any(a['name']==cur for a in r['aliases'])): out.append((t('sv_current'),'1'))
    if r['tool']!='claude' and r['extra']: out.append((r['extra'],'2'))      # codex: 워크스페이스 · 요금제
    return out
def stale_note(r):
    # claude 의 메모 = 낡은 값/추정과 관측 시각. 숫자를 믿어도 되는지가 걸린 말이라 잘리면 따로 한 줄로 낸다.
    return r['extra'] if r['tool']=='claude' and r['extra'] and r['extra']!='keychain-locked' else ""

def alias_tag(r):
    # 같은 계정으로 합쳐진 프로필 번호 — 이름 칸 바로 옆 '(=6)'. 줄 끝 메모는 좁은 화면에서 잘려 사라졌다(2026-12-02).
    if not r['aliases']: return ''
    return ' (='+','.join(str(a['i']) if numbered else a['name'] for a in r['aliases'])+')'
# ── 기본 화면 표 (2026-12-02 사용자: '그래프로도 잘 보이게, Fable·5시간 사용량도 같이') ─────────────
#  ▸ ★ 5) alpha        43%  ────┃━━━━━  62%   ─━━━━━━━┃━  93%   ──────┃━━━  43%◀  목 17:00
# 막대 = 왼쪽 ─ 쓴 양 + 오른쪽 ━ 남은 양. ┃ = 리셋 창에서 흐른 시간(왼쪽→오른쪽, 오른쪽 끝 = 곧 리셋).
# ┃ 가 ━ 위면 리셋 전에 다 못 써서 남고, ─ 위면 속도가 빠르다. 리셋이 지나 추정한 값에는 눈금을 그리지 않는다.
# 큰 숫자 = 쓸 수 있는 양(한도 중 가장 적게 남은 것). 막대·숫자는 남은 양, 색은 남은 양 기준(30 이하 노랑 · 10 이하 빨강).
# 막대는 가는 선(왼쪽 ─ 쓴 양 · 오른쪽 ━ 남은 양) — 굵은 블록 █░ 은 줄끼리 붙어 큰 색 덩어리로 보였고 ░ 빈칸은 어두운 테마에서
# 거의 안 보였다(2026-12-02 실제 화면). 빈칸은 흐린 회색(GREY)이지만 보이게 '2'(dim) 대신 밝은 검정(90).
# 막는 한도는 숫자 굵게 + ◀, 소진은 빨강 '✕ 0%'.
# 선택 줄은 반전 배경 대신 맨 앞 '▸' + 이름 굵게·밑줄 — 반전하면 막대 색이 사라져 회색 덩어리가 됐다. 추천은 ★. 리셋 칸은 막는 한도의 것 하나만 — 5시간 창이 1시간 안에
# 풀리면 그 숫자 뒤에 '↻23분'(막는 한도가 아니어도). codex 는 모델 한도가 없어 Fable 칸이 비어 있다.
LIMS={'claude':('w','s','m'),'codex':('w','s')}
def tool_lims(r): return LIMS.get(r['tool'],('w','s'))
def lim_used(r,k): return {'w':r['w'],'s':r['s'],'m':r['mp']}[k]
def scol(rem):
    if rem is None: return '2'
    if rem<=0: return '1;31'
    if rem<=10: return '31'
    if rem<=30: return '33'
    return '32'
def bold(c): return c if c.startswith('1;') or c=='1' else '1;'+c
GREY='90'        # 빈칸·범례: 흐리지만 어두운 테마에서도 보이는 회색
def sess_soon(r):
    m=r['sm']
    if r['s'] is None or m is None or not (0<m<=60): return ''
    return t('sv_sess_soon',m=m)
def lim_head(k,room):
    full=lim_label(k)
    for c in (t('sv_col_left',k=full),t('sv_col_left_short',k=full),full):
        if dw(c)<=room: return c
    short={'w':t('lim_weekly_short'),'s':t('lim_session_short'),'m':mlabel[:1]}[k]
    return cut(short,room)

def simple_plan(vis):
    # 넓으면 막대 10칸, 80열 안팎은 6칸, 그래도 안 들어가면 막대 없이 숫자만. 머리글은 칸보다 길면 짧은 이름(주·5h·F).
    lims=('w','s','m') if any(r['tool']=='claude' for r in vis) else ('w','s')
    head=2+2+NUMW
    namew=max([NAMEW]+[dw(r['name']+alias_tag(r))+1 for r in vis])   # 표식까지 넣고 한 칸 띄운다(막대와 붙지 않게)
    parts=[simple_parts(r) for r in vis]
    # 리셋 칸(resw)과 덧말('· 다른 모델로는 37%')까지(fullw)의 자리. 막대 폭 단계(10 → 6 → 0)는 리셋 칸만 보고 정하고,
    # 같은 단계 안에서는 덧말까지 들어가는 배치(큰 머리글·간격·↻ 태그를 줄인 것)를 먼저 고른다.
    resw=min(10,max([dw(p[1]) for p in parts if p[0] is not None]+[0]))
    # fullw 에는 꼬리말('BMC 2 · Team · 리셋권 3' 같은 codex 덧말, '15% 이하라 추천 안 함')도 넣는다 — 빼고 셈하면 120열에서도
    # 리셋 칸 뒤 자리가 모자라 codex 덧말이 통째로 빠졌다(2026-12-02 지휘소 실제 화면).
    fullw=min(40,max([dw(p[1]+''.join(' · '+x for x,_ in p[2]))+sum(2+dw(x) for x,_ in simple_tail(r))
                      for r,p in zip(vis,parts) if p[0] is not None]+[0]))
    tagw=max([dw(sess_soon(r)) for r in vis if 's' in tool_lims(r)]+[0])   # '↻23분' 자리(5시간 칸)
    # (막대, 큰 숫자 머리글 full/short/None(큰 숫자 칸 없음), 간격, ↻ 태그, 한도 칸 숫자에 '%')
    plans=[(10,'full',2,1,1),(10,'full',1,1,1),(10,'short',2,1,1),(10,'short',1,1,1),(10,'short',1,0,1),(6,'full',2,1,1),(6,'short',2,1,1),(6,'short',1,1,1),
           (6,'short',1,0,1),(0,'short',1,0,1),(0,'short',1,0,0),(0,None,1,0,0)]
    def shape(barw,big,gap,tags,pct,nw=None):
        bigw={'full':dw(t('sv_col_usable')),'short':4,None:0}[big]
        cw={k:(barw+1 if barw else 0)+(4 if pct else 3)+1+((tagw+1) if (k=='s' and tagw and tags) else 0) for k in lims}
        return bigw,cw,head+(namew if nw is None else nw)+(bigw+gap if bigw else 0)+sum(cw[k]+gap for k in lims)
    # 리셋 칸은 늘 남긴다(2026-12-02 리뷰: 좁은 폭에서 이름을 줄일 때 리셋 칸을 예약하지 않아 통째로 사라졌다).
    # 이름 칸을 먼저 줄인다 — 막대 단계에서는 NAMEW 까지(긴 이름 하나 때문에 막대를 잃지 않게), 숫자만 단계에서는 4 까지.
    # 숫자만 단계에서도 모자라면 한도 칸의 '%' 를, 그다음 큰 숫자 칸(◀ 칸의 숫자와 같다)을 뺀다.
    pick=None
    for bw in (10,6,0):
        tier=[p for p in plans if p[0]==bw]
        minnw=min(namew,NAMEW+1) if bw else min(namew,4)
        pick=(next((p for p in tier if shape(*p)[2]+fullw<=COLS-1),None)
              or next((p for p in tier if shape(*p)[2]+resw<=COLS-1),None)
              or next((p for p in tier if shape(*p,nw=minnw)[2]+resw<=COLS-1),None))
        if pick: break
    pick=pick or plans[-1]
    over=shape(*pick)[2]+resw-(COLS-1)
    if over>0: namew=max(minnw,namew-over)
    barw,big,gap,tags,pct=pick
    bigw,cw,fixed=shape(*pick)
    return dict(lims=lims,head=head,namew=namew,barw=barw,bigw=bigw,gap=gap,cw=cw,tags=bool(tagw and tags),pct=bool(pct),
                bigtitle=t('sv_col_usable') if big=='full' else t('sv_col_usable_short'))

def elapsed(m,window):
    # 창에서 흐른 시간의 비율(0=방금 시작, 1=리셋 직전) — ccp_statusline.elapsed 와 같은 계산(그 모듈은 import 하면
    # 표준입력을 읽어서 가져다 쓰지 못한다). 리셋 시각을 모르거나 이미 지났으면 None.
    if m is None or m<=0 or not window: return None
    return 1.0-max(0.0,min(1.0,m/window))
def tick_at(r,k,bw):
    # 시간 눈금 '┃' 의 칸(왼쪽→오른쪽으로 찬다, 오른쪽 끝 = 곧 리셋). 리셋이 지나 추정한 값이면 그리지 않는다.
    name={'w':'weekly','s':'session','m':'model'}[k]
    if not bw or name in r.get('est',()): return None
    m,win={'w':(r['wm'],r['ww']),'s':(r['sm'],r['sw']),'m':(r['mm'],r['ww'])}[k]
    e=elapsed(m,win)
    return None if e is None else min(bw-1,int(e*bw))     # 상태줄 bar() 와 같은 자리 계산

def lim_cell(r,k,P,dim):
    # 한 칸 = 가는 선 막대 + 숫자 '61%'(4) + 표식(◀/공백) [+ ↻ 태그] + 간격 — [(글, 색)]
    w=P['cw'][k]; bw=P['barw']; g=' '*P['gap']
    if k not in tool_lims(r): return [(' '*w+g,'')]
    u=lim_used(r,k)
    if u is None:
        if k=='s' and sess_unreported(r):        # 추정: 막대 자리 점선 + '?'
            return [(pad(('·'*bw+' ' if bw else '')+rpad('?',4 if P['pct'] else 3),w)+g,GREY)]
        # 확정(5시간 한도 없음 · 모델 미보고): 칸에 맞는 첫 문구
        cands=(['─ '+t('sess_none_short'),'─ '+t('sess_none_tiny')] if k=='s' else [])+['─']
        txt=next((c for c in cands if dw(c)<=w-1),'─')
        return [(pad(txt,w)+g,GREY)]
    rem=max(0,100-u)
    binds=(k==r['bk'])
    col=scol(rem)
    # 소진은 늘 굵은 빨강 — 흐린 줄(주간 소진 등)에서도(2026-12-02 리뷰: dim 이 앞서 '✕' 가 흐림만 됐다)
    if rem<=0: fc=nc='1;31'
    elif dim: fc=nc='2'
    elif binds: fc=col; nc=bold(col)
    else: fc=nc=col
    # 소진은 '✕ 0%', 막는 한도는 '43%◀', 나머지는 '62% '
    if P['pct']: num=('✕ 0%' if rem<=0 else rpad(f'{rem}%',4))+('◀' if (binds and rem>0) else ' ')
    else:        num=(' ✕0' if rem<=0 else rpad(str(rem),3))+('◀' if (binds and rem>0) else ' ')   # 아주 좁을 때
    segs=[]
    if bw:
        f=max(0,min(bw,int(round(rem/100*bw))))
        if rem>0 and f==0: f=1
        # 왼쪽 ─ = 쓴 양, 오른쪽 ━ = 남은 양(2026-12-02 결정 (a)). 시간 눈금 ┃ 는 왼쪽→오른쪽(흐른 시간)이라
        # 눈금이 ━ 위 = 리셋 전에 남는다(먼저 써도 됨), ─ 위 = 속도가 빠르다 — 상태줄 '주 ██░░░┃' 과 같은 방향.
        cells=[('─',GREY if not dim else '2')]*(bw-f)+[('━',fc)]*f
        tk=tick_at(r,k,bw)
        if tk is not None: cells[tk]=(TICK,'2' if dim else TICKC)
        run='';rc=None
        for ch,c in cells+[(' ',GREY if not dim else '2')]:
            if c!=rc and run: segs.append((run,rc)); run=''
            run+=ch; rc=c
        segs.append((run,rc))
    segs.append((num,nc))
    used=(bw+1 if bw else 0)+(5 if P['pct'] else 4)
    tag=sess_soon(r) if (k=='s' and P['tags']) else ''
    if tag: segs.append((' '+tag,GREY)); used+=1+dw(tag)
    segs.append((' '*max(0,w-used)+g,''))
    return segs

def simple_row(r,hl,P):
    base,dim,is_rec=row_style(r)
    pct,rs,more=simple_parts(r)
    numc=(f'{r["i"]})'.rjust(NUMW-1)+' ') if numbered else ''
    tag=alias_tag(r)
    nm=cut(r['name'],max(1,P['namew']-1-dw(tag)))
    # 선택 줄: 맨 앞 '▸' + 이름 굵게·밑줄(반전 배경은 막대 색을 지운다). 추천은 ★.
    lead=[('▸ ' if hl else '  ',bold(base) if hl else base)]
    namesegs=[(nm,(base+';' if base else '')+'1;4' if hl else base),(pad(tag,P['namew']-dw(nm)),base)]
    tail=simple_tail(r)
    if pct is None:
        # 조회 못 한 계정은 막대 없이 한 줄: ✕ 번호) 이름 · 이유
        segs=lead+[('✕ '+numc,base)]+namesegs+[(rs,base)]
    else:
        segs=lead+[(('★ ' if is_rec else '  ')+numc,base)]+namesegs
        if P['bigw']:
            segs.append((rpad(f'{pct}%',P['bigw'])+' '*P['gap'],'1;31' if pct<=0 else (base if dim else bold(scol(pct)))))
        for k in P['lims']: segs+=lim_cell(r,k,P,dim)
        segs.append((rs,base))
        # 덧말('다른 모델로는 37%')은 통째로 들어갈 때만 — 반쯤 잘린 '· 다른 모델로…' 는 읽히지 않는다
        for txt,c in more:
            if sum(vw(x) for x,_ in segs)+dw(' · '+txt)<=COLS-1: segs.append((' · '+txt,base or c))
    if stale_note(r): tail=tail[:1]+[(stale_note(r),'2')]+tail[1:]          # '15% 이하' 바로 뒤
    # 꼬리말은 통째로 들어갈 때만('15…' · '4분 전…' 은 읽히지 않는다). 자리가 모자라면 덜 중요한 것부터 뺀다:
    # [지금 이 창] > codex 덧말(어느 워크스페이스·요금제인지 — 지휘소 실제 화면에서 '15% 이하' 경고에 밀려 사라졌다)
    # > '15% 이하라 추천 안 함'(숫자 색으로도 보인다) > 낡은 값 메모(안 들어가면 아래 알림 줄로 옮긴다).
    def prio(txt):
        if txt==t('sv_current'): return 0
        if r['tool']!='claude' and txt==r['extra']: return 1
        if txt==stale_note(r): return 3
        return 2
    room=COLS-1-sum(vw(x) for x,_ in segs); keep=set(); moved=False
    for k in sorted(range(len(tail)),key=lambda k:prio(tail[k][0])):
        need=2+dw(tail[k][0])
        if need<=room: keep.add(k); room-=need
        elif tail[k][0]==stale_note(r): moved=True
    for k,(txt,c) in enumerate(tail):
        if k in keep: segs.append(('  '+txt,base if (dim and c!='1;32') else c))
    return finish(segs,False),moved

def simple_head(tool,P):
    name=TOOLNAME.get(tool,tool)
    g=' '*P['gap']
    segs=[(pad(cut(' '+name,P['head']+P['namew']),P['head']+P['namew']),'1;36')]
    if P['bigw']: segs.append((rpad(cut(P['bigtitle'],P['bigw']),P['bigw'])+g,'2'))
    for k in P['lims']:
        lab=lim_head(k,P['cw'][k]-1) if k in LIMS.get(tool,('w','s')) else ''
        segs.append((pad(lab,P['cw'][k])+g,'2'))
    room=COLS-1-sum(vw(x) for x,_ in segs)
    segs.append((t('sv_col_reset') if dw(t('sv_col_reset'))<=room else t('sv_col_reset_short'),'2'))
    return finish(segs,False)

def legend_lines(vis,P):
    # 맨 위 범례 한 줄: '━ 남은 양 · ┃ 리셋까지 흐른 시간(오른쪽 끝 = 곧 리셋) · ◀ 막는 한도 · ✕ 소진 · ? 미보고'.
    # 120열은 이대로, 80열은 눈금 설명을 줄인 것, 막대가 없으면(40열) 막대·눈금 없이 표식만. 통째로 들어가는 첫 후보만 —
    # 반쯤 잘린 범례는 읽히지 않는다. 하나도 안 들어가면 빈 줄. ★(추천)은 묶음 아래 '추천 …' 줄이 말한다.
    tail=[t('sv_lg_binds'),t('sv_lg_out')]
    if any(sess_unreported(r) and r['st'] in ('ok','stale') for r in vis): tail.append(t('sv_lg_unrep'))
    cands=([[t('sv_lg_left'),t('sv_lg_tick'),t('sv_lg_pace')]+tail,[t('sv_lg_left'),t('sv_lg_tick_mid'),t('sv_lg_pace')]+tail,
             [t('sv_lg_left'),t('sv_lg_tick_short')]+tail] if P['barw'] else [])+[tail]
    for parts in cands:
        txt='  '+' · '.join(parts)
        if dw(txt)<=COLS-1: return [C(txt,GREY)]
    return ['']

def build_simple(hl_idx,legend=True):
    hr=rows[hl_idx] if hl_idx is not None else None
    if hr is not None and hr['alias_of'] is not None: hr=hr['alias_of']   # 합쳐진 줄을 고르면 대표 줄이 밝아진다
    vis=[r for r in rows if r['alias_of'] is None]
    P=simple_plan(vis)
    unrep=any(sess_unreported(r) and r['st'] in ('ok','stale') for r in vis)
    lines=legend_lines(vis,P) if legend else ['']; notes=[]; curtool=None
    for r in vis:
        if r['tool']!=curtool:
            if curtool is not None: lines+=rec_lines(curtool)
            curtool=r['tool']
            lines.append(simple_head(curtool,P))
        ln,cutoff=simple_row(r,r is hr,P)
        lines.append(ln)
        if cutoff: notes.append(C(cut('    '+cut(r['name'],NAMEW)+' · '+stale_note(r),COLS-1),'2'))
    if curtool is not None: lines+=rec_lines(curtool)
    if unrep: notes.append(C(cut('  '+t('sv_unrep_legend'),COLS-1),'2'))
    return lines+notes+no_rec_lines()

def wrap(text,width,indent,lead=''):
    # 표시 폭 기준 줄 접기. 공백에서 끊고, 공백 없는 긴 덩어리(한·중·일 글)는 글자 단위로 끊는다. 첫 줄은 lead, 둘째 줄부터 indent.
    width-=dw(lead); indent=' '*max(0,dw(indent)-dw(lead))
    out=[]; line=''
    for word in text.split(' '):
        cand=word if not line else line+' '+word
        lim=width-(dw(indent) if out else 0)
        if dw(cand)<=lim: line=cand; continue
        if line: out.append(line); line=''; lim=width-dw(indent)
        while dw(word)>lim:
            k=0
            while k<len(word) and dw(word[:k+1])<=lim: k+=1
            out.append(word[:k]); word=word[k:]; lim=width-dw(indent)
        line=word
    if line: out.append(line)
    return [lead+(indent if i else '')+l for i,l in enumerate(out)]
def rec_lines(tool):
    # 도구 묶음 아래 한 줄: '  추천 5) alpha — 리셋이 가장 먼저라 안 쓰면 버려짐'. 표 줄에는 '▸' 만 남긴다.
    # 이 개편의 핵심이 이유라서 잘리지 않게 — 폭이 모자라면 접는다.
    r=RECS.get(tool)
    if r is None: return []
    return [C(l,'1;32') for l in wrap(t('sv_rec_line',who=num_name(r),why=rec_why(r)),COLS-1,'    ',lead='  ')]


FORCED=False
def build_detail(hl_idx):
    # 'd' 화면: 한도별 막대(그래프) 또는 표('v' 로 바꾼다). 리셋 달력은 't' 로 따로.
    global FORCED
    FORCED=False
    if VIEW=='graph' and PLAN is not None:
        g=with_notices(build_chart(hl_idx))
        if len(g)+2<=ROWS_H: return g
        FORCED=True
    elif VIEW=='graph':
        FORCED=True            # 너무 좁은 터미널 — 차트 폭이 안 나와 표(두 줄 배치)로
    return with_notices(build_table(hl_idx), table=True)
def build(hl_idx):
    if MODE=='detail': return build_detail(hl_idx)
    if MODE=='cal': return ['']+timeline_lines()+build_simple(hl_idx,legend=False)[1:]
    return build_simple(hl_idx)

def with_notices(lines, table=False):
    def append(text):
        chunk=''
        for ch in text:
            if dw(chunk+ch)>COLS-1 and chunk:
                lines.append(C(chunk, '2')); chunk=''
            chunk+=ch
        if chunk: lines.append(C(chunk, '2'))
    # 폭이 좁아 메모 칸이 잘려도 낡음/추정과 관측 시각은 반드시 보인다.
    for r in rows:
        fixed=dw(name_cell(r,r['is_rec']))
        if table and LAYOUT!='two':
            fixed+=sum(dw(text) for text,_ in usage_segs(r,'',True,LAYOUT=='wide'))
        if r['st']=='stale' and (not table or fixed+dw(r['extra'])>COLS-1):
            append('  '+cut(r['name'], NAMEW)+' · '+r['extra'])
        if r['mn'] and r['mt'] and r['mt']!=r['wt']:
            append('  '+cut(r['name'], NAMEW)+' · '+r['mn']+' ↻ '+rst(r['mm'],r['mt'],r['mp']))
    return lines

def write_meta(sel,act=None):
    with open(os.path.join(tmp,'_meta'),'w') as f:
        for r in rows:
            f.write(f'{r["i"]}\t{r["grp"]}\n')
        f.write(f'rec\t{rec["i"] if rec else -1}\n')
        if sel is not None: f.write(f'sel\t{sel}\n')
        # 메뉴 안 관리 동작: act\tadd  /  act\tdel\t<tool>\t<name>  /  act\tedit\t<tool>\t<name>. 실제 작업은 zsh(ccp) 가 한다.
        if act: f.write('act\t'+'\t'.join(act)+'\n')

# ── 대화형 선택 ──────────────────────────────────────────────────────────────
# ↑↓/j/k 이동 · 숫자 키 = 그 번호로 이동 · Enter 실행 · Esc/q 취소.
# 터미널이 아니면(파이프 등) 표만 찍고 끝낸다 — zsh 쪽이 예전 read 프롬프트로 받는다.
def interactive():
    return numbered and tty and os.path.exists('/dev/tty')

if not interactive():
    print('\n'.join(build(None)))
    write_meta(None)
    sys.exit(0)

import termios,tty as ttymod
from ccp_keys import KeyReader   # 한 번에 여러 키가 들어와도(연타·키 반복) 잃지 않는다
hl=rows.index(rec) if rec is not None else 0
NOTICE=None   # 무시된 키에 대한 한 줄 안내. 다음 키를 누르면 사라진다.
if all(r['name']==t('default') for r in rows): NOTICE=t('key_empty')   # 첫 설치: 기본만 있을 때
def fit_keys(items,room):
    # items = [(글 또는 (긴 글, 짧은 글), 버림 순서)]. 순서 0 은 끝까지 남긴다(x 삭제 · q 닫기).
    # 폭이 모자라면 순서가 큰 것(↑↓ 이동 같은 덜 중요한 안내)부터 뺀다 — 뒤에서 잘려 x/q 가 사라지지 않게.
    # 짧은 글이 있는 항목은 제 차례에 빠지지 않고 짧은 글로 바뀌어 남는다.
    items=[([x] if isinstance(x,str) else list(x),o) for x,o in items]
    joined=lambda: ' · '.join(a[0] for a,_ in items)
    while dw(joined())>room and any(o>0 for _,o in items):
        drop=max(o for _,o in items)
        items=[(a[1:],0) if (o==drop and len(a)>1) else (a,o) for a,o in items if not (o==drop and len(a)==1)]
    return cut(joined(),room)
def min_keys(items):
    # 끝까지 남는 안내(순서 0 + 짧은 글)의 폭 — 이마저 안 들어가면 줄 머리(이름)를 줄인다
    return dw(' · '.join((x if isinstance(x,str) else x[-1]) for x,o in items if o==0 or not isinstance(x,str)))
def key_items(text,order):
    # 사전의 안내 문구를 ' · ' 로 나눠 항목마다 버림 순서를 붙인다(네 언어 모두 같은 구분자).
    return list(zip(text.split(' · '),order))
def target_line(k):
    r=rows[k]
    if MODE=='simple' and not NOTICE:
        # 기본 화면의 맨 아래 한 줄 = 범례 겸 키 안내. 엔터가 무엇을 여는지부터.
        # 엔터 · d · t · ↑↓ · a · e · x · q
        items=key_items(t('sv_keys',rec=f'{r["i"]}) {r["name"]}'),(2,3,3,6,5,4,0,0))
        items[0]=((items[0][0],t('sv_keys',rec=f'{r["i"]})').split(' · ')[0]),2)   # 좁으면 이름 없이 번호만
        return C('  '+fit_keys(items,COLS-3),'2')
    head=f'  ▶ {r["i"]}) {r["name"]}  '
    if NOTICE: return C(head,"1")+C(cut(NOTICE,COLS-1-dw(head)),'1;33')
    if MODE=='cal':
        # 달력: 이 화면 이름과 돌아가는 법은 한 번만, 그다음 다른 키. 'd 자세히' 는 기본 화면 안내에서 가져온다.
        other='d '+t('sv_view_detail')
    else:
        other=(t('key_narrow') if PLAN is None else t('key_forced')) if FORCED else (t('key_table') if VIEW=='graph' else t('key_graph'))
    view,kk=(t('sv_view_cal'),'t') if MODE=='cal' else (t('sv_view_detail'),'d')
    # 돌아가는 법 · Enter · ↑↓ · 숫자 · {other} · a · e · x · Esc/q
    items=[((t('sv_keys_back',view=view,k=kk),t('sv_keys_back_short',k=kk)),3)]+key_items(t('key_help',other=other),(2,6,7,1,5,4,0,0))
    items[-1]=((items[-1][0],t('sv_keys',rec='').split(' · ')[-1]),1)   # 아주 좁으면 'Esc/q 취소' → 'q 닫기'
    if dw(head)+min_keys(items)>COLS-1:
        room=COLS-1-min_keys(items)-dw(f'  ▶ {r["i"]}) ')-2
        head=f'  ▶ {r["i"]}) '+(cut(r['name'],room)+'  ' if room>=2 else ' ')   # 그래도 모자라면 번호만
    return C(head,"1")+C(fit_keys(items,COLS-1-dw(head)),'2')
def step(k,d):
    # 위아래 이동. 기본 화면·달력에서는 합쳐진 줄(같은 계정)을 건너뛴다.
    for _ in range(len(rows)):
        k=(k+d)%len(rows)
        if MODE=='detail' or rows[k]['alias_of'] is None: return k
    return k
def redraw_all(n):
    # 줄 수가 달라지므로 이전 블록을 지우고 다시 그린다
    sys.stdout.write(f'\033[{n}A'+'\r\033[J'); sys.stdout.flush()
    return draw(hl,True)
def draw(k,first):
    lines=build(k)+[target_line(k)]
    out=sys.stdout
    if not first: out.write(f'\033[{len(lines)}A')
    for ln in lines: out.write('\r\033[2K'+ln+'\n')
    out.flush()
    return len(lines)

fd=os.open('/dev/tty',os.O_RDWR)
old=termios.tcgetattr(fd)
sel=-1; act=None
DEFAULT_NAME=t('default')
try:
    ttymod.setcbreak(fd)            # setraw 는 OPOST 까지 꺼서 출력 줄바꿈이 깨진다
    sys.stdout.write('\033[?25l'); n=draw(hl,True)
    keys=KeyReader(fd)
    while True:
        ch=keys.next()
        NOTICE=None
        if ch in ('esc','q','Q','\x03','\x04','eof'): break   # 단독 Esc/q = 취소
        elif ch=='up' or ch in ('k','K'): hl=step(hl,-1)
        elif ch=='down' or ch in ('j','J'): hl=step(hl,1)
        elif ch=='other': continue
        elif ch=='enter': sel=rows[hl]['i']; break
        elif ch in ('a','A'): act=('add',); break
        elif ch in ('e','E','x','X'):
            # 삭제는 x — d 는 '자세히'(2026-12-02). 파이프 모드의 'd N' 줄 입력은 zsh 쪽에서 그대로 삭제다.
            if rows[hl]['name']==DEFAULT_NAME:                 # 기본 프로필은 이름을 바꾸거나 지울 수 없다 — 이유를 보여 준다
                NOTICE=t('key_locked'); n=draw(hl,False); continue
            act=('edit' if ch in ('e','E') else 'del', rows[hl]['tool'], rows[hl]['name']); break
        elif ch in ('d','D','t','T'):
            want='detail' if ch in ('d','D') else 'cal'
            MODE='simple' if MODE==want else want            # 같은 키를 다시 누르면 기본 화면
            n=redraw_all(n); continue
        elif ch in ('v','V'):
            VIEW='table' if VIEW=='graph' else 'graph'
            try:
                os.makedirs(os.path.dirname(VIEWF),exist_ok=True); open(VIEWF,'w').write(VIEW)
            except Exception: pass
            MODE='detail'                                    # 그래프/표는 자세히 화면의 두 모양이다
            n=redraw_all(n); continue
        elif len(ch)==1 and ch.isdigit():
            k=next((k for k,r in enumerate(rows) if r['i']==int(ch)),None)
            if k is None: continue
            hl=k
        else: continue
        n=draw(hl,False)
except KeyboardInterrupt:
    sel=-1
finally:
    termios.tcsetattr(fd,termios.TCSADRAIN,old)
    sys.stdout.write('\033[?25h'); sys.stdout.flush()
    os.close(fd)
write_meta(sel,act)
