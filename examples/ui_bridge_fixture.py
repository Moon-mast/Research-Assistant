"""Isolated local fixture for browser acceptance tests; never uses real credentials."""
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import base64
import time
from contextlib import ExitStack
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'examples')]
(ROOT/'build').mkdir(exist_ok=True)
TEMP=tempfile.TemporaryDirectory(dir=ROOT/'build')
FIXTURE=Path(TEMP.name)
os.environ.update(HARNESS_ENV_FILE=str(FIXTURE/'empty-env'),HARNESS_DESKTOP_HOME=str(FIXTURE/'home'),
                  HARNESS_DATA_DIR=str(FIXTURE/'home'))
if os.environ.get('HARNESS_TEST_LOOPBACK_ONLY')=='1':
    from research_regression import loopback_only
    sys.addaudithook(loopback_only)
    for name in ('LLM_API_KEY','LLM_MODEL','LLM_BASE_URL','DEEPSEEK_API_KEY','OPENAI_API_KEY','OPENAI_BASE_URL'):
        os.environ.pop(name,None)
from assistant_web import Bridge
from harness.desktop import DesktopStore
from harness.config import HarnessConfig
A=FIXTURE/'Project Alpha';A.mkdir()
B=FIXTURE/'Project Beta';B.mkdir()
store=DesktopStore(FIXTURE/'state')
bridge=None
cfg=None
METHODS={'boot','pull','chat','save_preferences','conversation_new','conversation_open','conversation_update','conversation_view','conversation_list','conversation_search','conversation_draft','set_folder','task_list','task_archive'}
METHODS.update({'paper_read', 'paper_read_history', 'paper_clear_reading','paper_parallel','paper_glossary','research_lookup','research_verify','paper_layout'})

METHODS.update({'research_radar','research_radar_save','research_radar_refresh','research_version_diff','research_references','research_reference_lookup','research_reference_download'})
METHODS.update({'research_resume','research_multi_preview','research_multi_run','research_multi_cleanup','research_versions','research_resolve_versions','research_ocr','research_weekly','open_external','research_recommend','research_click','research_retention_save','research_keep_report','research_cleanup','research_pipeline','research_pipeline_preview','research_boot','research_import','research_import_choose','research_preview','research_run','research_job','research_cancel','research_report_open','research_export','research_export_choose','research_image','research_csv','research_csv_choose','research_delete_report','research_search','research_download','research_feedback','paper_delete','clear_saved_api','save_config','paper_delete_graph','papers_list','paper_choose','paper_import','paper_open','paper_generate','paper_job','paper_cancel','paper_question','paper_update_item','paper_open_pdf','archive_cleanup_preview','archive_cleanup','respond','project_list','project_archive','conversation_fork','codex_status','codex_preferences','codex_inventory','codex_manage','codex_mcp_save','codex_login','codex_logout','codex_interrupt','codex_steer','codex_reply','codex_fork','codex_terminal_start','codex_terminal_stop','codex_terminal_write','codex_history','codex_goal','workspace_tree','workspace_read','workspace_save','project_instructions','workspace_asset','git_action','choose_attachments','attachment_import','attachment_read','capabilities_list','schedules_list','schedule_save','schedule_run','schedule_toggle','notifications_list','notifications_read','media_preferences','image_generate','choose_audio','audio_speak','preview_start','preview_stop','third_party_notices'})
PNG=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jIioAAAAASUVORK5CYII=')
(A/'sample.txt').write_text('workspace before\n',encoding='utf-8')
(A/'index.html').write_text('<h1>Local preview fixture</h1>',encoding='utf-8')
(FIXTURE/'attachment.txt').write_text('attached fixture text',encoding='utf-8')
if (os.environ.get('HARNESS_TEST_PAPERS')=='1' or os.environ.get('HARNESS_TEST_RESEARCH')=='1'):
    from paper_fixture import create_pdf, model_answer
    create_pdf(FIXTURE/'GraphWidget.pdf')
    if os.environ.get('HARNESS_TEST_LAYOUT')=='1':
        from paper_fixture import create_layout_pdf
        create_layout_pdf(FIXTURE/'Layout.pdf')
    if os.environ.get('HARNESS_TEST_READER')=='1':
        from reportlab.pdfgen.canvas import Canvas
        doc=Canvas(str(FIXTURE/'Reader.pdf'))
        for lines in (['1 Introduction','See evidence [ 1] and unavailable source [99].'],
                      ['3 Model Architecture','3.2 Attention','3.2.2 Multi-Head Attention','We cite Layer normalization [1].'],
                      ['References','[1] Example Author. Layer normalization. 2016.']):
            for i,line in enumerate(lines):doc.drawString(36,750-i*30,line)
            doc.showPage()
        if os.environ.get('HARNESS_TEST_PARALLEL')=='1':
            for i in range(36):
                doc.drawString(36,790-i*20,f'Paragraph {i+1}. Attention layers encode input and output for experiment {i+1}.')
            doc.showPage()
        doc.save()
    if os.environ.get('HARNESS_TEST_RESEARCH')=='1':
        if not store.read('research_candidates',None):
            store.write('research_candidates',{'query':'GraphWidget','items':[
                {'id':'2601.00001v1','title':'GraphWidget comprehension','abstract':'GraphWidget studies document comprehension on Dataset A. https://github.com/test/graph-widget','authors':['Fixture Author'],'published':'2026-12-01','url':'https://arxiv.org/abs/2601.00001v1','pdf_url':'https://arxiv.org/pdf/2601.00001v1'},
                {'id':'2601.00002v1','title':'Solar observations','abstract':'Solar plasma observations.','authors':['Fixture Author'],'published':'2026-12-02','url':'https://arxiv.org/abs/2601.00002v1','pdf_url':'https://arxiv.org/pdf/2601.00002v1'}]})
        create_pdf(FIXTURE/'GraphWidget-B.pdf',' Alternate model.')
        (FIXTURE/'experiment.csv').write_text('step,accuracy,loss\n1,0.7,0.8\n2,0.8,0.5\n3,0.9,0.3\n',encoding='utf-8')
        from PIL import Image,ImageDraw,ImageFont
        from reportlab.pdfgen.canvas import Canvas
        from reportlab.lib.utils import ImageReader
        image=Image.new('RGB',(1600,600),'white');draw=ImageDraw.Draw(image);font=ImageFont.truetype('C:/Windows/Fonts/msyh.ttc',52)
        draw.text((50,70),'科研论文扫描测试',font=font,fill='black');draw.text((50,200),'GraphWidget research Dataset A',font=font,fill='black')
        canvas=Canvas(str(FIXTURE/'Scanned-OCR.pdf'));canvas.drawImage(ImageReader(image),0,300,width=580,height=218);canvas.save();image.close()
        for version in (1,2):
            canvas=Canvas(str(FIXTURE/f'2601.01234v{version}.pdf'))
            canvas.setFont('Helvetica',12)
            for line in range(8):canvas.drawString(30,760-line*25,'Molecular crystallography diffraction lattice spectroscopy atoms minerals optics.')
            canvas.drawString(30,500,f'Explicit version {version}');canvas.save()

def make_bridge():
    value=Bridge(store);value.config=cfg
    value.choose_attachments=lambda:value.attachment_import([str(FIXTURE/'attachment.txt')])
    value.choose_audio=lambda model:{'ok':True,'text':'fixture transcription'}
    if (os.environ.get('HARNESS_TEST_PAPERS')=='1' or os.environ.get('HARNESS_TEST_RESEARCH')=='1'):
        sample = 'Reader.pdf' if os.environ.get('HARNESS_TEST_READER')=='1' else 'GraphWidget.pdf'
        if os.environ.get('HARNESS_TEST_LAYOUT')=='1':
            sample='Layout.pdf'
        value.paper_choose=lambda:value.paper_import(str(FIXTURE/sample))
        if public_paper:
            value.paper_choose=lambda:value.paper_import(str(public_paper))
    if os.environ.get('HARNESS_TEST_CODEX')=='1':
        from harness.codex_runtime import CodexRuntime
        value._codex_runtime=CodexRuntime(store.root/'codex',value._codex_event,command=[sys.executable,'-u',str(ROOT/'examples/codex_fake_server.py')])
    if os.environ.get('HARNESS_TEST_RESEARCH')=='1':
        value.open_external=lambda url:{'ok':True}
        value.research_search=lambda *args:{'ok':False,'msg':'arXiv 搜索失败：fixture SSL EOF'}
        from datetime import datetime,timezone,timedelta
        year,week,_=datetime.now(timezone(timedelta(hours=8))).isocalendar()
        store.write('research_weekly',{'week':f'{year}-W{week:02d}','verified_week':True,'fetched_at':__import__('time').time(),'source':'Hugging Face fixture','items':[{'id':'2601.00003','title':'Weekly fixture paper','abstract':'Community research','authors':['Test'],'upvotes':42,'published':'2026-12-01','url':'https://arxiv.org/abs/2601.00003','pdf_url':'https://arxiv.org/pdf/2601.00003','community_url':'https://huggingface.co/papers/2601.00003'}]})
        value.research_import_choose=lambda:value.research_import([str(FIXTURE/'GraphWidget.pdf'),str(FIXTURE/'GraphWidget-B.pdf')])
        value.research_export_choose=lambda ident,fmt:value.research_export(ident,fmt)
        value.research_csv_choose=lambda chart_type='auto':value.research_csv(str(FIXTURE/'experiment.csv'),chart_type)
        if os.environ.get('HARNESS_TEST_MULTI')=='1':
            from multi_fixture import create_collection
            paths=create_collection(FIXTURE/'multi-papers')
            value.research_import_choose=lambda:value.research_import(paths)
            value._multi_latest=lambda topic,cancel=None:[{'paper_id':'arxiv:2612.01234','paper_title':'Latest calibration experiment','id':'abstract','page':0,'text':'We performed calibration experiments on Dataset B.','published':'2026-12-04','url':'https://arxiv.org/abs/2612.01234','kind':'latest_abstract'}]
    return value

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def reply(self,value,status=200,content_type='application/json; charset=utf-8'):
        body=value if isinstance(value,bytes) else json.dumps(value,ensure_ascii=False).encode()
        self.send_response(status);self.send_header('Content-Type',content_type);self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
    def do_GET(self):
        if self.path=='/':
            html = (ROOT/'assets/assistant_ui.html').read_bytes()
            if os.environ.get('HARNESS_TEST_STANDALONE') == '1':
                proxy = b'''<script>window.pywebview={api:new Proxy({}, {get:(_,m)=>(...args)=>fetch('/bridge/'+m,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(args)}).then(r=>r.json())})};</script>'''
                html = html.replace(b'<head>', b'<head>'+proxy, 1)
            self.reply(html,content_type='text/html; charset=utf-8')
        elif self.path=='/fixture':self.reply({'a':str(A),'b':str(B),'text':str(FIXTURE/'attachment.txt'),'scan':str(FIXTURE/'Scanned-OCR.pdf'),'v1':str(FIXTURE/'2601.01234v1.pdf'),'v2':str(FIXTURE/'2601.01234v2.pdf')})
        elif self.path=='/v1/models':self.reply({'object':'list','data':[{'id':'fixture-model','object':'model'}]})
        else:self.reply({'error':'not found'},404)
    def do_POST(self):
        global bridge
        body=self.rfile.read(int(self.headers.get('Content-Length','0')))
        if self.path=='/v1/images/generations':self.reply({'data':[{'b64_json':base64.b64encode(PNG).decode()}]});return
        if self.path=='/v1/audio/transcriptions':self.reply({'text':'fixture transcription'});return
        if self.path=='/v1/audio/speech':self.reply(b'fixture-audio',content_type='audio/mpeg');return
        args=json.loads(body or b'{}')
        if self.path=='/v1/chat/completions':
            users=[m['content'] for m in args['messages'] if m['role']=='user']
            answer='answer '+users[-1]+' | user_turns='+str(len(users))
            if (os.environ.get('HARNESS_TEST_PAPERS')=='1' or os.environ.get('HARNESS_TEST_RESEARCH')=='1'):
                answer=model_answer(users[-1],args['messages'][0]['content']) or answer
                if os.environ.get('HARNESS_TEST_PARALLEL')=='1' and users[-1].startswith('学术翻译，目标语言'):
                    answer=answer.replace('experiment 25.', 'experiment 75.')
            if args.get('stream'):
                self.send_response(200);self.send_header('Content-Type','text/event-stream');self.send_header('Connection','close');self.end_headers();self.close_connection=True
                pieces=[answer[i:i+5] for i in range(0,len(answer),5)]
                try:
                    for part in pieces:
                        chunk={'id':'fixture','object':'chat.completion.chunk','created':0,'model':'fixture-model','choices':[{'index':0,'delta':{'content':part},'finish_reason':None}]}
                        self.wfile.write(('data: '+json.dumps(chunk)+'\n\n').encode());self.wfile.flush();time.sleep(.16 if 'stream proof' in users[-1] else .01)
                    chunk['choices']=[{'index':0,'delta':{},'finish_reason':'stop'}]
                    self.wfile.write(('data: '+json.dumps(chunk)+'\n\ndata: [DONE]\n\n').encode());self.wfile.flush()
                except (BrokenPipeError,ConnectionResetError):pass
            else:
                self.reply({'id':'fixture','object':'chat.completion','created':0,'model':'fixture-model','choices':[{'index':0,'message':{'role':'assistant','content':answer},'finish_reason':'stop'}]})
        elif self.path=='/test/restart':
            bridge._shutdown();bridge=make_bridge();self.reply({'ok':True})
        elif self.path=='/test/shutdown':
            self.reply({'ok':True});threading.Thread(target=server.shutdown,daemon=True).start()
        elif self.path.startswith('/bridge/') and self.path[8:] in METHODS:
            try:self.reply(getattr(bridge,self.path[8:])(*args))
            except Exception as e:self.reply({'ok':False,'msg':str(e)},500)
        else:self.reply({'ok':False},404)

public_paper=None
with ExitStack() as lifetime:
    lifetime.callback(TEMP.cleanup)
    server=lifetime.enter_context(ThreadingHTTPServer(('127.0.0.1',0),Handler))
    cfg=HarnessConfig(base_url=f'http://127.0.0.1:{server.server_port}/v1',model='fixture-model')
    if sys.argv[1:2]==['--local-reader-check']:
        if os.environ.get('HARNESS_TEST_LOOPBACK_ONLY')!='1' or len(sys.argv)!=4:
            raise ValueError('Local verification needs a trusted bundle and an isolated loopback fixture')
        from reader_local_inference_check import local_server,MODEL
        public_paper=Path(sys.argv[3]).resolve()/'1706.03762v1.pdf'
        if not public_paper.is_file():
            raise FileNotFoundError('Missing public sample')
        url,key=lifetime.enter_context(local_server(Path(sys.argv[2]).resolve(),FIXTURE))
        cfg=HarnessConfig(base_url=url,model=MODEL,api_key=key,temperature=0,request_timeout=60,llm_max_tokens=768)
    bridge=make_bridge()
    lifetime.callback(lambda:bridge._shutdown())
    print(json.dumps({'url':f'http://127.0.0.1:{server.server_port}'}),flush=True)
    server.serve_forever()
