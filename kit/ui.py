"""Song editor: a local web page to listen to a song, see what the build detected and correct it.

Edits go into the song's json (sections, choir, downbeat, bpm_hint, meter, template, texts); "Save & build" runs the
normal build. Serves http://127.0.0.1:8765 only (this computer), standard library only.
"""
import json, re, subprocess, sys, threading, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

from .song import AUDIO_EXT

PORT = 8765
AUDIO_TYPES = {'.flac': 'audio/flac', '.mp3': 'audio/mpeg', '.ogg': 'audio/ogg', '.opus': 'audio/ogg', '.wav': 'audio/wav',
               '.m4a': 'audio/mp4', '.aac': 'audio/aac', '.wma': 'audio/x-ms-wma', '.aif': 'audio/aiff', '.aiff': 'audio/aiff'}
EDITABLE = ('enabled', 'title', 'composer', 'composer_description', 'description', 'year', 'template', 'meter',
            'bpm_hint', 'downbeat', 'preview_start', 'choir', 'sections')


def serve(root, discover, make_song, families, templates):
    build_state, known = {'running': False, 'log': ''}, {}

    def songs(refresh=False):
        """{id: song}; read again (ffprobe per song) only for the song list or an id not seen yet, not per audio request."""
        if refresh or not known:
            known.clear()
            for audio_path, cfg, base, own in discover():
                try:
                    s = make_song(audio_path, cfg, base, own)
                except SystemExit:
                    continue
                known[s['id']] = dict(song=s, cfg=cfg, json=base / 'song.json' if own else audio_path.with_suffix('.json'))
        return known

    def song(sid):
        return songs().get(sid) or songs(refresh=True).get(sid)

    def run_build():
        build_state.update(running=True, log='')
        p = subprocess.Popen([sys.executable, str(root / 'maestro_mods.py'), 'build'], cwd=root, text=True,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding='utf-8', errors='replace')
        for line in p.stdout:
            build_state['log'] += line
        build_state['log'] += f'\n[build finished, exit code {p.wait()}]\n'
        build_state['running'] = False

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, body, ctype='application/json', code=200, headers=()):
            data = json.dumps(body).encode() if ctype == 'application/json' else body
            self.send_response(code)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(data)))
            for k, v in headers: self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def local(self):
            """Only this page may use the editor: other websites in the browser can't (cross-site requests, DNS
            rebinding), since they would send another Origin or Host."""
            hosts = {f'127.0.0.1:{PORT}', f'localhost:{PORT}'}
            origin = self.headers.get('Origin')
            return self.headers.get('Host') in hosts and (origin is None or origin.split('//', 1)[-1] in hosts)

        def do_GET(self):
            if not self.local():
                return self.reply({'error': 'forbidden'}, code=403)
            if self.path == '/':
                return self.reply((Path(__file__).parent / 'ui.html').read_bytes(), 'text/html; charset=utf-8')
            if self.path == '/api/songs':
                return self.reply(dict(families=list(families), templates=templates, songs=[
                    dict(id=i, title=v['song']['title'], composer=v['song']['composer'], audio=v['song']['audio'].name,
                         enabled=v['cfg'].get('enabled', True) is not False,
                         settings={k: v['cfg'][k] for k in EDITABLE if k in v['cfg']},
                         defaults={k: v['song'].get(k) for k in ('title', 'composer', 'year', 'description')},
                         built=(root / 'build' / i / 'editor.json').exists())
                    for i, v in sorted(songs(refresh=True).items())]))
            if self.path == '/api/build':
                return self.reply(build_state)
            m = re.fullmatch(r'/api/(editor|audio)/(\w+)', self.path)
            if not m:
                return self.reply({'error': 'not found'}, code=404)
            kind, sid = m.groups()
            if kind == 'editor':
                f = root / 'build' / sid / 'editor.json'
                return self.reply(json.loads(f.read_text()) if f.exists() else None)
            entry = song(sid)
            if not entry:
                return self.reply({'error': 'unknown song'}, code=404)
            self.send_audio(entry['song']['audio'])

        def send_audio(self, path):
            """Audio with HTTP range support, so the browser can seek."""
            size = path.stat().st_size
            start, end = 0, size - 1
            r = re.match(r'bytes=(\d*)-(\d*)', self.headers.get('Range', ''))
            if r and (r.group(1) or r.group(2)):
                start = int(r.group(1)) if r.group(1) else max(0, size - int(r.group(2)))
                end = min(int(r.group(2)), size - 1) if r.group(1) and r.group(2) else size - 1
                if start >= size or start > end:  # nothing of the file in that range
                    return self.reply(b'', 'text/plain', 416, [('Content-Range', f'bytes */{size}')])
            with open(path, 'rb') as f:
                f.seek(start)
                data = f.read(end - start + 1)
            headers = [('Accept-Ranges', 'bytes')] + ([('Content-Range', f'bytes {start}-{end}/{size}')] if r else [])
            self.reply(data, AUDIO_TYPES.get(path.suffix.lower(), 'application/octet-stream'), 206 if r else 200, headers)

        def do_POST(self):
            if not self.local():
                return self.reply({'error': 'forbidden'}, code=403)
            if self.path == '/api/build':
                if not build_state['running']:
                    threading.Thread(target=run_build, daemon=True).start()
                return self.reply(build_state)
            m = re.fullmatch(r'/api/upload/([^/]+)', self.path)
            if m:  # add a song: the file goes into songs/ under its own name, never overwriting
                name = Path(unquote(m.group(1))).name
                target = root / 'songs' / name
                if Path(name).suffix.lower() not in AUDIO_EXT:
                    return self.reply({'error': f'{name}: not an audio file'}, code=400)
                if target.exists():
                    return self.reply({'error': f'{name} is already in songs/'}, code=409)
                target.write_bytes(self.rfile.read(int(self.headers.get('Content-Length', 0))))
                return self.reply({'added': name})
            m = re.fullmatch(r'/api/settings/(\w+)', self.path)
            entry = song(m.group(1)) if m else None
            if not entry:
                return self.reply({'error': 'unknown song'}, code=404)
            changes = json.loads(self.rfile.read(int(self.headers.get('Content-Length', 0))) or b'{}')
            path = entry['json']
            cfg = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
            for k, v in changes.items():
                if k not in EDITABLE: continue
                if v is None: cfg.pop(k, None)  # back to automatic
                else: cfg[k] = v
            path.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
            self.reply({'saved': str(path.name), 'settings': cfg})

    server = ThreadingHTTPServer(('127.0.0.1', PORT), Handler)
    url = f'http://127.0.0.1:{PORT}/'
    print(f'Song editor running at {url} (close this window to stop it)')
    threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    server.serve_forever()
