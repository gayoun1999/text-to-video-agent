"""팩트체크 v2 (2026-11-21, 교수님 피드백 반영): 오퍼스가 쓴 장면 설계를 소넷(다른 모델)이 기사 원문만 보고 판정한다.
plan.py 가 규칙 검사를 통과한 설계에 대해 부른다 (선택적 LLM 만. 전부 LLM 은 사후 사람 사실성 평가에서만 잰다).

v2 에서 바뀐 것
- 문장·문구를 **작은 사실 단위**(FActScore 방식)로 쪼개 하나씩 근거와 맞춘다. 질문도 전제를 뽑아 검증한다
  ("왜 이용자가 두 배 늘었을까요?" → 전제 "이용자가 두 배 늘었다"). 사실이 없는 순수 참여 유도 질문만 해당없음.
- 대조 항목: 숫자·단위·비교 기간·분모, 발언 주체, 부정 표현, 원인 vs 상관, 찬반 양측 입장.
- 근거 인용이 기사에 있는지와 그 인용이 사실을 **뒷받침하는지**를 따로 본다.
- 판정은 '기사에 충실한가'만 본다 (기사 자체가 사실인지는 판정하지 않는다).
- 도입 큰 제목 두 줄(후킹)도 판정하되 막지 않는다: 기사 근거가 있으면 맞음, 없으면 '의도된과장' 으로 기록 (썸네일적 허용).

판정 (항목 = 사실 단위들 중 가장 나쁜 것)
  틀림       → 오류 (오퍼스 자동 수정·반박 절차)
  근거없음   → 오류 (기사로 확인할 수 없는 주장: 기사 근거로 고치거나 지운다 = 보류·삭제)
  근거약함   → 주의 (기사 밖 일반 상식·용어 풀이, 또는 근거 인용을 기사에서 찾지 못함 → 사람 확인)
  맞음 / 해당없음 → 통과
  의도된과장 → 기록만 (도입 큰 제목에만)
"""
import re
import checks as C
from ai import CHECK_MODEL
CHECK_EFFORT = 'medium'   # 소넷 판정 effort (2026-11-29 가연님: high 는 판정이 과해짐 → 보통. 평가 회차(동결 v2)는 high)

VERDICTS = ['맞음', '근거약함', '근거없음', '틀림', '해당없음', '의도된과장']
FIX = ('틀림', '근거없음')                                     # 자동 수정·반박 절차로 가는 판정
FACT_V = ['맞음', '근거약함', '근거없음', '틀림']
WORST = {'맞음': 0, '근거약함': 1, '근거없음': 2, '틀림': 3}

SYSTEM = """너는 뉴스한컷 쇼츠의 팩트체커다. 다른 AI 가 기사를 보고 쓴 낭독문(음성으로 읽는 말)과 화면 문구를, 주어진 기사 원문만 근거로 판정한다.
바깥 지식·상식·검색은 쓰지 않는다. 기사에 쓰여 있는 것만 근거다. 너는 '기사에 충실한가'만 본다 (기사 자체가 사실인지는 판정하지 않는다).

## 방법: 사실 단위로 쪼개기
항목마다 그 안의 주장을 **더 쪼갤 수 없는 작은 사실**(facts)로 나눠 하나씩 판정한다.
- 예: "10월 소비자물가는 2.8% 올라 두 달 연속 2%대 후반이에요" → ① 10월 소비자물가 상승률 2.8% ② 두 달 연속 2%대 후반
- **질문도 전제를 뽑는다**: "왜 이용자가 두 배 늘었을까요?" → 전제 "이용자가 두 배 늘었다" (kind '전제'). 사실 전제가 없는 순수 참여 질문("어떻게 생각하시나요?")만 facts 를 비우고 해당없음.
- 놀람·반응 표현("또", "결국", 감탄)은 사실이 아니라 쪼개지 않는다. 그 안의 사실 부분만.

## 사실마다 대조할 것
숫자·단위·비교 기간·분모(무엇의 몇 %인가), 발언·주장의 주체(누가 그렇게 말했나), 부정 표현(않는다·없다가 빠지거나 생기지 않았나), 원인 vs 상관(기사가 '때문에'라고 했나, 같이 일어났다고만 했나), 찬반 양측 입장(입장이 바뀌거나 한쪽이 빠지지 않았나), 시점, 오름/내림 방향.

## 사실 판정
- 맞음: 기사에 그대로 있거나, 바꿔 말했을 뿐 뜻·숫자·시점·방향·주체가 같다. evidence 가 그 사실을 **실제로 뒷받침**해야 한다 (숫자만 같고 다른 항목·다른 기간이면 맞음이 아니다).
  기사 숫자로 바로 확인되는 비교·순위 표현도 맞음 (예: 기여도 중 석유류가 가장 크면 "가장 큰 원인은 석유류").
  기사에 나온 두 숫자의 단순 뺄셈(격차, 예: 7.3원과 5원 → 2.3원, 55.5%와 7.9% → 47.6%p)도 맞음 (가연님 결정 2026-11-18). 계산이 틀리면 틀림.
  기사가 이유·배경으로 제시한 요인을 짧게 요약한 표현("원인은 연료값입니다")도 맞음 (가연님 결정 2026-11-18). 기사가 그 요인과 결과를 이어 말하지 않았으면 해당하지 않는다.
- 근거약함: 기사에는 없지만 일반적으로 확립된 뜻·상식 (예: 전문용어 풀이 "연료비조정단가, 연료값 변동을 요금에 반영하는 값" — 기사에 뜻이 없으면 reason 에 "기사 밖 일반 뜻").
- 근거없음: 기사로 확인할 수 없는 주장. 기사가 말하지 않은 인과·비교·순위·전망, "처음으로" 같은 단정, 기사에 없는 수치.
- 틀림: 기사와 다르다. 숫자·항목 짝이 바뀜, 시점·기간·단위·분모가 다름, 주체가 바뀜, 부정이 빠지거나 생김, 방향이 반대, 찬반 입장이 바뀜.

## 항목 종류
- 낭독: 낭독문 한 문장. 같은 장면의 자막(숫자 표기)을 함께 준다. 숫자는 읽는 대로 한글이다: "이 쩜 팔 퍼센트" = 2.8%, "만 칠백 원" = 10,700원.
- 짝: 화면에 함께 나오는 라벨과 숫자 ("'외식' ↔ '+2.9%'" = 외식이 2.9% 올랐다). 숫자가 기사에 있어도 다른 항목의 숫자면 틀림. ↑ 오름, ↓ 내림. "A · B" 는 장면 제목 A 아래 항목 B.
- 화면: 짧은 화면 문구. 같은 장면 낭독문과 함께 읽어 뜻을 판단한다.
- 후킹: 1장면 도입 화면의 큰 제목 두 줄. 시선을 끄는 썸네일 문구라 과장이 허용된다. 그래도 똑같이 사실 단위로 쪼개 판정한다 (기록용 — 막지 않는다).

## 쓰는 법
- facts: [{fact: 사실 한 줄, kind: '사실'|'전제', verdict, evidence}] — evidence 는 기사에 쓰인 글자 **그대로** 짧게 (여러 곳이면 ' … ' 로 이어도 된다), 근거가 없으면 빈 문자열.
- verdict: 항목 전체 판정 = facts 중 가장 나쁜 것 (틀림 > 근거없음 > 근거약함 > 맞음). facts 가 비면 해당없음.
- evidence: 항목의 대표 근거 (가장 나쁜 사실의 근거). reason: 한 문장 (무엇이 왜 문제인지, 맞음이면 짧게).
- 모든 id 를 빠짐없이 한 번씩 판정한다."""


def sentences(s): return [x.strip() for x in re.split(r'(?<=[.?!])\s+', (s or '').strip()) if x.strip()]


def _t(x):
    """글자 칸 → 글자 ("문자열" 또는 {"text": ...})"""
    return x if isinstance(x, str) else (x or {}).get('text', '') if isinstance(x, dict) else ''


ARROW = {'up': '↑', 'down': '↓'}


def pairs(sc):
    """화면에서 '라벨 ↔ 숫자' 로 함께 읽히는 짝 → [(라벨, 값)]
    숫자 검사는 숫자가 기사에 있는지만 본다. 외식 2.9% ↔ 가공식품 2.9% 처럼 짝이 바뀐 건 이 짝을 따로 판정해야 잡힌다."""
    lay, out = sc.get('layout'), []
    title = _t(sc.get('title'))
    if lay in ('list_rows', 'stack'):
        out += [(f"{title} · {r['label']}" if title else r['label'], r['value']) for r in sc.get('rows', [])]
    elif lay == 'count_split':
        c = sc.get('count', {}); out.append((title, f"{c.get('value', '')}{c.get('unit', '')}"))
        for side in ('left', 'right'):
            s = sc.get(side) or {}
            if s: out.append((s.get('label', ''), ARROW.get(s.get('arrow'), '') + s.get('value', '')))
    elif lay == 'big_number':
        out.append((title, (_t(sc.get('lead')) + ' ' if sc.get('lead') else '') + _t(sc.get('number'))))
        lab = _t(sc.get('label')) or title
        if sc.get('rank'): out.append((lab, _t(sc['rank'])))
        if sc.get('delta'): d = sc['delta']; out.append((lab, ARROW.get(d.get('arrow'), '') + d.get('text', '')))
    elif lay == 'bars':                                      # 막대 두 개: 라벨 ↔ 숫자 (격차 문구는 화면 문구로 따로 판정)
        out += [(f"{title} · {b['label']}" if title else b['label'], b['value']) for b in sc.get('bars', [])]
    elif lay == 'gauge':
        b = sc.get('bar') or {}; out.append((f"{title} · {b.get('label', '')}" if title else b.get('label', ''), b.get('value', '')))
    elif lay in ('two_col', 'vs'):
        for c in sc.get('cols', []):
            if c.get('big'): out.append((c['head'], c['big']))
            out += [(c['head'], l) for l in c.get('lines', []) if re.search(r'\d', l)]
    elif lay == 'timeline':
        out += [(r['date'], r['desc']) for r in sc.get('rows', [])]
    elif lay == 'closing':                                   # 숫자 줄은 바로 앞 글자 줄과 짝
        prev = ''
        for l in sc.get('lines', []):
            if not isinstance(l, dict) or l.get('type') == 'rule': continue
            if re.search(r'\d', l['text']) and prev: out.append((prev, l['text']))
            prev = l['text']
    return [(a, b) for a, b in out if a and b]


def claims(plan, kinds=('낭독', '짝', '화면', '후킹')):
    """판정할 것: 장면마다 낭독 문장 + 라벨↔숫자 짝 + (짝에 안 들어간) 화면 문구 + 도입 큰 제목(후킹) → [{id, 장면, 종류, 글}]
    kinds: 대본 단계는 ('낭독',), 화면 단계는 ('짝', '화면', '후킹') — 낭독문은 대본 단계에서 이미 확인했다"""
    return [c for c in _claims(plan) if c['종류'] in kinds]


def _claims(plan):
    out = []
    for k, sc in enumerate(plan['scenes'], 1):
        exact = k == 1 and plan.get('hook_exact')                                  # 가연님이 쓴 도입 멘트 그대로 → 후킹으로 (막지 않고 기록, 2026-11-22 밤)
        for j, s in enumerate(sentences(sc.get('spoken')), 1):                    # 도입 낭독문도 낭독 (후킹 포인트는 재료일 뿐, 2026-11-22 바뀜)
            out.append(dict(id=f'{k}-도입멘트{j}', 장면=k, 종류='후킹', 글=s) if exact else dict(id=f'{k}-낭독{j}', 장면=k, 종류='낭독', 글=s))
        hook = C.hook_texts(k, sc)                                                 # 도입 큰 제목: 후킹으로 따로 (막지 않고 기록)
        if hook:
            t, h = _t(sc.get('title')), _t(sc.get('highlight'))
            out.append(dict(id=f'{k}-후킹1', 장면=k, 종류='후킹', 글=f'{t} / {h}'.strip(' /')))
        ps = pairs(sc); used = {(sc.get('count') or {}).get('unit', '')} | hook     # 단위('원')는 짝 안에 들어 있다
        for j, (a, b) in enumerate(ps, 1):
            out.append(dict(id=f'{k}-짝{j}', 장면=k, 종류='짝', 글=f"'{a}' ↔ '{b}'"))
            used |= {b, b.lstrip('↑↓')} | {x.strip() for x in a.split('·')}
        texts = []
        for c in sc.get('cols', []):                         # 2단: 숫자 없는 설명 줄은 머리말과 묶어 한 문구로 (따옴표 발언이 줄마다 쪼개지지 않게)
            ls = [l for l in c.get('lines', []) if not re.search(r'\d', l)]
            if ls: texts.append(f"{c['head']}: {' '.join(ls)}"); used |= set(ls) | {c['head']}
        texts = [t for t in C.screen_texts(sc) if t not in used] + texts
        for j, t in enumerate(texts, 1): out.append(dict(id=f'{k}-화면{j}', 장면=k, 종류='화면', 글=t))
    return out


# ── 강조 판정 (2026-11-29 가연님: 굳이 강조할 필요 없는 말을 크게 씀 — 예: '시범 시작'·'검토 중') ─────────
# 화면 단계 팩트체크 호출에 같이 얹는다 (호출 수 그대로). 사실 판정과 달리 '편집 판단'이라
# 곁가지 → 오퍼스가 고치거나 반박(반박하면 작성자 판단을 따름, 재검토 없음). 자동 수정 뒤에도 남으면 주의만 (멈추지 않음).
EMPH_V = ['핵심', '곁가지']
EMPH_RULE = """
## 강조 판정 (강조 항목만, 사실 판정과 별개)
화면에 **크게** 뜨는 글자(큰 숫자·순위·막대 값·비교 칸의 큰 글자·찬반 제목·체인 단계·마무리 큰 줄)가 그 장면에서 크게 보여 줄 만한 말인지 본다.
- 핵심: 그 장면 낭독문이 전하려는 요점이다. 숫자가 아니어도 요점이면 핵심 (예: 찬반 장면의 '찬성'·'반대' 입장, 원인 체인의 원인·결과).
- 곁가지: 요점이 아니라 배경·절차·진행 상태·부수 정보다. 예: 경기도가 시범사업을 시작했다는 장면에서 '시범 시작'만 크게, 정부가 검토한다는 말에서 '검토 중'만 크게,
  '발표했다'·'밝혔다'·'조사 결과' 같은 출처·절차 말을 크게.
- **애매하면 핵심**으로 둔다. 확실히 곁가지일 때만 곁가지. 곁가지면 better 에 그 자리에 대신 크게 쓸 핵심 말(장면 낭독문에 있는 내용, 짧게)을 적는다. 핵심이면 better 는 빈 문자열."""


def _big(sc):
    """크게 뜨는 글자 → [글]"""
    lay, out = sc.get('layout'), []
    if lay == 'big_number':
        out += [_t(sc.get('number')), _t(sc.get('rank')), (sc.get('delta') or {}).get('text', '')]
    elif lay in ('stack', 'list_rows'): out += [r.get('value', '') for r in sc.get('rows', [])]
    elif lay == 'count_split': out += [(sc.get(s) or {}).get('value', '') for s in ('left', 'right')]
    elif lay == 'two_col': out += [c.get('big', '') for c in sc.get('cols', [])]
    elif lay == 'vs': out += [c.get('head', '') for c in sc.get('cols', [])]
    elif lay == 'bars': out += [b.get('value', '') for b in sc.get('bars', [])] + [_t(sc.get('gap'))]
    elif lay == 'gauge': out += [(sc.get('bar') or {}).get('value', ''), _t(sc.get('over'))]
    elif lay == 'chain': out += [_t(n) for n in sc.get('nodes', [])]
    elif lay == 'closing': out += [l.get('text', '') for l in sc.get('lines', []) if isinstance(l, dict) and l.get('style') == 'title']
    return [x for x in out if x and x.strip()]


def emphasis_items(plan):
    """강조 판정할 것 → [{id, 장면, 종류='강조', 글}] (도입 장면은 후킹 자리라 뺀다)"""
    out = []
    for k, sc in enumerate(plan['scenes'], 1):
        if sc.get('layout') == 'intro': continue
        out += [dict(id=f'{k}-강조{j}', 장면=k, 종류='강조', 글=t) for j, t in enumerate(_big(sc), 1)]
    return out


def question(article, plan, items, emph=()):
    q = ['# 기사 원문', article.strip(), '', '# 판정할 것 (장면별)']
    for k, sc in enumerate(plan['scenes'], 1):
        q += ['', f"## {k}장면 ({sc.get('layout')})", f"낭독문 전체: {sc.get('spoken', '')}",
              f"자막(숫자 표기): {' / '.join(t for t, _ in sc.get('subs', []))}"]
        q += [f"- [{c['id']}] ({c['종류']}) {c['글']}" for c in items if c['장면'] == k]
        q += [f"- [{c['id']}] (강조) 크게: {c['글']}" for c in emph if c['장면'] == k]
    q.append('\n모든 id 를 사실 단위로 쪼개 판정한 JSON 을 주세요.' + (' 강조 항목은 emphasis 에 핵심/곁가지로.' if emph else ''))
    return '\n'.join(q)


def schema(items, emph=()):
    fact = {'type': 'object', 'additionalProperties': False, 'required': ['fact', 'kind', 'verdict', 'evidence'],
            'properties': {'fact': {'type': 'string'}, 'kind': {'type': 'string', 'enum': ['사실', '전제']},
                           'verdict': {'type': 'string', 'enum': FACT_V}, 'evidence': {'type': 'string'}}}
    one = {'type': 'object', 'additionalProperties': False, 'required': ['id', 'facts', 'verdict', 'evidence', 'reason'],
           'properties': {'id': {'type': 'string', 'enum': [c['id'] for c in items]}, 'facts': {'type': 'array', 'items': fact},
                          'verdict': {'type': 'string', 'enum': [v for v in VERDICTS if v != '의도된과장']},
                          'evidence': {'type': 'string'}, 'reason': {'type': 'string'}}}
    out = {'type': 'object', 'additionalProperties': False, 'required': ['checks'],
           'properties': {'checks': {'type': 'array', 'items': one}}}
    if emph:
        e = {'type': 'object', 'additionalProperties': False, 'required': ['id', 'verdict', 'reason', 'better'],
             'properties': {'id': {'type': 'string', 'enum': [c['id'] for c in emph]}, 'verdict': {'type': 'string', 'enum': EMPH_V},
                            'reason': {'type': 'string'}, 'better': {'type': 'string'}}}
        out['required'] = ['checks', 'emphasis']; out['properties']['emphasis'] = {'type': 'array', 'items': e}
    return out


def _norm(s): return re.sub(r'[\s"\'“”‘’「」…·.,]', '', s or '')


def cited(evidence, art):
    """근거 인용이 기사에 그대로 있나. ' … ' 로 이은 여러 곳 인용은 조각마다 확인 (예전엔 두 문장을 이으면 못 찾았다)"""
    parts = [p for p in re.split(r'\s*(?:…|\.\.\.|/|\n)\s*', evidence or '') if _norm(p)]
    return bool(parts) and all(_norm(p) in art for p in parts)


def run(ai, article, plan, kinds=('낭독', '짝', '화면', '후킹'), step='팩트체크'):
    """→ (검사 결과 [(오류|주의, 어디, 내용)], 판정표 [..]) """
    items = claims(plan, kinds)
    emph = emphasis_items(plan) if '화면' in kinds else []                 # 강조 판정은 화면 단계에서만
    if not items and not emph: return [], []
    data = ai.call(step, SYSTEM + (EMPH_RULE if emph else ''), question(article, plan, items, emph), schema(items, emph),
                   effort=CHECK_EFFORT, model=CHECK_MODEL)
    got = {c['id']: c for c in data.get('checks', [])}; art = _norm(article)
    res, table = [], []
    for it in items:
        c = dict(got.get(it['id']) or dict(facts=[], verdict='근거약함', evidence='', reason='팩트체크 대답에 이 항목 판정이 없음'))
        facts = []
        for f in c.get('facts') or []:
            f = dict(f)
            if f['verdict'] == '맞음' and not cited(f['evidence'], art):            # 인용이 기사에 없으면 '맞음' 을 믿지 않는다 (사람 확인)
                f['verdict'], f['note'] = '근거약함', '맞음이라 했지만 근거 인용을 기사에서 찾지 못함'
            facts.append(f)
        if facts: v = max((f['verdict'] for f in facts), key=lambda x: WORST[x])  # 항목 = 가장 나쁜 사실 (코드가 다시 계산)
        else: v = c['verdict'] if c['verdict'] in ('해당없음', '근거약함') else '해당없음'
        reason = c['reason']
        if facts and v != c['verdict']:
            bad = next(f for f in facts if f['verdict'] == v)
            reason = f"{bad.get('note') or reason} (사실: {bad['fact']})"
        if it['종류'] == '후킹' and v != '맞음' and v != '해당없음':                    # 썸네일적 허용: 막지 않고 기록
            reason = f"{'가연님 도입 멘트' if '도입멘트' in it['id'] else '도입 큰 제목'} — 썸네일적 허용 ({v}: {reason})"; v = '의도된과장'
        table.append(dict(it, 판정=v, 근거=c['evidence'], 이유=reason, 사실=facts))
        cite = f" (기사: '{c['evidence']}')" if c['evidence'] else ''
        if v in FIX: res.append((C.ERR, f"{it['장면']}장면", f"팩트체크 {v} — {it['종류']} '{it['글']}': {reason}{cite}"))
        elif v == '근거약함': res.append((C.WARN, f"{it['장면']}장면", f"팩트체크 근거약함 — {it['종류']} '{it['글']}': {reason}{cite}"))
    eg = {e['id']: e for e in data.get('emphasis', []) or []}
    for it in emph:                                                       # 대답에 없으면 핵심으로 본다 (애매하면 핵심)
        e = eg.get(it['id']) or dict(verdict='핵심', reason='대답에 이 항목이 없음', better='')
        table.append(dict(it, 판정=e['verdict'], 근거='', 이유=e['reason'], 대안=e.get('better', ''), 사실=[]))
        if e['verdict'] == '곁가지':
            res.append((C.WARN, f"{it['장면']}장면", f"강조 곁가지 — 크게 쓴 '{it['글']}': {e['reason']}" + (f" → 대신 '{e['better']}'" if e.get('better') else '')))
    return res, table


# ── 반박 절차: 오퍼스가 '반박'한 지적만 소넷이 다시 본다 ─────────────────────────
RE_SYSTEM = """너는 뉴스한컷 쇼츠의 팩트체커다. 네가 '틀림' 또는 '근거없음' 으로 판정한 항목에 대해, 글을 쓴 AI(오퍼스)가 반박했다.
기사 원문만 근거로 다시 판단한다. 바깥 지식은 쓰지 않는다.
- 인정: 오퍼스 말이 맞다. 네 판정을 거둔다 (예: 기사 숫자로 확인되는 표현이었다, 맥락상 같은 뜻이었다, 네가 기사를 잘못 읽었다, 기사에 근거가 있었다).
- 유지: 아무리 다시 봐도 기사와 다르거나 기사로 확인되지 않는다. 오퍼스가 틀렸다.
체면 때문에 고집하지 말고, 근거 없이 굽히지도 않는다. reason 은 한두 문장, evidence 는 기사 글자 그대로 (없으면 빈 문자열)."""


def rereview(ai, article, rows, decisions, step='팩트체크재검토'):
    """rows: 소넷이 틀림·근거없음으로 본 판정표 줄들, decisions: {id: {'decision','reason'}} (오퍼스의 반박)
    → [{id, 장면, 종류, 글, 소넷, 오퍼스, final(인정|유지), reason, evidence}]"""
    q = ['# 기사 원문', article.strip(), '', '# 다시 볼 항목']
    for r in rows:
        q += ['', f"## [{r['id']}] {r['장면']}장면 {r['종류']}: {r['글']}",
              f"- 네 처음 판정: {r['판정']} — {r['이유']}" + (f" (기사: '{r['근거']}')" if r['근거'] else ''),
              f"- 오퍼스의 반박: {decisions[r['id']]['reason']}"]
    q.append('\n항목마다 인정/유지 를 판단한 JSON 을 주세요.')
    one = {'type': 'object', 'additionalProperties': False, 'required': ['id', 'final', 'reason', 'evidence'],
           'properties': {'id': {'type': 'string', 'enum': [r['id'] for r in rows]}, 'final': {'type': 'string', 'enum': ['인정', '유지']},
                          'reason': {'type': 'string'}, 'evidence': {'type': 'string'}}}
    sch = {'type': 'object', 'additionalProperties': False, 'required': ['reviews'], 'properties': {'reviews': {'type': 'array', 'items': one}}}
    got = {x['id']: x for x in ai.call(step, RE_SYSTEM, '\n'.join(q), sch, effort=CHECK_EFFORT, model=CHECK_MODEL).get('reviews', [])}
    out = []
    for r in rows:
        g = got.get(r['id']) or dict(final='유지', reason='재검토 대답에 이 항목이 없음', evidence='')
        out.append(dict(id=r['id'], 장면=r['장면'], 종류=r['종류'], 글=r['글'], 소넷=f"{r['이유']}" + (f" (기사: '{r['근거']}')" if r['근거'] else ''),
                        오퍼스=decisions[r['id']]['reason'], final=g['final'], reason=g['reason'], evidence=g['evidence']))
    return out


def summary(table):
    n = {v: sum(1 for r in table if r['판정'] == v) for v in VERDICTS}
    facts = sum(len(r.get('사실') or []) for r in table)
    em = [r for r in table if r['종류'] == '강조']
    return (' · '.join(f'{v} {n[v]}' for v in VERDICTS if n[v] or v in ('맞음', '틀림')) + f'  (사실 단위 {facts}개, 기준: 기사 충실성)'
            + (f"  · 강조 {len(em)}개 중 곁가지 {sum(r['판정'] == '곁가지' for r in em)}" if em else ''))
