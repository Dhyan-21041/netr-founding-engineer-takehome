"""Local dashboard and evidence-grounded assistant (standard library)."""
import json, os, sqlite3, urllib.request, urllib.error
from collections import Counter
from contextlib import closing, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
from app.crawl import DB, setup
from app.db_access import connect_read_only
from app.quality import assess_search, FIELDS
from app.tracking import classify, load_config

def report(day=None, keyword=None, city=None):
    from app.analytics import report as analytical_report
    return analytical_report(DB, day, keyword, city, config_loader=load_config)

@contextmanager
def analytical_snapshot():
    from app.analytics import report as analytical_report
    with closing(connect_read_only(DB)) as conn:
        conn.execute('BEGIN')
        yield lambda day=None, keyword=None, city=None: analytical_report(
            DB, day, keyword, city, config_loader=load_config, connection=conn)


def answer(question, context, provider, guided=None):
    from app.guided import answer as grounded_answer
    with analytical_snapshot() as snapshot_report:
        result = grounded_answer(question, DB, snapshot_report, context, provider, guided)
    from app.model_summary import summarize
    return summarize(question, provider, result)

class Handler(BaseHTTPRequestHandler):
    def send_json(self,obj,status=200):
        body=json.dumps(obj).encode(); self.send_response(status); self.send_header('Content-Type','application/json'); self.send_header('Content-Length',str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        u=urlparse(self.path)
        if u.path=='/api/report':
            p=parse_qs(u.query); return self.send_json(report(*(p.get(k,[None])[0] for k in ('day','keyword','city'))))
        if u.path=='/api/dashboard':
            from app.dashboard import dashboard
            p=parse_qs(u.query)
            with analytical_snapshot() as snapshot_report:
                result = dashboard(snapshot_report, *(p.get(k,[None])[0] for k in ('day','city','keyword')))
            return self.send_json(result)
        if u.path=='/api/filters':
            with closing(sqlite3.connect(DB)) as c:
                data={'days':[r[0] for r in c.execute('SELECT DISTINCT day FROM pages ORDER BY day')], 'cities':[r[0] for r in c.execute('SELECT DISTINCT city FROM stores ORDER BY city')], 'keywords':[r[0] for r in c.execute('SELECT keyword FROM keywords ORDER BY keyword')]}
            return self.send_json(data)
        if u.path=='/':
            with open('app/index.html','rb') as f: body=f.read()
            self.send_response(200); self.send_header('Content-Type','text/html; charset=utf-8'); self.send_header('Content-Length',str(len(body))); self.end_headers(); self.wfile.write(body); return
        self.send_error(404)
    def do_POST(self):
        if self.path!='/api/ask': return self.send_error(404)
        port = self.server.server_port
        host = self.headers.get('Host')
        origin = self.headers.get('Origin')
        if host not in (f'127.0.0.1:{port}', f'localhost:{port}') or (
            origin is not None and origin != f'http://{host}'
        ):
            return self.send_json({'error': 'Use the local dashboard to ask a question.'}, 403)
        if self.headers.get_content_type() != 'application/json':
            return self.send_json({'error': 'Expected a JSON request.'}, 415)
        try:
            size=int(self.headers.get('Content-Length','0'))
            if not 0<size<=4096: return self.send_json({'error':'Question too long or missing'},400)
            body=json.loads(self.rfile.read(size))
            if not isinstance(body, dict) or not isinstance(body.get('question'), str):
                return self.send_json({'error': 'Question must be text.'}, 400)
            q=body['question'].strip()
            context=body.get('context', {})
            provider=body.get('provider', 'codex')
            if not isinstance(context, dict): return self.send_json({'error':'Invalid dashboard context'},400)
            if not q and 'guided' not in body: return self.send_json({'error':'Question required'},400)
            self.send_json(answer(q, context, provider, body.get('guided')))
        except (ValueError,TypeError,json.JSONDecodeError): self.send_json({'error':'Invalid request'},400)
if __name__=='__main__':
    import argparse
    from app.config import load_local_env
    parser = argparse.ArgumentParser(description='Run the local QuickShelf dashboard')
    parser.add_argument('--port', type=int, default=8000)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error('port must be between 1 and 65535')
    load_local_env()
    setup()
    try:
        httpd = ThreadingHTTPServer(('127.0.0.1', args.port), Handler)
    except OSError as exc:
        raise SystemExit(f'Cannot start dashboard on 127.0.0.1:{args.port}: {exc}. Choose another port with --port.') from exc
    print(f'Dashboard: http://127.0.0.1:{args.port}', flush=True)
    httpd.serve_forever()
