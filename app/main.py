import json, re, os
from pathlib import Path
from datetime import datetime, date, timedelta
from threading import RLock
from zoneinfo import ZoneInfo
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from typing import Literal

ROOT = Path(__file__).resolve().parents[1]
class Error(Exception):
    def __init__(self, code, message): self.code, self.message = code, message

def fail(code, message): raise Error(code, message)
def norm(s): return ' '.join(s.casefold().split())
def ident(s): return s.strip().upper()
def pick(r, *keys): return {k:r.get(k) for k in keys}
def dt(s):
    try:
        v=datetime.fromisoformat(s.replace('Z','+00:00'))
        if v.utcoffset() is None: raise ValueError()
        return v
    except (ValueError, TypeError): fail('invalid_request','Timezone-aware timestamp required.')
def day(s):
    for fmt in ('%Y-%m-%d','%d/%m/%Y'):
        try: return datetime.strptime(s,fmt).date()
        except ValueError: pass
    fail('invalid_request','Invalid date.')
def overlap(a,b,c,d): return a<d and c<b
class Strict(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True,str_strip_whitespace=True)
class Request(Strict):
    caller_id:str=Field(min_length=1)
    role:Literal['teen','parent','coach']
    args:dict
class ListArgs(Strict): name:str|None=None
class Student(Strict): student_id:str=Field(min_length=1)
class Sessions(Student): status:Literal['upcoming','past']|None=None
class Progress(Student):
    from_date:str|None=Field(None,alias='from')
    to_date:str|None=Field(None,alias='to')
class FAQ(Strict): query:str=Field(min_length=1)
class Move(Strict):
    session_id:str=Field(min_length=1)
    new_datetime:str=Field(min_length=1)
class Escalate(Student):
    reason:str=Field(min_length=1)
    summary:str=Field(min_length=1)
class Feedback(Student): text:str=Field(min_length=1)
SCHEMAS=dict(zip(('list_students','get_roadmap','list_sessions','get_progress','search_faqs','reschedule_session','escalate_to_coach','log_feedback'),(ListArgs,Student,Sessions,Progress,FAQ,Move,Escalate,Feedback)))
DESCRIPTIONS=[ 'List only authorized students; optionally filter by name. Clarify multiple matches before choosing.', 'Get goals and milestones for a known authorized student ID; never invent missing goals.', 'List sessions chronologically; upcoming means future scheduled sessions, past means historical sessions.', 'Get progress for an authorized student; inclusive optional from/to dates in YYYY-MM-DD.', 'Search current permitted programme policies; empty results mean no supported answer.', 'ACTION: confirm session ID and timezone-aware new time before moving; policy and conflicts may prevent it.', 'ACTION: create a task for the assigned coach with reason and accurate summary; no notification is sent.', 'ACTION: record actual user feedback for an authorized student; no notification is sent.']
class Store:
    def __init__(self, path, log): self.path,self.log,self.lock=Path(path),Path(log),RLock(); self.reset()
    def reset(self):
        with self.lock:
            self.data={k:json.loads((self.path/f'{k}.json').read_text(encoding='utf8')) for k in ('students','parents','coaches','roadmaps','sessions','progress_logs','faqs','meta')}
            self.log.write_text('',encoding='utf8'); self.actions=[]
    @property
    def now(self): return dt(self.data['meta']['now'])
    def append(self, tool, req, sid, payload):
        row=dict(tool=tool,caller_id=req.caller_id,role=req.role,student_id=sid,timestamp=self.now.isoformat(),payload=payload)
        with self.log.open('a',encoding='utf8') as f: f.write(json.dumps(row)+'\n'); f.flush(); os.fsync(f.fileno())
        self.actions.append(row)
    def scope(self, req):
        cid=ident(req.caller_id); role=req.role
        students={ident(s['student_id']):s for s in self.data['students']}
        if role=='teen':
            if cid not in students: fail('forbidden','Invalid identity.')
            return {cid}
        records=[r for r in self.data['parents' if role=='parent' else 'coaches'] if ident(r[role+'_id'])==cid]
        if len(records)!=1: fail('forbidden','Invalid identity.')
        return {sid for raw in records[0]['student_ids'] if (sid:=ident(raw)) in students and (cid in map(ident,students[sid].get('parent_ids',[])) if role=='parent' else ident(students[sid]['coach_id'])==cid)}
    def latest(self,role):
        groups={}
        for f in self.data['faqs']:
            if f.get('audience')!='all' and not (role=='coach' and f.get('audience')=='internal'): continue
            key=norm(f['question']).rstrip('?')
            if key not in groups or day(f['updated_at'])>day(groups[key]['updated_at']): groups[key]=f
        return list(groups.values())

def public_session(s): return dict(pick(s,'session_id','student_id','type','mentor_name','start','duration_min','status'),summary=s.get('summary_for_family') or None)
def tokens(s):
    stop=set('a an the is are how what when where why do does can could i my we our you your to of for in on it be get there and with me much'.split())
    synonyms={'rescheduling':'reschedule','move':'reschedule','sessions':'session','refunds':'refund','duration':'long','length':'long','mentors':'mentor','fees':'payment','payments':'payment','reports':'report','workshops':'workshop','paused':'pause'}
    return {synonyms.get(w,w) for w in re.findall(r'[a-z0-9]+',norm(s)) if w not in stop}

def execute(st,req,tool,a):
    scope=st.scope(req); d=st.data
    def authorize(raw):
        sid=ident(raw)
        if sid not in scope: fail('forbidden','Student access denied.')
        return sid
    if tool=='list_students':
        rows=[dict(pick(s,'student_id','name','grade','coach_id','status'),name=s['name'].strip()) for s in d['students'] if ident(s['student_id']) in scope and norm(a.name or '') in norm(s['name'])]
        return {'students':sorted(rows,key=lambda s:s['student_id'])}
    if tool=='search_faqs':
        q=tokens(a.query); ranked=[]
        for f in st.latest(req.role):
            t=tokens(f['question']); ans=tokens(f['answer']); common=q&t
            if not common or len(q&(t|ans))*2<len(q): continue
            score=5*len(common)+len(q&ans)+50*(q==t)+100*(norm(a.query).rstrip('?')==norm(f['question']).rstrip('?'))
            ranked.append((score,f))
        ranked.sort(key=lambda x:(-x[0],-day(x[1]['updated_at']).toordinal(),x[1]['faq_id']))
        return {'results':[pick(f,'faq_id','question','answer','updated_at') for score,f in ranked[:5] if score>=ranked[0][0]*.4]}
    if tool=='reschedule_session':
        matches=[s for s in d['sessions'] if ident(s['session_id'])==ident(a.session_id)]
        if not matches: fail('not_found','Session unavailable.')
        for s in matches: authorize(s['student_id'])
        s=matches[0]; sid=ident(s['student_id'])
        if any(x!=s for x in matches): fail('needs_clarification','Conflicting session records.')
        student=next(x for x in d['students'] if ident(x['student_id'])==sid)
        old,new=dt(s['start']),dt(a.new_datetime)
        if student['status']!='active' or s['status']!='scheduled' or old<=st.now or new<=st.now or old==new: fail('invalid_request','Session cannot be moved.')
        policy=next((f for f in st.latest('teen') if norm(f['question'])=='how do i reschedule a session?'),None)
        if not policy: fail('invalid_request','Policy unavailable.')
        notice=re.search(r'at least (\d+) hours',policy['answer']); limit=re.search(r'up to (\d+) sessions a month',policy['answer'])
        if not notice or not limit: fail('invalid_request','Policy unclear.')
        if old-st.now<timedelta(hours=int(notice[1])): fail('invalid_request','Insufficient notice.')
        tz=ZoneInfo(d['meta']['timezone']); now=st.now.astimezone(tz)
        count=sum(x['tool']==tool and x['student_id']==sid and dt(x['timestamp']).astimezone(tz).strftime('%Y-%m')==now.strftime('%Y-%m') for x in st.actions)
        if count>=int(limit[1]): fail('invalid_request','Monthly limit reached.')
        end=new+timedelta(minutes=s['duration_min']); local=new.astimezone(tz)
        for year in range(local.year-1,end.astimezone(tz).year+1):
            if overlap(new,end,datetime(year,12,30,tzinfo=tz),datetime(year+1,1,4,tzinfo=tz)): fail('invalid_request','Winter break.')
        for other in d['sessions']:
            if ident(other['session_id'])==ident(s['session_id']) or other['status']!='scheduled': continue
            if ident(other['student_id'])!=sid and other['mentor_id']!=s['mentor_id']: continue
            start=dt(other['start'])
            if overlap(new,end,start,start+timedelta(minutes=other['duration_min'])): fail('invalid_request','Requested time unavailable.')
        st.append(tool,req,sid,dict(session_id=s['session_id'],old_datetime=s['start'],new_datetime=new.isoformat()))
        for item in matches: item['start']=new.isoformat()
        return {'session':public_session(s)}
    sid=authorize(a.student_id)
    if tool=='get_roadmap':
        r=next((r for r in d['roadmaps'] if ident(r['student_id'])==sid),None)
        if r is None: fail('not_found','Roadmap unavailable.')
        return dict(student_id=sid,updated_at=r['updated_at'],goals=[dict(pick(g,'goal_id','title'),milestones=[pick(m,'milestone_id','title','status','due_date') for m in g['milestones']]) for g in r['goals']])
    if tool=='list_sessions':
        seen={}
        for s in d['sessions']:
            if ident(s['student_id'])!=sid: continue
            key=ident(s['session_id'])
            if key in seen and seen[key]!=s: fail('needs_clarification','Conflicting session records.')
            seen[key]=s
        rows=[public_session(s) for s in seen.values() if a.status is None or (a.status=='past' and dt(s['start'])<st.now) or (a.status=='upcoming' and dt(s['start'])>=st.now and s['status']=='scheduled')]
        return {'sessions':sorted(rows,key=lambda s:(dt(s['start']),s['session_id']))}
    if tool=='get_progress':
        lo=day(a.from_date) if a.from_date else date.min; hi=day(a.to_date) if a.to_date else date.max
        if lo>hi: fail('invalid_request','Reversed date range.')
        rows=[dict(pick(r,'log_id','text'),student_id=sid,date=day(r['date']).isoformat()) for r in d['progress_logs'] if ident(r['student_id'])==sid and lo<=day(r['date'])<=hi]
        return {'entries':sorted(rows,key=lambda r:(r['date'],r['log_id']))}
    if tool=='escalate_to_coach':
        student=next(s for s in d['students'] if ident(s['student_id'])==sid)
        coach=student['coach_id']
        if not any(c['coach_id']==coach for c in d['coaches']): fail('not_found','Coach unavailable.')
        row=dict(task_id=f'T-{len(st.actions)+1:04d}',student_id=sid,coach_id=coach,reason=a.reason)
        st.append(tool,req,sid,dict(row,summary=a.summary)); return {'task':row}
    row=dict(feedback_id=f'FB-{len(st.actions)+1:04d}',student_id=sid)
    st.append(tool,req,sid,dict(row,text=a.text)); return {'feedback':row}

def create_app(data_dir=ROOT/'data', log=ROOT/'actions_log.jsonl'):
    app=FastAPI(
        title='Alcovia Student Mentoring Assistant',
        description='Trusted-caller tool layer for the Alcovia SDE Intern assignment. HTTP 200 is used for application responses; application-level `ok: false` indicates a policy or request error.',
        version='1.0.0',
    ); st=Store(data_dir,log); app.state.store=st
    def error(code,message): return {'ok':False,'error':{'code':code,'message':message}}
    @app.exception_handler(RequestValidationError)
    async def invalid(request,exc):
        from fastapi.responses import JSONResponse
        return JSONResponse(error('invalid_request','Invalid request.'),status_code=200)
    @app.get('/tools',tags=['tools'],summary='List available tools')
    def registry(): return [dict(name=k,description=desc,parameters=v.model_json_schema(by_alias=True)) for (k,v),desc in zip(SCHEMAS.items(),DESCRIPTIONS)]
    @app.post('/reset',tags=['system'],summary='Reset dataset and action state')
    def reset(): st.reset(); return {'ok':True,'data':{'reset':True}}
    @app.post('/tools/{tool}',tags=['tools'],summary='Execute an Alcovia tool')
    def call(tool:str,req:Request):
        try:
            with st.lock:
                st.scope(req)
                if tool not in SCHEMAS: fail('not_found','Unknown tool.')
                return {'ok':True,'data':execute(st,req,tool,SCHEMAS[tool].model_validate(req.args))}
        except Error as e: return error(e.code,e.message)
        except ValidationError: return error('invalid_request','Invalid arguments.')
    return app
