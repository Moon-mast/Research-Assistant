"""Opt-in CPU check against an isolated copy of the bundled 1.5B llama.cpp engine.

No live user library, saved connection, chat logs, model wrapper, training data or
external endpoint is used. Tests use synthetic evidence, not private papers.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
MODEL = 'paper-assistant-1.5b'
WEIGHT = 'paper-assistant-q4.gguf'
TEXT = 'The baseline model achieved 82.5% accuracy on Dataset A.'
QUESTION = '基线模型在 Dataset A 上的准确率是多少？'


def sha256(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


@contextmanager
def local_server(folder, temp):
    engine = temp / 'engine'
    engine.mkdir()
    for file in (folder / 'engine').iterdir():
        if (file.name == 'llama-server.exe' or
                (file.suffix.lower() == '.dll' and not any(x in file.name for x in ('vulkan', 'rpc')))):
            shutil.copyfile(file, engine / file.name)
    origin = folder / WEIGHT
    before = sha256(origin)
    copied = temp / WEIGHT
    shutil.copyfile(origin, copied)
    if sha256(copied) != before:
        raise RuntimeError('Isolated weight copy failed verification')
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    url = f'http://127.0.0.1:{port}'
    key = secrets.token_hex(24)
    keyfile = temp / 'disposable-key'
    keyfile.write_text(key + '\n', encoding='ascii')
    env = {k: os.environ[k] for k in ('SYSTEMROOT', 'WINDIR', 'PATH', 'NUMBER_OF_PROCESSORS') if k in os.environ}
    for k in ('HOME', 'USERPROFILE', 'APPDATA', 'LOCALAPPDATA', 'TEMP', 'TMP'):
        env[k] = str(temp)
    cmd = [str(engine / 'llama-server.exe'), '-m', str(copied), '-a', MODEL, '--offline', '--no-webui',
           '--host', '127.0.0.1', '--port', str(port), '-ngl', '0', '-c', '8192', '-t', '4', '--parallel', '1',
           '--api-key-file', str(keyfile), '--temp', '0', '--seed', '731', '--log-disable']
    proc = subprocess.Popen(cmd, env=env, cwd=engine, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    try:
        limit = time.monotonic() + 60
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        while time.monotonic() < limit:
            if proc.poll() is not None:
                raise RuntimeError('Isolated llama.cpp failed to start')
            try:
                check = urllib.request.Request(url + '/v1/models', headers={'Authorization': 'Bearer ' + key})
                with opener.open(check, timeout=1) as response:
                    if json.load(response)['data'][0]['id'] == MODEL:
                        break
            except OSError:
                time.sleep(.2)
        else:
            raise TimeoutError('Isolated llama.cpp did not become ready')
        yield url + '/v1', key
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=10)
        if before != sha256(origin):
            raise RuntimeError('Source weight changed during check')
        print('Original weight SHA-256 unchanged. Test server stopped.', flush=True)


def exercise(bridge, temp, cases):
    from reportlab.pdfgen.canvas import Canvas
    from harness.paper_reading import utf16_length
    sample = temp / 'Experiment.pdf'
    doc = Canvas(str(sample))
    doc.drawString(40, 740, TEXT)
    doc.showPage()
    doc.drawString(40, 740, 'Other experiments use a different dataset.')
    doc.showPage()
    doc.save()
    ident = bridge.paper_import(str(sample))['id']
    paper = bridge._paper_record(ident)
    anchor = dict(paper_id=ident, revision=paper['revision'], page=1, block_ids=[paper['blocks'][0]['id']],
                  text=TEXT, start=0, end=utf16_length(TEXT))
    failures = []

    def check(name, response, research=False):
        if not response['ok']:
            raise ValueError(response['msg'])
        until = time.monotonic() + 240
        while time.monotonic() < until:
            job = (bridge.research_job if research else bridge.paper_job)(response['job_id'])['job']
            if job['status'] not in ('running','cancelling'):
                break
            time.sleep(.1)
        else:
            (bridge.research_cancel if research else bridge.paper_cancel)(response['job_id'])
            raise TimeoutError(name)
        if job['status'] != 'completed':
            raise ValueError(job.get('error', job['status']))
        result = job['result']
        if research:
            result = bridge._research_report(result['report_id'])
            summary = [[p['text'] for p in s['paragraphs']] for s in result['sections']]
            verdict = result.get('team',{}).get('status') or result.get('claim_review',{}).get('conclusion','')
            print(name, job['model_requests'], verdict, str(summary)[:360], flush=True)
            if not result['citations'] or not all(c['page']==1 and c['quote'] in TEXT for c in result['citations']):
                raise ValueError('Missing or invalid bounded source')
            if name == 'claim' and verdict != '引句支持':
                raise ValueError('Expected support for a verbatim claim')
            if name == 'team' and verdict != 'accepted':
                raise ValueError('No usable team report')
            if name in ('qa','team') and '82.5' not in str(summary):
                raise ValueError('Expected the measured value')
        else:
            print(name, job['model_requests'], result['answer'][:310], result.get('issues',[]), flush=True)
            if name=='word' and not any(term in result['answer'] for term in ('准确','正确率','精确')):
                raise ValueError('Unexpected translation for the test term')
            if name in ('ask','explain') and (not result.get('quote') or result['quote'] not in TEXT):
                raise ValueError('The returned quotation was not copied from the source')
            if name != 'word' and ('82.5' not in result['answer'] or result.get('issues')):
                raise ValueError('Check measured value, units and warnings')
        return result

    token = bridge._reader_connection()['token']
    parent = ''
    for name in cases:
        print('Running', name, flush=True)
        try:
            if name in ('qa','claim','team'):
                check(name, bridge.research_run(name, [ident], TEXT if name=='claim' else QUESTION, 1, 1), True)
                continue
            chosen = anchor
            op = name
            if name == 'word':
                pos = TEXT.index('accuracy')
                chosen = {**anchor, 'text':'accuracy', 'start':pos, 'end':pos+len('accuracy')}
                op = 'translate'
            if name == 'parallel':
                chosen = bridge.paper_parallel(ident, paper['revision'], 1, '中文')['anchor']
            result = check(name, bridge.paper_read(ident, chosen, op, '中文', QUESTION if name=='ask' else '',
                                                   parent if name=='ask' else '', token))
            if name == 'explain':
                parent = result['id']
            if name == 'ask' and parent and result.get('context_turns') != 1:
                raise ValueError('Lost follow-up context')
            if name == 'parallel' and bridge.paper_parallel(ident, paper['revision'], 1, '中文')['requests'] != 0:
                raise ValueError('Missing cached translation')
        except (KeyError, ValueError, TimeoutError) as exc:
            failures.append(name)
            print('CHECK FAILED', name, str(exc)[:380], flush=True)
    print('Cases', len(cases), 'failed', failures, flush=True)
    return int(bool(failures))


def public_sample(bridge, samples):
    """Optional offline check on one public paper, bounded to page 7 for retrieval."""
    from harness.paper_reading import utf16_length
    source = samples/'1706.03762v1.pdf'
    initial = sha256(source)
    loaded = bridge.paper_import(str(source))
    if not loaded.get('ok'):
        raise RuntimeError(loaded['msg'])
    ident = loaded['id']
    paper = bridge._paper_record(ident)
    blocks = [b for b in paper['blocks'] if b['page']==7]
    raw = ''.join(b['text'] for b in blocks)
    start = raw.index('We trained our models on')
    end = raw.index('GPUs.',start)+5
    sentence = raw[start:end]
    pos, ids = 0, []
    for b in blocks:
        if pos<end and pos+len(b['text'])>start:
            ids.append(b['id'])
        pos += len(b['text'])
    anchor = dict(paper_id=ident, revision=paper['revision'], page=7, block_ids=ids, text=sentence,
                  start=utf16_length(raw[:start]), end=utf16_length(raw[:end]))
    question = '论文中训练使用了多少块 GPU？型号是什么？'
    token = bridge._reader_connection()['token']
    failures = []
    for op in ('translate','ask','qa'):
        print('Public sample page 7',op,flush=True)
        research = op=='qa'
        if research:
            response = bridge.research_run(op, [ident], question, 7, 7, '中文')
        else:
            response = bridge.paper_read(ident, anchor, op, '中文', question if op=='ask' else '', '', token)
        if not response.get('ok'):
            raise RuntimeError(response['msg'])
        until = time.monotonic()+240
        while time.monotonic()<until:
            job = (bridge.research_job if research else bridge.paper_job)(response['job_id'])['job']
            if job['status'] not in ('running','cancelling'):
                break
            time.sleep(.1)
        else:
            (bridge.research_cancel if research else bridge.paper_cancel)(response['job_id'])
            raise TimeoutError(op)
        if job['status']!='completed':
            failures.append(op)
            print('Rejected:',job.get('error',job['status'])[:270],flush=True)
            continue
        result = job['result']
        if research:
            report=bridge._research_report(result['report_id'])
            answer=' '.join(row['text'] for s in report['sections'] for row in s['paragraphs'])
            grounded=any(c['page']==7 and 'P100' in c['quote'] for c in report['citations'])
        else:
            answer=result['answer']
            grounded=result.get('quote') in sentence and 'P100' in result['quote']
        print(op,job['model_requests'],answer[:240],'source:',grounded,flush=True)
        if not grounded or 'P100' not in answer or not ('8' in answer or '八' in answer):
            failures.append(op)
    if sha256(source)!=initial:
        raise RuntimeError('Source PDF changed')
    print('Original PDF SHA-256 unchanged. Public sample failures',failures,flush=True)
    return int(bool(failures))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--model-dir', type=Path, required=True, help='Read-only, trusted 1.5B bundle with engine/')
    parser.add_argument('--samples', type=Path, help='Optional read-only public contest sample folder')
    names = ('word','translate','explain','ask','parallel','qa','claim','team')
    parser.add_argument('--cases', nargs='+', choices=names, default=names)
    args = parser.parse_args()
    sys.path[:0] = [str(ROOT), str(ROOT/'examples')]
    from research_regression import loopback_only
    sys.addaudithook(loopback_only)
    (ROOT/'build'/'reader-tests').mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=ROOT/'build'/'reader-tests') as tmp:
        temp = Path(tmp)
        for var in ('LLM_API_KEY','LLM_MODEL','LLM_BASE_URL','OPENAI_API_KEY','OPENAI_BASE_URL','DEEPSEEK_API_KEY'):
            os.environ.pop(var,None)
        os.environ.update(HARNESS_ENV_FILE=str(temp/'empty-env'), HARNESS_DESKTOP_HOME=str(temp/'home'),
                          HARNESS_DATA_DIR=str(temp/'home'))
        from assistant_web import Bridge
        from harness.desktop import DesktopStore
        from harness.config import HarnessConfig
        with local_server(args.model_dir, temp) as (url,key):
            bridge = Bridge(DesktopStore(temp/'state'))
            try:
                bridge.config = HarnessConfig(base_url=url,model=MODEL,api_key=key,temperature=0,
                                              request_timeout=60,llm_max_tokens=768)
                connection = bridge._reader_connection()
                if not (connection['ready'] and connection['local'] and connection['model'] == MODEL
                        and bridge._connection_config().base_url == url):
                    raise RuntimeError('Reader did not select the isolated local model')
                code=exercise(bridge,temp,args.cases)
                if args.samples:
                    code |= public_sample(bridge,args.samples)
                return code
            finally:
                bridge._shutdown()


if __name__ == '__main__':
    raise SystemExit(main())
