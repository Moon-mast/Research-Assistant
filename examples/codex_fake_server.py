"""Deterministic stdio fixture, no real credentials, commands or network."""
import base64,copy,json,sys,threading,time,uuid
lock=threading.Lock();threads={};stops={};requests={}
def send(data):
 with lock:print(json.dumps(data),flush=True)
def notice(method,params):send({'method':method,'params':params})
def run_turn(tid,turn,text):
 stop=stops[tid]
 notice('turn/started',{'threadId':tid,'turn':{'id':turn,'status':'inProgress'}})
 notice('turn/plan/updated',{'threadId':tid,'plan':[{'step':'Verify fixture behavior','status':'inProgress'}]})
 if 'approval' in text:
  event=threading.Event();req='req-'+turn;requests[req]=event
  send({'id':req,'method':'item/commandExecution/requestApproval','params':{'threadId':tid,'turnId':turn,'itemId':'cmd-'+turn,'command':'echo approved','cwd':threads[tid]['cwd']}})
  while not event.wait(.02) and not stop.is_set():pass
 if 'slow' in text:
  for _ in range(100):
   if stop.wait(.01):break
 item={'id':'msg-'+turn,'type':'agentMessage','text':'','phase':'final_answer'}
 notice('item/started',{'threadId':tid,'item':item})
 answer='Fixture answer: '+text
 for part in [answer[:10],answer[10:]]:
  if stop.is_set():break
  notice('item/agentMessage/delta',{'threadId':tid,'itemId':item['id'],'delta':part});time.sleep(.02)
 status='interrupted' if stop.is_set() else 'completed'
 if status=='completed':
  item['text']=answer;threads[tid]['turns'].append({'id':turn,'status':'completed','items':[copy.deepcopy(item)]})
  notice('item/completed',{'threadId':tid,'item':item})
  notice('thread/tokenUsage/updated',{'threadId':tid,'tokenUsage':{'total':{'totalTokens':42}}})
 notice('turn/completed',{'threadId':tid,'turn':{'id':turn,'status':status,'error':None}})
for line in sys.stdin:
 try:
  m=json.loads(line)
  if 'method' not in m:
   if str(m.get('id')) in requests:
    requests[str(m['id'])].set();notice('serverRequest/resolved',{'requestId':m['id']})
   continue
  method=m['method'];p=m.get('params',{});result={}
  if method=='initialized':continue
  if method=='initialize':result={'userAgent':'fixture-codex','codexHome':'isolated'}
  elif method=='account/read':result={'account':None,'requiresOpenaiAuth':True}
  elif method=='model/list':result={'data':[{'id':'fixture-model','model':'fixture-model','displayName':'Fixture'}]}
  elif method=='thread/start':
   tid=str(uuid.uuid4());threads[tid]={'id':tid,'cwd':p.get('cwd'),'turns':[]};result={'thread':copy.deepcopy(threads[tid])}
  elif method=='thread/resume':result={'thread':copy.deepcopy(threads[p['threadId']])}
  elif method=='thread/fork':
   tid=str(uuid.uuid4());threads[tid]=copy.deepcopy(threads[p['threadId']]);threads[tid]['id']=tid;result={'thread':copy.deepcopy(threads[tid])}
  elif method=='thread/read':result={'thread':copy.deepcopy(threads[p['threadId']])}
  elif method=='turn/start':
   tid=p['threadId'];turn=uuid.uuid4().hex;stops[tid]=threading.Event();result={'turn':{'id':turn,'status':'inProgress'}}
   send({'id':m['id'],'result':result});threading.Thread(target=run_turn,args=(tid,turn,p['input'][0]['text']),daemon=True).start();continue
  elif method=='turn/interrupt':stops[p['threadId']].set()
  elif method=='command/exec':
   notice('command/exec/outputDelta',{'processId':p['processId'],'stream':'stdout','capReached':False,'deltaBase64':base64.b64encode(b'terminal fixture\n').decode()});result={'exitCode':0,'stdout':'','stderr':''}
  elif method in ('thread/archive','thread/unarchive','thread/name/set','skills/extraRoots/set','turn/steer','command/exec/write','command/exec/terminate','account/logout','config/value/write','config/mcpServer/reload'):pass
  elif method in ('skills/list','hooks/list','plugin/list','app/list','mcpServerStatus/list'):result={'data':[]}
  elif method.startswith('thread/goal/'):result={'goal':p}
  elif method=='account/login/start':result={'type':p['type']}
  else:send({'id':m.get('id'),'error':{'code':-32601,'message':'fixture does not implement '+method}});continue
  if 'id' in m:send({'id':m['id'],'result':result})
 except Exception as e:send({'id':m.get('id'),'error':{'code':-1,'message':str(e)}})
