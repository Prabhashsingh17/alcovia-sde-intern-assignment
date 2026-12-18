import json
from pathlib import Path
import re
import pytest
from fastapi.testclient import TestClient
from app.main import create_app

@pytest.fixture
def client(tmp_path):
    # Deliberately invented fixtures, not original Alcovia data.
    def student(s,p): return dict(student_id=s,name='Alex',grade=8,coach_id='C1',parent_ids=[p],status='active',phone='SECRET')
    def session(sid,student,start): return dict(session_id=sid,student_id=student,type='mentor',mentor_name='Mentor',mentor_id='M1',start=start,duration_min=45,status='scheduled',internal_note='SECRET')
    data=dict(students=[student('A','P1'),student('B','P2')],parents=[dict(parent_id='P1',student_ids=['A']),dict(parent_id='P2',student_ids=['B'])],coaches=[dict(coach_id='C1',student_ids=['A','B'])],roadmaps=[dict(student_id='A',updated_at='2026-12-01',goals=[])],sessions=[session('S1','A','2026-12-22T18:00:00+05:30'),session('S2','B','2026-12-23T18:00:00+05:30')],progress_logs=[dict(log_id='L1',student_id='a',date='17/12/2026',text='Done')],meta=dict(now='2026-12-21T10:00:00+05:30',timezone='Asia/Kolkata'),faqs=[dict(faq_id='old',question='How do I reschedule a session?',answer='at least 24 hours; up to 2 sessions a month',updated_at='2025-01-01',audience='all'),dict(faq_id='new',question='How do I reschedule a session?',answer='at least 12 hours; up to 3 sessions a month',updated_at='2026-01-01',audience='all'),dict(faq_id='private',question='Escalation SLA',answer='SECRET',updated_at='2026-01-01',audience='internal')])
    for k,v in data.items(): (tmp_path/f'{k}.json').write_text(json.dumps(v))
    return TestClient(create_app(tmp_path,tmp_path/'log.jsonl'))
def call(c,t,args=None,who='A',role='teen'):
    return c.post('/tools/'+t,json=dict(caller_id=who,role=role,args=args or {})).json()
@pytest.mark.parametrize('tool,args',[('get_roadmap',{'student_id':'B'}),('list_sessions',{'student_id':'B'}),('get_progress',{'student_id':'B'}),('log_feedback',{'student_id':'B','text':'x'}),('escalate_to_coach',{'student_id':'B','reason':'x','summary':'x'}),('reschedule_session',{'session_id':'S2','new_datetime':'2026-12-24T10:00:00+05:30'})])
def test_privacy(client,tool,args): assert call(client,tool,args)['error']['code']=='forbidden'
def test_scope(client):
    assert [s['student_id'] for s in call(client,'list_students',who='P1',role='parent')['data']['students']]==['A']
    assert len(call(client,'list_students',who='C1',role='coach')['data']['students'])==2
    assert 'SECRET' not in str(call(client,'list_students'))
def test_spoof(client): assert call(client,'list_students',who='P1')['error']['code']=='forbidden'
def test_sessions(client): assert 'SECRET' not in str(call(client,'list_sessions',{'student_id':'A'}))
def test_progress(client): assert call(client,'get_progress',{'student_id':'A','from':'2026-12-17','to':'2026-12-17'})['data']['entries'][0]['date']=='2026-12-17'
def test_roadmap(client): assert call(client,'get_roadmap',{'student_id':'A'})['data']['goals']==[]
def test_faq(client):
    assert call(client,'search_faqs',{'query':'reschedule session'})['data']['results'][0]['faq_id']=='new'
    assert call(client,'search_faqs',{'query':'escalation SLA'})['data']['results']==[]
    assert call(client,'search_faqs',{'query':'escalation SLA'},'C1','coach')['data']['results'][0]['faq_id']=='private'
def move(c,time): return call(c,'reschedule_session',dict(session_id='S1',new_datetime=time))
@pytest.mark.parametrize('time',['2026-12-23T18:15:00+05:30','2026-12-30T10:00:00+05:30','2027-01-03T10:00:00+05:30','2026-12-20T10:00:00+05:30','2026-12-24T10:00:00','bad'])
def test_rejected_move(client,time):
    assert not move(client,time)['ok']; assert not client.app.state.store.actions

def test_quota_reset(client):
    for hour in (10,11,12): assert move(client,f'2026-12-24T{hour}:00:00+05:30')['ok']
    assert not move(client,'2026-12-24T13:00:00+05:30')['ok']
    assert call(client,'list_sessions',{'student_id':'A'})['data']['sessions'][0]['start']=='2026-12-24T12:00:00+05:30'
    assert client.post('/reset').json()['ok']; assert not client.app.state.store.actions
    assert call(client,'list_sessions',{'student_id':'A'})['data']['sessions'][0]['start']=='2026-12-22T18:00:00+05:30'
def test_actions(client):
    assert call(client,'log_feedback',{'student_id':'A','text':'x\ny'})['ok']
    assert call(client,'escalate_to_coach',{'student_id':'A','reason':'help','summary':'x'})['data']['task']['coach_id']=='C1'
    assert len([json.loads(x) for x in client.app.state.store.log.read_text().splitlines()])==2

def test_registry(client):
    registry = client.get('/tools').json()
    assert [item['name'] for item in registry] == [
        'list_students', 'get_roadmap', 'list_sessions', 'get_progress',
        'search_faqs', 'reschedule_session', 'escalate_to_coach', 'log_feedback',
    ]
    assert all(item['parameters']['type'] == 'object' for item in registry)

def test_validation(client): assert not call(client,'list_students',{'private':True})['ok']

def test_original_contracts(tmp_path):
    root=Path(__file__).resolve().parents[1]/'data'
    if not (root/'sample_calls.json').exists(): pytest.skip('Original data not downloaded')
    c=TestClient(create_app(root,tmp_path/'log.jsonl'))
    seen_ids=set()
    for sample in json.loads((root/'sample_calls.json').read_text(), object_pairs_hook=dict):
        c.post('/reset')
        tool=sample['tool']
        actual=c.post('/tools/'+tool,json=sample['request']).json()
        expected=json.loads(json.dumps(sample['response']))
        assert actual['ok']==expected['ok'],tool
        if tool=='search_faqs':
            assert actual['data']['results'],tool
            assert actual['data']['results'][0]==expected['data']['results'][0],tool
            continue
        if 'task' in expected.get('data',{}):
            task=actual['data']['task']
            assert re.fullmatch(r'T-\d{4}',task['task_id'])
            assert task['task_id'] not in seen_ids
            seen_ids.add(task['task_id'])
            expected['data']['task']['task_id']=task['task_id']
        if 'feedback' in expected.get('data',{}):
            feedback=actual['data']['feedback']
            assert re.fullmatch(r'FB-\d{4}',feedback['feedback_id'])
            assert feedback['feedback_id'] not in seen_ids
            seen_ids.add(feedback['feedback_id'])
            expected['data']['feedback']['feedback_id']=feedback['feedback_id']
        assert actual==expected,tool

def test_scheduled_session_s016_is_reschedulable(tmp_path):
    root = Path(__file__).resolve().parents[1] / 'data'
    c = TestClient(create_app(root, tmp_path / 's016-actions.jsonl'))
    result = call(c, 'reschedule_session', {
        'session_id': 'S016',
        'new_datetime': '2027-01-12T16:00:00+05:30',
    }, 'P001', 'parent')
    assert result['ok']
    assert result['data']['session']['session_id'] == 'S016'
    assert result['data']['session']['start'] == '2027-01-12T16:00:00+05:30'

def test_same_mentor_scheduling_conflict(client):
    result = move(client, '2026-12-23T18:00:00+05:30')
    assert not result['ok']
    assert result['error']['message'] == 'Requested time unavailable.'

def test_same_student_scheduling_conflict(client):
    st = client.app.state.store
    st.data['sessions'].append({
        'session_id': 'S3', 'student_id': 'A', 'mentor_id': 'M2',
        'mentor_name': 'Other Mentor', 'type': 'mentor_1on1',
        'start': '2026-12-24T10:00:00+05:30', 'duration_min': 45,
        'status': 'scheduled', 'summary_for_family': '', 'internal_note': '',
    })
    result = move(client, '2026-12-24T10:00:00+05:30')
    assert not result['ok']
    assert result['error']['message'] == 'Requested time unavailable.'

@pytest.mark.parametrize('offset,allowed',[(0,True),(-1,False)])
def test_notice_boundary(client,offset,allowed):
    from datetime import timedelta
    st=client.app.state.store
    st.data['sessions'][0]['start']=(st.now+timedelta(hours=12,seconds=offset)).isoformat()
    assert move(client,'2026-12-24T10:00:00+05:30')['ok'] is allowed

def test_concurrent_quota(client):
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=4) as pool:
        results=list(pool.map(lambda h:move(client,f'2026-12-24T{h}:00:00+05:30'),[10,11,12,13]))
    assert sum(r['ok'] for r in results)==3

def test_back_to_back(client):
    assert move(client,'2026-12-23T18:45:00+05:30')['ok']

def test_caller_role_mismatch(client):
    assert call(client,'list_students',who='P1',role='teen')['error']['code']=='forbidden'
    assert call(client,'list_students',who='A',role='coach')['error']['code']=='forbidden'

def test_missing_roadmap_original_data(tmp_path):
    c=TestClient(create_app(Path(__file__).resolve().parents[1]/'data',tmp_path/'log.jsonl'))
    result=c.post('/tools/get_roadmap',json={'caller_id':'P001','role':'parent','args':{'student_id':'ST999'}}).json()
    assert result['error']['code']=='forbidden'

def test_multiple_children_parent_scope(client):
    st=client.app.state.store
    st.data['parents'][0]['student_ids'].append('B')
    st.data['students'][1]['parent_ids'].append('P1')
    result=call(client,'list_students',who='P1',role='parent')
    assert result['ok']
    assert {s['student_id'] for s in result['data']['students']}=={'A','B'}

@pytest.mark.parametrize('date_text,ok_expected',[
    ('2026-12-29T10:00:00+05:30',True),
    ('2026-12-30T00:00:00+05:30',False),
    ('2027-01-03T23:59:00+05:30',False),
    ('2027-01-04T00:00:00+05:30',True),
])
def test_winter_break_boundaries(client,date_text,ok_expected):
    assert move(client,date_text)['ok'] is ok_expected

def test_empty_and_irrelevant_faq_search(client):
    assert call(client,'search_faqs',{'query':'zzzzzz impossible'})['data']['results']==[]

def test_failed_action_does_not_modify_or_log(client):
    before=json.dumps(client.app.state.store.data['sessions'],sort_keys=True)
    result=move(client,'2026-12-30T10:00:00+05:30')
    after=json.dumps(client.app.state.store.data['sessions'],sort_keys=True)
    assert not result['ok']
    assert before==after
    assert client.app.state.store.actions==[]
    assert client.app.state.store.log.read_text()==''

def test_reset_clears_log_file(client):
    assert call(client,'log_feedback',{'student_id':'A','text':'reset test'})['ok']
    assert client.app.state.store.log.read_text().strip()
    assert client.post('/reset').json()=={'ok':True,'data':{'reset':True}}
    assert client.app.state.store.log.read_text()==''
    assert client.app.state.store.actions==[]

def test_action_log_jsonl_format_and_contents(client):
    assert call(client,'escalate_to_coach',{'student_id':'A','reason':'mentor_change','summary':'Need review'})['ok']
    rows=[json.loads(line) for line in client.app.state.store.log.read_text().splitlines()]
    assert len(rows)==1
    assert set(rows[0])=={'tool','caller_id','role','student_id','timestamp','payload'}
    assert rows[0]['tool']=='escalate_to_coach'

def test_ambiguous_name_scope(client):
    st=client.app.state.store
    st.data['students'][1]['name']='Alex'
    result=call(client,'list_students',who='C1',role='coach',args={'name':'Alex'})
    assert len(result['data']['students'])==2
