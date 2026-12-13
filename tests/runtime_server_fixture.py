"""CPU-only fault-injection child, never a real inference engine."""
import argparse,json,os,time
from http.server import BaseHTTPRequestHandler,HTTPServer
p=argparse.ArgumentParser();p.add_argument('--port',type=int);p.add_argument('--scenario');p.add_argument('--alias');a=p.parse_args()
print('fixture startup '+a.scenario,flush=True)
if a.scenario=='crash':time.sleep(.2);raise SystemExit(17)
if a.scenario=='timeout':time.sleep(30);raise SystemExit()
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        code=200
        if self.path=='/health':body={'status':'loading' if a.scenario=='load-failure' else 'ok'}
        elif self.path.endswith('/models'):body={'data':[{'id':a.alias if a.scenario!='wrong-model' else 'another-model'}]}
        else:code=404;body={}
        data=json.dumps(body).encode();self.send_response(code);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
HTTPServer(('127.0.0.1',a.port),Handler).serve_forever()
