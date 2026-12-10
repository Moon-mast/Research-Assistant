"""Native desktop acceptance fixture: real UI/Bridge/SDK, synthetic PDF and local error server."""
import sys,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT));sys.path.insert(0,str(Path(__file__).parent))
from structured_output_check import endpoint
from paper_fixture import create_pdf,model_answer
from harness.desktop import DesktopStore
from assistant_web import Bridge,UI_HTML
import webview

def main():
    directory=ROOT/'build/native-structured-cua';directory.mkdir(exist_ok=True)
    def replies(request,index):
        (directory/'calls.json').write_text(json.dumps({'requests':index,'stream':request.get('stream',False),'injected_errors':min(index,2)}),encoding='utf-8')
        if index<=2:return (502,{'message':'Upstream response stream ended before completion'})
        return model_answer(request['messages'][-1]['content'],request['messages'][0]['content'])
    with endpoint(replies) as (_,calls,cfg):
        bridge=Bridge(DesktopStore(directory/'state'));bridge.config=cfg
        pdf=directory/'GraphWidget.pdf'
        if not pdf.exists():create_pdf(pdf)
        if not bridge.papers_list()['items']:bridge.paper_import(str(pdf))
        window=webview.create_window('科研小助手 · 断流恢复验证（隔离测试）',html=UI_HTML.read_text(encoding='utf-8'),js_api=bridge,width=1120,height=780,min_size=(760,540))
        window.events.closed+=bridge._shutdown
        webview.start(gui='edgechromium',debug=False)

if __name__=='__main__':main()
