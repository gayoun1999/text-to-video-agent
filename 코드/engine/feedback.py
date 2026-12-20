"""영상 피드백 → 이번 영상 고치기 + 다음 영상에 쓸 규칙 만들기 (이 도구의 핵심)

  사람: UI(또는 설계/{이름}_수정요청.json)에 수정사항을 남긴다 (장면 번호 + 고칠 점)
  python 코드/engine/feedback.py 이름 [--mock 시나리오]
      오퍼스가 수정사항마다 '이번 영상만' / '규칙으로' 를 판단하고 이번 영상 설계를 고친다 (규칙·화면 검사, 최대 2번 다시 고침).
      규칙감이면 규칙 문장(+ 화면값 변경)을 제안 → 코드/engine/규칙/제안.json (대기)
  python 코드/engine/feedback.py --list
  python 코드/engine/feedback.py --approve R1    제안을 규칙으로 등록 (가연님이 정함 → [확정])
  python 코드/engine/feedback.py --reject R1     등록 안 함
  python 코드/engine/feedback.py --remove L1     등록한 규칙 빼기 (화면값도 되돌림)

  python 코드/engine/feedback.py --conflict R1 [--mock 시나리오]   등록 전 충돌 검사 (소넷이 스타일 규칙의 [확정] 부분과 대조)
  python 코드/engine/feedback.py --approve R1 --force             충돌이 있어도 등록 (사람이 알고 정함)
  python 코드/engine/feedback.py --freeze "평가 회차 1"  /  --unfreeze   규칙 동결 (동결 중에는 등록·빼기 안 됨)

  등록한 규칙은
   - 글쓰기 규칙: 문서/학습_규칙.md (스타일 규칙과 따로 둔 파일, 자동 생성) → AI 가 스타일 규칙 다음에 매번 읽는다.
     스타일 규칙의 [확정] 과 부딪히면 확정 규칙이 먼저다 (그래서 등록 전에 충돌 검사를 한다).
   - 화면값 규칙: 코드/engine/규칙/화면값.json (layouts.py 가 읽음) → 다음 렌더부터 모든 영상에 적용
  규칙 원장: 코드/engine/규칙/학습규칙.json (화면값.json 은 원장에서 다시 계산한다)
  버전: 등록·빼기마다 v 가 하나 오르고, 그때의 규칙·화면값 전체를 코드/engine/규칙/버전/v{n}.json 에 남긴다.
        각 단계의 AI기록·UI 실행 기록에 '규칙 버전'(학습 규칙 v + 스타일 규칙 파일 지문)이 저장된다.
"""
import datetime, json, os, re, sys
sys.stdout.reconfigure(encoding='utf-8', line_buffering=True)
import build as B
import checks as C
import layouts as LY
import plan as P
from ai import Caller

HERE = os.path.dirname(os.path.abspath(__file__))
RULE_DIR = os.path.join(HERE, '규칙')
PROPOSALS, LEARNED = os.path.join(RULE_DIR, '제안.json'), os.path.join(RULE_DIR, '학습규칙.json')
STYLE = os.path.join(B.ROOT, '문서', '스타일_규칙_v2.md')
LEARNED_MD = os.path.join(B.ROOT, '문서', '학습_규칙.md')            # 학습 규칙은 스타일 규칙과 따로 (장 번호를 차지하지 않는다) — rulever.LEARNED_MD 와 같은 곳
VERSION_DIR = os.path.join(RULE_DIR, '버전')
START, END = '<!-- 학습규칙 시작: feedback.py 가 자동으로 고치는 곳 -->', '<!-- 학습규칙 끝 -->'   # 예전에 스타일 규칙 안에 두던 표시 (있으면 뺀다)
APPLIES = ['전체'] + list(P.TYPES)
SCOPES = ['이번 영상만', '규칙으로']
RESULTS = ['반영', '일부', '못 함']                                  # 2026-11-22: 못 하는 요청을 '반영됨'으로 넘기지 않게
STATUS = {'반영': '반영됨', '일부': '일부 반영', '못 함': '못 함'}


def jload(p, default):
    try: return json.load(open(p, encoding='utf-8'))
    except (FileNotFoundError, ValueError): return default


def jsave(p, obj):
    os.makedirs(os.path.dirname(p), exist_ok=True); json.dump(obj, open(p, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)


def now(): return datetime.datetime.now().isoformat(timespec='seconds')


# ── 수정사항 (영상마다) ────────────────────────────────────────────────
def fb_path(name): return os.path.join(B.DESIGN_DIR, name + '_수정요청.json')


def add_feedback(name, scene, text):
    fb = jload(fb_path(name), {'items': []}); n = max([int(i['id'][1:]) for i in fb['items']] or [0]) + 1
    fb['items'].append({'id': f'f{n}', 'time': now(), 'scene': int(scene or 0), 'text': text.strip(), 'status': '대기'})
    jsave(fb_path(name), fb); return f'f{n}'


def delete_feedback(name, fid):
    fb = jload(fb_path(name), {'items': []})
    fb['items'] = [i for i in fb['items'] if not (i['id'] == fid and i['status'] == '대기')]; jsave(fb_path(name), fb)


def knob_table():
    return '\n'.join(f"- {k}: 지금 {LY.K(k)} (처음 값 {d}) — {desc}" for k, (d, desc) in LY.KNOB_DEFAULTS.items())


SYSTEM = """너는 뉴스한컷 쇼츠의 편집 담당이다. 사람(가연님)이 완성 영상을 보고 남긴 수정사항을 받아
① 이번 영상 설계를 고치고 ② 다음 영상에도 적용할 만한 것은 규칙으로 제안한다. 이 도구의 핵심은 사람의 수정이 규칙으로 쌓여 다음 영상이 처음부터 더 좋게 나오는 것이다.

## 수정사항마다 판단 (items)
- 이번 영상만: 이 영상의 특정 내용·문구·숫자·아이콘 선택에만 해당 (예: "3장면 제목을 '석유값'으로", "이 아이콘 대신 주유기").
- 규칙으로: 다른 영상에서도 같은 문제가 생길 만한 일반적인 지적 (예: "아이콘이 글자에 비해 너무 작다", "마무리 질문이 길다", "숫자가 나오기 전에 자막이 먼저 나온다").
  규칙으로 고른 것도 이번 영상에는 바로 반영한다.
- how: 이번 영상에 무엇을 어떻게 고쳤는지 한 문장. reason: 그렇게 판단한 이유 한 문장.
- result: 반영(요청대로 다 고침) / 일부(일부만 — how 에 못 한 부분) / 못 함(지금 엔진으로 불가능 — how 에 무엇이 필요한지).
  **지시문의 장면 필드에 없는 연출·필드는 만들어 넣지 않는다** (렌더러가 무시해서 영상에 안 나온다). 못 하는 건 솔직하게 '못 함'·'일부'로.
  예: 같은 아이콘을 여러 개 하나씩 띄우기 = big_number 의 icon_row (있음). 지시문에 없는 효과(흔들림·확대 등)는 못 함.

## 규칙 제안 (rules) — '규칙으로' 고른 수정사항마다
- text: 다음 영상을 만드는 AI 가 그대로 따를 수 있게 구체적인 한 문장 (숫자·비율·조건을 넣어서). 예: "아이콘은 같은 장면 제목 글자보다 확실히 크게: 높이를 제목 글자 크기의 약 2.5배 이상으로 한다."
- applies_to: 전체 또는 특정 유형 (숫자 강조 / 찬반 / 원인·결과). 유형과 상관없는 화면·말투 문제는 전체.
- kind: 글쓰기(대본·화면 설계 때 AI 가 지킬 규칙) 또는 화면값(아래 화면값 표의 크기를 바꾸면 해결되는 것).
- 화면값이면 knobs 에 바꿀 키와 새 값(정수 px)을 적는다. 지금 값에서 출발해 지적한 만큼 조정한다 (보통 10~30%). 안전영역(위 288·아래 1530·왼쪽 60·오른쪽 940)을 넘거나 다른 요소와 겹치지 않을 범위로. 관련된 키는 함께 (예: 아이콘이 작다 → 아이콘 키 여러 개).
- 이미 등록된 규칙과 같은 뜻이면 새로 만들지 말고, 그 규칙을 더 구체적으로 고친 문장으로 낸다.

## 이번 영상 고치기 (plan_json)
- 지금 설계 JSON 과 같은 모양의 **전체 JSON 을 문자열로** 낸다 (scenes[].subs 는 [자막, 시작 단어] 배열).
- 수정사항과 관계없는 부분은 그대로 둔다.
- 이 영상만의 위치·크기 조정은 칸에 덮어쓰기(글자 size·x·y·maxw / 아이콘 h·cx·cy)를 써도 된다. 화면값 규칙으로 해결할 것은 덮어쓰지 않는다 (규칙이 등록되면 자동 적용).
- 낭독문(spoken)을 바꾸면 음성을 다시 만들어야 한다. 꼭 필요할 때만 바꾸고, 바꿨으면 voice_change 를 true 로.
- at·자막 시작 단어는 낭독문에 글자 그대로 있어야 하고, 숫자는 기사와 같아야 한다."""


SYSTEM_ALL = """너는 뉴스 쇼츠 설계 JSON 의 편집 담당이다. 사람이 완성 영상을 보고 남긴 수정사항대로 이번 영상 설계를 고친다.
- items: 수정사항마다 scope 는 '이번 영상만', how 는 무엇을 고쳤는지 한 문장, reason 은 한 문장.
- plan_json: 지금 설계 JSON 과 같은 모양의 전체 JSON 을 문자열로. 수정사항과 관계없는 부분은 그대로 둔다.
- 낭독문(spoken)을 바꿨으면 voice_change 를 true 로.
- rules 는 빈 배열로 둔다 (이 조건에서는 규칙을 만들지 않는다)."""


def schema(ids):
    S = {'type': 'string'}
    def obj(props): return {'type': 'object', 'additionalProperties': False, 'required': list(props), 'properties': props}
    knob = obj({'key': {'type': 'string', 'enum': list(LY.KNOB_DEFAULTS)}, 'value': {'type': 'integer'}})
    return obj({'items': {'type': 'array', 'items': obj({'id': {'type': 'string', 'enum': ids}, 'scope': {'type': 'string', 'enum': SCOPES}, 'reason': S, 'how': S,
                                                         'result': {'type': 'string', 'enum': RESULTS}})},
                'plan_json': S, 'voice_change': {'type': 'boolean'},
                'rules': {'type': 'array', 'items': obj({'from': {'type': 'array', 'items': {'type': 'string', 'enum': ids}}, 'text': S,
                                                        'applies_to': {'type': 'string', 'enum': APPLIES}, 'kind': {'type': 'string', 'enum': ['글쓰기', '화면값']},
                                                        'knobs': {'type': 'array', 'items': knob}})}})


def plan_only_schema():
    return {'type': 'object', 'additionalProperties': False, 'required': ['plan_json'], 'properties': {'plan_json': {'type': 'string'}}}


def file_json(plan): return json.dumps({k: v for k, v in plan.items() if k != '_path'}, ensure_ascii=False, indent=1)


def parse_plan(text, old):
    try: data = json.loads(text)
    except ValueError as e: raise SystemExit(f'AI 가 준 설계 JSON 을 읽지 못했어요: {e}')
    keep = {k: old[k] for k in ('name', 'date', 'voice', 'type', 'type_reason', 'topic', 'stage') if k in old}
    return dict(data, **keep, _path=old.get('_path'))


def check(plan):
    """규칙 검사 + (음성이 대본과 같으면 실제 타이밍으로) 화면 검사"""
    vs, _, _ = C.voice_state(plan)
    if vs == '같음': os.environ.pop('NEWS_MOCK', None); P.voice_timing(plan)          # 장면별 음성 나누기 (크레딧 없음)
    else: os.environ['NEWS_MOCK'] = '1'
    # 대본 말투 규칙은 대본 단계가 관문 — 가연님이 고친 말투(예: '그러니까')를 수정 반영 때 다시 막지 않는다 (2026-11-29)
    return [(C.WARN, w, m + ' (말투 — 대본 단계에서 확인함)') if lv == C.ERR and m.startswith(P.HUMAN_SOFT) else (lv, w, m) for lv, w, m in P.screen_rules(plan)]


def run(name, mock):
    fb = jload(fb_path(name), {'items': []}); pend = [i for i in fb['items'] if i['status'] == '대기']
    if not pend: raise SystemExit('남은 수정사항이 없어요. 영상을 보고 수정사항을 먼저 남겨 주세요.')
    out = os.path.join(B.DESIGN_DIR, name + '.json')
    if not os.path.exists(out): raise SystemExit(f'설계가 없어요: 설계/{name}.json')
    plan = B.load(out)
    if not any('layout' in sc for sc in plan['scenes']): raise SystemExit('아직 화면 설계 전이에요. 화면을 만든 뒤 수정사항을 반영해 주세요.')
    ap = os.path.join(B.DESIGN_DIR, name + '_기사.txt'); article = open(ap, encoding='utf-8').read() if os.path.exists(ap) else ''
    all_llm = plan.get('condition') == 'all_llm'
    learned = [] if all_llm else jload(LEARNED, {'rules': []})['rules']
    print(f"━━ {name}: 수정사항 {len(pend)}개 반영{' (전부 LLM — 규칙 제안·자동 재수정 없음)' if all_llm else ''} ━━")
    started = datetime.datetime.now(); ai = Caller(name, mock); log = []
    print('\n[수정단계] 1 수정사항 읽기·고치기', flush=True)                 # UI 진행 표시 (수정 반영 5단계)
    if all_llm:      # 전부 LLM 조건 (2026-11-21): 같은 요구사항(규칙 문서·예시)은 받되, 규칙 제안·학습 규칙 등록·자동 재수정은 없다
        sysm = [{'type': 'text', 'text': SYSTEM_ALL + '\n\n---\n' + P.system_prompt()[0]['text']}]
    else: sysm = [{'type': 'text', 'text': SYSTEM + '\n\n---\n' + P.system_prompt()[0]['text']}]
    user = (f"영상 이름: {name}\n기사 유형: {plan.get('type') or P.EXAMPLE_TYPES.get(name) or '(모름)'}\n"
            + (f'\n# 기사 원문\n{article.strip()}\n' if article else '')
            + ('' if all_llm else '\n# 화면값 (지금 값)\n' + knob_table()
               + '\n\n# 이미 등록된 규칙\n' + ('\n'.join(f"- [{r['id']}·{r['applies_to']}·{r['kind']}] {r['text']}" for r in learned) or '(없음)'))
            + '\n\n# 지금 설계 JSON\n```json\n' + file_json(plan) + '\n```'
            + '\n\n# 가연님의 수정사항\n' + '\n'.join(f"- [{i['id']}] {(str(i['scene']) + '장면') if i['scene'] else '전체'}: {i['text']}" for i in pend))
    data = ai.call('수정반영', sysm, user, schema([i['id'] for i in pend]))
    if all_llm: data['rules'] = []                                    # 전부 LLM 은 학습 규칙을 만들지 않는다
    new = parse_plan(data['plan_json'], plan)
    log.append({'검사': '수정반영(오퍼스)', '판단': data['items'], '규칙_제안': data['rules'], '고친_내용': P.diff(plan, new)})
    print('\n[오퍼스 판단]')
    dec = {x['id']: x for x in data['items']}
    for i in pend:
        x = dec.get(i['id'], {}); mark = {'반영': '✔', '일부': '△', '못 함': '✘'}.get(x.get('result'), '?')
        print(f"  {mark} {i['id']} {x.get('result', '?')} · {x.get('scope', '?')}: {i['text']}\n      → {x.get('how', '')}")
        print('[고침] ' + json.dumps({'id': i['id'], 'scene': i['scene'], 'text': i['text'], 'result': x.get('result', ''), 'scope': x.get('scope', ''),
                                      'how': x.get('how', '')}, ensure_ascii=False), flush=True)
    print('[수정단계] 2 검사 · 자동 재수정', flush=True)
    ok = False
    for r in range(P.MAX_FIX + 1):
        try: res = check(new)
        except Exception as e: res = [(C.ERR, '전체', f'검사기가 이 설계를 읽지 못함: {type(e).__name__}: {e}')]
        errs = [x for x in res if x[0] == C.ERR]
        if all_llm:                                                    # 전부 LLM: 검사 결과는 기록만, 자동으로 다시 고치지 않는다
            C.report(res, '고친 설계 검사 (전부 LLM — 기록만)')
            log.append({'검사': '고친 설계 검사 (기록만)', '오류': [f'{w}: {m}' for _, w, m in errs], '주의': [f'{w}: {m}' for lv, w, m in res if lv == C.WARN]})
            ok = True; break
        C.report(res, f'고친 설계 검사 ({r + 1}차)'); log.append({'검사': f'고친 설계 검사 {r + 1}차', '오류': [f'{w}: {m}' for _, w, m in errs]})
        if not errs: ok = True; break
        if r == P.MAX_FIX: break
        fix = user + '\n\n# 방금 고친 설계\n```json\n' + file_json(new) + '\n```\n\n# 검사 오류 (모두 고칠 것)\n' + '\n'.join(f'- {w}: {m}' for _, w, m in errs) \
              + '\n\n오류만 고친 전체 설계 JSON 을 plan_json 문자열로 주세요.'
        new = parse_plan(ai.call('수정고치기', sysm, fix, plan_only_schema())['plan_json'], new)
    print('[바뀐곳] ' + json.dumps([d for d in P.diff({k: v for k, v in plan.items() if k != '_path'}, {k: v for k, v in new.items() if k != '_path'})][:30],
                                    ensure_ascii=False), flush=True)
    P.save(new, out)
    for i in pend:
        x = dec.get(i['id'], {}); res = x.get('result', '반영')
        i.update(status=STATUS.get(res, '반영됨'), result=res, scope=x.get('scope', ''), reason=x.get('reason', ''),
                 how=(f'{res}: ' if res != '반영' else '') + x.get('how', ''), done=now())
    jsave(fb_path(name), fb)
    props = jload(PROPOSALS, {'rules': []}); new_ids = []
    for rl in data['rules']:
        rid = f"R{max([int(x['id'][1:]) for x in props['rules']] or [0]) + 1}"; new_ids.append(rid)
        props['rules'].append(dict(id=rid, status='대기', time=now(), video=name, feedback=[next((i['text'] for i in pend if i['id'] == f), f) for f in rl['from']],
                                   text=rl['text'], applies_to=rl['applies_to'], kind=rl['kind'], knobs=rl['knobs']))
    jsave(PROPOSALS, props)
    lp = P.write_log(out, {'이름': name, '단계': '수정반영', '시작': started.isoformat(timespec='seconds'), '가짜_대답': mock, '결과': '통과' if ok else '규칙 실패',
                           '규칙_버전': rules_version(),
                           '검사': log, '호출': [{k: c[k] for k in ('시각', '단계', '차례', '모델', '토큰', '비용_달러', '걸린_초')} for c in ai.calls],
                           '비용_합계_달러': round(ai.cost, 5), '대답_원문': [c['대답'] for c in ai.calls]})
    print(f"\n{'✔' if ok else '△'} 고친 설계 저장: {os.path.relpath(out, B.ROOT)} (이전 설계는 설계/_이전) · 로그 {os.path.relpath(lp, B.ROOT)}")
    print('  다음: ' + ('낭독문이 바뀌었어요 → ② 음성을 다시 만든 뒤 ④ 영상' if data['voice_change'] or C.voice_state(new)[0] != '같음' else '④ 영상 다시 만들기'))
    if new_ids:
        print(f"  규칙 제안 {len(new_ids)}개 ({', '.join(new_ids)}) → 확정 규칙과 부딪히는지 먼저 검사해요 (소넷)")
        for rid in new_ids: conflict_check(rid, mock)               # 구독 모드에서 대답이 없으면 여기서 멈춘다 (설계·제안은 이미 저장됨)
        print("  → 등록할지 정해 주세요: UI '학습 규칙' 또는 feedback.py --approve " + new_ids[0])


# ── 규칙 버전·동결 ─────────────────────────────────────────────────────
from rulever import ledger, style_hash, rules_version     # noqa: E402  (plan.py 도 같이 쓴다)


def _check_frozen():
    fz = ledger().get('frozen')
    if fz: raise SystemExit(f"규칙이 동결돼 있어요 (v{fz['version']}, {fz['time'][:16]}{', ' + fz['reason'] if fz.get('reason') else ''}). 동결을 풀어야 등록·빼기를 할 수 있어요.")


def _commit(led, action, rule):
    """등록·빼기 → 버전 +1, 이력 한 줄, 그 버전의 규칙·화면값 전체를 스냅숏으로"""
    led['version'] = led.get('version', 0) + 1; v = led['version']
    knobs = rebuild(led['rules'], v)
    led.setdefault('history', []).append({'version': v, 'time': now(), 'action': action, 'rule': rule['id'], 'text': rule['text'], 'style': style_hash()})
    jsave(LEARNED, led)
    jsave(os.path.join(VERSION_DIR, f'v{v}.json'), {'version': v, 'time': now(), 'action': f"{action} {rule['id']}", 'style': style_hash(), 'rules': led['rules'], '화면값': knobs})
    return v


def freeze(reason=''):
    led = ledger()
    if led.get('frozen'): raise SystemExit(f"이미 동결돼 있어요 (v{led['frozen']['version']})")
    led['frozen'] = {'version': led.get('version', 0), 'time': now(), 'reason': reason, 'style': style_hash()}
    led.setdefault('history', []).append({'version': led.get('version', 0), 'time': now(), 'action': '동결', 'rule': '', 'text': reason, 'style': style_hash()})
    jsave(LEARNED, led); print(f"규칙 동결: v{led['version']} (스타일 규칙 {style_hash()})" + (f' — {reason}' if reason else ''))


def unfreeze():
    led = ledger()
    if not led.get('frozen'): raise SystemExit('동결돼 있지 않아요')
    led.setdefault('history', []).append({'version': led.get('version', 0), 'time': now(), 'action': '동결 풂', 'rule': '', 'text': '', 'style': style_hash()})
    led['frozen'] = None; jsave(LEARNED, led); print('규칙 동결을 풀었어요')


# ── 충돌 검사: 새 규칙이 스타일 규칙의 [확정] 과 부딪히나 ────────────────────────
def confirmed_text():
    """스타일 규칙에서 [확정] 이 붙은 장·절 (제목줄에 [확정] 이 있으면 그 절 전체, 아니면 [확정] 이 붙은 줄만)"""
    doc = open(STYLE, encoding='utf-8').read()
    doc = re.sub(re.escape(START) + r'.*?' + re.escape(END), '', doc, flags=re.S)
    out, cur, take = [], None, False
    for l in doc.splitlines():
        if l.startswith('#'):
            if cur and cur[1]: out.append('\n'.join(cur[1]))
            take = '[확정' in l; cur = (l, [l] if take else [])
            continue
        if cur is None: continue
        if take or '[확정' in l: cur[1].append(l if take else f'{cur[0]}\n{l}')
    if cur and cur[1]: out.append('\n'.join(cur[1]))
    return '\n\n'.join(x for x in out if x.strip())


# 스타일 규칙에 숫자로 박힌 확정 값 ↔ 화면값 키 (화면값 제안이 이 값을 바꾸면 코드로 바로 잡는다)
FIXED_VALUES = []        # 지금 화면값 14개(아이콘 높이·장면 글자 크기)는 확정 문서에 숫자로 정해진 것이 없다. 자막 55px 등은 화면값으로 바꿀 수 없다.

CONFLICT_SYSTEM = """너는 뉴스한컷 쇼츠의 규칙 관리자다. 영상 피드백에서 나온 '새 규칙 제안' 이, 사람이 이미 확정한 스타일 규칙과 부딪히는지 본다.
- 부딪힘: 새 규칙을 따르면 확정 규칙을 어기게 된다 (예: 확정 "아이콘은 문구보다 먼저 나오지 않는다" ↔ 새 "아이콘을 먼저 띄워 시선을 끈다").
- 애매: 직접 어기지는 않지만 확정 규칙의 뜻을 바꾸거나 둘 중 무엇을 따를지 사람이 정해야 한다.
- 없음: 확정 규칙과 관계없거나, 확정 규칙 안에서 더 구체적으로 정하는 것 (예: 확정 문서에 없는 아이콘 크기 비율).
quote 에는 부딪히는 확정 규칙 문장을 문서에 쓰인 글자 그대로 옮긴다. section 은 장·절 제목. 부딪히는 것이 없으면 conflicts 는 빈 배열."""


def conflict_schema():
    one = {'type': 'object', 'additionalProperties': False, 'required': ['section', 'quote', 'why', 'level'],
           'properties': {'section': {'type': 'string'}, 'quote': {'type': 'string'}, 'why': {'type': 'string'}, 'level': {'type': 'string', 'enum': ['부딪힘', '애매']}}}
    return {'type': 'object', 'additionalProperties': False, 'required': ['verdict', 'conflicts', 'summary'],
            'properties': {'verdict': {'type': 'string', 'enum': ['없음', '애매', '부딪힘']}, 'conflicts': {'type': 'array', 'items': one}, 'summary': {'type': 'string'}}}


def _norm(s): return re.sub(r'[\s*`"\'“”‘’·.,()\[\]]', '', s or '')


def conflict_check(rid, mock=None):
    """제안 rid 를 확정 규칙과 대조 → 제안에 conflict 를 적는다 {verdict, conflicts, style(지문), time}"""
    props = jload(PROPOSALS, {'rules': []}); r = next((x for x in props['rules'] if x['id'] == rid), None)
    if not r: raise SystemExit(f'제안이 없어요: {rid}')
    found = []
    for key, val, where in FIXED_VALUES:                              # 코드 검사: 숫자로 확정된 값
        for k in r.get('knobs', []):
            if k['key'] == key and k['value'] != val: found.append({'section': where, 'quote': f'{key}={val}', 'why': f"확정 값 {val} 을 {k['value']} 로 바꿈", 'level': '부딪힘', '검사': '코드'})
    fixed = confirmed_text(); doc_n = _norm(open(STYLE, encoding='utf-8').read())
    led = ledger()['rules']
    q = ('# 스타일 규칙 중 [확정] 부분\n' + fixed + '\n\n# 이미 등록된 학습 규칙\n' + ('\n'.join(f"- [{x['id']}·{x['applies_to']}] {x['text']}" for x in led) or '(없음)')
         + f"\n\n# 새 규칙 제안 {r['id']} (적용: {r['applies_to']}, 종류: {r['kind']})\n{r['text']}"
         + (f"\n화면값 바꿈: {', '.join(k['key'] + ' ' + str(LY.K(k['key'])) + '→' + str(k['value']) for k in r['knobs'])}" if r.get('knobs') else '')
         + f"\n(나온 곳: '{r['video']}' 영상 수정사항 — {' / '.join(r.get('feedback', []))})\n\n확정 규칙과 부딪히는지 판단한 JSON 을 주세요.")
    ai = Caller(r['video'], mock)
    from ai import CHECK_MODEL
    data = ai.call('규칙충돌', CONFLICT_SYSTEM, q, conflict_schema(), model=CHECK_MODEL)
    for c in data.get('conflicts', []):
        c['검사'] = 'AI'
        if _norm(c['quote']) not in doc_n:                            # 인용이 문서에 없으면 믿지 않고 '애매' 로 (사람이 보게)
            c['level'] = '애매'; c['why'] += ' (인용한 문장이 스타일 규칙에 그대로 없음 — 직접 확인)'
        found.append(c)
    verdict = '부딪힘' if any(c['level'] == '부딪힘' for c in found) else '애매' if found else '없음'
    r['conflict'] = {'verdict': verdict, 'conflicts': found, 'summary': data.get('summary', ''), 'style': style_hash(), 'time': now(), '가짜': bool(mock)}
    jsave(PROPOSALS, props)
    print(f"[충돌 검사 {rid}] {verdict}" + (f" — {data.get('summary', '')}" if data.get('summary') else ''))
    for c in found: print(f"  {'✘' if c['level'] == '부딪힘' else '△'} {c['level']} · {c['section']}: '{c['quote']}' — {c['why']}")
    return verdict


# ── 규칙 등록·빼기 ──────────────────────────────────────────────────────
def rebuild(learned, version=None):
    """원장 → 화면값.json 다시 계산 (등록 순서대로 덮어씀) + 문서/학습_규칙.md 다시 쓰기 → 화면값"""
    ov = {}
    for r in learned:
        for k in r.get('knobs', []): ov[k['key']] = k['value']
    jsave(LY.KNOB_FILE, ov)
    version = ledger().get('version', 0) if version is None else version
    body = '\n'.join(f"- **[{r['applies_to']}]** {r['text']}"
                     + (f" (화면값: {', '.join(k['key'] + '=' + str(k['value']) for k in r['knobs'])})" if r.get('knobs') else '')
                     + f" — {r['id']}, {r['date']} '{r['video']}' 피드백" for r in learned)
    md = (f"# 학습 규칙 (영상 피드백에서 배운 규칙) — v{version}\n"
          "가연님이 완성 영상을 보고 남긴 수정사항 중 규칙으로 등록한 것이에요. feedback.py 가 자동으로 쓰는 파일이니 손으로 고치지 마세요.\n"
          "스타일 규칙(스타일_규칙_v2.md)과 따로 둔 파일이라 장 번호를 쓰지 않아요.\n\n"
          "- 적용 범위가 [전체] 이거나 지금 영상의 유형과 같은 규칙을 지킨다.\n"
          "- **스타일 규칙의 [확정] 과 부딪히면 확정 규칙을 따른다.** (등록 전에 충돌 검사를 거침)\n\n"
          f"{body or '- (아직 없음)'}\n")
    os.makedirs(os.path.dirname(LEARNED_MD), exist_ok=True); open(LEARNED_MD, 'w', encoding='utf-8').write(md)
    doc = open(STYLE, encoding='utf-8').read()                        # 예전처럼 스타일 규칙 안에 넣어 둔 장이 있으면 뺀다
    if START in doc:
        doc = re.sub(r'\n*' + re.escape(START) + r'.*?' + re.escape(END) + r'\n*', '\n', doc, flags=re.S).rstrip() + '\n'
        open(STYLE, 'w', encoding='utf-8').write(doc)
    return ov


def approve(rid, force=False):
    _check_frozen()
    props = jload(PROPOSALS, {'rules': []}); r = next((x for x in props['rules'] if x['id'] == rid), None)
    if not r: raise SystemExit(f'제안이 없어요: {rid}')
    if r['status'] != '대기': raise SystemExit(f"{rid} 는 이미 '{r['status']}'")
    cf = r.get('conflict')
    if not cf: raise SystemExit(f'{rid}: 등록 전에 충돌 검사를 먼저 해 주세요 (feedback.py --conflict {rid})')
    if cf.get('style') != style_hash(): raise SystemExit(f'{rid}: 충돌 검사 뒤에 스타일 규칙이 바뀌었어요. 충돌 검사를 다시 해 주세요.')
    if cf['verdict'] != '없음' and not force:
        raise SystemExit(f"{rid}: 확정 규칙과 {cf['verdict']} — " + '; '.join(f"{c['section']} '{c['quote']}'" for c in cf['conflicts'])
                         + '\n  알고 등록하려면 --force (UI 에서는 한 번 더 확인)')
    led = ledger(); lid = f"L{max([int(x['id'][1:]) for x in led['rules']] or [0]) + 1}"
    led['rules'].append(dict(id=lid, date=datetime.date.today().isoformat(), video=r['video'], feedback=r['feedback'], text=r['text'],
                             applies_to=r['applies_to'], kind=r['kind'], knobs=r['knobs'], proposal=rid,
                             conflict=cf['verdict'] + (' (알고 등록)' if cf['verdict'] != '없음' else '')))
    v = _commit(led, '등록', led['rules'][-1])
    r.update(status='등록', learned=lid, decided=now(), version=v); jsave(PROPOSALS, props)
    print(f"✔ {rid} → 규칙 {lid} 등록 (규칙 v{v}): {r['text']}" + (f"\n  화면값 바꿈: {', '.join(k['key'] + '=' + str(k['value']) for k in r['knobs'])} (다음 렌더부터 모든 영상)" if r['knobs'] else ''))
    return lid


def reject(rid):
    props = jload(PROPOSALS, {'rules': []}); r = next((x for x in props['rules'] if x['id'] == rid), None)
    if not r or r['status'] != '대기': raise SystemExit(f'대기 중인 제안이 아니에요: {rid}')
    r.update(status='등록 안 함', decided=now()); jsave(PROPOSALS, props); print(f'{rid}: 등록 안 함')


def remove(lid):
    _check_frozen()
    led = ledger(); r = next((x for x in led['rules'] if x['id'] == lid), None)
    if not r: raise SystemExit(f'등록된 규칙이 없어요: {lid}')
    led['rules'] = [x for x in led['rules'] if x['id'] != lid]; v = _commit(led, '빼기', r)
    props = jload(PROPOSALS, {'rules': []})
    for x in props['rules']:
        if x.get('learned') == lid: x['status'] = '뺌'
    jsave(PROPOSALS, props); print(f"{lid} 뺌 (규칙 v{v}): {r['text']} (화면값은 남은 규칙으로 다시 계산)")


def listing():
    props, led = jload(PROPOSALS, {'rules': []})['rules'], jload(LEARNED, {'rules': []})['rules']
    print('[제안]'); [print(f"  {x['id']} {x['status']} [{x['applies_to']}·{x['kind']}] {x['text']}  ← {x['video']}: {' / '.join(x['feedback'])}") for x in props] or print('  (없음)')
    print('[등록된 규칙]'); [print(f"  {x['id']} [{x['applies_to']}·{x['kind']}] {x['text']}") for x in led] or print('  (없음)')
    print('[화면값]'); print(knob_table())


def main():
    a = sys.argv[1:]
    opt = lambda k: a[a.index(k) + 1] if k in a and a.index(k) + 1 < len(a) else None
    if '--list' in a: return listing()
    if opt('--conflict'): return conflict_check(opt('--conflict'), opt('--mock'))
    if opt('--approve'): return approve(opt('--approve'), force='--force' in a)
    if opt('--reject'): return reject(opt('--reject'))
    if opt('--remove'): return remove(opt('--remove'))
    if '--freeze' in a: return freeze(opt('--freeze') if opt('--freeze') and not opt('--freeze').startswith('--') else '')
    if '--unfreeze' in a: return unfreeze()
    taken = {a.index('--mock') + 1} if '--mock' in a else set()
    names = [x for i, x in enumerate(a) if not x.startswith('--') and i not in taken]
    if not names: raise SystemExit(__doc__)
    run(names[0], opt('--mock'))


if __name__ == '__main__':
    main()
