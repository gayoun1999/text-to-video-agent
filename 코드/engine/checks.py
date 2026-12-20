"""뉴스한컷 규칙 검사기 (크레딧·API 사용 안 함, 파일을 바꾸지 않음). 기준: 문서/스타일_규칙_v2.md

  before(plan)            장면을 만들기 전에 JSON 만 보고 하는 검사 (오류가 있으면 렌더하지 않는다)
  after(plan, S, voice)   장면을 만든 뒤 화면·음성까지 보고 하는 검사
  결과: [(등급, 어디, 내용)]  등급 = '오류'(규칙 위반, 고쳐야 함) / '주의'(사람이 확인)

대본 쪽 검사
  - 대본 읽기 규칙: 문장 끝 부호, 같은 끝맺음 반복, 느낌표, 이모지·자모, 날짜-요일, 발음사전 뒤 영문
  - 숫자 원문 대조: 대본의 숫자가 기사에 있는지 (article_numbers)
  - stray_speech: 타입캐스트가 대본에 없는 말을 덧붙였는지
"""
import datetime, json, os, re
import build as B
RN = B.RN

ERR, WARN = '오류', '주의'
TTS = os.path.join(B.ROOT, 'tts_tool')
ICON_DIR = os.path.join(B.ROOT, '자산', '아이콘_전체')
END_PUNCT = ('.', '?', '!', '…')
WEEKDAYS = '월화수목금토일'
PUSH_WORDS = ('댓글', '구독', '좋아요', '알림 설정', '공유해')        # 규칙 3: 마무리는 질문으로만, 직접 유도 금지
LENGTH = (30, None)                                                 # 규칙 3: 30초보다 짧으면 주의, 상한 없음 [확정 2026-11-15]


# ── 읽는 말로 바꾸기 (자막 '10,700원' ↔ 음성 '만 칠백 원') ─────────────────
D = '영일이삼사오육칠팔구'
ALIAS = [('%p', '퍼센트포인트'), ('%', '퍼센트'), ('CT', '씨티'), ('MRI', '엠알아이'), ('OECD', '오이씨디')]


def _read4(n):
    s = ''
    for v, u in ((1000, '천'), (100, '백'), (10, '십'), (1, '')):
        q = n // v % 10
        if q: s += ('' if q == 1 and u else D[q]) + u
    return s


def read_int(n):
    """정수 → 한자어 수 (10700 → 만칠백, 2156880 → 이백십오만육천팔백팔십)"""
    if n == 0: return '영'
    out = ''
    for v, u in ((10 ** 12, '조'), (10 ** 8, '억'), (10 ** 4, '만'), (1, '')):
        g = n // v % 10000
        if g: out += ('' if g == 1 and u == '만' else _read4(g)) + u
    return out


def read_num(tok):
    tok = tok.replace(',', '')
    if '.' in tok:
        a, b = tok.split('.', 1); return read_int(int(a)) + '쩜' + ''.join(D[int(c)] for c in b)   # 소수점은 '쩜' [확정 2026-11-15]
    return read_int(int(tok))


def pron_pairs():
    """tts_tool/발음사전.txt '원문=읽을 말' (make_voice 와 같은 순서)"""
    p, out = os.path.join(TTS, '발음사전.txt'), []
    if os.path.exists(p):
        for l in open(p, encoding='utf-8'):
            l = l.rstrip('\n')
            if l.strip() and not l.startswith('#') and '=' in l:
                a, b = l.split('=', 1); out.append((a.strip(), b.strip()))
    return out


def pron_watch():
    """tts_tool/발음_주의.txt '말 | 바꿔 쓸 말 | 이유' → [(말, 바꿔 쓸 말, 이유)] — 음성이 잘못 읽는 말 [2026-11-22 가연님]"""
    p, out = os.path.join(TTS, '발음_주의.txt'), []
    if os.path.exists(p):
        for l in open(p, encoding='utf-8'):
            if l.strip() and not l.lstrip().startswith('#') and '|' in l:
                f = [x.strip() for x in l.split('|')] + ['', '']
                if f[0]: out.append((f[0], f[1], f[2]))
    return out


def pron_watch_hits(sp):
    """낭독문에서 따로 쓰인(앞뒤 한글이 붙지 않은) 주의 말"""
    return [(w, alt, why) for w, alt, why in pron_watch() if re.search(rf'(?<![가-힣]){re.escape(w)}(?![가-힣])', sp or '')]


_HOOK_TAIL = r'(인데|는다|ㄴ다|한다|된다|합니다|해요|나요|까요|일까|을까|ㄹ까|에서|으로|까|다|은|는|이|가|을|를|에|의|도|로|만|과|와)$'


_HOOK_PRED = r'(다|요|까|니|죠|냐|네|래)$'      # 서술어로 끝나는 낱말 = 키워드 아님 [2026-11-22 저녁 가연님: 후킹 포인트는 재료, 문장은 새로]
_HOOK_LINK = r'(는데|은데|다는|더니|었고|았고|내고|우고|나면|으면|라면|이면|지자|짐)$'   # 이어 주는 말·명사형 서술어 (늘었는데·보내고·나면·커짐) — '인데'(김장철인데)는 조사로 떼고 남김


def hook_keywords(hook):
    """후킹 포인트 → 꼭 써야 할 낱말들 = 명사·숫자 낱말만 (문장부호·끝 조사를 뗀 줄기). 서술어(받는다·찍었다·될까)는 빼서 문장을 새로 쓰게 한다.
    '마운자로 비용지원 받는다?' → 마운자로·비용지원 / '워킹맘 고용률 역대 최고치 찍었다' → 워킹맘·고용률·역대·최고치"""
    out = []
    for t in re.split(r'[\s/]+', hook or ''):
        t = re.sub(r'^[\'"‘’“”(\[]+|[\'"‘’“”)\].,?!…~]+$', '', t)
        if not t: continue
        if re.fullmatch(r'[ㄱ-ㅎㅏ-ㅣ]+', t): continue                    # ㄷㄷ·ㅋㅋ 같은 자모는 키워드 아님 (규칙: 자모·이모티콘 안 씀)
        if not re.search(r'\d', t):
            t = re.sub(r'(이?라고요|이?라고|이?래요)$', '', t) or t           # 'SNS라고요' → SNS
            t = re.sub(r'(하다는|한다는|했더니|하더니|했는데|하는데|하고|하면|했다|한다)$', '', t) or t   # '폐지했더니' → 폐지, '안전하다는' → 안전
            if len(t) > 1 and (re.search(_HOOK_PRED, t) or re.search(_HOOK_LINK, t)): continue   # 서술어·이어 주는 말 (찍었다·늘었는데·커짐·보내고·나면)
        core = re.sub(_HOOK_TAIL, '', t) if not re.search(r'\d', t) and len(t) > 1 else t
        out.append((t, core or t))
    return out


def hook_missing(hook, text, plan=None):
    """후킹 낱말 중 text 에 없는 것 (띄어쓰기 무시, 숫자는 읽는 소리로도 찾음)"""
    flat = re.sub(r'\s', '', text or '')
    miss = []
    for t, core in hook_keywords(hook):
        cands = {re.sub(r'\s', '', core)}
        if re.search(r'\d', core): cands.add(re.sub(r'\s', '', to_spoken(core, plan)))
        if not any(c and c in flat for c in cands): miss.append(t)
    return miss


HOOK_COPY_MAX = 0.85   # 후킹 포인트와 도입 문장의 글자 닮음 비율이 이 이상 + 서술어까지 따라 쓰면 '그대로 옮김' (워킹맘: 그대로 1.0, 조사·어미만 바꿈 0.88 ✘ / '마운자로 비용지원, 우리 동네만 받는다?' 0.81 ✔)


def hook_copied(hook, text):
    """도입 낭독문 문장 중 후킹 포인트를 (조사·어미만 바꿔) 그대로 옮긴 것 → [(문장, 닮음 비율)]"""
    import difflib
    norm = lambda s: re.sub(r'[\s/\'"‘’“”(),.?!…~·:;-]', '', s or '')
    h = norm(hook)
    if len(h) < 6: return []
    preds = []                                                          # 후킹 포인트의 서술어 줄기 (찍었다 → 찍었) — 이걸 따라 쓴 문장만 '옮김'
    for t in re.split(r'[\s/]+', hook or ''):
        t = norm(t)
        if t and not re.search(r'\d', t) and len(t) > 1 and re.search(_HOOK_PRED, t): preds.append(t[:-1] if len(t) > 2 else t)
    if not preds: return []                                             # 낱말만 준 후킹 포인트 → 낱말을 쓰는 건 옮김이 아님
    out = []
    for s in re.split(r'(?<=[.?!])\s+', (text or '').strip()):
        r = difflib.SequenceMatcher(None, h, norm(s)).ratio()
        if r >= HOOK_COPY_MAX and any(p in norm(s) for p in preds): out.append((s, round(r, 2)))
    return out


MONTHS = {'6': '유월', '10': '시월'}                                  # 달 이름은 소리가 바뀐다 (육월 ✗, 십월 ✗)
NATIVE_UNITS = '개|명|곳|가지|달|시간|살|마리|군데|차례|배|잔|권|시|건|채|그루|켤레|벌'   # 고유어 수로 읽는 단위 (3개 → 세 개, 3시 → 세 시 [2026-11-22], 9건 → 아홉 건 [2026-11-29])
# 단위 뒤에 붙어도 되는 조사·말 (6시간만 → 여섯 시간만). 이것 말고 한글이 붙으면 다른 낱말(개월·달러·시장)이라 바꾸지 않는다 [2026-11-29: 평가 S4 '육 시간'·'구 건' 오류]
NATIVE_AFTER = ('이나|이면|이라|이고|이며|이죠|이지|이었|이에|입니|으로|부터|까지|보다|밖에|동안|짜리|이상|이하|이내|이후|씩|'
                '이|가|을|를|은|는|만|도|에|의|과|와|로|뿐|쯤|당|째|예|였|면|나')
_N1, _N10 = ['', '한', '두', '세', '네', '다섯', '여섯', '일곱', '여덟', '아홉'], ['', '열', '스물', '서른', '마흔', '쉰', '예순', '일흔', '여든', '아흔']


def read_native(n):
    """1~99 → 고유어 수 (3 → 세, 20 → 스무, 21 → 스물한). 그 밖은 한자어"""
    if not 0 < n < 100: return read_int(n)
    return '스무' if n == 20 else _N10[n // 10] + _N1[n % 10]


def _months_natives(s):
    s = re.sub(r'(?<![\d.,])(6|10)\s?월', lambda m: MONTHS[m.group(1)], s)
    return re.sub(r'(?<![\d.,])(\d{1,2})\s?(' + NATIVE_UNITS + r')(?=[^가-힣]|$|(?:' + NATIVE_AFTER + r'))',
                  lambda m: read_native(int(m.group(1))) + ' ' + m.group(2), s)


def to_spoken(s, plan=None):
    """자막(화면 표기) → 낭독문 (사람이 자막을 고치면 낭독문을 이걸로 다시 만든다)
    '14분기' → '십사 분기', '549.64원' → '오백사십구 쩜육사 원', '2.8%' → '이 쩜팔 퍼센트', '10월' → '시월', '3개' → '세 개', '223만' → '이백이십삼만'"""
    for a, b in sorted(((plan or {}).get('readings') or {}).items(), key=lambda x: -len(x[0])): s = s.replace(a, b)
    s = _months_natives(s)

    def num(m):
        tok, unit = m.group(1), m.group(2) or ''
        out = read_num(tok).replace('쩜', ' 쩜', 1)
        if unit: return out + ' ' + dict(ALIAS)[unit]
        nxt = m.string[m.end():m.end() + 1]
        return out + ('' if not nxt or nxt in '만억조천' or not re.match(r'[가-힣A-Za-z]', nxt) else ' ')
    return re.sub(r'(\d[\d,]*(?:\.\d+)?)(%p|%)?', num, s)


def spoken_form(s, plan, pron):
    """비교용: 읽는 말로 바꾸고 띄어쓰기·문장부호(마침표 포함)를 모두 지운다"""
    for a, b in sorted((plan.get('readings') or {}).items(), key=lambda x: -len(x[0])): s = s.replace(a, b)
    for a, b in pron: s = s.replace(a, b)
    for a, b in ALIAS: s = s.replace(a, b)
    s = _months_natives(s)
    s = re.sub(r'\d[\d,]*(?:\.\d+)?', lambda m: read_num(m.group(0)), s)
    return re.sub(r'[^가-힣A-Za-z]', '', s)


def sub_cues(spoken, texts, plan, pron=None):
    """자막 줄마다 시작 단어(at)를 낭독문에서 자동으로 고른다 → [[자막, 시작 단어], …]
    첫 자막은 '' (장면 시작부터). 시작 단어는 낭독문에서 처음 나오는 자리가 그 자막 자리와 같아질 때까지 단어를 늘린다."""
    pron = pron_pairs() if pron is None else pron
    words = list(re.finditer(r'\S+', spoken)); flat, offs = '', []
    for w in words: offs.append(len(flat)); flat += spoken_form(w.group(0), plan, pron)
    out, pos = [], 0
    for k, t in enumerate(texts):
        sn = spoken_form(t, plan, pron); i = flat.find(sn, pos) if sn else -1
        if i < 0 and '쩜' in sn: i = flat.find(sn.replace('쩜', '점'), pos); sn = sn.replace('쩜', '점')
        if k == 0 or i < 0 or not words: out.append([t, '']); pos = max(pos, i + len(sn)) if i >= 0 else pos; continue
        j = max(x for x in range(len(words)) if offs[x] <= i); key = ''
        for e in range(j, len(words)):
            key = spoken[words[j].start():words[e].end()]
            if spoken.find(key) == words[j].start(): break
        out.append([t, key]); pos = i + len(sn)
    return out


# ── 숫자 원문 대조 (대본 숫자 ↔ 기사 원문) ─────────
def _norm(n):
    n = n.replace(',', '')
    return (n.rstrip('0').rstrip('.') or '0') if '.' in n else str(int(n))      # 50.0 → 50, 07 → 7


def numbers(text): return {_norm(n) for n in re.findall(r'\d[\d,]*(?:\.\d+)?', text)}


def composites(text):
    """'223만 6,300' → (2236300, {'223','6300'}), '4억 9,279만' → (492790000, …), '73만 7천' → (737000, …), '215만' → (2150000, …)"""
    i = lambda s: int(s.replace(',', ''))
    out = []
    for a, b in re.findall(r'(\d[\d,]*)\s*억\s*(\d[\d,]*)\s*만', text): out.append((i(a) * 10 ** 8 + i(b) * 10 ** 4, {_norm(a), _norm(b)}))
    for a, b in re.findall(r'(\d[\d,]*)\s*만\s*(\d[\d,]*)\s*천', text): out.append((i(a) * 10 ** 4 + i(b) * 1000, {_norm(a), _norm(b)}))
    for a, b in re.findall(r'(\d[\d,]*)\s*만\s*(\d[\d,]*)(?![\d,]*\s*[천만])', text): out.append((i(a) * 10 ** 4 + i(b), {_norm(a), _norm(b)}))
    for a, unit in re.findall(r'(\d[\d,]*)\s*(억|만|천)(?!\s*\d)', text): out.append((i(a) * {'억': 10 ** 8, '만': 10 ** 4, '천': 1000}[unit], {_norm(a)}))
    return out


def article_numbers(text):
    """기사 숫자들. 표기가 달라도 같은 값이면 찾을 수 있게 넓혀 둔다 (2026.10.07 → 2026, 10, 7 / 1천 → 1000 / 215만 6,880 → 2156880)"""
    nums = numbers(text)
    for n in list(nums): nums.update(_norm(p) for p in n.split('.') if p)
    for n, unit in re.findall(r'(\d+)\s*(천|백)', text): nums.add(str(int(n) * (1000 if unit == '천' else 100)))
    nums.update(str(v) for v, _ in composites(text))
    vals = [float(n) for n in numbers(text) if len(n.replace('.', '')) <= 8] + [float(v) for v, _ in composites(text)]     # '1만 290명' 같은 합친 숫자도
    for i, a in enumerate(vals):                  # 기사 숫자끼리의 단순 뺄셈(격차·차이, 예: 7.3-5=2.3)은 허용 [확정, 2026-11-18 가연님]
        for b in vals[i + 1:]:
            d = round(abs(a - b), 2)
            if d: nums.add(_norm(f'{d:.2f}'))
    return nums


def missing_numbers(text, have):
    """화면·자막 글자 속 숫자 중 기사에 없는 것 (만·억 단위로 나눠 쓴 숫자는 합친 값으로도 찾는다)"""
    ok = set().union(*[parts for v, parts in composites(text) if str(v) in have] or [set()])
    return {n for n in numbers(text) if n not in have and n not in ok}


def hook_texts(k, sc):
    """1장면 도입의 큰 제목 두 줄(흰 title + 노랑 highlight) = 후킹 문구. 썸네일적 허용 [확정 2026-11-21 가연님]:
    완벽한 사실이 아니어도 시선을 끄는 표현을 허용 → 팩트체크 대상에서 빼고, 숫자 대조는 기록만 한다"""
    if k != 1 or sc.get('layout') != 'intro': return set()
    return {(s if isinstance(s, str) else s.get('text', '')) for s in (sc.get('title'), sc.get('highlight')) if s}


def screen_texts(sc):
    """장면 JSON 안의 화면 글자들 (자막 제외)"""
    out = []
    def walk(x, key=None):
        if isinstance(x, dict):
            for k, v in x.items():
                if k in ('spoken', 'subs', 'at', 'say', 'value_at', 'layout', 'icon', 'icons', 'name', 'style', 'type', 'role'): continue   # style·type: 마무리 줄의 역할 이름, role: 대본 단계의 장면 역할
                walk(v, k)
        elif isinstance(x, list):
            for v in x: walk(v, key)
        elif isinstance(x, str) and key not in ('font', 'color', 'kind', 'arrow'):
            out.append(x)
    walk(sc); return out


def icon_names(sc):
    out = []
    for k in ('icon', 'icons', 'icon_row'):
        v = sc.get(k)
        for x in (v if isinstance(v, list) else [v] if v else []): out.append(x if isinstance(x, str) else x['name'])
    for r in sc.get('rows', []) + sc.get('cols', []):
        if isinstance(r, dict) and 'icon' in r: out.append(r['icon'])
    return out


def at_keys(x):
    """장면 JSON 안의 모든 'at'·'say' 단어"""
    out = []
    if isinstance(x, dict):
        for k, v in x.items():
            if k in ('at', 'say') and isinstance(v, str): out.append(v)
            else: out += at_keys(v)
    elif isinstance(x, list):
        for v in x: out += at_keys(v)
    return out


ENDINGS = (('라고 하네요', r'[라다냐자]고\s*하네요$'), ('라고 합니다', r'[라다냐자]고\s*(합니다|해요|하죠)$'),
           ('데요', r'데요$'), ('네요', r'네요$'), ('죠', r'(죠|지요)$'), ('세요', r'세요$'),
           ('예요', r'(예요|에요)$'), ('습니다', r'니다$'), ('어요', r'요$'), ('다', r'다$'))


def ending_group(sentence):
    """문장 끝맺음 갈래 (질문은 None). ~예요·이에요 와 ~어요·아요 는 따로 센다"""
    if sentence.rstrip().endswith('?'): return None
    s = re.sub(r'[.?!…\s]+$', '', sentence)
    for key, pat in ENDINGS:
        if re.search(pat, s): return key
    return '명사' if s else None


def near_year(month, day, now):
    best = None
    for y in (now.year - 1, now.year, now.year + 1):
        try: d = datetime.date(y, month, day)
        except ValueError: continue
        if best is None or abs((d - now.date()).days) < abs((best - now.date()).days): best = d
    return best


def article_text(plan):
    p = plan.get('article') or os.path.join(B.DESIGN_DIR, plan['name'] + '_기사.txt')   # 기사 원문 (없으면 숫자 대조를 건너뛴다)
    if not os.path.isabs(p): p = os.path.join(B.ROOT, p)
    return open(p, encoding='utf-8').read() if os.path.exists(p) else None


# ══ 대본(낭독문)만 보는 검사 — 대본 단계(plan.py 이름 대본)에서도 쓴다 ═══════════
SCENE_MAX, SENT_MAX, TOTAL_MAX = 60, 45, 260    # [임의 2026-11-22] 확정 4편 기준 (장면 최대 60자, 문장 최대 57자, 전체 206~266자)
ENDING_MAX = 2                                  # [2026-11-22 가연님] 같은 끝맺음 영상 전체 최대 2번 ("3회 이상 반복 안 되게")
FILLERS = ('그러니까', '다시 말해', '즉,', '이른바', '라는 분석', '분석이에요', '분석입니다', '지적도 나')


def script_rules(plan):
    out, pron = [], pron_pairs()
    scs = plan['scenes']
    if len(scs) != 6: out.append((ERR, '전체', f'장면이 {len(scs)}개 (규칙 3: 6장면 기준)'))
    for k, sc in enumerate(scs, 1):
        w = f'{k}장면'; sp = sc.get('spoken', '')
        if not sp.rstrip().endswith(END_PUNCT): out.append((ERR, w, '낭독문이 . ? ! 로 끝나지 않음'))
        odd = re.findall(r'[ㄱ-ㅎㅏ-ㅣ]+|[\U0001F000-\U0001FAFF☀-➿]', sp)
        if odd: out.append((ERR, w, f"음성이 읽을 수 없는 글자 {''.join(odd)}"))
        if re.search(r'\d', sp): out.append((ERR, w, '낭독문에 아라비아 숫자가 있음 → 읽는 대로 한글로 (예: 이 쩜 육 퍼센트)'))
        if any(s.count('!') > 1 for s in re.split(r'(?<=[.?!])\s+', sp)): out.append((WARN, w, '느낌표가 한 문장에 2개 이상'))
        t_ = sp
        for a, b in pron: t_ = t_.replace(a, b)
        eng = sorted(set(re.findall(r'[A-Za-z][A-Za-z0-9&+.\-]*[A-Za-z0-9]|[A-Za-z]', t_)))
        if eng: out.append((WARN, w, f"발음사전에 없는 영문 {', '.join(eng)} → 음성이 잘못 읽을 수 있음"))
    # 핵심만 간결하게 [확정 2026-11-22 가연님] — 확정 4편 수준 (영상 206~266자, 장면 60자 안쪽). 글자 수 = 공백 뺀 낭독문
    new = bool(plan.get('condition'))                                   # 이 규칙 전에 만든 설계(condition 없음)는 주의만
    total = 0
    for k, sc in enumerate(scs, 1):
        sp = sc.get('spoken', ''); n = len(re.sub(r'\s', '', sp)); total += n
        if k > 1 and n > SCENE_MAX: out.append((ERR if new else WARN, f'{k}장면', f'낭독문이 길어요 {n}자 > {SCENE_MAX}자 (핵심만 1~2문장, 50자 안팎)'))
        for s in re.split(r'(?<=[.?!])\s+', sp.strip()):
            m = len(re.sub(r'\s', '', s))
            if m > SENT_MAX: out.append((WARN, f'{k}장면', f"문장이 길어요 {m}자 > {SENT_MAX}자: '{s}'"))
        for f in FILLERS:
            if f in sp: out.append((ERR if new else WARN, f'{k}장면', f"군더더기 표현 '{f}' → 빼고 핵심만 (용어는 풀이 문장 대신 쉬운 말로 바꿔 쓰기)"))
        for w_, alt, why in pron_watch_hits(sp):                         # 음성이 잘못 읽는 말 [2026-11-22 가연님, tts_tool/발음_주의.txt]
            out.append((ERR if new else WARN, f'{k}장면', f"음성이 잘못 읽는 말 '{w_}' ({why}) → 맥락에 맞게 바꿔 쓰기 (예: '{alt}')"))
    if plan.get('hook') and scs and plan.get('hook_exact'):              # 가연님이 쓴 도입 멘트 그대로 [2026-11-22 밤 가연님] — 띄어쓰기·문장부호만 무시
        norm = lambda x: re.sub(r'[\s\'"‘’“”(),.?!…~·:;-]', '', x or '')
        want = to_spoken(plan['hook'], plan)
        if norm(scs[0].get('spoken', '')) != norm(want):
            out.append((ERR if new else WARN, '1장면', f"도입 낭독문이 가연님 도입 멘트와 다름 → 글자 그대로: '{want}' (지금: '{scs[0].get('spoken', '')}')"))
    elif plan.get('hook') and scs:                                       # 후킹 낱말은 빠짐없이 그대로 [2026-11-22 오후 가연님]
        subs0 = ' '.join(s if isinstance(s, str) else s[0] for s in scs[0].get('subs', []))   # 'N수생' 은 낭독문엔 '엔수생', 자막엔 'N수생' → 둘 다 본다
        miss = hook_missing(plan['hook'], scs[0].get('spoken', '') + ' ' + subs0, plan)
        if miss: out.append((ERR if new else WARN, '1장면', f"후킹 포인트 낱말이 도입 낭독문에 없음: {', '.join(miss)} → 바꿔 말하지 말고 그 낱말 그대로 넣어 문장으로"))
        for s, r in hook_copied(plan['hook'], scs[0].get('spoken', '')):   # 후킹 포인트는 재료 — 문장을 그대로 옮기지 않는다 [2026-11-22 저녁 가연님]
            out.append((ERR if new else WARN, '1장면', f"후킹 포인트 문장을 거의 그대로 옮김 (닮음 {r}): '{s}' → 낱말만 살리고 질문·놀람·대비·비교 심리 중 하나로 새 도입 문장을"))
    if total > TOTAL_MAX: out.append((WARN, '전체', f'낭독문 전체 {total}자 > {TOTAL_MAX}자 (250자 안팎 — 확정 4편은 206~266자)'))
    # 마무리는 질문으로만, 직접 유도 금지 — 규칙 3
    last = re.split(r'(?<=[.?!])\s+', scs[-1]['spoken'].strip())[-1] if scs else ''
    if not last.endswith('?'): out.append((ERR, f'{len(scs)}장면', f"마지막 문장이 질문이 아님: '{last}'"))
    for sc in scs[-1:]:
        for word in PUSH_WORDS:
            if word in sc['spoken'] or any(word in t for t in screen_texts(sc)): out.append((ERR, f'{len(scs)}장면', f"직접 유도 금지어 '{word}' (규칙 3)"))
    # 끝맺음 다양하게 [확정 2026-11-22 가연님]: 같은 끝맺음은 영상 전체 2번까지 (~데요는 1번), 질문은 세지 않는다
    seen = {}
    for k, sc in enumerate(scs, 1):
        for s in re.split(r'(?<=[.?!])\s+', sc['spoken'].strip()):
            g = ending_group(s)
            if not g: continue
            seen[g] = seen.get(g, 0) + 1
            if seen[g] > (1 if g == '데요' else ENDING_MAX):
                out.append((ERR if new else WARN, f'{k}장면', f"같은 끝맺음 '~{g}' {seen[g]}번째: '{s}' → 다른 끝맺음으로 (~라고 합니다·~라고 하네요·~네요·~죠·~습니다·명사로 끝내기 등)"))
    return out


# ══ 장면을 만들기 전 검사 (대본 검사 + 화면 설계 검사) ═══════════════════════════
def before(plan):
    out = script_rules(plan)
    if plan.get('hook') and plan['scenes'] and hook_texts(1, plan['scenes'][0]):   # 큰 제목에도 후킹 낱말 (주의 — 글자 수 때문에 다 못 넣을 수 있음)
        miss = hook_missing(plan['hook'], ' '.join(hook_texts(1, plan['scenes'][0])), plan)
        if miss: out.append((WARN, '1장면', f"후킹 포인트 낱말이 큰 제목에 없음: {', '.join(miss)}"))
    for k, sc in enumerate(plan['scenes'], 1):
        w = f'{k}장면'; sp = sc.get('spoken', '')
        if sc.get('layout') not in B.LAYOUTS: out.append((ERR, w, f"모르는 장면 유형 '{sc.get('layout')}'")); continue
        for key in at_keys(sc):
            if key not in sp: out.append((ERR, w, f"낭독문에 없는 단어 '{key}' (at·say·자막 시작 단어는 낭독문 그대로)"))
        rt = sc.get('ratio')
        if isinstance(rt, dict):                                         # 10명 중 k명 그림 [2026-11-22 가연님]
            p = float(rt.get('percent') or 0); frac = p / 10 - int(p / 10)
            if not 5 <= p <= 95: out.append((ERR, w, f"ratio.percent {p:g} — 5~95% 만 (10칸 중 1~9칸)"))
            elif 0.45 <= frac <= 0.55: out.append((ERR, w, f"ratio.percent {p:g}% 는 반올림 경계값 (10칸에 맞지 않음) → ratio 를 쓰지 않는다"))
            tn = re.sub(r'[^\d.]', '', str(rt.get('text', '')))
            if not tn or abs(float(tn) - p) > 1e-9: out.append((ERR, w, f"ratio.text '{rt.get('text')}' 와 percent {p:g} 가 다름 (text 는 기사 숫자 그대로, 예: '38%')"))
            for k_ in ('rule', 'label', 'rank', 'delta', 'icon_row'):
                if k_ in sc: out.append((ERR, w, f"ratio 와 {k_} 는 같이 못 씀 (그림이 그 자리를 쓴다)"))
        if isinstance(sc.get('icon_row'), dict) and not 2 <= int(sc['icon_row'].get('n') or 0) <= 10:
            out.append((ERR, w, f"icon_row.n 은 2~10 (지금 {sc['icon_row'].get('n')}) — 기사 숫자 그대로, 10 넘으면 icon_row 를 쓰지 않는다"))
        for n in icon_names(sc):
            if not os.path.exists(os.path.join(ICON_DIR, n + '.png')): out.append((ERR, w, f"아이콘 파일 없음: {n}.png (자산/아이콘_전체)"))
            if n == '복지_하트' and plan.get('topic') != '복지': out.append((ERR, w, '하트 아이콘은 복지 주제일 때만 (규칙 2)'))
        for t in screen_texts(sc):
            if re.search(r'(출처|자료)\s*[:：]', t): out.append((ERR, w, f"화면에 출처 문구: '{t}' (규칙 3)"))
    return out + sub_rules(plan, skip=[k for k, sc in enumerate(plan['scenes'], 1) if sc.get('layout') not in B.LAYOUTS])


def extra_words(spoken, subs, plan, pron):
    """낭독문 단어 중 자막에 없는 것 (읽는 말로 바꿔 글자 단위로 맞춰 본다) → ['여러분은', ...]"""
    import difflib
    words = re.findall(r'\S+', spoken); A, owner = '', []
    for i, w_ in enumerate(words):
        f = spoken_form(w_, plan, pron).replace('점', '쩜'); A += f; owner += [i] * len(f)    # 소수점을 예전처럼 '점'으로 읽은 설계도 같은 말로
    Bs = spoken_form(' '.join(subs), plan, pron).replace('점', '쩜')
    if A == Bs: return []
    size, hit = [0] * len(words), [0] * len(words)
    for i in owner: size[i] += 1
    for a, _, n in difflib.SequenceMatcher(None, A, Bs, autojunk=False).get_matching_blocks():
        for j in range(a, a + n): hit[owner[j]] += 1
    return [words[i] for i in range(len(words)) if size[i] and hit[i] * 2 < size[i]]


BOUND_START = ('수 ', '수가', '것', '거 ', '거예요', '겁니다', '게 ', '줄 ', '뿐', '만큼', '때문', '데 ', '중 ')


def sub_breaks(shown):
    """규칙 6 자막은 뜻 단위로 끊는다 [확정 2026-11-21]: 화면에 실제로 보이는 자막 줄(합친 뒤)에서 잘못 끊은 곳 → [메시지]
    잡는 것: '~할 수 / 없다' 처럼 의존명사 앞뒤로 끊음, 서술어 한 낱말만 따로 떨어진 줄. (꾸미는 말↔꾸밈받는 말은 AI 지시문으로만)"""
    out = []
    for a, b in zip(shown, shown[1:]):
        a_, b_ = a.rstrip(' ,'), b.lstrip()
        if re.search(r'(?:^|\s)수$', a_) or b_.startswith(BOUND_START):
            out.append(f"자막을 묶음 중간에서 끊음: '{a}' / '{b}' ('할 수 없다', '~는 것' 같은 묶음은 한 줄에)")
    for k, s in enumerate(shown[1:], 1):
        t = s.strip().rstrip('.,?!')
        if ' ' not in t and len(t) <= 5 and re.search(r'(다|요|죠|까)$', t) and not shown[k - 1].rstrip().endswith(','):   # 쉼표 뒤는 자연스러운 쉼
            out.append(f"서술어만 따로 떨어진 자막: '{shown[k - 1]}' / '{s}' (앞 줄과 합치거나 끊는 곳을 앞으로)")
    return out


def sub_rules(plan, skip=()):
    """자막 검사: 한 줄 폭, 음성 ⊇ 자막, 날짜-요일, 숫자 원문 대조. 대본 단계(자막만 있고 화면 없음)에서도 쓴다"""
    out, pron = [], pron_pairs()
    scs = plan['scenes']
    for k, sc in enumerate(scs, 1):
        if k in skip: continue
        w = f'{k}장면'; sp = sc.get('spoken', '')
        for k_ in [k_ for _, k_ in sc.get('subs', []) if k_]:
            if k_ not in sp: out.append((ERR, w, f"낭독문에 없는 단어 '{k_}' (at·say·자막 시작 단어는 낭독문 그대로)"))
        # 자막: 한 줄 800px (합친 뒤, 마침표 뺀 글자로) — 규칙 6
        shown = [RN.sub_text(lines[0]) for lines, _ in RN.merge_chunks([([s], key) for s, key in sc.get('subs', [])])]
        for s in shown:
            wpx = RN.txt(s, RN.FM, RN.SUB_SIZE, RN.WHITE).width
            if wpx > RN.SUB_MAX_W: out.append((ERR, w, f"자막 {wpx}px > {RN.SUB_MAX_W}px: '{s}'"))
        out += [(WARN, w, m) for m in sub_breaks(shown)]
        # 대본-자막 일치: 자막의 말이 음성에 순서대로 다 들어 있는지 (음성 ⊇ 자막, 마침표·띄어쓰기 무시) — 규칙 7
        sp_n, pos = spoken_form(sp, plan, pron), 0
        for s, _ in sc.get('subs', []):
            sn = spoken_form(s, plan, pron); i = sp_n.find(sn, pos)
            if i < 0 and '쩜' in sn:                # 소수점을 예전처럼 '점'으로 쓴 낭독문 (확정 4편) → 막지 않고 주의만
                j = sp_n.find(sn.replace('쩜', '점'), pos)
                if j >= 0:
                    out.append((WARN, w, f"소수점을 '점'으로 읽음: 자막 '{s}' → 낭독문에서 '쩜'으로 (규칙 7)")); i, sn = j, sn.replace('쩜', '점')
            if i < 0: out.append((ERR, w, f"자막 '{s}' 가 음성에 없음 (읽는 말: '{sn}'). 숫자를 다르게 읽으면 JSON 'readings' 에 적기"))
            else: pos = i + len(sn)
        # 자막 = 음성 [확정 2026-11-15]: 음성에만 있는 말도 없어야 한다. 이 규칙 전에 만든 설계(condition 없음)는 주의만
        if sc.get('subs'):
            extra = extra_words(sp, [s for s, _ in sc['subs']], plan, pron)
            if extra: out.append((ERR if plan.get('condition') else WARN, w, f"자막에 없는 말을 음성이 함: '{' / '.join(extra)}' (규칙 7: 자막 = 음성 — 자막에 넣거나 낭독문에서 빼기)"))
    # 날짜와 요일 (자막·화면 글자)
    now = datetime.datetime.strptime(plan.get('date', datetime.date.today().strftime('%Y.%m.%d')), '%Y.%m.%d')
    alltext = ' '.join(' '.join(screen_texts(sc)) + ' ' + ' '.join(s for s, _ in sc.get('subs', [])) for sc in scs)
    for m in re.finditer(r'(\d{1,2})월\s*(\d{1,2})일\s*\(?([월화수목금토일])\)?요?일?', alltext):
        d = near_year(int(m.group(1)), int(m.group(2)), now)
        if d and WEEKDAYS[d.weekday()] != m.group(3): out.append((ERR, '날짜', f"'{m.group(0)}': {d.year}년 {d.month}월 {d.day}일은 {WEEKDAYS[d.weekday()]}요일"))
    # 숫자 원문 대조 (기사에 없는 숫자)
    art = article_text(plan)
    if art is None:
        out.append((WARN, '숫자 대조', f"기사 원문이 없어 건너뜀 (설계/{plan['name']}_기사.txt 또는 JSON 'article')"))
    else:
        have = article_numbers(art)
        for k, sc in enumerate(scs, 1):
            hook = hook_texts(k, sc)
            texts = [t for t in screen_texts(sc) if t not in hook] + [s for s, _ in sc.get('subs', [])]
            miss = sorted({n for t in texts for n in missing_numbers(t, have)}, key=lambda x: float(x))
            for n in miss: out.append((WARN, f'{k}장면', f"숫자 '{n}' 이(가) 기사에 그대로 없음 → 원문에서 직접 확인"))
            for n in sorted({n for t in hook for n in missing_numbers(t, have)}):   # 썸네일적 허용 [확정 2026-11-21]: 막지 않고 기록만
                out.append((WARN, f'{k}장면', f"도입 큰 제목의 숫자 '{n}' 은 기사에 없음 — 썸네일적 허용(후킹), 기록만"))
    return out


# ══ 장면을 만든 뒤 검사 ══════════════════════════════════════════════════
def is_line(i):
    """화면 폭 가로선(RULE)·세로선(VLINE) 같은 장식 → 안전영역·겹침 검사에서 뺀다"""
    im = i.get('img')
    return im is not None and (i.get('deco') or (im.width >= RN.W and im.height <= 4) or im.width <= 3)    # deco: 막대 위에 겹쳐 칠한 격차·점선·칸 배경 같은 일부러 겹친 장식 (새 장면 모양)


def safe_area(S):
    """규칙 2: 안전영역. 장면 길이의 30/60/90/100% 시점 + 요소마다 등장이 끝난 시점"""
    bad, SAFE = [], RN.SAFE
    for k, (d, items) in enumerate(S, 1):
        # 예전에는 '폭이 화면만 한 것'을 모두 뺐는데, 화면보다 넓게 그려진 글자까지 빠져서 가로선만 뺀다
        content = [i for i in items if i['kind'] in ('count', 'countl') or not is_line(i)]
        ts = sorted({round(min(d - 0.01, t), 2) for t in [d * f for f in (0.3, 0.6, 0.9, 1.0)] + [i['t0'] + i['dur'] for i in items]})
        seen = set()
        for t in ts:
            bb = RN.draw(content, t).getchannel('A').point(lambda v: 255 if v > 40 else 0).getbbox()
            if not bb: continue
            x0, y0, x1, y1 = bb; w = []
            if x0 < SAFE['left']: w.append(f'왼쪽(x={x0})')
            if x1 > SAFE['right']: w.append(f'오른쪽(x={x1})')
            if y0 < SAFE['top']: w.append(f'위(y={y0})')
            if y1 > SAFE['bottom']: w.append(f'아래(y={y1})')
            for x in w:
                if x.split('(')[0] not in seen: seen.add(x.split('(')[0]); bad.append((ERR, f'{k}장면 {t:.1f}초', f'안전영역 벗어남: {x}'))
    return bad


def overlap(S, min_px=400, min_ratio=0.05):
    """화면 요소(글자·아이콘)끼리 겹치는지: 장면 끝 화면에서, 실제로 칠해진 영역 기준. 자막·선은 뺀다"""
    bad = []
    for k, (d, items) in enumerate(S, 1):
        t = d - 0.01; boxes = []
        for i in items:
            im = i.get('img')
            if im is None or i['kind'] == 'cut' or is_line(i) or i['t0'] > t or (i.get('t1') is not None and t >= i['t1']): continue
            bb = im.getchannel('A').point(lambda v: 255 if v > 40 else 0).getbbox()
            if not bb: continue
            x = i['cx'] - im.width / 2
            boxes.append((x + bb[0], i['y'] + bb[1], x + bb[2], i['y'] + bb[3]))
        for a in range(len(boxes)):
            for b in range(a + 1, len(boxes)):
                A, Bx = boxes[a], boxes[b]
                w, h = min(A[2], Bx[2]) - max(A[0], Bx[0]), min(A[3], Bx[3]) - max(A[1], Bx[1])
                if w <= 0 or h <= 0: continue
                small = min((A[2] - A[0]) * (A[3] - A[1]), (Bx[2] - Bx[0]) * (Bx[3] - Bx[1]))
                if w * h >= min_px and w * h >= small * min_ratio:
                    bad.append((ERR, f'{k}장면', f'화면 요소가 겹침: y {A[1]:.0f}~{A[3]:.0f} 요소와 y {Bx[1]:.0f}~{Bx[3]:.0f} 요소 ({w:.0f}×{h:.0f}px)'))
    return bad


def _visible_end(items, d):
    """장면 끝 화면에 남아 있는 글자·아이콘 (자막·선 제외)"""
    t = d - 0.01
    return [i for i in items if i.get('img') is not None and i['kind'] != 'cut' and not is_line(i)
            and i['t0'] <= t and (i.get('t1') is None or t < i['t1'])]


ALIGN_AXES = (('왼쪽 끝', lambda i: i['cx'] - i['img'].width / 2), ('가운데', lambda i: i['cx']), ('오른쪽 끝', lambda i: i['cx'] + i['img'].width / 2))
ALIGN_ANCHORS = {'왼쪽 끝': [80, 184], '가운데': [540], '오른쪽 끝': []}     # 왼쪽 여백 80, 화살표 옆 증감 숫자 184 (layouts), 화면 가운데 540


def alignment(S, near=12):
    """정렬: 어느 기준(왼쪽 끝·가운데·오른쪽 끝)으로도 다른 요소나 기준선에 딱 맞지 않으면서,
    어떤 요소와 1~near px 차이로 '거의' 맞는 요소 → 맞추려다 어긋난 것으로 본다.
    (가운데 정렬 글자는 왼쪽 끝이 제각각인 게 정상이라, 한 기준이라도 딱 맞으면 정렬된 것으로 친다)"""
    bad = []
    for k, (d, items) in enumerate(S, 1):
        vis = [i for i in _visible_end(items, d) if not i.get('row_')]          # 아이콘 줄(icon_row)은 같은 간격·가운데로 코드가 놓는다
        axes = lambda i: ALIGN_AXES[1:2] if i.get('icon_') else ALIGN_AXES      # 아이콘은 가운데로만 맞춘다 (끝선이 글자 끝과 우연히 가까운 건 정렬 문제가 아님)
        for a in vis:
            others = [b for b in vis if b is not a]
            ok = any(abs(f(a) - f(b)) <= 0.5 for name, f in axes(a) for b in others if (name, f) in axes(b)) or \
                 any(abs(f(a) - x) <= 0.5 for name, f in axes(a) for x in ALIGN_ANCHORS[name])
            if ok: continue
            miss = [(name, f(a), f(b)) for name, f in axes(a) for b in others if (name, f) in axes(b) and 0.5 < abs(f(a) - f(b)) <= near]
            miss += [(name, f(a), x) for name, f in axes(a) for x in ALIGN_ANCHORS[name] if 0.5 < abs(f(a) - x) <= near]
            if miss:
                name, xa, xb = min(miss, key=lambda m: abs(m[1] - m[2]))
                bad.append((ERR, f'{k}장면', f'정렬 어긋남: y {a["y"]:.0f} 요소의 {name} x={xa:g} 가 x={xb:g} 와 {abs(xa - xb):g}px 어긋남'))
    return bad


def icon_symmetry(S, tol=6):
    """대칭: 한 줄(같은 높이)에 놓인 아이콘 2~3개는 간격이 고르고, 화면 가운데(540) 또는 2단 구분선 기준으로 좌우 대칭"""
    bad = []
    for k, (d, items) in enumerate(S, 1):
        ics = sorted((i for i in _visible_end(items, d) if i.get('icon_') and not i.get('row_')), key=lambda i: i['y'] + i['img'].height / 2)
        divs = [i['cx'] for i in items if i.get('img') is not None and i['img'].width <= 3 and i['img'].height > 100]   # 세로 구분선
        rows, cur = [], []
        for i in ics:                                        # 가운데 높이가 20px 안이면 같은 줄
            cy = i['y'] + i['img'].height / 2
            if cur and cy - (cur[-1]['y'] + cur[-1]['img'].height / 2) > 20: rows.append(cur); cur = []
            cur.append(i)
        if cur: rows.append(cur)
        for row in rows:
            if len(row) < 2: continue
            xs = sorted(round(i['cx']) for i in row); gaps = [b - a for a, b in zip(xs, xs[1:])]; mid = (xs[0] + xs[-1]) / 2
            if max(gaps) - min(gaps) > tol: bad.append((ERR, f'{k}장면', f'아이콘 간격이 고르지 않음: x {xs}'))
            if abs(mid - RN.W / 2) > tol and not any(abs(mid - v) <= tol for v in divs):
                bad.append((ERR, f'{k}장면', f'아이콘 줄이 가운데(540)·구분선 기준 대칭이 아님: x {xs} (가운데 {mid:g})'))
    return bad


def spoiler(plan, S):
    """규칙 5: 카운트업이 끝난 뒤에 음성이 그 숫자를 말한다. 숫자가 든 자막은 그 화면 효과와 같은 프레임에"""
    out = []
    for k, ((d, items), sc, m) in enumerate(zip(S, plan['scenes'], RN.META), 1):
        tm = m['tm']
        for it in items:
            if it['kind'] in ('count', 'countl') and sc.get('count', {}).get('say'):
                say = tm.at(sc['count']['say'], lead_in=0.0); end = it['t0'] + it['dur']
                if end > say + 1e-6: out.append((ERR, f'{k}장면', f"숫자 스포: 카운트업이 {end:.2f}초에 끝나는데 음성은 {say:.2f}초에 '{sc['count']['say']}'"))
        effects = [it['t0'] for it in items if it['kind'] != 'cut'] + [it['t0_voice'] for it in items if 't0_voice' in it]   # 빈 화면이라 앞당긴 요소는 원래(음성) 시각으로도 본다
        counts = [it['t0'] + it['dur'] for it in items if it['kind'] in ('count', 'countl')]
        on_screen = {n for t in screen_texts(sc) for n in numbers(t)} | {str(sc['count']['value'])} if sc.get('count') else {n for t in screen_texts(sc) for n in numbers(t)}
        for it in items:
            # 화면에도 나오는 숫자가 든 자막만 (화면에 없는 숫자는 맞출 효과가 없다)
            if it['kind'] == 'cut' and numbers(it.get('sub_', '')) & on_screen and it['t0'] > 0:
                same = any(abs(e - it['t0']) < 1 / RN.FPS for e in effects) or any(c <= it['t0'] + 1e-6 for c in counts)
                if not same: out.append((WARN, f'{k}장면 {it["t0"]:.2f}초', f"숫자 자막 '{it['sub_']}' 과 같은 시각에 나오는 화면 효과가 없음"))
    return out


STRAY_SEC, STRAY_LINE_SEC = 0.9, 1.0   # 덧붙은 말로 볼 최소 길이(초) (목소리에 따라 조정 필요할 수 있음)


def stray_speech(chars, lines_tts=None):
    """타입캐스트가 대본에 없는 말을 덧붙였는지 → [(시작 초, 앞뒤 글자, 길이)]"""
    seq = [c for c in (chars or []) if c['text'].strip()]; out = []
    for i, c in enumerate(seq):
        if c['text'] not in '.,?!~…·' and c['end'] - c['start'] > STRAY_SEC:
            out.append((round(c['start'], 2), ''.join(x['text'] for x in seq[max(0, i - 3):i + 3]), round(c['end'] - c['start'], 2)))
    if lines_tts and ''.join(c['text'] for c in seq) == ''.join(''.join(l.split()) for l in lines_tts):
        i = 0
        for l in lines_tts:
            n = len(''.join(l.split())); over = seq[i + n - 1]['end'] - seq[i]['start'] - n * 0.12
            if over > STRAY_LINE_SEC and not any(seq[i]['start'] <= t <= seq[i + n - 1]['end'] for t, *_ in out):
                out.append((round(seq[i]['start'], 2), l, round(over, 2)))
            i += n
    return out


def voice_cfg(plan):
    """유형별 목소리 [2026-11-21 가연님]: 숫자 강조 = 진희, 찬반 = 서현, 원인·결과 = 강일 (tts_tool/config.json 의 type_voices).
    사람이 고른 유형(plan['voice_type'], UI 유형 칩·plan.py --voice-type)이 있으면 그것, 없으면 설계 유형.
    평가 때는 사람이 유형을 골라 두 조건이 같은 목소리를 받는다 → (설정, 쓴 유형, 그 유형의 목소리 칸)"""
    cfg = json.load(open(os.path.join(TTS, 'config.json'), encoding='utf-8')); tv = cfg.get('type_voices') or {}
    vt = plan.get('voice_type') or plan.get('type')
    v = tv.get(vt) or {}
    return dict(cfg, **{k: x for k, x in v.items() if k != 'name'}), (vt if v else None), v


def voice_state(plan):
    """통짜 음성이 지금 대본과 같은 내용인지 (글자 수가 아니라 줄 내용 전체로 비교)
    → ('없음'|'다름'|'같음', 메타 또는 None, 설명)"""
    j = os.path.join(TTS, 'output', plan['voice'] + '_timestamps.json')
    if not os.path.exists(j) or not os.path.exists(j.replace('_timestamps.json', '.wav')): return '없음', None, f"음성 없음: tts_tool/output/{plan['voice']}.wav"
    meta = json.load(open(j, encoding='utf-8'))
    want = [l for l in B.script_text(plan).splitlines() if l.strip()]
    if meta.get('lines') != want:
        diff = next((f"{i + 1}번째 줄: 대본 '{a}' / 음성 '{b}'" for i, (a, b) in enumerate(zip(want, meta.get('lines') or [])) if a != b),
                    f"줄 수: 대본 {len(want)} / 음성 {len(meta.get('lines') or [])}")
        return '다름', meta, diff
    want_id = voice_cfg(plan)[0].get('voice_id')
    if meta.get('voice_id') and want_id and meta['voice_id'] != want_id:       # 목소리를 바꿨으면 다시 만든다 (목소리 기록이 없는 예전 음성은 그대로 둔다)
        return '다름', meta, f"목소리가 바뀜: 음성 {meta.get('voice_name') or meta['voice_id']} → 지금 {voice_cfg(plan)[2].get('name') or want_id}"
    return '같음', meta, ''


def after(plan, S, voice=True):
    out = safe_area(S) + overlap(S) + alignment(S) + icon_symmetry(S) + spoiler(plan, S)
    if voice:
        st, meta, why = voice_state(plan)
        if st != '같음': out.append((WARN if st == '없음' else ERR, '음성', why + (' → --voice 로 다시 만들기' if st == '다름' else '')))
        else:
            seq = [c for c in meta['characters'] if c['text'].strip()]
            need = sum(RN.tts_count(m['spoken']) for m in RN.META)
            if len(seq) != need and len(seq) != sum(len(RN.raw_origins(m['spoken'])) for m in RN.META): out.append((ERR, '음성', f'대본 글자 수 {need} / 음성 글자 수 {len(seq)} (발음사전이 글자 수를 바꿨을 수 있음)'))
            for t, ctx, sec in stray_speech(meta['characters'], meta.get('lines_tts')):
                out.append((WARN, f'음성 {t:.1f}초', f"대본에 없는 말이 섞였을 수 있음 ('{ctx}', {sec:.2f}초) → 들어 보고 이상하면 다시 만들기"))
        real = sum(1 for m in RN.META if m['wav'])
        if real and real < len(RN.META): out.append((ERR, '음성', f'장면 {len(RN.META)}개 중 {real}개만 실제 음성'))
    total = sum(d for d, _ in S)
    if total < LENGTH[0]: out.append((WARN, '전체', f'영상 {total:.1f}초 ({LENGTH[0]}초보다 짧음)'))
    return out


def report(results, title='검사'):
    errs = [r for r in results if r[0] == ERR]; warns = [r for r in results if r[0] == WARN]
    print(f'\n[{title}] 오류 {len(errs)}개 · 주의 {len(warns)}개')
    for lv, w, msg in errs + warns: print(f'  {"✘" if lv == ERR else "△"} {w}: {msg}')
    return not errs
