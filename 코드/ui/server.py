"""뉴스한컷 엔진 UI (이 컴퓨터에서만 열린다) — 기준: 문서/UI_지시문.md

  python 코드/ui/server.py        → 브라우저에서 http://127.0.0.1:8770 이 열린다 (쓰이고 있으면 8771…)

입력(기사 여러 개·유형·모드·사람 확인) → ① 대본 생성 → ② 규칙 검사·팩트체크 → [자막 확인: 사람이 고칠 수 있음]
→ "음성 생성 시작" → ③ 음성 → ④ 화면 구성 → ⑤ 화면 체크 → ⑥ 렌더링 → ⑦ 완료 를 한 화면에서 돌리고, 실행마다 기록을 쌓는다.
엔진(코드/engine)의 plan.py·run.py 를 그대로 실행한다 (UI 는 규칙을 따로 구현하지 않는다). 엔진이 찍는 '[진행] n …' 줄로 단계 시각을 잰다.
키: tts_tool/.env 에만 저장·읽는다 (ANTHROPIC_API_KEY, TYPECAST_API_KEY). 화면·로그·실행 기록·오류 메시지에 값을 남기지 않는다.
구독 모드(--mock 영상이름): AI 대답이 필요한 곳에서 멈춘다 (코드/engine/AI시험/{영상이름}/…_요청.md → Claude Code 가 대답 파일을 쓴 뒤 다시 실행).
추가 설치 없음 (파이썬 표준 라이브러리만).
"""
import csv, datetime, difflib, glob, html, io, json, os, re, shutil, subprocess, sys, threading, urllib.parse, urllib.request, webbrowser
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from html.parser import HTMLParser
sys.stdout.reconfigure(encoding='utf-8', line_buffering=True)

HERE = os.path.dirname(os.path.abspath(__file__)); CODE = os.path.dirname(HERE); ROOT = os.path.dirname(CODE)
ENGINE = os.path.join(CODE, 'engine'); sys.path.insert(0, ENGINE)
import build as B, checks as C, ai as AI          # noqa: E402  (엔진 모듈: 상태 읽기에만 쓴다)
from plan import EXAMPLE_TYPES, TYPES
from factcheck import VERDICTS              # noqa: E402
import factcheck as FC                             # noqa: E402  (사실성 검수 목록: 두 조건 같은 판정 단위)
import feedback as FBK                             # noqa: E402  (수정사항·학습 규칙)
import layouts as LY                               # noqa: E402  (화면값)
import rulever as RV                               # noqa: E402  (규칙 버전·동결)
import refs as REFS                                # noqa: E402  (후킹 레퍼런스)

PORT = 8770          # 쓰이고 있으면 다음 번호로 넘어간다
DESIGN, VIDEO, TEST = B.DESIGN_DIR, os.path.join(ROOT, '영상'), os.path.join(ENGINE, 'AI시험')
TTS_OUT, ENV = os.path.join(ROOT, 'tts_tool', 'output'), os.path.join(ROOT, 'tts_tool', '.env')
RUNS = os.path.join(ROOT, '기록', '실행기록.json')
EVAL_DIR = os.path.join(ROOT, '기록', '평가')            # 사람 평가 기록 (사용 가능 여부·작업 시간·사실성 검수), 영상 파일마다
NAME_RE = re.compile(r'^[0-9A-Za-z가-힣_]{1,40}$')
SIDE = ('_AI기록', '_검토대기', '_확인요청', '_기사', '_입력', '_자막수정', '_수정요청')
STEPS = ['AI 기사 읽기 및 대본 생성', '규칙 검사 · AI 대본 팩트 체크', 'AI 음성 생성', '장면 화면 구성', 'AI 화면 체크', '렌더링 중', '생성 완료']
CONDITIONS = {'selective': '선택적 LLM', 'all_llm': '전부 LLM'}   # 연구 비교 조건 2개 (문서/조건_지시문.md)
ALL_SUFFIX = '_all_llm'                                         # 전부 LLM 은 같은 기사라도 따로 만든다: 내부 이름 {이름}_all_llm
KEYS = {'ai': 'ANTHROPIC_API_KEY', 'voice': 'TYPECAST_API_KEY'}
now = lambda: datetime.datetime.now().isoformat(timespec='seconds')


def jload(p, default):
    try: return json.load(open(p, encoding='utf-8'))
    except (OSError, ValueError): return default


def jsave(p, obj):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + '.tmp'; json.dump(obj, open(tmp, 'w', encoding='utf-8'), ensure_ascii=False, indent=1); os.replace(tmp, p)


def rel(p): return os.path.relpath(p, ROOT).replace('\\', '/')


# ── 키 (.env 에만, 값은 어디에도 보이지 않게) ─────────────────────────────
def env_has(var):
    if not os.path.exists(ENV): return False
    m = re.search(rf'^\s*{var}\s*=\s*(\S+)', open(ENV, encoding='utf-8-sig').read(), re.M)
    return bool(m and m.group(1).strip('"\''))


def env_set(var, value):
    lines = open(ENV, encoding='utf-8-sig').read().splitlines() if os.path.exists(ENV) else []
    out, done = [], False
    for l in lines:
        if re.match(rf'^\s*{var}\s*=', l): out.append(f'{var}={value}'); done = True
        else: out.append(l)
    if not done: out.append(f'{var}={value}')
    os.makedirs(os.path.dirname(ENV), exist_ok=True)
    open(ENV, 'w', encoding='utf-8').write('\n'.join(out) + '\n')


def keys_state(): return {'api_key': env_has(KEYS['ai']), 'voice_key': env_has(KEYS['voice'])}


# ── 기사 링크 → 제목·본문 ────────────────────────────────────────────────
class _Text(HTMLParser):
    """본문 찾기: 글자가 가장 많이 모인 상자(div·article·section)의 글을 문단째로 모은다"""
    SKIP = {'script', 'style', 'noscript', 'header', 'footer', 'nav', 'aside', 'form', 'button', 'select', 'iframe', 'svg', 'figcaption'}
    INLINE = {'a', 'span', 'b', 'strong', 'em', 'i', 'u', 'font', 'sup', 'sub', 'mark', 'small', 'big', 'img'}
    PARA = {'p', 'li', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'blockquote', 'dd', 'dt'}
    VOID = {'br', 'img', 'meta', 'link', 'input', 'hr', 'source', 'wbr', 'area', 'base', 'col', 'embed', 'param', 'track'}

    def __init__(self):
        super().__init__(convert_charrefs=True); self.stack, self.n, self.skip, self.frags, self.score, self.brk = [], 0, 0, [], {}, True
        self.meta, self.title, self.in_title = {}, '', False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == 'meta' and (a.get('property') or a.get('name')): self.meta[(a.get('property') or a.get('name')).lower()] = a.get('content') or ''
        if tag == 'title': self.in_title = True
        if tag == 'br': self.brk = True; return
        if tag in self.VOID: return
        if tag in self.SKIP: self.skip += 1
        self.n += 1; self.stack.append((tag, self.n))
        if tag not in self.INLINE: self.brk = True

    def handle_endtag(self, tag):
        if tag == 'title': self.in_title = False
        if tag in self.VOID: return
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                for t, _ in self.stack[i:]:
                    if t in self.SKIP: self.skip -= 1
                del self.stack[i:]; break
        if tag not in self.INLINE: self.brk = True

    def handle_data(self, d):
        if self.in_title: self.title += d
        t = re.sub(r'\s+', ' ', d).strip()
        if not t or self.skip > 0: return
        blocks = [x for x in self.stack if x[0] not in self.INLINE]
        if not blocks: return
        cid = blocks[-2][1] if blocks[-1][0] in self.PARA and len(blocks) > 1 else blocks[-1][1]   # 문단(p) 글은 그 문단을 품은 상자의 점수
        self.score[cid] = self.score.get(cid, 0) + len(t); self.frags.append((cid, t, self.brk)); self.brk = False


def fetch_article(url):
    if not re.match(r'^https?://', url): raise ValueError('http:// 또는 https:// 로 시작하는 링크만 가져올 수 있어요')
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36',
                                               'Accept-Language': 'ko-KR,ko;q=0.9'})
    with urllib.request.urlopen(req, timeout=15) as r:
        raw = r.read(4_000_000); cs = r.headers.get_content_charset()
    if not cs:
        m = re.search(rb'charset=["\']?([A-Za-z0-9_-]+)', raw[:4000]); cs = m.group(1).decode() if m else 'utf-8'
    try: page = raw.decode(cs, 'replace')
    except LookupError: page = raw.decode('utf-8', 'replace')
    p = _Text(); p.feed(page)
    title = html.unescape(p.meta.get('og:title') or p.title or '').strip()
    if not p.score: return {'title': title, 'text': html.unescape(p.meta.get('og:description', '')).strip()}
    best = max(p.score, key=p.score.get); out = ''
    for cid, t, brk in p.frags:
        if cid != best: continue
        out += ('\n' if brk and out else ' ' if out else '') + t
    text = '\n'.join(l.strip() for l in out.splitlines() if l.strip())
    return {'title': title, 'text': text}


def suggest_name(title):
    """기사 제목 → 파일 이름 제안 (앞쪽 낱말 두 개, 한글·영문·숫자만)"""
    t = re.sub(r'\[[^\]]*\]|\([^)]*\)|<[^>]*>|【[^】]*】', ' ', title or '')
    words = [re.sub(r'[^0-9A-Za-z가-힣]', '', w) for w in re.split(r'[\s,·…|:\-–—"\'“”‘’]+', t)]
    words = [w for w in words if w][:2]
    return '_'.join(words)[:20] or '새영상'


# ── 실행 기록 (실행마다 한 줄) ───────────────────────────────────────────
RLOCK = threading.Lock()


def runs_all(): return jload(RUNS, {'runs': []})['runs']


def run_get(rid): return next((r for r in runs_all() if r['id'] == rid), None)


def run_update(rid, **kw):
    with RLOCK:
        d = jload(RUNS, {'runs': []})
        for r in d['runs']:
            if r['id'] == rid: r.update(kw); jsave(RUNS, d); return r


def run_new(name, inp, note=''):
    with RLOCK:
        d = jload(RUNS, {'runs': []}); rid = max([r['id'] for r in d['runs']] or [0]) + 1
        r = {'id': rid, '시작': now(), '영상': name, '유형': inp.get('type', '자동'), '기사_링크': [a.get('link', '') for a in inp.get('articles', []) if a.get('link')],
             '조건': inp.get('condition', 'selective'), '모드': inp.get('mode', 'mock'), '사람확인': bool(inp.get('human', True)),
             '단계': {}, '상태': '진행 중', '사람_수정': 0, '크레딧': 0, '스키마_재요청': 0, '렌더': '', '비고': note}
        d['runs'].append(r); jsave(RUNS, d); return rid


def run_latest(name):
    rs = [r for r in runs_all() if r['영상'] == name]
    return rs[-1] if rs else None


def run_stats(r):
    """AI기록(이 실행 시작 뒤의 회차들)에서 호출·토큰·비용·검사 수·판정 수·자동 수정 횟수를 센다"""
    log = jload(os.path.join(DESIGN, r['영상'] + '_AI기록.json'), {'회차': []})['회차']
    es = [e for e in log if e.get('시작', '') >= r['시작']]
    calls = [c for e in es for c in e.get('호출', [])]
    tok = sum(sum(v for v in (c.get('토큰') or {}).values() if isinstance(v, int)) for c in calls)
    rules = [x for e in es for x in e.get('검사', []) if str(x.get('검사', '')).startswith('규칙')]
    last_tab = {}
    for e in es:
        for x in e.get('검사', []):
            if x.get('판정표') is not None: last_tab[e.get('단계')] = x['판정표']
    verdicts = {}
    for tab in last_tab.values():
        for row in tab: verdicts[row['판정']] = verdicts.get(row['판정'], 0) + 1
    out = {'API_호출': len(calls), '토큰': tok, '비용_달러': round(sum(c.get('비용_달러') or 0 for c in calls), 4),
           '자동_수정': sum(1 for c in calls if str(c.get('단계', '')).endswith(('고치기', '정정'))), '팩트체크_판정': verdicts,
           '실패_호출': sum(1 for c in calls if c.get('실패')), '실제_호출': bool(calls) and not any(c.get('가짜') for c in calls),
           '기사_해시': next((e.get('기사_해시') for e in reversed(es) if e.get('기사_해시')), None)}
    cs = {}                                                           # 조건부 호출: 회차들을 합친다 (교수님 피드백)
    for e in es:
        for k, v in (e.get('조건부_호출') or {}).items():
            for f, n in v.items(): cs.setdefault(k, {}).setdefault(f, 0); cs[k][f] += n
    out['조건부_호출'] = cs
    if rules:
        out['규칙_초기'] = [len(rules[0].get('오류', [])), len(rules[0].get('주의', []))]
        fin = [len(rules[-1].get('오류', [])), len(rules[-1].get('주의', []))]
        if r.get('화면검사'): fin = [fin[0] + r['화면검사'][0], fin[1] + r['화면검사'][1]]
        out['규칙_최종'] = fin
    return out


# ── 작업(엔진 명령) 하나씩 실행하고 로그·단계 시각을 모은다 ─────────────────────
JOB = {'id': 0, 'name': None, 'title': '', 'lines': [], 'running': False, 'code': None, 'started': None, 'ended': None, 'run': None}
LOCK = threading.Lock()


LAST = {}     # 영상 이름 → 마지막 작업 (구독 모드 '이어서 진행' = 같은 명령을 다시 — 대답 파일이 생겼으니 그다음으로 넘어간다)


def start_job(name, title, cmds, rid=None, after=None):
    with LOCK:
        if JOB['running']: return False
        LAST[name] = (title, cmds, rid, after)
        JOB.update(id=JOB['id'] + 1, name=name, title=title, lines=[], running=True, code=None, started=now(), ended=None, run=rid)
    if rid:                                                      # 이 작업을 어떤 규칙 버전으로 돌렸나 (실행 하나에 작업이 여럿이면 모두 남긴다)
        r = run_get(rid) or {}; lab = RV.label(RV.rules_version()); vs = r.get('규칙_버전') or []
        if lab not in vs: run_update(rid, 규칙_버전=vs + [lab])
    threading.Thread(target=_run, args=(cmds, rid, after), daemon=True).start()
    return True


def _step_mark(rid, n, last=7):
    """'[진행] n' → n 단계 시작, 앞 단계들은 끝 (수정 반영은 5단계라 last=5)"""
    r = run_get(rid)
    if not r: return
    st = r['단계']; t = now()
    for k, v in st.items():
        if int(k) < n and v.get('열림'): v['초'] = v.get('초', 0) + _secs(v['열림'], t); v['끝'] = t; v.pop('열림')
    v = st.setdefault(str(n), {'시작': t, '초': 0}); v['열림'] = t
    if n == last: v['끝'] = t; v.pop('열림')
    run_update(rid, 단계=st)


FIX_MAP = {3: 3, 6: 4, 7: 5}     # 수정 반영 실행: run.py 의 [진행] 3 음성 · 6 렌더링 · 7 완료 → 수정 단계 3·4·5 (1·2 는 feedback.py 의 [수정단계])


def _close_steps(rid):
    r = run_get(rid)
    if not r: return
    t = now()
    for v in r['단계'].values():
        if v.get('열림'): v['초'] = v.get('초', 0) + _secs(v['열림'], t); v['끝'] = t; v.pop('열림')
    run_update(rid, 단계=r['단계'])


def _secs(a, b): return round((datetime.datetime.fromisoformat(b) - datetime.datetime.fromisoformat(a)).total_seconds())


def _run(cmds, rid, after):
    env = dict(os.environ, PYTHONIOENCODING='utf-8', PYTHONUTF8='1')
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    code = 0
    fix = bool(rid) and (run_get(rid) or {}).get('종류') == '수정'
    for cmd in cmds:
        JOB['lines'].append('$ python ' + ' '.join(os.path.relpath(c, ROOT).replace('\\', '/') if os.path.isabs(c) else c for c in cmd[1:]))
        try:
            p = subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, creationflags=flags)
            for raw in p.stdout:
                line = raw.decode('utf-8', 'replace').rstrip('\r\n'); JOB['lines'].append(line)
                if not rid: continue
                m = re.match(r'^\[진행\] (\d)', line)
                if m and not fix: _step_mark(rid, int(m.group(1)))
                elif m and int(m.group(1)) in FIX_MAP: _step_mark(rid, FIX_MAP[int(m.group(1))], 5)
                m = re.match(r'^\[수정단계\] (\d)', line)
                if m and fix: _step_mark(rid, int(m.group(1)), 5)
                if fix and line.startswith('[음성건너뜀]'): run_update(rid, 음성_건너뜀=True)
                if fix and line.startswith('[고침] '):
                    try: run_update(rid, 고침=((run_get(rid) or {}).get('고침') or []) + [json.loads(line[5:])])
                    except ValueError: pass
                if fix and line.startswith('[바뀐곳] '):
                    try: run_update(rid, 바뀐곳=json.loads(line[6:]))
                    except ValueError: pass
                m = re.match(r'^\[크레딧\] (\d+)', line)
                if m: run_update(rid, 크레딧=(run_get(rid) or {}).get('크레딧', 0) + int(m.group(1)))
                m = re.match(r'^\[완성\] (.+?) \| ([\d.]+)', line)
                if m: run_update(rid, 영상_파일=m.group(1).replace('\\', '/'), 영상_길이=float(m.group(2)), 렌더='성공')
                m = re.match(r'^\[(렌더실패|실패)\] (.*)', line)
                if m: run_update(rid, 렌더='실패', 실패_이유=m.group(2)[:200])
                m = re.match(r'^\[스키마재요청\] (\d+)', line)
                if m: run_update(rid, 스키마_재요청=(run_get(rid) or {}).get('스키마_재요청', 0) + int(m.group(1)))
                if line.startswith('[렌더경고]'): run_update(rid, 렌더경고=((run_get(rid) or {}).get('렌더경고') or [])[:30] + [line[7:].strip()[:120]])
                m = re.match(r'^\[설계검사\] 오류 (\d+) 주의 (\d+)', line)
                if m: run_update(rid, 설계검사=[int(m.group(1)), int(m.group(2))])
                m = re.match(r'^\[화면검사\] 오류 (\d+) 주의 (\d+)', line)
                if m: run_update(rid, 화면검사=[int(m.group(1)), int(m.group(2))])
            code = p.wait()
        except Exception as e:                                   # 실행 자체가 안 되면 로그에 남긴다
            JOB['lines'].append(f'실행하지 못했어요: {type(e).__name__}'); code = -1
        if code != 0: break
    if rid:
        _close_steps(rid); r = run_get(rid) or {}
        pend = bool(pending(JOB['name']))
        status = ('완료' if ('5' if fix else '7') in r.get('단계', {}) else after if code == 0 and after else '진행 중' if code == 0
                  else '구독 모드: AI 대답 대기' if pend else '사람 확인 필요 (교차 검증)' if code == 2 else '팩트체크 틀림 남음' if code == 3
                  else '실패 (렌더할 수 없음)' if r.get('렌더') == '실패' else '멈춤 (오류)')
        r = run_update(rid, 상태=status, 끝=now(), **run_stats(r)) or r
        st = r.get('단계', {})
        if st: run_update(rid, 총_초=sum(v.get('초', 0) for v in st.values()))
    JOB.update(running=False, code=code, ended=now())


# ── 추천 뉴스 (코드/도구/추천.py — 영상 작업과 따로 돈다) ─────────────────────────
sys.path.insert(0, os.path.join(CODE, '도구'))
REC = {'running': False, 'lines': [], 'error': None}
YT_AUTH = {'running': False, 'error': None}      # 유튜브 연결(브라우저 허락) 진행 상태 (코드/도구/유튜브.py)


def rec_start():
    if REC['running']: return False
    REC.update(running=True, lines=[], error=None)

    def work():
        import 추천 as RC
        try: RC.run(fetch_article, log=lambda s: REC['lines'].append(s))
        except SystemExit as e: REC['error'] = str(e)
        except Exception as e: REC['error'] = f'{type(e).__name__}: {e}'
        REC['running'] = False
    threading.Thread(target=work, daemon=True).start()
    return True


def rec_state():
    import 추천 as RC
    last = RC.latest() or {}
    made = {a.get('link') for p in glob.glob(os.path.join(DESIGN, '*_입력.json')) for a in (jload(p, {}).get('articles') or [])}
    ex = set(jload(RC.EXCLUDE, []))
    for it in last.get('추천', []):
        it['만듦'] = it['링크'] in made; it['제외'] = it['링크'] in ex; it['이름_제안'] = suggest_name(it['제목'])
    return {'running': REC['running'], 'lines': REC['lines'][-12:], 'error': REC['error'], 'last': last or None}


# ── 영상(프로젝트) 상태 읽기 ──────────────────────────────────────────────
def names():
    out = set()
    for p in glob.glob(os.path.join(DESIGN, '*_기사.txt')): out.add(os.path.basename(p)[:-len('_기사.txt')])
    for p in glob.glob(os.path.join(DESIGN, '*.json')):
        n = os.path.splitext(os.path.basename(p))[0]
        if not n.endswith(SIDE): out.add(n)
    return sorted(out, key=lambda n: -max([os.path.getmtime(p) for p in glob.glob(os.path.join(DESIGN, n + '*'))] or [0]))


def credits(plan):
    """run.make_voice 와 같은 셈: 발음사전을 적용한 줄을 띄어쓰기로 이은 글자 수"""
    lines = [l.strip() for l in B.script_text(plan).splitlines() if l.strip()]; pron = C.pron_pairs(); tts = []
    for l in lines:
        for a, b in pron: l = l.replace(a, b)
        tts.append(l)
    return len(' '.join(tts))


def pending(name):
    out = []
    for f in sorted(glob.glob(os.path.join(TEST, name, '*_요청.md'))):
        if not os.path.exists(f[:-len('_요청.md')] + '.json'): out.append({'step': os.path.basename(f)[:-len('_요청.md')], 'file': rel(f)})
    return out


def extras(spoken, subs, plan, pron):
    """낭독문 단어마다: 자막에 없는 말인가 (음성은 자막보다 말을 더 할 수 있다 → 색으로 표시)"""
    words = re.findall(r'\S+', spoken)
    A, owner = '', []
    for i, w in enumerate(words):
        f = C.spoken_form(w, plan, pron); A += f; owner += [i] * len(f)
    Bs = C.spoken_form(' '.join(subs), plan, pron)
    hit = [0] * len(words); size = [0] * len(words)
    for i in owner: size[i] += 1
    for a, _, n in difflib.SequenceMatcher(None, A, Bs, autojunk=False).get_matching_blocks():
        for j in range(a, a + n): hit[owner[j]] += 1
    return [{'w': w, 'extra': bool(subs) and size[i] > 0 and hit[i] * 2 < size[i]} for i, w in enumerate(words)]


def voice_view(plan):
    """음성 낭독문 칸: 장면별 낭독문 + 자막에 없는 말 + 통짜 음성에서 그 장면 구간(초)"""
    vs, meta, _ = C.voice_state(plan)
    if vs != '같음': return None
    seq = [c for c in meta['characters'] if c['text'].strip()]; k = 0; pron = C.pron_pairs(); out = []
    use_raw = sum(B.RN.tts_count(sc['spoken']) for sc in plan['scenes']) != len(seq)   # 예전 사전으로 녹음한 음성이면 낭독문 글자 그대로
    for sc in plan['scenes']:
        n = len(B.RN.raw_origins(sc['spoken'])) if use_raw else B.RN.tts_count(sc['spoken']); part = seq[k:k + n]; k += n      # 발음사전으로 늘어난 글자까지 (AI→에이아이)
        out.append({'words': extras(sc['spoken'], [t for t, _ in sc.get('subs', [])], plan, pron),
                    'start': round(max(0, part[0]['start'] - 0.08), 2) if part else 0, 'end': round(part[-1]['end'] + 0.06, 2) if part else 0})
    return {'wav': rel(os.path.join(TTS_OUT, plan['voice'] + '.wav')), 'v': int(os.path.getmtime(os.path.join(TTS_OUT, plan['voice'] + '.wav'))), 'scenes': out}


def script_check(name):
    """대본 단계의 마지막 검사 결과 (자막 확인 칸 위에 띄울 것)"""
    log = jload(os.path.join(DESIGN, name + '_AI기록.json'), {'회차': []})['회차']
    es = [e for e in log if e.get('단계') in ('대본', '전부')]
    if not es: return None
    e = es[-1]; rules = [x for x in e.get('검사', []) if str(x.get('검사', '')).startswith('규칙')]
    tabs = [x['판정표'] for x in e.get('검사', []) if x.get('판정표') is not None]
    rows = [{'판정': r['판정'], '장면': r['장면'], '글': r['글'], '이유': r['이유'], '근거': r['근거']} for r in (tabs[-1] if tabs else []) if r['판정'] in ('틀림', '근거없음', '근거약함', '의도된과장', '곁가지')]   # 곁가지 = 강조 판정 (2026-11-29, '주의'로 보임)
    return {'결과': e.get('결과'), '시작': e.get('시작'), '가짜': bool(e.get('가짜_대답')),
            '오류': rules[-1].get('오류', []) if rules else [], '주의': rules[-1].get('주의', []) if rules else [], '지적': rows,
            '판정': ({k: sum(1 for r in tabs[-1] if r['판정'] == k) for k in VERDICTS} if tabs else {})}


EVAL_VERDICTS = ('맞음', '틀림', '근거없음', '의도된과장', '해당없음')
USABLE_CHECKS = ('화면 잘림·겹침 없음', '숫자 발음 맞음', '자막·음성 동기 맞음', '사실 오류 없음')


def eval_path(name): return os.path.join(EVAL_DIR, name + '.json')


def eval_load(name): return jload(eval_path(name), {'영상': {}})


def eval_save(name, file, data):
    """영상 파일 하나의 사람 평가를 저장 (교수님 피드백: 만들어진 영상 ≠ 사용 가능한 영상, 사람 수정 전/후, 사람 작업 시간, 원문 대조 사실성)"""
    e = eval_load(name)
    checks = {k: bool((data.get('체크') or {}).get(k)) for k in USABLE_CHECKS}
    facts = {str(k): v for k, v in (data.get('사실성') or {}).items() if v in EVAL_VERDICTS}
    texts = {str(k): str(v)[:300] for k, v in (data.get('사실성_글') or {}).items() if str(k) in facts}
    try: mins = max(0.0, round(float(data.get('사람_작업_분') or 0), 1))
    except (TypeError, ValueError): mins = 0.0
    e['영상'][file] = {'단계': data.get('단계') if data.get('단계') in ('수정 전', '수정 후') else '수정 전', '체크': checks,
                     '사용_가능': all(checks.values()), '메모': str(data.get('메모') or '')[:500], '사람_작업_분': mins,
                     '사실성': facts, '사실성_글': texts, '저장': now()}
    os.makedirs(EVAL_DIR, exist_ok=True); jsave(eval_path(name), e)
    return e['영상'][file]


def eval_summary(name, file):
    x = eval_load(name)['영상'].get(file or '')
    if not x: return {}
    c = {v: sum(1 for y in x['사실성'].values() if y == v) for v in EVAL_VERDICTS}
    return {'평가_단계': x['단계'], '사용_가능': '예' if x['사용_가능'] else '아니오', '사람_작업_분': x['사람_작업_분'], **{f'사실성_{k}': n for k, n in c.items()}}


def project(name):
    d = {'name': name}
    ap = os.path.join(DESIGN, name + '_기사.txt')
    d['article'] = open(ap, encoding='utf-8').read() if os.path.exists(ap) else ''
    d['input'] = jload(os.path.join(DESIGN, name + '_입력.json'), None)
    pj = os.path.join(DESIGN, name + '.json')
    if os.path.exists(pj):
        plan = B.load(pj); has_screen = any('layout' in sc for sc in plan['scenes'])
        d['plan'] = {'stage': plan.get('stage') or ('화면' if has_screen else '대본'), 'has_screen': has_screen, 'type': plan.get('type') or EXAMPLE_TYPES.get(name),
                     'type_reason': plan.get('type_reason'), 'date': plan.get('date'),
                     'scenes': [{'role': sc.get('role', ''), 'subs': [t for t, _ in sc.get('subs', [])], 'spoken': sc.get('spoken', '')} for sc in plan['scenes']],
                     'modified': datetime.datetime.fromtimestamp(os.path.getmtime(pj)).strftime('%m-%d %H:%M')}
        if has_screen:                                                  # 사실성 검수 목록 (코드가 뽑아서 두 조건 똑같이)
            try: d['claims'] = [{k: c[k] for k in ('id', '장면', '종류', '글')} for c in FC.claims(plan)]
            except Exception: d['claims'] = []
        d['eval'] = eval_load(name)['영상']
        s0 = plan['scenes'][0] if plan['scenes'] else {}
        if s0.get('layout') == 'intro' and isinstance(s0.get('title'), dict) and isinstance(s0.get('highlight'), dict):
            d['plan']['intro'] = [s0['title'].get('text', ''), s0['highlight'].get('text', '')]
        vs, _, why = C.voice_state(plan); d['voice'] = {'state': vs, 'why': why, 'credits': credits(plan)}
        try: d['voice_view'] = voice_view(plan)
        except Exception: d['voice_view'] = None                     # 전부 LLM 설계가 깨져 있어도 화면은 열리게
        cond = plan.get('condition') or ('all_llm' if name.endswith(ALL_SUFFIX) else 'selective')
        st = d['plan']['stage']
        d['plan'].update(condition=cond, phase='대본' if st == '대본' or (st == '전부' and vs != '같음') else '완성')
    base = os.path.join(DESIGN, name)
    if os.path.exists(base + '_확인요청.md'):
        d['dispute'] = {'md': open(base + '_확인요청.md', encoding='utf-8').read(), **jload(base + '_확인요청.json', {})}
    d['pending'] = pending(name)
    d['check'] = script_check(name)
    vids = glob.glob(os.path.join(VIDEO, f'뉴스한컷_{name}_v*.mp4')) + glob.glob(os.path.join(VIDEO, f'뉴스한컷_{name}_selective_v*.mp4'))
    base = name[:-len(ALL_SUFFIX)] if name.endswith(ALL_SUFFIX) else name
    d['base'] = base
    d['blind_ready'] = bool(glob.glob(os.path.join(VIDEO, f'뉴스한컷_{base}_selective_v*.mp4')) and glob.glob(os.path.join(VIDEO, f'뉴스한컷_{base}_all_llm_v*.mp4')))
    d['videos'] = [{'file': rel(v), 'name': os.path.basename(v), 'time': datetime.datetime.fromtimestamp(os.path.getmtime(v)).strftime('%m-%d %H:%M')}
                   for v in sorted(vids, key=os.path.getmtime, reverse=True)]
    d['run'] = run_latest(name)
    d['feedback'] = FBK.jload(FBK.fb_path(name), {'items': []})['items']
    d['proposals'] = [r for r in FBK.jload(FBK.PROPOSALS, {'rules': []})['rules'] if r['video'] == name and r['status'] == '대기']
    return d


THUMBS = os.path.join(VIDEO, '_썸네일')
VID_RE = re.compile(r'^뉴스한컷_(.+)_v(\d+)\.mp4$')


def article_info(name):
    """영상(프로젝트)의 기사 제목·링크: 입력.json → 없으면 기사.txt 첫 줄"""
    inp = jload(os.path.join(DESIGN, name + '_입력.json'), {}) or {}
    arts = [a for a in inp.get('articles', []) if a.get('title') or a.get('link')]
    if arts: return {'title': arts[0].get('title', ''), 'link': arts[0].get('link', ''), 'more': len(arts) - 1}
    p = os.path.join(DESIGN, name + '_기사.txt')
    if os.path.exists(p):
        text = open(p, encoding='utf-8').read()
        lines = [l.strip() for l in text.splitlines() if l.strip() and not l.lstrip().startswith('#')]   # '#' 줄은 파일 설명
        src = next((m for m in (re.match(r'^-\s*(.+?)\s*["“](.+?)["”]', l) for l in lines) if m), None)    # '- 매체 "제목" (날짜)' 형식 (예전 기사 정리 파일)
        title = f'{src.group(1)} “{src.group(2)}”' if src else re.sub(r'^\[기사 \d+\]\s*', '', lines[0]) if lines else ''
        link = re.search(r'https?://\S+', text)
        return {'title': title[:70], 'link': link.group(0) if link else '', 'more': 0}
    return {'title': '', 'link': '', 'more': 0}


def videos_list():
    """영상 폴더의 최종 영상 → 이름별 묶음 (최신 버전 먼저). 정보는 실행 기록 → 입력·설계에서"""
    runs = {r.get('영상_파일'): r for r in runs_all() if r.get('영상_파일')}
    groups = {}
    for p in glob.glob(os.path.join(VIDEO, '뉴스한컷_*_v*.mp4')):
        m = VID_RE.match(os.path.basename(p))
        if not m: continue
        stem, ver = m.group(1), int(m.group(2))
        cond = 'selective' if stem.endswith('_selective') else 'all_llm' if stem.endswith(ALL_SUFFIX) else None
        name = stem[:-len('_selective')] if cond == 'selective' else stem
        r = runs.get(rel(p)) or {}
        plan = jload(os.path.join(DESIGN, name + '.json'), {}) or {}
        info = article_info(name)
        groups.setdefault(stem, []).append({
            'file': rel(p), 'file_name': os.path.basename(p), 'stem': stem, 'version': ver, 'name': name,
            'condition': r.get('조건') or cond or plan.get('condition') or 'selective', 'type': plan.get('type') or EXAMPLE_TYPES.get(name) or '',
            'date': datetime.datetime.fromtimestamp(os.path.getmtime(p)).strftime('%Y-%m-%d %H:%M'), 'mtime': os.path.getmtime(p),
            'title': info['title'], 'link': (r.get('기사_링크') or [info['link']])[0] if (r.get('기사_링크') or info['link']) else '',
            'rules': ' → '.join(r.get('규칙_버전') or []) or '', 'length': r.get('영상_길이'), 'run': r.get('id'), 'has_project': os.path.exists(os.path.join(DESIGN, name + '.json'))})
    out = []
    for stem, vs in groups.items():
        vs.sort(key=lambda v: v['version'], reverse=True)
        out.append({'stem': stem, 'latest': vs[0], 'older': vs[1:]})
    out.sort(key=lambda g: g['latest']['mtime'], reverse=True)
    return out


def thumb(relpath):
    """영상 1.5초 지점 한 장 (ffmpeg) → 영상/_썸네일/{파일}.jpg 캐시 (영상이 더 새것이면 다시)"""
    p = os.path.realpath(os.path.join(ROOT, relpath))
    if not (p.startswith(os.path.realpath(VIDEO) + os.sep) and p.endswith('.mp4') and os.path.isfile(p)): return None
    os.makedirs(THUMBS, exist_ok=True); t = os.path.join(THUMBS, os.path.basename(p)[:-4] + '.jpg')
    if not os.path.exists(t) or os.path.getmtime(t) < os.path.getmtime(p):
        subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-ss', '1.5', '-i', p, '-frames:v', '1', '-vf', 'scale=270:-2', '-q:v', '4', t],
                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0), timeout=60)
    return t if os.path.exists(t) else None


def rules_state():
    props = FBK.jload(FBK.PROPOSALS, {'rules': []})['rules']
    ov = LY.knob_overrides()
    led = RV.ledger()
    return {'proposals': sorted(props, key=lambda r: (r['status'] != '대기', r['time']), reverse=False),
            'learned': led['rules'], 'version': led['version'], 'history': led['history'][::-1], 'frozen': led['frozen'], 'style': RV.style_hash(), 'refs_version': RV.refs_version(),
            'knobs': [{'key': k, 'value': ov.get(k, d), 'default': d, 'desc': desc} for k, (d, desc) in LY.KNOB_DEFAULTS.items()]}


# ── 엔진 명령 ─────────────────────────────────────────────────────────
PY, PLAN, RUN = sys.executable, os.path.join(ENGINE, 'plan.py'), os.path.join(ENGINE, 'run.py')


def inp_of(name): return jload(os.path.join(DESIGN, name + '_입력.json'), {}) or {}


UI_SET = os.path.join(ROOT, '기록', 'UI설정.json')


def ai_mode():
    """AI 모드 = UI 전체 설정 하나 (2026-11-29: 영상마다가 아니라 지금 모드로 — API 로 만든 영상도 수정 반영은 구독 모드로 할 수 있게)"""
    return 'mock' if jload(UI_SET, {}).get('mode') == 'mock' else 'api'


def mock_of(name):
    """구독 모드면 --mock 영상이름 (API 모드인데 키가 없으면 막는다)"""
    if ai_mode() == 'api':
        if not AI.api_key(): raise ValueError('API 모드인데 AI 키가 없어요. 키를 저장하거나 ⚙ 설정에서 구독 모드로 바꿔 주세요.')
        return []
    return ['--mock', name]


def cond_of(name): return inp_of(name).get('condition') or ('all_llm' if name.endswith(ALL_SUFFIX) else 'selective')


def cmd_script(name):
    hook = inp_of(name).get('hook') or ''
    vt = inp_of(name).get('type')
    vt = ['--voice-type', vt] if vt in TYPES else []                                  # 목소리 유형: 사람이 고른 유형 (두 조건 같은 목소리)
    if cond_of(name) == 'all_llm': return [PY, PLAN, name, '전부', '--condition', 'all_llm'] + (['--hook', hook] if hook else []) + vt + mock_of(name)   # 전부 LLM: 한 번에, 유형 선택 없음 (후킹 포인트는 같이)
    t = inp_of(name).get('type', '자동')
    return [PY, PLAN, name, '대본', '--condition', 'selective'] + (['--type', t] if t in TYPES else []) + (['--hook', hook] if hook else []) + vt + mock_of(name)


def cmds_after_script(name):
    """선택적: ③ 음성 → ④ 화면 구성 → ⑤ 화면 체크 → ⑥ 렌더링 → ⑦ (멈춤 없이). 전부 LLM: ③ 음성 → ⑥ 렌더링 → ⑦ (④⑤ 없음)"""
    if not env_has(KEYS['voice']): raise ValueError('음성 키(타입캐스트)가 없어요. 키를 저장해 주세요.')
    if cond_of(name) == 'all_llm': return [[PY, RUN, name, '--voice', '--yes', '--condition', 'all_llm']]
    return [[PY, RUN, name, '--voice', '--yes', '--condition', 'selective'], [PY, PLAN, name, '화면', '--condition', 'selective'] + mock_of(name),
            [PY, RUN, name, '--condition', 'selective']]


def gather_articles(name, links):
    """링크마다 서버에서 제목·본문을 가져온다. 링크가 없으면 저장된 기사를 그대로 쓴다 (예전에 본문으로 만든 영상)"""
    arts = []
    for url in links:
        a = fetch_article(url)
        if not a['text'].strip(): raise ValueError(f'본문을 찾지 못했어요: {url}')
        arts.append(dict(a, link=url))
    return arts


def save_article(name, articles):
    """기사 여러 개 → 설계/이름_기사.txt 하나 (한 영상으로 합쳐 설계). 덮어쓰기 전에 보관"""
    parts = []
    for i, a in enumerate(articles, 1):
        text = (a.get('text') or '').strip()
        if not text: continue
        head = f"[기사 {i}]" + (f" {a['title'].strip()}" if a.get('title') else '') + (f"\n링크: {a['link'].strip()}" if a.get('link') else '')
        parts.append(head + '\n\n' + text if len(articles) > 1 or a.get('title') or a.get('link') else text)
    if not parts: raise ValueError('기사 본문이 비어 있어요 (링크는 "가져오기" 로 본문을 채워 주세요)')
    p = os.path.join(DESIGN, name + '_기사.txt'); os.makedirs(DESIGN, exist_ok=True)
    if os.path.exists(p):
        keep = os.path.join(DESIGN, '_이전'); os.makedirs(keep, exist_ok=True)
        shutil.copy2(p, os.path.join(keep, f'{name}_기사_{datetime.datetime.now():%Y%m%d_%H%M%S}.txt'))
    open(p, 'w', encoding='utf-8').write('\n\n'.join(parts) + '\n')


# ── HTTP ──────────────────────────────────────────────────────────────
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def send_json(self, obj, code=200):
        b = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        self.send_response(code); self.send_header('Content-Type', 'application/json; charset=utf-8'); self.send_header('Content-Length', str(len(b)))
        self.send_header('Cache-Control', 'no-store'); self.end_headers(); self.wfile.write(b)

    def body(self):
        n = int(self.headers.get('Content-Length') or 0)
        return json.loads(self.rfile.read(n).decode('utf-8') or '{}')

    def send_file(self, path, ctype):
        size = os.path.getsize(path); start, end = 0, size - 1
        m = re.match(r'bytes=(\d*)-(\d*)', self.headers.get('Range') or '')
        if m:                                                    # 영상·음성 앞뒤로 넘기기(Range)
            start = int(m.group(1) or 0); end = min(int(m.group(2)) if m.group(2) else size - 1, size - 1)
            self.send_response(206); self.send_header('Content-Range', f'bytes {start}-{end}/{size}')
        else: self.send_response(200)
        self.send_header('Content-Type', ctype); self.send_header('Accept-Ranges', 'bytes'); self.send_header('Content-Length', str(end - start + 1))
        self.end_headers()
        try:
            with open(path, 'rb') as f:
                f.seek(start); left = end - start + 1
                while left > 0:
                    chunk = f.read(min(1 << 20, left))
                    if not chunk: break
                    self.wfile.write(chunk); left -= len(chunk)
        except (ConnectionResetError, BrokenPipeError, ConnectionAbortedError): pass

    def safe(self, relpath, roots):
        p = os.path.realpath(os.path.join(ROOT, relpath))
        return p if any(p.startswith(os.path.realpath(r) + os.sep) for r in roots) and os.path.isfile(p) else None

    def do_GET(self):
        u = urllib.parse.urlparse(self.path); q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        try:
            if u.path == '/':
                return self.send_file(os.path.join(HERE, 'index.html'), 'text/html; charset=utf-8')
            if u.path == '/logo.png':
                return self.send_file(os.path.join(ROOT, '자산', '로고_뉴스한컷.png'), 'image/png')
            if u.path == '/api/state':
                return self.send_json(dict(keys_state(), mode=ai_mode(), names=names(), types=list(TYPES), conditions=CONDITIONS,
                                           recent=[{'name': n, 'run': (run_latest(n) or {}).get('상태', '')} for n in names()[:12]],
                                           job={k: JOB[k] for k in ('id', 'name', 'title', 'running', 'code', 'run')}))
            if u.path == '/api/project':
                n = q.get('name', '')
                if not NAME_RE.match(n): return self.send_json({'error': '이름이 올바르지 않아요'}, 400)
                return self.send_json(project(n))
            if u.path == '/api/rules': return self.send_json(rules_state())
            if u.path == '/api/runs':                             # 영상 목록도 이걸 쓴다 (기사 제목을 붙여서)
                rs = runs_all()[::-1]; titles = {}
                for r in rs:
                    if r['영상'] not in titles: titles[r['영상']] = article_info(r['영상'])['title']
                    r['기사_제목'] = titles[r['영상']]
                return self.send_json({'runs': rs, 'steps': STEPS})
            if u.path == '/api/videos': return self.send_json({'groups': videos_list()})
            if u.path == '/api/recommend': return self.send_json(rec_state())
            if u.path == '/api/youtube':                          # 연결 상태 + (file 이 있으면) 그 영상의 업로드 기록
                import 유튜브 as YT
                f = q.get('file', '')
                return self.send_json(dict(YT.state(), auth=YT_AUTH, record=YT.record_of(f) if f else None))
            if u.path == '/api/thumb':                            # 썸네일 (없으면 만들어 캐시)
                t = thumb(q.get('file', ''))
                if not t: self.send_response(404); self.end_headers(); return
                return self.send_file(t, 'image/jpeg')
            if u.path == '/api/refs':
                d = REFS.load()
                return self.send_json({'version': d['version'], 'items': d['items'][::-1], 'history': d['history'][::-1][:50], 'kinds': REFS.KINDS,
                                       'kind_desc': REFS.KIND_DESC, 'fields': REFS.FIELDS, 'frozen': RV.ledger()['frozen']})
            if u.path == '/api/runs.csv':
                buf = io.StringIO(); w = csv.writer(buf)
                head = ['id', '실행 시각', '영상', '유형', '기사 링크', '조건', '모드', '사람 확인', '상태', '렌더', '스키마 재요청'] + [f'{i} {s} (초)' for i, s in enumerate(STEPS, 1)] + \
                       ['총 시간(초)', '타입캐스트 크레딧', 'API 호출 수', '토큰', '비용($)', '규칙 오류 초기', '규칙 주의 초기', '규칙 오류 최종', '규칙 주의 최종',
                        '판정 맞음', '판정 근거약함', '판정 근거없음', '판정 틀림', '판정 해당없음', '판정 의도된과장', '실패 호출', '실제 API', '기사 해시', '조건부 호출(기회/호출/개선/악화)', '평가 단계', '사용 가능', '사람 작업(분)', '사실성 맞음', '사실성 틀림', '사실성 근거없음', '사실성 의도된과장', '사실성 해당없음', '자동 수정', '사람 수정', '영상 길이(초)', '영상 파일', '규칙 버전', '비고']
                w.writerow(head)
                for r in runs_all():
                    st, v = r.get('단계', {}), r.get('팩트체크_판정', {}); ri, rf = r.get('규칙_초기', ['', '']), r.get('규칙_최종', ['', ''])
                    ev = eval_summary(r['영상'], r.get('영상_파일'))
                    w.writerow([r['id'], r['시작'], r['영상'], r.get('유형'), ' '.join(r.get('기사_링크', [])), r.get('조건'), r.get('모드'), 'ON' if r.get('사람확인') else 'OFF',
                                r.get('상태'), r.get('렌더', ''), r.get('스키마_재요청', 0)] + [st.get(str(i), {}).get('초', '') for i in range(1, 8)] +
                               [r.get('총_초', ''), r.get('크레딧', ''), r.get('API_호출', ''), r.get('토큰', ''), r.get('비용_달러', ''), ri[0], ri[1], rf[0], rf[1],
                                v.get('맞음', 0), v.get('근거약함', 0), v.get('근거없음', 0), v.get('틀림', 0), v.get('해당없음', 0), v.get('의도된과장', 0),
                                r.get('실패_호출', 0), '예' if r.get('실제_호출') else '아니오(모의)', r.get('기사_해시', ''),
                                ' / '.join(f"{k} {x.get('기회', 0)}/{x.get('호출', 0)}/{x.get('개선', 0)}/{x.get('악화', 0)}" for k, x in (r.get('조건부_호출') or {}).items()),
                                *[ev.get(k, '') for k in ('평가_단계', '사용_가능', '사람_작업_분', '사실성_맞음', '사실성_틀림', '사실성_근거없음', '사실성_의도된과장', '사실성_해당없음')], r.get('자동_수정', ''), r.get('사람_수정', 0),
                                r.get('영상_길이', ''), r.get('영상_파일', ''), ' → '.join(r.get('규칙_버전') or []), r.get('비고', '')])
                b = ('﻿' + buf.getvalue()).encode('utf-8')               # 엑셀에서 한글이 깨지지 않게 BOM
                self.send_response(200); self.send_header('Content-Type', 'text/csv; charset=utf-8')
                self.send_header('Content-Disposition', "attachment; filename*=UTF-8''" + urllib.parse.quote(f'뉴스한컷_실행기록_{datetime.date.today():%Y%m%d}.csv'))
                self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b); return
            if u.path == '/api/job':
                s = int(q.get('since', 0))
                return self.send_json(dict({k: JOB[k] for k in ('id', 'name', 'title', 'running', 'code', 'started', 'ended', 'run')}, lines=JOB['lines'][s:], total=len(JOB['lines'])))
            if u.path == '/api/text':                             # 요청·확인 문서 보기 (AI시험·설계 폴더의 글 파일만)
                p = self.safe(q.get('path', ''), [TEST, DESIGN])
                if not p or not p.endswith(('.md', '.txt', '.json')): return self.send_json({'error': '볼 수 없는 파일'}, 404)
                return self.send_json({'text': open(p, encoding='utf-8').read()})
            if u.path == '/file':                                 # 영상(영상 폴더) · 음성(tts_tool/output 의 wav)
                p = self.safe(q.get('path', ''), [VIDEO, TTS_OUT])
                if not p or not p.endswith(('.mp4', '.png', '.wav')): self.send_response(404); self.end_headers(); return
                return self.send_file(p, 'video/mp4' if p.endswith('.mp4') else 'audio/wav' if p.endswith('.wav') else 'image/png')
            self.send_response(404); self.end_headers()
        except Exception as e:
            self.send_json({'error': f'{type(e).__name__}: {e}'}, 500)

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        try:
            b = self.body(); n = b.get('name', '')
            if u.path == '/api/keys':                             # 키는 .env 에만. 값은 돌려주지도, 기록하지도 않는다
                try:
                    for k, var in KEYS.items():
                        v = (b.get(k) or '').strip()
                        if not v: continue
                        if len(v) > 400 or re.search(r'\s', v): return self.send_json({'error': f'{"AI" if k == "ai" else "음성"} 키 모양이 올바르지 않아요'}, 400)
                        env_set(var, v)
                except OSError: return self.send_json({'error': '키를 저장하지 못했어요 (tts_tool/.env 파일을 확인해 주세요)'}, 500)
                return self.send_json(keys_state())
            if u.path == '/api/resume':                           # 구독 모드: 대답 파일을 쓴 뒤 멈춘 작업을 같은 명령으로 다시 (처음부터가 아니라 이어서)
                if JOB['running']: return self.send_json({'error': '다른 작업이 진행 중이에요'}, 409)
                if n not in LAST:
                    return self.send_json({'error': '이어서 할 작업 기록이 없어요 (UI 를 다시 켰다면 원래 버튼을 한 번 눌러 주세요 — 대답 파일은 그대로 써요)'}, 400)
                title, cmds, rid, after = LAST[n]
                if rid: run_update(rid, 상태='진행 중')
                start_job(n, title, cmds, rid, after); return self.send_json({'ok': True})
            if u.path == '/api/mode':                             # AI 모드: api | mock(구독 — Claude Code 가 대답 파일을 쓴다)
                s = jload(UI_SET, {}); s['mode'] = 'mock' if b.get('mode') == 'mock' else 'api'; jsave(UI_SET, s)
                return self.send_json({'mode': ai_mode()})
            if u.path == '/api/youtube':                          # 유튜브: 연결(브라우저 허락) · 올리기(비공개, 가연님이 OK 를 눌렀을 때만)
                import 유튜브 as YT
                act = b.get('action')
                if act == 'auth':
                    if YT_AUTH['running']: return self.send_json({'error': '이미 연결 중이에요 (브라우저 창을 확인해 주세요)'}, 409)
                    if not os.path.exists(YT.SECRET): return self.send_json({'error': 'tts_tool 폴더에 youtube_client_secret.json 을 먼저 넣어 주세요 (설정 화면 안내)'}, 400)
                    YT_AUTH.update(running=True, error=None)

                    def work():
                        try: YT.authorize()
                        except BaseException as e: YT_AUTH['error'] = str(e)[:300]
                        YT_AUTH['running'] = False
                    threading.Thread(target=work, daemon=True).start()
                    return self.send_json(dict(YT.state(), auth=YT_AUTH))
                if act == 'upload':
                    f = (b.get('file') or '').replace('\\', '/')
                    if not NAME_RE.match(n) or not self.safe(f, [VIDEO]) or not f.endswith('.mp4'): return self.send_json({'error': '잘못된 영상'}, 400)
                    if not YT.state()['connected']: return self.send_json({'error': '유튜브 연결이 필요해요 (⚙ 설정 → 유튜브 연결)'}, 400)
                    YT.upload_bg(f, n, why='OK · ' + ('수정 반영본' if re.search(r'_v([2-9]|\d{2,})\.mp4$', f) else '첫 영상'))
                    return self.send_json(dict(YT.state(), auth=YT_AUTH, record=YT.record_of(f)))
                return self.send_json({'error': '잘못된 요청'}, 400)
            if u.path == '/api/recommend':                        # 추천 받기 · 제외 (영상 작업 중에도 된다)
                if b.get('action') == 'exclude':
                    import 추천 as RC
                    link = (b.get('link') or '').strip()
                    if not link.startswith('http'): return self.send_json({'error': '잘못된 링크'}, 400)
                    RC.exclude(link); return self.send_json(rec_state())
                if not keys_state()['api_key']: return self.send_json({'error': 'API 연결이 필요해요. ⚙ 설정에서 AI 키를 넣어 주세요.'}, 400)
                if not rec_start(): return self.send_json({'error': '이미 추천을 받는 중이에요'}, 409)
                return self.send_json(rec_state())
            if u.path == '/api/fetch':
                try: a = fetch_article((b.get('url') or '').strip())
                except ValueError as e: return self.send_json({'error': str(e)}, 400)
                except Exception as e: return self.send_json({'error': f'기사를 가져오지 못했어요 ({type(e).__name__}). 본문을 직접 붙여 넣어 주세요.'}, 502)
                return self.send_json(dict(a, name=suggest_name(a['title'])))
            if u.path == '/api/rules':                           # 규칙 등록·등록 안 함·빼기·충돌 검사·동결 (가연님이 정함)
                rid, act = b.get('id', ''), b.get('action')
                try:
                    if act == 'freeze': FBK.freeze((b.get('reason') or '').strip()[:80]); return self.send_json(rules_state())
                    if act == 'unfreeze': FBK.unfreeze(); return self.send_json(rules_state())
                    if not re.match(r'^[RL]\d{1,4}$', rid) or act not in ('approve', 'reject', 'remove', 'conflict'): return self.send_json({'error': '잘못된 요청'}, 400)
                    if act == 'conflict':                         # 소넷이 확정 규칙과 대조 (AI 호출이라 작업으로 돌린다)
                        pr = next((x for x in FBK.jload(FBK.PROPOSALS, {'rules': []})['rules'] if x['id'] == rid), None)
                        if not pr: return self.send_json({'error': f'제안이 없어요: {rid}'}, 400)
                        try: mk = mock_of(pr['video'])
                        except ValueError as e: return self.send_json({'error': str(e)}, 400)
                        if not start_job(pr['video'], f'충돌 검사 {rid}', [[PY, os.path.join(ENGINE, 'feedback.py'), '--conflict', rid] + mk]):
                            return self.send_json({'error': '다른 작업이 아직 돌고 있어요'}, 409)
                        return self.send_json(dict(rules_state(), job=JOB['id']))
                    if act == 'approve': FBK.approve(rid, force=bool(b.get('force')))
                    else: {'reject': FBK.reject, 'remove': FBK.remove}[act](rid)
                except SystemExit as e: return self.send_json({'error': str(e)}, 400)
                return self.send_json(rules_state())
            if u.path == '/api/refs':                             # 후킹 레퍼런스 추가·수정·삭제 (동결 중에는 막힘)
                act, hid = b.get('action'), b.get('id', '')
                try:
                    if act == 'add': REFS.add(b)
                    elif act in ('update', 'delete'):
                        if not re.match(r'^H\d{1,5}$', hid): return self.send_json({'error': '잘못된 레퍼런스 번호'}, 400)
                        REFS.update(hid, b) if act == 'update' else REFS.delete(hid)
                    else: return self.send_json({'error': '잘못된 요청'}, 400)
                except SystemExit as e: return self.send_json({'error': str(e)}, 400)
                return self.send_json({'ok': True, 'version': REFS.version()})
            if u.path == '/api/open':                             # 영상 폴더 열기 (파일을 골라 둔 채로)
                p = self.safe(b.get('file', ''), [VIDEO]) if b.get('file') else None
                if p: subprocess.Popen(['explorer', '/select,', p])
                else: os.startfile(VIDEO)
                return self.send_json({'ok': True})
            if not NAME_RE.match(n): return self.send_json({'error': '파일 이름은 한글·영문·숫자·_ 만, 40자 이하'}, 400)
            if JOB['running'] and u.path in ('/api/start', '/api/continue', '/api/script', '/api/run'):
                return self.send_json({'error': '다른 작업이 아직 돌고 있어요'}, 409)
            if u.path == '/api/eval':                             # 사람 평가 저장 (영상 파일마다)
                f = str(b.get('file') or '')
                if not f.startswith('영상/') or '..' in f: return self.send_json({'error': '영상 파일이 올바르지 않아요'}, 400)
                return self.send_json({'ok': True, 'eval': eval_save(n, f, b.get('data') or {})})
            if u.path == '/api/feedback':
                if b.get('action') == 'delete': FBK.delete_feedback(n, b.get('id', '')); return self.send_json({'ok': True})
                text = (b.get('text') or '').strip()
                if not text: return self.send_json({'error': '수정사항이 비어 있어요'}, 400)
                return self.send_json({'ok': True, 'id': FBK.add_feedback(n, int(b.get('scene') or 0), text)})
            if u.path == '/api/start':                            # 입력 저장 → ① ② (사람 확인 OFF 면 ⑦ 까지)
                mode = ai_mode()                                              # 2026-11-29 가연님: API 크레딧이 없어 구독 모드 다시 (⚙ 설정에서 고름)
                if mode == 'api' and not AI.api_key(): return self.send_json({'error': 'API 연결이 필요해요. ⚙ 설정에서 AI 키를 넣거나 구독 모드로 바꿔 주세요.'}, 400)
                cond = b.get('condition') if b.get('condition') in CONDITIONS else 'selective'
                if n.endswith(ALL_SUFFIX): n, cond = n, 'all_llm'                     # 이미 있는 전부 LLM 영상을 다시 시작
                elif cond == 'all_llm': n = n + ALL_SUFFIX
                if not NAME_RE.match(n): return self.send_json({'error': '파일 이름이 너무 길어요'}, 400)
                typ = b.get('type') if b.get('type') in TYPES else '자동'   # 전부 LLM 은 유형을 AI 에게 주지 않고 목소리만 그 유형으로
                links = [l.strip() for l in b.get('links', []) if l and l.strip()]
                try: arts = gather_articles(n, links)
                except ValueError as e: return self.send_json({'error': str(e)}, 400)
                except Exception as e: return self.send_json({'error': f'기사를 가져오지 못했어요 ({type(e).__name__}). 링크를 확인해 주세요.'}, 502)
                if not arts and not os.path.exists(os.path.join(DESIGN, n + '_기사.txt')): return self.send_json({'error': '기사 링크를 넣어 주세요'}, 400)
                inp = {'articles': [{'link': a['link'], 'title': a['title']} for a in arts] or (inp_of(n).get('articles') or []),
                       'type': typ, 'hook': re.sub(r'\s+', ' ', str(b.get('hook') or '')).strip()[:200], 'mode': mode, 'human': bool(b.get('human', True)), 'condition': cond, 'saved': now()}
                if arts: save_article(n, arts)                     # 링크가 없으면 저장된 기사 그대로
                jsave(os.path.join(DESIGN, n + '_입력.json'), inp)
                try: cmds = [cmd_script(n)] + ([] if inp['human'] else cmds_after_script(n))
                except ValueError as e: return self.send_json({'error': str(e)}, 400)
                rid = run_new(n, inp)
                start_job(n, ('① 전부 LLM 설계 → ②' if cond == 'all_llm' else '① 대본 → ②') + ('' if inp['human'] else ' → ⑦'), cmds, rid, after='자막 확인 대기' if inp['human'] else None)
                return self.send_json({'ok': True, 'id': JOB['id'], 'name': n})
            if u.path == '/api/continue':                         # "음성 생성 시작": ③ → ⑦ 멈춤 없이
                r = run_latest(n)
                if not r or r.get('상태') == '완료': r = {'id': run_new(n, inp_of(n), '대본에서 다시 시작')}
                try: cmds = cmds_after_script(n)
                except ValueError as e: return self.send_json({'error': str(e)}, 400)
                start_job(n, '③ 음성 → ⑦', cmds, r['id'])
                return self.send_json({'ok': True, 'id': JOB['id']})
            if u.path == '/api/script':                           # 사람이 고친 자막 → 낭독문 다시 만들기 → 검사·팩트체크
                scenes = b.get('scenes') or []
                if not all(isinstance(s.get('subs'), list) for s in scenes): return self.send_json({'error': '잘못된 자막'}, 400)
                r = run_latest(n)
                if not r or r.get('상태') == '완료': r = {'id': run_new(n, inp_of(n), '자막 수정')}
                cnt = (run_get(r['id']) or {}).get('사람_수정', 0) + 1
                ep = os.path.join(DESIGN, n + '_자막수정.json')
                jsave(ep, {'차례': cnt, '시각': now(), 'scenes': [{'subs': [str(t) for t in s['subs']]} for s in scenes]})
                try: cmd = ([PY, PLAN, n, '전부', '--condition', 'all_llm', '--edit', ep] if cond_of(n) == 'all_llm'
                            else [PY, PLAN, n, '대본', '--condition', 'selective', '--edit', ep]) + mock_of(n)
                except ValueError as e: return self.send_json({'error': str(e)}, 400)
                run_update(r['id'], 사람_수정=cnt)
                start_job(n, f'자막 수정 {cnt}번째 → 검사', [cmd], r['id'], after='자막 확인 대기')
                return self.send_json({'ok': True, 'id': JOB['id']})
            if u.path == '/api/run':
                step, who = b.get('step'), b.get('who')
                try:
                    if step == '확인':                            # 교차 검증이 엇갈려 멈춘 것을 사람이 정함
                        if who not in ('오퍼스', '소넷'): return self.send_json({'error': '오퍼스 또는 소넷'}, 400)
                        stg = jload(os.path.join(DESIGN, n + '_확인요청.json'), {}).get('단계')
                        if stg not in ('대본', '화면'): return self.send_json({'error': '확인 요청이 없어요'}, 400)
                        r = run_latest(n); rid = r['id'] if r else run_new(n, inp_of(n), '사람 확인')
                        run_update(rid, 사람_결정=((run_get(rid) or {}).get('사람_결정') or []) + [f'{stg}: {who}'])
                        cmds = [[PY, PLAN, n, stg, '--resolve', who] + mock_of(n)] + ([[PY, RUN, n]] if stg == '화면' else [])
                        start_job(n, f'사람 확인 → {who}', cmds, rid, after='자막 확인 대기' if stg == '대본' else None)
                    elif step == '수정':                          # 수정사항 → 오퍼스가 설계 고치기 + 규칙 제안 → 이어서 영상까지 (낭독문이 바뀌었으면 음성부터) [2026-11-22: 버튼 하나로]
                        rid = run_new(n, inp_of(n), '수정 반영'); run_update(rid, 종류='수정')
                        start_job(n, '수정 반영 → 영상', [[PY, os.path.join(ENGINE, 'feedback.py'), n] + mock_of(n),
                                                         [PY, RUN, n, '--voice', '--yes', '--condition', cond_of(n)]], rid)
                    elif step == '다시':                          # 수정 반영 뒤 영상 다시 만들기 (낭독문이 바뀌었으면 음성부터)
                        rid = run_new(n, inp_of(n), '수정 반영 뒤 다시 만들기')
                        start_job(n, '영상 다시 만들기', [[PY, RUN, n, '--voice', '--yes', '--condition', cond_of(n)]], rid)
                    elif step == '블라인드':                      # 두 조건 영상 → 조건 표시 없는 사본 + 따로 둔 매핑표
                        base = n[:-len(ALL_SUFFIX)] if n.endswith(ALL_SUFFIX) else n
                        start_job(n, '블라인드 사본', [[PY, os.path.join(ENGINE, 'blind.py'), base]])
                    else: return self.send_json({'error': '모르는 단계'}, 400)
                except ValueError as e: return self.send_json({'error': str(e)}, 400)
                return self.send_json({'ok': True, 'id': JOB['id']})
            self.send_response(404); self.end_headers()
        except Exception as e:
            self.send_json({'error': f'{type(e).__name__}: {e}'}, 500)


def main():
    want = int(sys.argv[sys.argv.index('--port') + 1]) if '--port' in sys.argv else PORT
    srv = None
    ThreadingHTTPServer.allow_reuse_address = False               # 윈도우는 같은 포트에 서버가 겹쳐 붙을 수 있어서, 이미 쓰는 포트면 오류가 나게 한다
    for port in range(want, want + 20):                           # 다른 프로그램이 쓰는 포트면 다음 번호로
        try: srv = ThreadingHTTPServer(('127.0.0.1', port), H); break
        except OSError: continue
    if not srv: raise SystemExit(f'{want}~{want + 19} 포트가 모두 쓰이고 있어요. --port 로 다른 번호를 주세요.')
    url = f'http://127.0.0.1:{port}'
    ks = keys_state()
    print(f'뉴스한컷 UI: {url}  (끄려면 이 창에서 Ctrl+C)\n  AI 키: {"있음" if ks["api_key"] else "없음 → 구독 모드만"} · 음성 키: {"있음" if ks["voice_key"] else "없음"}')
    if '--no-browser' not in sys.argv: webbrowser.open(url)
    try: srv.serve_forever()
    except KeyboardInterrupt: print('\n끝냈어요.')


if __name__ == '__main__':
    main()
