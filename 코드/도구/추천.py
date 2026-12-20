"""뉴스한컷 추천 뉴스 — 언론사 RSS 에서 최근 기사를 모아 하이쿠가 쇼츠로 만들 만한 기사를 고른다 (2026-11-29 가연님 아이디어)

쓰는 법: python 코드/도구/추천.py          → 기록/추천/{날짜_시각}.json + 화면 요약
         UI '추천 뉴스' 탭의 [오늘 추천 받기] 가 같은 일을 한다 (server.py 가 run() 을 부른다)

흐름: RSS 모으기(최근 36시간) → 이미 만든 기사·제외한 기사 빼기 → 하이쿠 한 번(제목·요약만 보고 상위 12개, 유형·점수·이유·후킹 초안)
      → 고른 기사 본문을 실제로 가져와 확인(본문 짧음·숫자 없음은 뺌) → 8개까지 저장
가연님이 읽어 보고 [이걸로 만들기] 를 누르면 새 영상 만들기 화면에 링크·유형·후킹 초안이 채워진다. 영상 제작 엔진은 건드리지 않는다.
키: tts_tool/.env 의 ANTHROPIC_API_KEY (엔진 ai.api_key 와 같은 곳)
"""
import datetime, email.utils, html, json, os, re, sys, urllib.error, urllib.request
sys.stdout.reconfigure(encoding='utf-8', line_buffering=True)
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, '코드', 'engine'))
from ai import api_key   # noqa: E402

OUT = os.path.join(ROOT, '기록', '추천')
EXCLUDE = os.path.join(OUT, '제외.json')               # 가연님이 [제외] 누른 기사 링크 (다음 추천에서 뺀다)
FEEDS_FILE = os.path.join(OUT, 'RSS.json')             # 있으면 이 목록을 쓴다 (설정에서 고칠 수 있게)
FEEDS = [   # 2026-11-29 가연님 확정 (경제·사회) — 접속 확인함
    ['연합뉴스', '경제', 'https://www.yna.co.kr/rss/economy.xml'], ['연합뉴스', '사회', 'https://www.yna.co.kr/rss/society.xml'],
    ['한국경제', '경제', 'https://www.hankyung.com/feed/economy'], ['한국경제', '사회', 'https://www.hankyung.com/feed/society'],
    ['매일경제', '경제', 'https://www.mk.co.kr/rss/30100041/'], ['매일경제', '사회', 'https://www.mk.co.kr/rss/50400012/'],
    ['머니투데이', '전체', 'https://rss.mt.co.kr/mt_news.xml'],
    ['한겨레', '경제', 'https://www.hani.co.kr/rss/economy/'], ['한겨레', '사회', 'https://www.hani.co.kr/rss/society/'],
    ['경향신문', '경제', 'https://www.khan.co.kr/rss/rssdata/economy_news.xml'], ['경향신문', '사회', 'https://www.khan.co.kr/rss/rssdata/society_news.xml'],
]
MODEL = 'claude-haiku-5-5'
PRICE = (0.10, 0.50)        # $/100만 토큰 (입력, 출력) — 2026-11 기준
HOURS = 36                  # 이 시간 안에 나온 기사만
MAX_ITEMS = 160             # 하이쿠에 보낼 최대 기사 수 (제목 + 요약 앞부분)
PICK, KEEP = 12, 8          # 하이쿠가 고르는 수 → 본문 확인 뒤 남기는 수
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36'
SKIP_TITLE = re.compile(r'헤드라인|\[(?:포토|사진|부고|인사|게시판|오늘의 운세|날씨|속보|영상)\]|^\[?(?:포토|사진)\]?')


def now(): return datetime.datetime.now().astimezone()


def jload(p, d):
    try: return json.load(open(p, encoding='utf-8'))
    except (OSError, ValueError): return d


def _tag(block, name):
    m = re.search(rf'<{name}[^>]*>(.*?)</{name}>', block, re.S)
    if not m: return ''
    t = re.sub(r'^\s*<!\[CDATA\[(.*?)\]\]>\s*$', r'\1', m.group(1), flags=re.S)
    return html.unescape(re.sub(r'<[^>]+>', ' ', html.unescape(t))).strip()


def fetch_feed(press, sec, url):
    raw = None
    for h in ({'User-Agent': UA, 'Accept': 'application/rss+xml,application/xml,text/xml,*/*'}, {'User-Agent': 'Mozilla/5.0'}):   # 언론사마다 받는 헤더가 다르다 (매일경제 = 브라우저처럼, 한국경제 = 짧게)
        try: raw = urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=12).read(); break
        except urllib.error.HTTPError:
            if h.get('Accept') is None: raise
    text = raw.decode('utf-8', 'replace'); out = []
    for b in re.findall(r'<item[ >].*?</item>', text, re.S):
        title, link = re.sub(r'\s+', ' ', _tag(b, 'title')), _tag(b, 'link') or _tag(b, 'guid')
        if not title or not link.startswith('http'): continue
        when = None
        for k in ('pubDate', 'dc:date'):
            v = _tag(b, k)
            if v:
                try: when = email.utils.parsedate_to_datetime(v) if k == 'pubDate' else datetime.datetime.fromisoformat(v)
                except (TypeError, ValueError): pass
                break
        desc = re.sub(r'\s+', ' ', _tag(b, 'description'))[:160]
        out.append({'언론사': press, '분야': sec, '제목': title, '링크': link, '요약': desc, '시각': when.isoformat() if when else ''})
    return out


def used_links():
    """이미 영상으로 만든 기사 링크 (설계/*_입력.json) + 제외한 링크"""
    s = set(jload(EXCLUDE, []))
    import glob
    for p in glob.glob(os.path.join(ROOT, '설계', '*_입력.json')):
        for a in jload(p, {}).get('articles', []) or []:
            if a.get('link'): s.add(a['link'])
    return s


def collect(log=print):
    feeds = jload(FEEDS_FILE, None) or FEEDS
    items, errs, cut = [], [], now() - datetime.timedelta(hours=HOURS)
    for press, sec, url in feeds:
        try: got = fetch_feed(press, sec, url); items += got; log(f'  · {press} {sec}: {len(got)}개')
        except Exception as e: errs.append(f'{press} {sec}: {type(e).__name__}'); log(f'  ✘ {press} {sec}: {type(e).__name__}')
    used, seen, out = used_links(), set(), []
    for it in items:
        if it['링크'] in used or SKIP_TITLE.search(it['제목']): continue
        if it['시각']:
            try:
                t = datetime.datetime.fromisoformat(it['시각'])
                if t.tzinfo is None: t = t.astimezone()
                if t < cut: continue
            except ValueError: pass
        key = re.sub(r'[^0-9가-힣A-Za-z]', '', it['제목'])[:18]             # 같은 기사(제목 앞부분 같음)는 하나만
        if key in seen: continue
        seen.add(key); out.append(it)
    # 언론사마다 번갈아 뽑는다 (기사가 많은 곳으로 쏠리지 않게, 날짜 없는 RSS(한겨레)도 들어가게). 언론사 안에서는 최신순(날짜 없으면 RSS 순서)
    by = {}
    for it in out: by.setdefault(it['언론사'], []).append(it)
    for v in by.values(): v.sort(key=lambda x: x['시각'] or '', reverse=True)
    mixed, i = [], 0
    while len(mixed) < MAX_ITEMS and any(i < len(v) for v in by.values()):
        mixed += [v[i] for v in by.values() if i < len(v)]; i += 1
    return mixed[:MAX_ITEMS], errs


SYSTEM = """너는 '뉴스한컷' 쇼츠(30~40초 세로 뉴스 영상) 기획자다. 오늘 나온 기사 목록에서 쇼츠로 만들기 좋은 기사를 고른다.
시청자: 20~30대. 영상 유형은 셋 중 하나다.
- 숫자 강조: 기사의 핵심이 정책·통계 숫자 자체 (얼마·몇 %·언제부터). "그래서 얼마?"가 궁금한 기사.
- 찬반: 사회적으로 의견이 갈리는 정책·제도 (찬성·반대 양쪽 입장이 기사에 있음).
- 원인·결과: 무언가 오르거나 내린 '이유'를 설명하는 기사 (물가·금리·집값·환율 등).
좋은 기사: 20~30대 생활(월급·집·물가·일자리·세금·교육·건강)과 바로 이어지고, 기사에 숫자 근거가 있고, 한 가지 이야기로 30초 안에 설명된다.
나쁜 기사: 인사·부고·사건사고 단신, 정치인 발언만 있는 기사, 특정 기업 홍보, 숫자 없는 의견 기사, 너무 전문적인 업계 기사, 범죄·선정적 기사.
같은 사건을 다룬 기사가 여럿이면 하나만 고른다 (제목·요약이 가장 구체적인 것).
hook 은 도입 큰 제목 초안: 흰 줄(상황) / 노랑 줄(핵심 + 물음) 형식, 짧게. 기사에 있는 숫자·낱말로만 (지어내지 않는다).
score 는 1~5 (5 = 오늘 꼭 만들 만함). reason 은 한 문장."""


def schema(n):
    pick = {'type': 'object', 'additionalProperties': False, 'required': ['id', 'type', 'score', 'reason', 'hook'],
            'properties': {'id': {'type': 'integer'}, 'type': {'type': 'string', 'enum': ['숫자 강조', '찬반', '원인·결과']},
                           'score': {'type': 'integer'}, 'reason': {'type': 'string'}, 'hook': {'type': 'string'}}}
    return {'type': 'object', 'additionalProperties': False, 'required': ['picks'], 'properties': {'picks': {'type': 'array', 'items': pick}}}


def ask(items):
    import anthropic
    key = api_key()
    if not key: raise SystemExit('클로드 API 키가 없어요 (⚙ 설정에서 AI 키를 넣어 주세요).')
    lines = [f"[{i}] {it['언론사']}·{it['분야']} | {it['제목']}" + (f" — {it['요약']}" if it['요약'] else '') for i, it in enumerate(items)]
    user = f'오늘 기사 {len(items)}개:\n' + '\n'.join(lines) + f'\n\n쇼츠로 만들기 좋은 기사를 좋은 순서로 {PICK}개 골라 주세요 (id 는 대괄호 번호).'
    client = anthropic.Anthropic(api_key=key)
    try:
        r = client.messages.create(model=MODEL, max_tokens=8000, system=SYSTEM, messages=[{'role': 'user', 'content': user}],
                                   output_config={'effort': 'low', 'format': {'type': 'json_schema', 'schema': schema(len(items))}})
    except anthropic.AuthenticationError: raise SystemExit('클로드 API 키가 맞지 않아요.')
    except anthropic.RateLimitError: raise SystemExit('클로드 API 사용 한도에 걸렸어요. 잠시 뒤 다시 해 주세요.')
    except anthropic.APIStatusError as e: raise SystemExit(f'클로드 API 오류 ({e.status_code}): {e.message}')
    except anthropic.APIConnectionError: raise SystemExit('클로드 API 에 연결하지 못했어요. 인터넷 연결을 확인해 주세요.')
    if r.stop_reason == 'refusal': raise SystemExit('AI 가 이 요청을 거절했어요.')
    text = ''.join(b.text for b in r.content if b.type == 'text')
    cost = (r.usage.input_tokens * PRICE[0] + r.usage.output_tokens * PRICE[1]) / 1e6
    return json.loads(text)['picks'], {'입력': r.usage.input_tokens, '출력': r.usage.output_tokens}, round(cost, 5)


def run(fetch_article=None, log=print):
    """→ 저장한 결과 dict. fetch_article: 링크 → {title, text} (UI 서버의 본문 추출기)"""
    t0 = now(); log('RSS 모으는 중…')
    items, errs = collect(log)
    if not items: raise SystemExit('가져온 기사가 없어요 (인터넷 연결 또는 RSS 주소 확인).')
    log(f'기사 {len(items)}개 → 하이쿠가 고르는 중…')
    picks, tok, cost = ask(items)
    out, seen = [], set()
    for p in sorted(picks, key=lambda x: -x['score']):
        if not (0 <= p['id'] < len(items)) or p['id'] in seen: continue
        seen.add(p['id']); it = dict(items[p['id']], 유형=p['type'], 점수=max(1, min(5, p['score'])), 이유=p['reason'], 후킹_초안=p['hook'])
        if fetch_article:                                               # 본문이 실제로 읽히는지 (엔진이 쓸 수 있는 기사인지)
            try:
                a = fetch_article(it['링크']); body = a.get('text') or ''
                it['본문_글자수'], it['숫자_개수'] = len(body), len(re.findall(r'\d+(?:[.,]\d+)?', body))
                if len(body) < 400: log(f"  ✘ 본문이 짧아 뺌: {it['제목'][:30]}"); continue
                if it['숫자_개수'] < 2: log(f"  ✘ 숫자가 거의 없어 뺌: {it['제목'][:30]}"); continue
            except Exception as e: log(f"  ✘ 본문을 못 가져와 뺌 ({type(e).__name__}): {it['제목'][:30]}"); continue
        out.append(it)
        if len(out) >= KEEP: break
    res = {'시각': t0.isoformat(timespec='seconds'), '모은_기사': len(items), 'RSS_실패': errs, '모델': MODEL, '토큰': tok, '비용_달러': cost,
           '걸린_초': round((now() - t0).total_seconds(), 1), '추천': out}
    os.makedirs(OUT, exist_ok=True)
    json.dump(res, open(os.path.join(OUT, t0.strftime('%Y-%m-%d_%H%M') + '.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    log(f'추천 {len(out)}개 · ${cost:.4f} · {res["걸린_초"]}초')
    return res


def latest():
    import glob
    fs = sorted(f for f in glob.glob(os.path.join(OUT, '20*.json')))
    return jload(fs[-1], None) if fs else None


def exclude(link):
    xs = jload(EXCLUDE, [])
    if link not in xs: xs.append(link); os.makedirs(OUT, exist_ok=True); json.dump(xs, open(EXCLUDE, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    return xs


if __name__ == '__main__':
    sys.path.insert(0, os.path.join(ROOT, '코드', 'ui'))
    from server import fetch_article   # noqa: E402
    r = run(fetch_article)
    for i, it in enumerate(r['추천'], 1):
        print(f"\n{i}. [{it['유형']} {'★' * it['점수']}] {it['언론사']} · {it['제목']}\n   왜: {it['이유']}\n   후킹: {it['후킹_초안']}\n   {it['링크']}")
