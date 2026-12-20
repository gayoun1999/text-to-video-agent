"""뉴스한컷 유튜브 비공개 업로드 (2026-11-29 가연님: 개인 채널, 비공개로 올리고 가연님이 확인 후 공개 전환)

처음 한 번:  python 코드/도구/유튜브.py --auth      → 브라우저에서 구글 계정·채널 허락 → tts_tool/youtube_token.json
올리기:      python 코드/도구/유튜브.py 영상/뉴스한컷_이름_v1.mp4 --name 이름
UI: 완성 영상 카드의 [OK · 이대로 올리기] 를 누를 때만 (수정 반영 뒤에도 자동으로 올리지 않음 — 가연님 2026-11-29: 수정을 여러 번 할 수 있어서)

- 공개 상태는 항상 비공개(private). 공개 전환은 가연님이 유튜브 스튜디오에서.
- 제목 = 도입 큰 제목 두 줄 + #Shorts, 설명 = 기사 제목·링크(출처).
- 같은 영상 파일은 두 번 올리지 않는다 (기록/유튜브/업로드기록.json).
- 키 파일(OAuth 클라이언트·토큰)은 tts_tool/ 에만 두고, 화면·기록에 내용을 남기지 않는다.
- 업로드 1번 = YouTube API 할당량 약 1,600 (하루 기본 10,000 → 하루 약 6편).
"""
import datetime, json, os, re, sys, threading
sys.stdout.reconfigure(encoding='utf-8', line_buffering=True)
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(os.path.dirname(HERE))
SECRET = os.path.join(ROOT, 'tts_tool', 'youtube_client_secret.json')     # 구글 클라우드에서 받은 데스크톱 OAuth 클라이언트 파일
TOKEN = os.path.join(ROOT, 'tts_tool', 'youtube_token.json')              # 허락한 뒤 생기는 토큰 (다시 허락하지 않아도 되게)
LOG = os.path.join(ROOT, '기록', '유튜브', '업로드기록.json')
SETTINGS = os.path.join(ROOT, '기록', '유튜브', '설정.json')
SCOPES = ['https://www.googleapis.com/auth/youtube.upload', 'https://www.googleapis.com/auth/youtube.readonly']
LOCK = threading.Lock()


def now(): return datetime.datetime.now().isoformat(timespec='seconds')


def jload(p, d):
    try: return json.load(open(p, encoding='utf-8'))
    except (OSError, ValueError): return d


def jsave(p, obj):
    os.makedirs(os.path.dirname(p), exist_ok=True); tmp = p + '.tmp'
    json.dump(obj, open(tmp, 'w', encoding='utf-8'), ensure_ascii=False, indent=1); os.replace(tmp, p)


def settings(): return jload(SETTINGS, {})   # 연결한 채널 이름만 (자동 업로드 없음)


def _creds():
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    if not os.path.exists(TOKEN): return None
    c = Credentials.from_authorized_user_file(TOKEN, SCOPES)
    if c and c.expired and c.refresh_token:
        c.refresh(Request()); open(TOKEN, 'w', encoding='utf-8').write(c.to_json())
    return c if c and c.valid else None


def state():
    """UI 용: 라이브러리·키 파일·연결 상태 (키 내용은 보내지 않는다)"""
    try: import googleapiclient, google_auth_oauthlib   # noqa: F401
    except ImportError: return {'lib': False, 'secret': os.path.exists(SECRET), 'connected': False, 'channel': None}
    out = {'lib': True, 'secret': os.path.exists(SECRET), 'connected': False, 'channel': settings().get('channel')}
    try: out['connected'] = _creds() is not None
    except Exception: out['connected'] = False
    return out


def authorize():
    """브라우저를 열어 구글 계정·채널 허락 → 토큰 저장 → 채널 이름 기록"""
    if not os.path.exists(SECRET):
        raise SystemExit('OAuth 클라이언트 파일이 없어요: tts_tool/youtube_client_secret.json (설정 화면의 안내대로 받아서 넣어 주세요)')
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build
    c = InstalledAppFlow.from_client_secrets_file(SECRET, SCOPES).run_local_server(port=0, prompt='consent',
                                                                                   success_message='뉴스한컷: 유튜브 연결이 끝났어요. 이 창은 닫아도 돼요.')
    open(TOKEN, 'w', encoding='utf-8').write(c.to_json())
    ch = build('youtube', 'v3', credentials=c).channels().list(part='snippet', mine=True).execute().get('items', [])
    name = ch[0]['snippet']['title'] if ch else '(채널 없음)'
    s = settings(); s['channel'] = name; jsave(SETTINGS, s)
    return name


def meta(name):
    """설계·입력 → (제목, 설명, 태그). 제목 = 도입 큰 제목 두 줄 + #Shorts (100자 안)"""
    plan = jload(os.path.join(ROOT, '설계', name + '.json'), {}); inp = jload(os.path.join(ROOT, '설계', name + '_입력.json'), {})
    t = lambda x: x if isinstance(x, str) else (x or {}).get('text', '') if isinstance(x, dict) else ''
    sc = (plan.get('scenes') or [{}])[0]
    head = ' '.join(s for s in (t(sc.get('title')), t(sc.get('highlight'))) if s).strip()
    head = re.sub(r'\s+', ' ', head.replace('\n', ' ')) or plan.get('topic') or name
    title = (head[:88] + ' #Shorts') if len(head) > 88 else head + ' #Shorts'
    arts = [a for a in inp.get('articles', []) if a.get('link')]
    desc = [head, '']
    if arts: desc += ['📰 출처'] + [f"- {a.get('title') or ''} {a['link']}".replace('  ', ' ') for a in arts] + ['']
    desc += ['#Shorts #뉴스 #뉴스한컷']
    tags = ['뉴스', '쇼츠', '뉴스한컷'] + ([plan['type']] if plan.get('type') else [])
    return title, '\n'.join(desc)[:4900], tags


def records(): return jload(LOG, {'uploads': []})['uploads']


def record_of(file): return next((r for r in records()[::-1] if r['영상_파일'] == file), None)


def _log(**r):
    with LOCK:
        d = jload(LOG, {'uploads': []}); rs = d['uploads']
        old = next((x for x in rs if x['영상_파일'] == r['영상_파일']), None)
        if old: old.update(r)
        else: rs.append(r)
        jsave(LOG, d)


def upload(file, name, why='OK', log=print):
    """file: ROOT 기준 영상 경로. 비공개로 올리고 기록. 이미 올린 파일이면 그 기록을 돌려준다"""
    rec = record_of(file)
    if rec and rec.get('상태') in ('완료', '올리는 중'): return rec
    path = os.path.join(ROOT, file)
    if not os.path.isfile(path): raise SystemExit(f'영상 파일이 없어요: {file}')
    c = _creds()
    if not c: raise SystemExit('유튜브 연결이 필요해요 (⚙ 설정 → 유튜브 연결)')
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload
    title, desc, tags = meta(name)
    _log(영상_파일=file, 영상=name, 이유=why, 제목=title, 상태='올리는 중', 시작=now(), 진행=0)
    try:
        req = build('youtube', 'v3', credentials=c).videos().insert(part='snippet,status', body={
            'snippet': {'title': title, 'description': desc, 'tags': tags, 'categoryId': '25', 'defaultLanguage': 'ko'},   # 25 = 뉴스·정치
            'status': {'privacyStatus': 'private', 'selfDeclaredMadeForKids': False}},
            media_body=MediaFileUpload(path, mimetype='video/mp4', chunksize=4 * 1024 * 1024, resumable=True))
        res = None
        while res is None:
            st, res = req.next_chunk()
            if st: _log(영상_파일=file, 진행=int(st.progress() * 100)); log(f'  올리는 중 {int(st.progress() * 100)}%')
        vid = res['id']
        _log(영상_파일=file, 상태='완료', 끝=now(), 진행=100, 유튜브_id=vid, 주소=f'https://youtu.be/{vid}', 스튜디오=f'https://studio.youtube.com/video/{vid}/edit')
        log(f'✔ 비공개로 올렸어요: https://youtu.be/{vid}')
    except Exception as e:
        msg = str(e)
        if 'quotaExceeded' in msg: msg = '오늘 유튜브 업로드 할당량을 다 썼어요 (하루 약 6편). 내일 다시 올려 주세요.'
        elif 'uploadLimitExceeded' in msg: msg = '채널의 업로드 한도에 걸렸어요. 잠시 뒤 다시 올려 주세요.'
        _log(영상_파일=file, 상태='실패', 끝=now(), 오류=f'{type(e).__name__}: {msg}'[:300]); raise
    return record_of(file)


def upload_bg(file, name, why='OK'):
    """UI 용: 뒤에서 올린다 (실패는 기록에 남는다)"""
    def work():
        try: upload(file, name, why, log=lambda s: None)
        except BaseException as e:
            if not (record_of(file) or {}).get('상태') == '실패': _log(영상_파일=file, 영상=name, 상태='실패', 끝=now(), 오류=str(e)[:300])
    threading.Thread(target=work, daemon=True).start()


if __name__ == '__main__':
    if '--auth' in sys.argv: print('연결된 채널:', authorize()); sys.exit()
    if len(sys.argv) < 2: print(__doc__); sys.exit()
    f = sys.argv[1].replace('\\', '/'); n = sys.argv[sys.argv.index('--name') + 1] if '--name' in sys.argv else re.sub(r'^뉴스한컷_|_v\d+$', '', os.path.splitext(os.path.basename(f))[0])
    print(upload(f, n))
