"""기사 → 대본 → (음성) → 화면 설계. 음성에 맞춰 화면을 짜도록 두 단계로 나눈다.

  1) python 코드/engine/plan.py 이름 대본      설계/이름_기사.txt → 오퍼스가 6장면 낭독문 → 규칙 검사 → 소넷 팩트체크(문장) → 설계/이름.json
  2) python 코드/engine/run.py  이름 --voice   확정 대본으로 타입캐스트 음성 (크레딧, 확인을 받음)
  3) python 코드/engine/plan.py 이름 화면      실제 음성 타이밍을 보고 오퍼스가 화면 설계 (낭독문 고정)
                                               → 규칙·화면 검사(안전영역·겹침·정렬·대칭) → 소넷 팩트체크(라벨↔숫자 짝·화면 문구)
  4) python 코드/engine/run.py  이름           최종 영상

  팩트체크에서 '틀림'·'근거없음' 이 나오면 (반박 절차, 팩트체크 v2 2026-11-21)
    오퍼스에게 정정 요청 → 항목마다 수용(바로 고침) 또는 반박(그대로 두고 근거를 댐)
    → 반박한 항목만 소넷이 다시 검토 → 인정하면 진행, 끝까지 유지하면 멈추고 사람에게 확인 요청
       (설계/이름_확인요청.md 에 양쪽 주장, 설계/이름_검토대기.json 에 오퍼스 안)
    사람이 정하면:  plan.py 이름 대본|화면 --resolve 오퍼스   (오퍼스 안 그대로)
                    plan.py 이름 대본|화면 --resolve 소넷     (소넷 지적대로 오퍼스가 고침)
  수용해 고친 것은 소넷이 다시 팩트체크한다. 자동 수정 2번 뒤에도 '틀림' 이 남으면 멈추고 사람 확인.
  '근거약함' 은 주의로만, '의도된과장'(도입 큰 제목) 은 기록만 남긴다. 규칙 오류는 반박 없이 오퍼스가 고친다 (최대 2번), 그래도 남으면 종료 코드 1 (다음 단계로 안 넘어감).

  대본 단계에서 오퍼스는 낭독문과 함께 자막 줄(화면 표기 숫자)도 쓴다. 사람은 자막을 보고 고치고,
  고친 장면의 낭독문은 자막에서 다시 만든다 (checks.to_spoken: 숫자 → 읽는 소리, 쩜). 화면 단계는 이 자막을 그대로 쓴다.

  옵션: --mock 시나리오 (가짜 대답: 코드/engine/AI시험/시나리오/{단계}_{n}.json, 없으면 요청 파일을 남기고 멈춤)
        --date 2026.11.15  --topic 경제  --out 다른경로.json
        대본 단계 --type 원인·결과 : 유형을 사람이 정함 (오퍼스는 그 유형으로만 씀)
        대본 단계 --edit 고친자막.json : 사람이 고친 자막 {"scenes":[{"subs":[…]}…]} → 낭독문 다시 만들기 → 규칙 검사 · 팩트체크만
                                         (자동으로 고치지 않음, 틀림이 남으면 종료 코드 3)
        대본 단계 --script 쇼츠_이름 --type 원인·결과 : 확정 대본 파일을 가져와 검사·팩트체크만 (오퍼스가 쓰지 않음, 유형은 사람이 지정)
  대본 단계에서 오퍼스는 먼저 기사 유형(숫자 강조 / 찬반 / 원인·결과)을 고르고 그 유형의 6장면 구성대로 쓴다 (스타일 규칙 3장).
  로그: 설계 JSON 옆 {이름}_AI기록.json (단계·차수별 검사 결과, 팩트체크 판정표, 반박 절차, 호출별 비용·시간)
"""
import datetime, glob, json, os, re, shutil, sys
sys.stdout.reconfigure(encoding='utf-8', line_buffering=True)
import build as B
import checks as C
import factcheck as F
import rulever as RV
import refs as REFS
from ai import Caller, BadJSON as AI_BadJSON, MODEL as MODEL_W, CHECK_MODEL, TEST_DIR as AI_TEST_DIR


def voice_name(name):
    """통짜 음성·대본 파일 이름 (tts_tool/scripts/{voice}.txt, output/{voice}.wav).
    엔진이 만든 것이 아닌 같은 이름 파일이 이미 있으면(예: 예전 방식 news_전기요금.py 용 쇼츠_전기요금.txt) 덮어쓰지 않게 '_엔진' 을 붙인다."""
    v = f'쇼츠_{name}'
    old = os.path.join(B.DESIGN_DIR, name + '.json')
    if os.path.exists(old):                                            # 엔진 설계가 이미 있으면 그 이름을 그대로 (다시 만들기)
        try: return json.load(open(old, encoding='utf-8')).get('voice') or v
        except ValueError: pass
    theirs = [os.path.join(B.SCRIPT_DIR, v + '.txt'), os.path.join(B.ROOT, 'tts_tool', 'output', v + '.wav')]
    return v + '_엔진' if any(os.path.exists(p) for p in theirs) else v

HERE = os.path.dirname(os.path.abspath(__file__))
MAX_FIX = 2
STAGES = ('대본', '화면')
TYPES = ('숫자 강조', '찬반', '원인·결과')                          # 기사 유형 (스타일 규칙 3장, 연구 범위 3가지)
EXAMPLE_TYPES = {'최저임금': '숫자 강조', '건강보험': '숫자 강조', '고령빈곤': '숫자 강조', '서논술형': '찬반', '소비자물가': '원인·결과'}
EXAMPLE_TYPES.update({'삼시하교': '찬반', '월세난': '원인·결과'})
# AI 에게 보여 주는 예시: 개발 회차만 (평가 회차 기사는 넣지 않는다). 2026-11-21 규칙 확정에 맞춰 찬반·원인결과 예시를
# 새 모양(vs·bars·closing vote / bars·chain)과 새 도입 큰 제목으로 만든 삼시하교·월세난으로 바꿈 (서논술형·소비자물가는 예전 모양)
DEV_EXAMPLES = ['최저임금', '건강보험', '고령빈곤', '삼시하교', '월세난']
OVERRIDE_KEYS = {'size', 'x', 'y', 'h', 'cx', 'cy', 'maxw', 'dur', 'font', 'kind', 'value_style', 'label_size', 'label_y', 'value_size',
                 'value_y', 'arrow_y', 'head_size', 'lines_y', 'lines_delay', 'y1', 'row_y', 'row_gap', 'color', 'w'}
HUMAN_EXIT = 2      # 사람 확인이 필요해 멈출 때의 종료 코드
FACT_EXIT = 3       # 사람이 고친 대본에 팩트체크 '틀림' 이 남았을 때 (규칙 오류는 1)


def icon_list(): return sorted(os.path.splitext(os.path.basename(p))[0] for p in glob.glob(os.path.join(C.ICON_DIR, '*.png')))


# ── 답 모양 (JSON 스키마) ─────────────────────────────────────────────────
def schema(new=True):
    """화면 설계. 위치·크기 덮어쓰기는 받지 않는다 (AI 는 장면 유형의 기본값만)
    new: 2026-11-18 새 장면 모양(bars·vs·chain·gauge·scale, closing 투표 버튼)을 AI 에게 알려 주나. 선택적 LLM 만 True (전부 LLM 은 모른다)"""
    S = lambda: {'type': 'string'}
    def obj(req, opt=None):
        return {'type': 'object', 'properties': dict(req, **(opt or {})), 'required': list(req), 'additionalProperties': False}
    icon_name = {'type': 'string', 'enum': icon_list()}
    text, icon, at_only = obj({'text': S(), 'at': S()}), obj({'name': icon_name, 'at': S()}), obj({'at': S()})
    arrow = {'type': 'string', 'enum': ['up', 'down']}
    base = {'spoken': S(), 'subs': {'type': 'array', 'items': obj({'text': S(), 'at': S()})}}
    lay = lambda name, req, opt=None: obj(dict({'layout': {'type': 'string', 'const': name}}, **base, **req), opt)
    rows = lambda opt=None: {'type': 'array', 'items': obj({'label': S(), 'value': S(), 'at': S()}, opt)}
    line = obj({'text': S(), 'at': S(), 'style': {'type': 'string', 'enum': ['title', 'question', 'note', 'link']}})
    rule_line = obj({'type': {'type': 'string', 'const': 'rule'}, 'at': S()})
    scenes = [
        lay('intro', {'label': S(), 'title': text, 'highlight': text, 'icon': icon}),
        lay('timeline', {'kicker': S(), 'titles': {'type': 'array', 'items': S()},
                         'rows': {'type': 'array', 'items': obj({'date': S(), 'desc': S(), 'icon': icon_name, 'at': S()})}}),
        lay('count_split', {'kicker': S(), 'title': text, 'note': text, 'count': obj({'value': {'type': 'integer'}, 'unit': S(), 'say': S()}),
                            'left': obj({'label': S(), 'value': S(), 'arrow': arrow, 'at': S()}), 'right': obj({'label': S(), 'value': S(), 'at': S()}),
                            'icon': icon}, {'rule': at_only, 'icon_row': obj({'name': icon_name, 'n': {'type': 'integer'}, 'at': S()})}),
        lay('big_number', {'kicker': S(), 'title': text, 'note': text, 'number': text, 'icon': icon},
            {'lead': text, 'rule': at_only, 'label': text, 'rank': text, 'delta': obj({'arrow': arrow, 'text': S(), 'at': S()}),
             'icon_row': obj({'name': icon_name, 'n': {'type': 'integer'}, 'at': S()}),
             'ratio': obj({'percent': {'type': 'number'}, 'text': S(), 'at': S()})}),
        lay('stack', {'kicker': S(), 'title': text, 'rows': rows({'value_at': S()}), 'icon': icon}, {'note': text}),
        lay('list_rows', {'kicker': S(), 'title': text, 'rows': rows(), 'icon': icon}),
        lay('two_col', {'kicker': S(), 'title': S(),
                        'cols': {'type': 'array', 'items': obj({'head': S(), 'icon': icon_name, 'at': S(), 'lines': {'type': 'array', 'items': S()}}, {'big': S()})}},
            {'divider': at_only}),
        lay('closing', {'kicker': S(), 'lines': {'type': 'array', 'items': {'anyOf': [line, rule_line]}}, 'icons': {'type': 'array', 'items': icon}},
            {'vote': obj({'at': S(), 'labels': {'type': 'array', 'items': S(), 'minItems': 2, 'maxItems': 2}})} if new else None),
    ]
    if new:
        num = {'type': 'number'}
        scenes += [
            lay('bars', {'kicker': S(), 'title': text, 'bars': {'type': 'array', 'minItems': 2, 'maxItems': 2, 'items': obj({'label': S(), 'value': S(), 'num': num, 'at': S()}, {'value_at': S()})}},
                {'note': text, 'gap': text}),
            lay('vs', {'kicker': S(), 'title': S(),
                       'cols': {'type': 'array', 'minItems': 2, 'maxItems': 2, 'items': obj({'head': S(), 'icon': icon_name, 'at': S(), 'lines': {'type': 'array', 'items': S()}})}},
                {'divider': at_only}),
            lay('chain', {'kicker': S(), 'title': text, 'nodes': {'type': 'array', 'minItems': 3, 'maxItems': 5, 'items': text}}),
            lay('gauge', {'kicker': S(), 'title': text, 'needed': num, 'cap': num, 'bar': obj({'label': S(), 'value': S(), 'at': S()}, {'value_at': S()}),
                          'cap_mark': text, 'over': text}, {'note': text}),
            lay('scale', {'kicker': S(), 'scale': at_only, 'left': text, 'right': text}, {'lines': {'type': 'array', 'items': line}}),
        ]
    readings = {'type': 'array', 'items': obj({'text': S(), 'read': S()})}
    return obj({'topic': S(), 'readings': readings, 'scenes': {'type': 'array', 'items': {'anyOf': scenes}}})


def script_schema(types=TYPES):
    """대본: 기사 유형(+ 고른 이유) + 장면마다 역할 + 낭독문 + 자막 줄(화면 표기)"""
    S = {'type': 'string'}
    sc = {'type': 'object', 'additionalProperties': False, 'required': ['role', 'spoken', 'subs'],
          'properties': {'role': S, 'spoken': S, 'subs': {'type': 'array', 'items': S}}}
    return {'type': 'object', 'additionalProperties': False, 'required': ['type', 'type_reason', 'topic', 'scenes'],
            'properties': {'type': {'type': 'string', 'enum': list(types)}, 'type_reason': S, 'topic': S, 'scenes': {'type': 'array', 'items': sc}}}


def set_hook(meta, text):
    """후킹 포인트 입력 → meta. 맨 앞이 '=' 이면 가연님이 쓴 도입 멘트를 **그대로** 쓰기 (hook_exact) [2026-11-22 밤 가연님], 아니면 재료(키워드)"""
    t = re.sub(r'\s+', ' ', text).strip()[:200]
    if t.startswith('='): meta['hook_exact'] = True; t = t[1:].strip()
    meta['hook'] = t


def hook_line(meta):
    """가연님이 준 후킹 포인트 → 안내 한 줄 (스타일 규칙 3-6, 두 조건 모두: 선택적 대본·화면 단계, 전부 LLM)"""
    if not meta.get('hook'): return ''
    if meta.get('hook_exact'):
        return (f"\n# 도입 멘트 (가연님이 직접 쓴 것 — 그대로 쓰기): {meta['hook']}\n"
                "1장면 낭독문은 **이 문장을 글자 그대로** 쓴다 — 낱말·어미·순서를 바꾸지 않고, 덧붙이지도 않는다 (숫자만 읽는 소리로, 문장부호는 . ? ! 정도로 맞춤). "
                "1장면 자막은 이 문장을 뜻 단위로 끊는다. 화면 큰 제목 두 줄(흰 title = 상황·꾸밈, 노랑 highlight = 핵심 대상 + 물음·여운)은 이 문장의 키워드를 살려 만든다 [스타일 규칙 3-6, 2026-11-22 밤]. "
                "이 도입 멘트는 썸네일적 허용(기록만), 2장면부터는 기사 근거를 지킨다.\n")
    return (f"\n# 후킹 포인트 (가연님이 준 것): {meta['hook']}\n"
            "후킹 포인트는 **재료(키워드)** 다 — 문장을 그대로 옮기지 않는다. "
            f"키워드 — {', '.join(t for t, _ in C.hook_keywords(meta['hook']))} — 는 빠짐없이 쓰고 다른 말로 바꿔 말하지 않는다(숫자만 읽는 소리로, 조사는 문장에 맞게). "
            "서술어(~했다·~될까 등)와 문장 틀은 따라 하지 말고, 그 키워드로 **새 도입 문장**을 만든다 (질문·놀람·대비·숫자 앞세우기·비교 심리 중 주제에 맞게). "
            "예: '워킹맘 고용률 역대 최고치 찍었다' → '워킹맘 고용률이 역대 최고치를 찍었습니다' ✗(옮김) / '일하는 엄마, 이렇게 많았던 적 없다? 워킹맘 고용률 역대 최고치' ✓. "
            "화면 큰 제목 두 줄(흰 title = 상황·꾸밈, 노랑 highlight = 핵심 대상 + 물음·여운)에도 그 키워드를 살린다 [스타일 규칙 3-6, 2026-11-22 저녁]. "
            "큰 제목은 썸네일적 허용(완벽한 사실이 아니어도 시선을 끄는 표현 가능), 도입 낭독문의 사실 부분과 2장면부터는 기사 근거를 지킨다.\n")


def script_stage_rules(plan):
    """대본 단계 검사 = 낭독문 규칙 + 유형 + 자막 (한 줄 폭, 음성 ⊇ 자막, 숫자 원문 대조)"""
    res = C.script_rules(plan)
    if plan.get('type') not in TYPES: res.append((C.ERR, '전체', f"기사 유형이 없거나 모르는 이름: '{plan.get('type')}' (가능: {', '.join(TYPES)})"))
    if plan.get('type_fixed') and plan.get('type') != plan['type_fixed']:
        res.append((C.ERR, '전체', f"기사 유형은 사람이 '{plan['type_fixed']}' 로 정했어요 (지금 '{plan.get('type')}')"))
    for k, sc in enumerate(plan['scenes'], 1):
        if not sc.get('subs'): res.append((C.WARN, f'{k}장면', '자막 줄이 없음 (화면 단계에서 AI 가 만듦)'))
    return res + C.sub_rules(plan)


def progress(n, what):
    """UI 진행 표시용 줄: '[진행] 4 장면 화면 구성' (UI 가 이 줄을 보고 단계 시각을 잰다)"""
    print(f'\n[진행] {n} {what}', flush=True)


def with_decisions(sch, ids):
    """정정 요청의 답 모양 = 고친 전체 JSON + 지적마다 수용/반박"""
    s = json.loads(json.dumps(sch, ensure_ascii=False))
    s['properties']['decisions'] = {'type': 'array', 'items': {
        'type': 'object', 'additionalProperties': False, 'required': ['id', 'decision', 'reason'],
        'properties': {'id': {'type': 'string', 'enum': ids}, 'decision': {'type': 'string', 'enum': ['수용', '반박']}, 'reason': {'type': 'string'}}}}
    s['required'] = s['required'] + ['decisions']
    return s


# ── AI 대답 ↔ 설계 JSON ───────────────────────────────────────────────────
def to_plan(data, meta):
    """화면 설계 대답 → 설계 JSON (자막 {text, at} → [자막, 시작 단어], 읽기 [{text, read}] → {표기: 읽는 말})"""
    plan = dict(meta, topic=meta.get('topic') or data.get('topic') or '기타', stage='화면')
    if data.get('readings'): plan['readings'] = {r['text']: r['read'] for r in data['readings']}
    plan['scenes'] = [dict(sc, subs=[[s['text'], s['at']] for s in sc['subs']]) for sc in data['scenes']]
    return plan


def from_plan(plan):
    """설계 JSON → AI 대답 모양 (예시·고치기 때 보여 주는 용도)"""
    return {'topic': plan.get('topic', ''), 'readings': [{'text': k, 'read': v} for k, v in (plan.get('readings') or {}).items()],
            'scenes': [dict(sc, subs=[{'text': t, 'at': a} for t, a in sc['subs']]) for sc in plan['scenes']]}


def to_script(data, meta):
    """대본 대답 → 설계 JSON. 자막 줄의 시작 단어(at)는 낭독문에서 자동으로 맞춘다 (화면 단계도 이 자막을 그대로 쓴다)"""
    plan = dict(meta, type=data.get('type'), type_reason=data.get('type_reason', ''), topic=meta.get('topic') or data.get('topic') or '기타', stage='대본')
    pron = C.pron_pairs()
    plan['scenes'] = [dict({'role': s['role'], 'spoken': s['spoken']},
                           **({'subs': C.sub_cues(s['spoken'], [t for t in s['subs'] if t.strip()], plan, pron)} if s.get('subs') else {}))
                      for s in data['scenes']]
    return plan


def from_script(plan):
    return {'type': plan.get('type', ''), 'type_reason': plan.get('type_reason', ''), 'topic': plan.get('topic', ''),
            'scenes': [{'role': sc.get('role', ''), 'spoken': sc['spoken'], 'subs': [t for t, _ in sc.get('subs', [])]} for sc in plan['scenes']]}


def apply_edits(plan, edits, keep_layout=False):
    """사람이 고친 자막 → 그 장면의 낭독문을 자막에서 다시 만든다 (숫자 → 읽는 소리, 쩜). 화면 설계가 있었으면 대본 단계로 되돌린다.
    keep_layout: 전부 LLM 조건 — 화면 설계를 지우지 않고 낭독문·자막만 바꾼다 (화면 at 이 낭독문과 어긋나면 검사기가 기록만 한다)
    edits: {'scenes': [{'subs': ['자막 줄', …]}, …]} (장면 수 그대로) → (새 설계, 바뀐 장면 [{장면, 전, 후}])"""
    keep = {k: v for k, v in plan.items() if k in ('name', 'date', 'topic', 'voice', 'type', 'type_reason', 'readings', 'article', 'type_fixed', 'condition', 'hook', 'hook_exact', 'voice_type')}
    if keep_layout: keep = {k: v for k, v in plan.items() if k not in ('scenes', '_path')}
    new = dict(keep, stage='전부' if keep_layout else '대본', scenes=[]); changed = []; pron = C.pron_pairs()
    if len(edits['scenes']) != len(plan['scenes']): raise SystemExit(f"고친 장면 수({len(edits['scenes'])})가 대본({len(plan['scenes'])})과 달라요")
    for k, (sc, e) in enumerate(zip(plan['scenes'], edits['scenes']), 1):
        old = [t for t, _ in sc.get('subs', [])]; subs = [t.strip() for t in e['subs'] if t.strip()]
        spoken = sc['spoken']
        if subs != old:
            spoken = re.sub(r'\s+', ' ', ' '.join(C.to_spoken(t, plan) for t in subs)).strip()
            if spoken and not spoken.endswith(C.END_PUNCT): spoken += '.'
            changed.append({'장면': k, '전': old, '후': subs, '낭독문': spoken})
        base = {k: v for k, v in sc.items() if k not in ('spoken', 'subs')} if keep_layout else {'role': sc.get('role', '')}
        if keep_layout and subs == old: new['scenes'].append(dict(sc)); continue        # 안 고친 장면은 그대로 (AI 가 정한 자막 시작 단어 포함)
        new['scenes'].append(dict(base, spoken=spoken, subs=C.sub_cues(spoken, subs, new, pron)))
    return new, changed


# ── 전부 LLM 조건 (all_llm): 같은 요구사항을 받고 LLM 한 번으로 장면·낭독문·자막 전부 (2026-11-21 교수님 피드백: 정보 양은 같게) ─────────────
CONDITIONS = ('selective', 'all_llm')
ALL_MAX_RETRY = 2          # 스키마 오류에 한해서만 다시 요청 (내용 수정 요청은 하지 않는다)
ALL_SYSTEM = """너는 뉴스 기사 한 편을 세로 숏폼 뉴스 영상(쇼츠)의 설계 JSON 으로 만든다.
영상 형식: 1080×1920 세로, 30fps, 30초 안팎, 6장면 정도. 장면마다 화면 구성(layout), 음성이 읽는 낭독문, 화면 아래 자막이 있다.

## 렌더러·음성이 읽는 형식
- scenes[].layout: 장면 화면 종류. intro(도입) · timeline(일정) · count_split(올라가는 숫자 + 좌우 두 값) · big_number(큰 숫자) · stack(위아래 두 값 비교) · list_rows(항목 나열) · two_col(2단 대비) · closing(마무리) · bars(두 숫자 막대) · vs(찬성 vs 반대) · chain(원인→결과 체인) · gauge(상한선) · scale(저울). 장면마다 그 layout 의 필드를 스키마대로 채운다.
- scenes[].spoken: 그 장면에서 음성 합성(TTS)이 그대로 읽을 문장. 장면들의 spoken 을 이으면 영상 전체 음성이 된다.
- scenes[].subs: 화면 아래 자막 목록 {text, at}. text 는 화면에 보일 자막, at 은 그 자막이 나오기 시작할 때 들리는 spoken 속 단어다.
- 화면 요소의 at·say: 그 요소가 화면에 나타나는 순간에 들리는 spoken 속 단어. at·say·자막 at 은 spoken 에 글자 그대로 있어야 한다 (첫 자막 at 은 빈 문자열이면 장면 시작부터).
- icon·icons 의 name: 스키마의 목록 중 하나 (자산 폴더의 아이콘 그림 파일 이름).
- readings: 화면 표기와 음성이 읽는 말이 다를 때 {text: 표기, read: 읽는 말} (없으면 빈 배열).
- topic: 기사 주제 한 단어.
JSON 하나만 답한다."""


def all_llm_system():
    """전부 LLM [2026-11-21 교수님 피드백 반영]: 선택적 LLM 과 **같은 제작 요구사항**(지시문·스타일 규칙·학습 규칙·아이콘·예시)을 받는다.
    다른 것은 '한 번에 전부' 라는 점과, 코드 검사 후 자동 수정·팩트체크·코드 보장(화면 먼저·도입 글자 맞춤)이 없다는 점뿐"""
    return [{'type': 'text', 'text': system_prompt()[0]['text'] + TASK['전부'] + '\n\n' + ALL_SYSTEM}]


def all_schema():
    """전부 LLM 답 모양 = 선택적 LLM 화면 스키마(새 장면 모양 포함) + 기사 유형·고른 이유 (2026-11-21: 두 조건 같은 장면 모양)"""
    s = schema(new=True)
    s['properties'] = dict({'type': {'type': 'string', 'enum': list(TYPES)}, 'type_reason': {'type': 'string'}}, **s['properties'])
    s['required'] = ['type', 'type_reason'] + s['required']
    return s


def validate(x, s, path='$'):
    """JSON 스키마 확인 (이 엔진의 스키마가 쓰는 것만: type·properties·required·additionalProperties·items·enum·const·anyOf) → 오류 목록"""
    if 'anyOf' in s:
        errs = [validate(x, o, path) for o in s['anyOf']]
        if any(not e for e in errs): return []
        best = min(errs, key=len); return best if len(best) <= 3 else [f'{path}: 어느 모양에도 맞지 않음 ({best[0]})']
    t = s.get('type'); out = []
    ok = {'object': isinstance(x, dict), 'array': isinstance(x, list), 'string': isinstance(x, str),
          'integer': isinstance(x, int) and not isinstance(x, bool), 'boolean': isinstance(x, bool)}.get(t, True)
    if not ok: return [f'{path}: {t} 이어야 함']
    if 'const' in s and x != s['const']: return [f"{path}: '{s['const']}' 이어야 함"]
    if 'enum' in s and x not in s['enum']: return [f"{path}: '{x}' 는 허용 값이 아님"]
    if t == 'object':
        for k in s.get('required', []):
            if k not in x: out.append(f'{path}.{k}: 빠짐')
        for k, v in x.items():
            if k in s.get('properties', {}): out += validate(v, s['properties'][k], f'{path}.{k}')
            elif s.get('additionalProperties') is False: out.append(f'{path}.{k}: 스키마에 없는 필드')
    if t == 'array':
        if 'minItems' in s and len(x) < s['minItems']: out.append(f"{path}: {s['minItems']}개 이상이어야 함 (지금 {len(x)}개)")   # API 는 개수 제한을 못 받아서 여기서 본다
        if 'maxItems' in s and len(x) > s['maxItems']: out.append(f"{path}: {s['maxItems']}개 이하여야 함 (지금 {len(x)}개)")
        for i, v in enumerate(x): out += validate(v, s.get('items', {}), f'{path}[{i}]')
    return out


def run_all_llm(name, article, meta, ai, log):
    """→ (설계 또는 None, 스키마 재요청 횟수, 실패 이유). 검사기는 돌리되 고치지 않는다 (기록만)"""
    sch, sysm = all_schema(), all_llm_system()
    user = (f"영상 이름: {name}\n발행일: {meta['date']}\n주제: 기사를 보고 한 단어로 (경제·복지·노동·교육·주거·기타)\n" + hook_line(meta)
            + f"\n# 기사 원문\n{article.strip()}\n")
    picked = REFS.pick(article, '')                                   # 후킹 레퍼런스도 두 조건 똑같이
    user += REFS.prompt_block(picked); meta['_refs'] = [i['id'] for i in picked]
    progress(1, 'AI 기사 읽기 및 장면·낭독문·자막 생성 (전부 LLM)')
    retry, data, errs, raw = 0, None, [], ''
    for k in range(ALL_MAX_RETRY + 1):
        ask = user if k == 0 else (user + '\n\n# 방금 준 대답\n```\n' + raw[:20000] + '\n```\n\n# 스키마 오류\n' + '\n'.join(f'- {e}' for e in errs[:40])
                                  + '\n\n스키마 오류만 고쳐 같은 내용의 JSON 을 다시 주세요. 내용은 바꾸지 않는다.')
        try:
            data = ai.call('전부작성' if k == 0 else '전부스키마재요청', sysm, ask, sch); raw = json.dumps(data, ensure_ascii=False)
            errs = validate(data, sch)
        except AI_BadJSON as e: data, raw, errs = None, e.text, [str(e)]
        log.append({'단계': '전부', '검사': f'스키마 {k + 1}차', '오류': errs})
        print(f"[스키마] {k + 1}차: {'통과' if not errs else f'오류 {len(errs)}개 — ' + '; '.join(errs[:3])}")
        if not errs: break
        if k < ALL_MAX_RETRY: retry += 1
    print(f'[스키마재요청] {retry}')
    if errs: return None, retry, f'스키마 오류가 {ALL_MAX_RETRY}번 다시 요청한 뒤에도 남음'
    plan = to_plan(data, {k: v for k, v in meta.items() if k != '_refs'}); plan['stage'] = '전부'
    plan['type'], plan['type_reason'] = data.get('type'), data.get('type_reason', '')
    progress(2, '규칙 검사 (기록만 · 자동 수정·팩트체크 없음)')
    try: res = C.before(plan)
    except Exception as e: res = [(C.ERR, '전체', f'검사기가 이 설계를 읽지 못함: {type(e).__name__}: {e}')]
    C.report(res, '규칙 검사 (전부 LLM — 기록만, 고치지 않음)')
    log.append({'단계': '전부', '검사': '규칙 기록만 1차', '오류': [f'{w}: {m}' for lv, w, m in res if lv == C.ERR],
                '주의': [f'{w}: {m}' for lv, w, m in res if lv == C.WARN]})
    return plan, retry, None


def strip(x):
    """예시에서 위치·크기 덮어쓰기를 뺀다 (AI 는 기본값만 쓴다)"""
    if isinstance(x, dict): return {k: strip(v) for k, v in x.items() if k not in OVERRIDE_KEYS}
    if isinstance(x, list): return [strip(v) for v in x]
    return x


def system_prompt():
    rules = open(os.path.join(B.ROOT, '문서', '스타일_규칙_v2.md'), encoding='utf-8').read()
    guide = open(os.path.join(HERE, '지시문', '장면설계.md'), encoding='utf-8').read()
    ex = []
    for n in DEV_EXAMPLES:
        d = strip(json.load(open(os.path.join(B.DESIGN_DIR, n + '.json'), encoding='utf-8')))
        for sc in d['scenes']: sc.pop('role', None)          # 대본 단계 기록(role)은 화면 답 모양에 없다 → 예시에서 빼야 전부 LLM 이 따라 쓰다 스키마 재요청을 받지 않는다 [2026-11-22]
        ex.append(f'### 예시: {n} — 유형 {EXAMPLE_TYPES[n]} (확정된 개발 회차 영상)\n```json\n' + json.dumps(from_plan(d), ensure_ascii=False, indent=1) + '\n```')
    learned = open(RV.LEARNED_MD, encoding='utf-8').read() if os.path.exists(RV.LEARNED_MD) else ''   # 영상 피드백에서 배운 규칙 (따로 둔 파일)
    return [{'type': 'text', 'text': guide + '\n\n---\n# 스타일 규칙 v2 (최우선)\n\n' + rules
             + ('\n\n---\n# 학습 규칙 (스타일 규칙의 [확정] 과 부딪히면 확정 규칙이 먼저)\n\n' + learned if learned.strip() else '')
             + ('\n\n---\n# 음성이 잘못 읽는 말 (낭독문에 따로 쓰지 말고 맥락에 맞게 바꿔 쓴다, 자막도 같이)\n'
                + '\n'.join(f"- '{w}' → 예: '{a}' ({y})" for w, a, y in C.pron_watch()) if C.pron_watch() else '')
             + '\n\n---\n# 아이콘 목록\n' + ', '.join(icon_list()) + '\n\n---\n# 확정된 영상 예시 (JSON 모양·장면 구성을 따라 한다. 말투는 스타일 규칙 3-7 이 먼저, 도입은 3-6 후킹)\n\n' + '\n\n'.join(ex)}]


TASK = {
    '대본': """

# 이번 단계: 대본 (낭독문 + 자막)
화면은 음성을 만든 뒤, 실제 음성 타이밍을 보고 따로 설계한다. 지금은
- type: 기사 유형 하나 (숫자 강조 / 찬반 / 원인·결과, 스타일 규칙 3-1 기준)
- type_reason: 그 유형을 고른 이유 한 문장 (기사에서 무엇을 보고 골랐나)
- 6장면 각각 role(그 유형의 6장면 표에 있는 역할 이름), spoken(낭독문), subs(자막 줄 목록)
만 쓴다. 장면 순서는 고른 유형의 6장면 표를 따른다. 낭독문 규칙(핵심만 간결하게: 장면마다 1~2문장·공백 제외 50자 안팎·60자 넘기지 않기, 영상 전체 약 250자, 군더더기('그러니까' 풀이·'다시 말해'·'~라는 분석' 등) 없이, 숫자는 읽는 대로 한글, 소수점은 쩜, 20~30대 대상 구어체·쉬운 말, 어려운 용어는 풀이 문장 대신 쉬운 말로, 1장면은 후킹 한 줄(후킹 포인트가 있으면 그걸 살려 직접 구성), 문장 끝맺음은 다양하게(같은 끝맺음 영상 전체 2번까지 — ~예요·~어요·~습니다·~라고 합니다·~라고 하네요·~네요·~죠·명사로 끝내기 등 섞기), 마지막 문장은 질문)을 지킨다.
subs 는 영상 아래에 나오는 자막이다. 사람이 이 자막을 보고 대본을 확인·수정하고, 고치면 낭독문을 자막에서 다시 만든다.
- 숫자는 화면 표기로 (14분기, 549.64원, 2.8%, 10월). **자막 = 음성**: 자막 줄을 이어 읽으면 낭독문 전체와 같은 말이 되게 (빠지는 말도, 더하는 말도 없이 순서 그대로).
- 한 줄은 짧게 (800px, 한글 14자 안팎), 낭독문의 끊어 읽는 자리에서 나눈다. 문장 끝 마침표·물음표는 그대로 둔다 (화면에서는 마침표가 빠진다).
- **뜻 단위로 끊는다** (스타일 규칙 6장): 꾸미는 말과 꾸밈받는 말, '할 수 없다'·'~는 것' 같은 묶음은 한 줄에. 서술어 한 낱말만 따로 떨어뜨리지 않는다 ("다르다고 / 맞섭니다" ✗). 숫자와 그 서술은 붙인다 ("52.8%로 올라 / 전세를 앞질렀습니다").
화면 요소(layout·at)는 아직 쓰지 않는다.""",
    '전부': """

# 이번 단계: 전부 한 번에 (대본·자막·화면)
이 조건에서는 한 번의 대답으로 기사 유형(type·type_reason)·6장면의 낭독문(spoken)·자막(subs)·화면 설계를 모두 쓴다.
음성은 이 대답의 spoken 으로 나중에 녹음되고, 실제 음성 타이밍은 미리 알 수 없다. 화면 요소는 at 단어가 들리는 시각에 나온다.
이 조건에서는 프로그램이 대신 해 주는 것이 없다: 검사 후 자동 수정, 팩트체크, 도입 화면 첫 프레임 표시·빈 화면 줄이기(요소 당기기), 도입 글자 크기 맞춤을 하지 않는다.
위 스타일 규칙과 지시문은 네가 직접 지켜야 한다 (예: 빈 화면이 2초를 넘지 않게 at 을 고르고, 도입 큰 제목은 화면 폭 852px 에 맞게).
낭독문·자막 규칙은 위 지시문의 대본 규칙과 같다 (자막 = 음성, 뜻 단위로 끊기, 숫자는 읽는 대로 한글·소수점은 쩜, 마지막 문장은 질문).""",
    '화면': """

# 이번 단계: 화면 설계
위 확정 대본으로 음성을 이미 녹음했다. 낭독문(spoken)은 한 글자도 바꾸지 않고 장면 순서 그대로 쓴다.
확정 자막이 있는 장면은 subs 에 그 자막 줄을 그대로 옮긴다 (사람이 확인한 자막이라 프로그램이 확정 자막으로 되돌리고, 시작 단어도 다시 맞춘다).
아래 '음성 타이밍' 은 실제 녹음의 장면 길이와, 단어가 들리기 시작하는 시각(초)이다.
- at·say·자막 시작 단어는 이 단어들에서 고른다 (띄어쓰기까지 그대로).
- 장면이 짧으면(2초 안팎) 화면 요소를 적게, 길면 말하는 순서대로 나눠 등장시킨다.
- count(카운트업)를 쓰면 그 숫자를 말하기 전에 1.1초 이상 여유가 필요하다 (모자라면 프로그램이 음성 시작을 늦춰 장면이 길어진다)."""}


def script_scenes(path):
    """확정 대본 파일: 빈 줄 = 장면, 줄바꿈 = 띄어쓰기"""
    blocks = re.split(r'\n\s*\n', open(path, encoding='utf-8').read().strip())
    return [' '.join(l.strip() for l in b.splitlines() if l.strip()) for b in blocks]


def voice_timing(plan):
    """녹음된 통짜 음성을 장면별로 나눠 → '1장면 (1.78초): 시월@0.00 소비자물가,@0.31 …' (크레딧 없음)"""
    RN = B.RN; os.environ.pop('NEWS_MOCK', None)
    B.use(plan); RN.Timeline.n = 0; RN.META.clear()
    for sc in plan['scenes']: RN.Timeline(sc['spoken'])
    RN.split_voice()
    RN.Timeline.n = 0; RN.META.clear(); out = []
    for k, sc in enumerate(plan['scenes'], 1):
        tm = RN.Timeline(sc['spoken'])
        out.append(f"{k}장면 ({tm.dur:.2f}초): " + ' '.join(f"{m.group(0)}@{tm.lead + tm.start[m.start()]:.2f}" for m in re.finditer(r'\S+', sc['spoken'])))
    RN.Timeline.n = 0; RN.META.clear()
    return '\n'.join(out)


def diff(a, b, path=''):
    """두 설계의 바뀐 곳 → ['3장면.subs: … → …', …]"""
    out = []
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b), key=str): out += diff(a.get(k), b.get(k), f'{path}.{k}' if path else k)
    elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b) and path.endswith('scenes'):
        for i, (x, y) in enumerate(zip(a, b), 1): out += diff(x, y, f'{i}장면')
    elif a != b:
        s = lambda v: json.dumps(v, ensure_ascii=False)[:160]
        out.append(f'{path}: {s(a)} → {s(b)}')
    return out


# ── 화면 단계의 검사: 설계 검사 + 실제 음성으로 장면을 만들어 화면 검사 ──────────────
COUNTS = {'bars': ('bars', 2, 2), 'vs': ('cols', 2, 2), 'chain': ('nodes', 3, 5)}   # API 스키마에서 뺀 개수 제한 (ai.api_schema) → 여기서 본다


def count_rules(plan):
    out = []
    for k, sc in enumerate(plan['scenes'], 1):
        lay = sc.get('layout')
        if lay in COUNTS:
            key, lo, hi = COUNTS[lay]; n = len(sc.get(key) or [])
            if not lo <= n <= hi: out.append((C.ERR, f'{k}장면', f"{lay} 의 {key} 는 {lo}{'' if lo == hi else f'~{hi}'}개여야 해요 (지금 {n}개)"))
        v = sc.get('vote')
        if lay == 'closing' and v and len(v.get('labels') or []) != 2: out.append((C.ERR, f'{k}장면', f"투표 버튼(vote.labels)은 2개여야 해요 (지금 {len(v.get('labels') or [])}개)"))
    return out


def screen_rules(plan):
    res = count_rules(plan) + C.before(plan)
    if any(x[0] == C.ERR for x in res): return res            # 설계가 틀리면 장면을 만들 수 없다
    S = B.scenes(plan)
    return res + C.safe_area(S) + C.overlap(S) + C.alignment(S) + C.icon_symmetry(S) + C.spoiler(plan, S)


# 사람이 고친 대본에서 오류 대신 주의로만 보이는 말투 규칙 (2026-11-29 가연님). 자막 폭·숫자·질문 끝맺음·발음 주의처럼 영상이 깨지거나 틀리게 읽는 것은 그대로 오류
HUMAN_SOFT = ('군더더기 표현', '같은 끝맺음', '낭독문이 길어요', '후킹 포인트', '도입 낭독문이 가연님')


# ── 한 단계 (작성 → 규칙 → 팩트체크 → 반박 절차) ──────────────────────────────
class Stage:
    def __init__(self, stage, ai, user, meta, article, log, locked=None, locked_subs=None):
        self.stage, self.ai, self.user, self.meta, self.article, self.log = stage, ai, user, meta, article, log
        self.sysm = system_prompt()
        self.locked = locked                                          # 화면 단계: 확정 낭독문
        self.locked_subs = locked_subs                                # 화면 단계: 확정 자막 (대본 단계에서 사람이 확인한 것)
        if stage == '대본': self.sch, self.to, self.frm, self.rules, self.kinds = script_schema(TYPES if not meta.get('type_fixed') else (meta['type_fixed'],)), to_script, from_script, script_stage_rules, ('낭독',)
        else:
            self.sch, self.to, self.frm, self.kinds = schema(), to_plan, from_plan, ('짝', '화면', '후킹')
            # 화면 단계: 낭독문은 녹음돼 고정 → 대본 말투 규칙은 여기서 고칠 수 없다 (대본 단계가 관문). 주의만 (2026-11-29)
            self.rules = lambda p: [(C.WARN, w, m + ' (말투 — 대본 단계에서 확인함)') if lv == C.ERR and m.startswith(HUMAN_SOFT) else (lv, w, m) for lv, w, m in screen_rules(p)]

    def lock(self, plan):
        if not self.locked: return
        for i, (sc, s) in enumerate(zip(plan['scenes'], self.locked), 1):
            if sc.get('spoken') != s: print(f'  ⚠ {i}장면: AI 가 낭독문을 바꿔서 확정 대본(녹음된 음성)으로 되돌림'); sc['spoken'] = s
        for i, (sc, subs) in enumerate(zip(plan['scenes'], self.locked_subs or []), 1):
            if not subs: continue
            if [t for t, _ in sc.get('subs', [])] != [t for t, _ in subs]: print(f'  ⚠ {i}장면: AI 가 자막을 바꿔서 확정 자막으로 되돌림')
            sc['subs'] = [list(x) for x in subs]

    def json_of(self, plan): return '```json\n' + json.dumps(self.frm(plan), ensure_ascii=False, indent=1) + '\n```'

    def rule_loop(self, plan, tag):
        """규칙 오류는 반박 없이 오퍼스가 고친다 (최대 MAX_FIX 번) → (설계, 통과?)"""
        for r in range(MAX_FIX + 1):
            self.lock(plan); res = self.rules(plan); errs = [x for x in res if x[0] == C.ERR]
            C.report(res, f'{self.stage} 규칙 검사 ({tag}, {r + 1}차)')
            self.log.append({'단계': self.stage, '검사': f'규칙 {tag} {r + 1}차', '오류': [f'{w}: {m}' for _, w, m in errs],
                             '주의': [f'{w}: {m}' for lv, w, m in res if lv == C.WARN]})
            if not errs: return plan, True
            if r == MAX_FIX or self.author is False: return plan, False
            fix = (self.user + f'\n\n# 방금 쓴 {self.stage}\n' + self.json_of(plan) + '\n\n# 규칙 검사 오류 (모두 고칠 것)\n'
                   + '\n'.join(f'- {w}: {m}' for _, w, m in errs) + '\n\n오류만 고치고 나머지는 그대로 둔, 고친 전체 JSON 을 주세요.')
            new = self.to(self.ai.call(f'{self.stage}고치기', self.sysm, fix, self.sch), self.meta)
            self.log[-1]['고친_내용'] = diff(plan, new); plan = new
        return plan, False

    def run(self, plan=None, human_edit=False):
        """→ (설계, 결과) 결과: '통과' | '규칙 실패' | '틀림 남음'(사람이 고친 대본) | ('사람 확인', 분쟁 목록)
        팩트체크 '틀림' → 오퍼스 정정(수용/반박) → 반박만 소넷 재검토 → 수용해 고친 것은 다시 팩트체크 (자동 수정 최대 MAX_FIX 번, 그래도 남으면 사람)"""
        self.author = plan is None                                   # 대본 파일을 가져왔거나 사람이 고친 경우에는 고쳐 줄 작성자가 없다
        if human_edit:                                               # 사람이 고친 대본: 말투 규칙은 주의만 (가연님이 일부러 쓴 말투를 막지 않는다, 2026-11-29)
            rules = self.rules
            self.rules = lambda p: [(C.WARN, w, m + ' (사람이 고친 말투 — 주의만)') if lv == C.ERR and m.startswith(HUMAN_SOFT) else (lv, w, m)
                                    for lv, w, m in rules(p)]
        a, b = (1, 2) if self.stage == '대본' else (4, 5)
        if plan is None:
            progress(a, 'AI 기사 읽기 및 대본 생성' if self.stage == '대본' else '장면 화면 구성')
            plan = self.to(self.ai.call(f'{self.stage}작성', self.sysm, self.user + TASK[self.stage], self.sch), self.meta)
        progress(b, '규칙 검사 · AI 대본 팩트 체크' if self.stage == '대본' else 'AI 화면 체크')
        plan, ok = self.rule_loop(plan, '사람 수정 뒤' if human_edit else '첫 작성')
        if not ok: return plan, '규칙 실패'
        if not self.article:
            print('  (기사 원문이 없어 팩트체크를 건너뜀)'); return plan, '통과'
        conceded = set()                                             # 소넷이 재검토에서 인정한(거둔) 지적의 글 → 다음 차에 다시 막지 않는다
        for rnd in range(1, MAX_FIX + 2):
            # ① 소넷 팩트체크
            fres, table = F.run(self.ai, self.article, plan, self.kinds, step=f'{self.stage}팩트체크')
            C.report(fres, f'{self.stage} 팩트체크 (소넷{"" if rnd == 1 else f", 자동 수정 {rnd - 1}번 뒤"})'); print(f'  판정: {F.summary(table)}')
            self.log.append({'단계': self.stage, '검사': '팩트체크' if rnd == 1 else f'팩트체크 {rnd}차', '판정표': table})
            wrong = [r for r in table if r['판정'] in F.FIX and r['글'] not in conceded]
            # 강조 곁가지 (2026-11-29): 오퍼스가 고치거나 반박(반박 = 작성자 판단 따름). 자동 수정 횟수 안에서만, 남아도 멈추지 않는다
            emph = [r for r in table if r['종류'] == '강조' and r['판정'] == '곁가지' and r['글'] not in conceded]
            if human_edit or self.author is False or rnd > MAX_FIX: emph = []
            if not wrong and not emph: return plan, '통과'
            if wrong and human_edit: return plan, '틀림 남음'           # 사람이 고친 대본: 자동으로 고치지 않고 사람에게 보여 준다
            if wrong and self.author is False:                       # 오퍼스가 쓴 게 아니면 반박할 작성자가 없다 → 사람
                return plan, ('사람 확인', [dict(r, 소넷=r['이유'], 오퍼스='(가져온 대본 — 작성자 의견 없음)', final='유지', reason=r['이유'], evidence=r['근거']) for r in wrong])
            if wrong and rnd > MAX_FIX:                              # 자동 수정 MAX_FIX 번 뒤에도 틀림 → 사람
                print(f'\n✘ 자동 수정 {MAX_FIX}번 뒤에도 틀림 {len(wrong)}건이 남았어요 → 사람 확인')
                return plan, ('사람 확인', [dict(r, 소넷=r['이유'], 오퍼스=f'(오퍼스가 {MAX_FIX}번 고쳤지만 소넷이 여전히 틀림으로 봄)', final='유지',
                                                reason=r['이유'], evidence=r['근거']) for r in wrong])
            # ② 오퍼스에게 정정 요청: 항목마다 수용(고침) / 반박(그대로 두고 근거)
            ask = (self.user + TASK[self.stage] + f'\n\n# 방금 쓴 {self.stage}\n' + self.json_of(plan)
                   + ('\n\n# 팩트체크(소넷) 지적 — 항목마다 기사와 대조해 판단\n'
                      + '\n'.join(f"- [{r['id']}] {r['장면']}장면 {r['종류']} '{r['글']}' — 소넷: {r['이유']}" + (f" (기사: '{r['근거']}')" if r['근거'] else '') for r in wrong)
                      + '\n\n지적이 맞으면 decision "수용" 하고 JSON 에서 그 부분을 기사에 맞게 고친다 (근거없음은 기사 근거가 있는 말로 바꾸거나 그 말을 뺀다). 네 원래 판단이 맞다고 보면 "반박" 하고 그 부분은 그대로 두며, '
                        'reason 에 기사 근거를 들어 설명한다 (기사 숫자로 확인되거나 맥락상 같은 뜻이면 반박해도 된다).' if wrong else '')
                   + ('\n\n# 강조 지적 (소넷) — 크게 쓴 글자가 장면의 요점이 아니라 곁가지라는 지적\n'
                      + '\n'.join(f"- [{r['id']}] {r['장면']}장면 크게 쓴 '{r['글']}' — 소넷: {r['이유']}" + (f" (대신: '{r['대안']}')" if r.get('대안') else '') for r in emph)
                      + '\n\n맞으면 "수용" 하고 그 자리에 장면의 요점을 크게 쓴다 (소넷의 대신 말은 참고, 기사 근거가 있는 말만, 필요하면 장면 모양을 바꿔도 된다). '
                        '그 강조가 장면의 요점이라고 보면 "반박" 하고 그대로 두며 reason 에 이유를 쓴다.' if emph else '')
                   + ' 지적받지 않은 부분은 바꾸지 않는다.'
                   + (' 낭독문은 이미 녹음했으니 바꿀 수 없다. 화면 쪽에서 고친다.' if self.locked else ' 낭독문을 고치면 자막 줄도 같이 고친다.')
                   + '\ndecisions 와 고친 전체 JSON 을 함께 주세요.')
            data = self.ai.call(f'{self.stage}정정', self.sysm, ask, with_decisions(self.sch, [r['id'] for r in wrong + emph]))
            dec = {d['id']: d for d in data.get('decisions', [])}
            for r in wrong + emph: dec.setdefault(r['id'], dict(id=r['id'], decision='수용', reason='(오퍼스 대답에 판단이 없어 수용으로 봄)'))
            new = self.to(data, self.meta); self.lock(new)
            conceded |= {r['글'] for r in emph if dec[r['id']]['decision'] == '반박'}   # 강조 반박은 작성자 판단을 따른다 (재검토 없음)
            took = [r for r in wrong + emph if dec[r['id']]['decision'] == '수용']
            rebut = [r for r in wrong if dec[r['id']]['decision'] == '반박']
            print(f'\n[{self.stage} 정정 (오퍼스, {rnd}번째)] 수용 {len(took)} · 반박 {len(rebut) + len(emph) - sum(r in took for r in emph)}')
            for r in wrong + emph: print(f"  {'✔ 수용' if r in took else '↩ 반박'} [{r['id']}] {r['글'][:40]} — {dec[r['id']]['reason']}")
            self.log.append({'단계': self.stage, '검사': '정정(오퍼스)', '판단': list(dec.values()), '고친_내용': diff(plan, new)})
            # ③ 반박한 것만 소넷이 다시 본다
            if rebut:
                rv = F.rereview(self.ai, self.article, rebut, dec, step=f'{self.stage}재검토')
                print(f'\n[{self.stage} 재검토 (소넷)]')
                for x in rv: print(f"  {'✔ 인정' if x['final'] == '인정' else '✘ 유지'} [{x['id']}] {x['reason']}")
                self.log.append({'단계': self.stage, '검사': '재검토(소넷)', '결과': rv})
                keep = [x for x in rv if x['final'] == '유지']
                if keep: return new, ('사람 확인', keep)
                conceded |= {r['글'] for r in rebut}
            # 수용해 고친 것: 규칙을 다시 보고, 고친 내용이 맞는지 팩트체크를 다시 한다
            new, ok = self.rule_loop(new, f'정정 {rnd}번째 뒤')
            if not ok: return new, '규칙 실패'
            plan = new
            if not took: return plan, '통과'                             # 고친 것 없이 반박이 모두 인정됨
        return plan, '통과'


# ── 파일 ───────────────────────────────────────────────────────────────
def save(plan, out):
    if os.path.exists(out):                                            # 덮어쓰기 전에 보관 (지우지 않는다)
        keep = os.path.join(os.path.dirname(out), '_이전'); os.makedirs(keep, exist_ok=True)
        shutil.copy2(out, os.path.join(keep, f"{os.path.splitext(os.path.basename(out))[0]}_{datetime.datetime.now():%Y%m%d_%H%M%S}.json"))
    plan = {k: v for k, v in plan.items() if k != '_path'}
    json.dump(plan, open(out, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)


def write_log(out, entry):
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)     # --out 으로 새 폴더를 줘도 되게
    p = os.path.splitext(out)[0] + '_AI기록.json'
    log = json.load(open(p, encoding='utf-8')) if os.path.exists(p) else {'이름': entry['이름'], '회차': []}
    log['회차'].append(entry); json.dump(log, open(p, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    return p


def ask_human(out, stage, plan, disputes):
    """반박 절차가 끝까지 엇갈림 → 오퍼스 안을 검토대기로, 양쪽 주장을 확인요청으로 남긴다"""
    base = os.path.splitext(out)[0]; os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    json.dump({k: v for k, v in plan.items() if k != '_path'}, open(base + '_검토대기.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
    json.dump({'단계': stage, '분쟁': disputes}, open(base + '_확인요청.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    md = [f'# 확인 요청: {os.path.basename(base)} — {stage} 단계', '',
          '오퍼스(작성)와 소넷(팩트체크)의 판단이 끝까지 엇갈렸어요. 항목마다 누가 맞는지 정해 주세요.', '']
    for d in disputes:
        md += [f"## [{d['id']}] {d['장면']}장면 {d['종류']}", f"> {d['글']}", '',
               f"- **소넷 (처음 판정: 틀림)**: {d['소넷']}", f"- **오퍼스 (반박)**: {d['오퍼스']}",
               f"- **소넷 (재검토: {d['final']})**: {d['reason']}" + (f" (기사: '{d['evidence']}')" if d.get('evidence') else ''), '']
    md += ['## 정하는 법', f'- 오퍼스가 맞으면: `python 코드/engine/plan.py {plan["name"]} {stage} --resolve 오퍼스`',
           f'- 소넷이 맞으면: `python 코드/engine/plan.py {plan["name"]} {stage} --resolve 소넷` (오퍼스가 지적대로 고침)',
           '- 둘 다 아니면: 설계 JSON 을 직접 고친 뒤 다시 실행']
    open(base + '_확인요청.md', 'w', encoding='utf-8').write('\n'.join(md))
    return base + '_확인요청.md'


CALL_KEYS = ('시각', '단계', '차례', '모델', '가짜', '설정', '비용_근거', '토큰', '비용_달러', '걸린_초', '프롬프트', '실패', '오류')


def article_hash(name):
    """기사 본문 스냅샷 해시 (sha256 앞 16자리) — 기사 수정·추출 차이를 구분하려고 (교수님 피드백)"""
    import hashlib
    p = os.path.join(B.DESIGN_DIR, name + '_기사.txt')
    return hashlib.sha256(open(p, 'rb').read()).hexdigest()[:16] if os.path.exists(p) else None


def cond_stats(log):
    """조건부 LLM 호출 통계 (교수님 피드백: 호출 조건별 기회 수·실제 호출 수·호출 뒤 개선/악화)
    규칙 검사: 검사할 때마다 기회 1, 오류가 있어 오퍼스에게 고치게 하면 호출 1 → 다음 검사의 오류 수와 비교
    팩트체크: 판정표마다 기회 1, 틀림·근거없음이 있어 정정을 부르면 호출 1 → 다음 판정표의 틀림·근거없음 수와 비교"""
    out = {}
    def bump(key, field, n=1): out.setdefault(key, {'기회': 0, '호출': 0, '개선': 0, '악화': 0, '같음': 0})[field] += n
    for stage in ('대본', '화면', '전부', None):
        es = [e for e in log if e.get('단계') == stage]
        rules = [e for e in es if str(e.get('검사', '')).startswith('규칙')]
        for i, e in enumerate(rules):
            bump(f'{stage or "기타"} 규칙', '기회')
            if e.get('고친_내용') is not None and i + 1 < len(rules):
                bump(f'{stage or "기타"} 규칙', '호출'); a, b = len(e.get('오류') or []), len(rules[i + 1].get('오류') or [])
                bump(f'{stage or "기타"} 규칙', '개선' if b < a else '악화' if b > a else '같음')
        tabs = [e for e in es if e.get('판정표') is not None]; fixes = [e for e in es if e.get('검사') == '정정(오퍼스)']
        for i, e in enumerate(tabs):
            bump(f'{stage} 팩트체크', '기회')
            if i < len(fixes):
                bump(f'{stage} 팩트체크', '호출')
                if i + 1 < len(tabs):
                    a = sum(1 for r in e['판정표'] if r['판정'] in F.FIX); b = sum(1 for r in tabs[i + 1]['판정표'] if r['판정'] in F.FIX)
                    bump(f'{stage} 팩트체크', '개선' if b < a else '악화' if b > a else '같음')
    return out


def run_meta(ai, log, name):
    """회차 기록 공통 칸: 모델·실제/모의·실패 호출·조건부 호출·기사 해시"""
    return {'모델': {'작성': MODEL_W, '검증': CHECK_MODEL}, '실제_호출': not ai.mock, '실패_호출': sum(1 for c in ai.calls if c.get('실패')),
            '조건부_호출': cond_stats(log), '기사_해시': article_hash(name)}


def finish(out, stage, plan, result, ai, log, started, name, extra=None):
    entry = {'이름': name, '단계': stage, '시작': started.isoformat(timespec='seconds'), '가짜_대답': ai.mock, '결과': result if isinstance(result, str) else '사람 확인',
             '규칙_버전': RV.rules_version(), '조건': plan.get('condition') or 'selective',
             '검사': log, '호출': [{k: c.get(k) for k in CALL_KEYS if k in c} for c in ai.calls],
             '비용_합계_달러': round(ai.cost, 5), '대답_원문': [c.get('대답') for c in ai.calls], **run_meta(ai, log, name)}
    if extra: entry.update(extra)
    lp = write_log(out, entry)
    cost = f"AI 호출 {len(ai.calls)}번 · 비용 약 ${ai.cost:.3f} → 로그 {os.path.relpath(lp, B.ROOT)}"
    if isinstance(result, tuple):
        md = ask_human(out, stage, plan, result[1])
        print(f"\n⏸ 사람 확인이 필요해요: 오퍼스와 소넷의 판단이 {len(result[1])}건 엇갈렸어요.\n  → {os.path.relpath(md, B.ROOT)} 를 보고 정해 주세요. ({cost})")
        sys.exit(HUMAN_EXIT)
    save(plan, out)
    nxt = {'대본': f'python 코드/engine/run.py {name} --voice  (음성을 만든 뒤 → plan.py {name} 화면)',
           '화면': f'python 코드/engine/run.py {name}  (최종 영상)',
           '전부': f'python 코드/engine/run.py {name} --voice --condition all_llm  (음성 → 렌더)'}[stage]
    print(f"\n{'✔' if result == '통과' else '△'} {stage} 저장: {os.path.relpath(out, B.ROOT)}  ({cost})")
    if result == '규칙 실패':
        print('  ✘ 규칙 오류가 남았어요. 위 검사 결과를 보고 고치거나 다시 실행해 주세요. (다음 단계로 넘어가지 않음)'); sys.exit(1)
    if result == '틀림 남음':
        print('  ✘ 팩트체크 틀림이 남았어요. 위 지적을 보고 자막을 다시 고쳐 주세요.'); sys.exit(FACT_EXIT)
    print(f'  다음: {nxt}')


def main():
    args = sys.argv[1:]
    opt = lambda k: args[args.index(k) + 1] if k in args and args.index(k) + 1 < len(args) else None
    taken = {args.index(k) + 1 for k in ('--script', '--type', '--date', '--topic', '--mock', '--out', '--resolve', '--edit', '--condition', '--hook', '--voice-type') if k in args}   # 옵션 바로 뒤 자리 = 옵션 값
    names = [a for i, a in enumerate(args) if not a.startswith('--') and i not in taken]   # 값이 영상 이름과 같아도 이름을 지우지 않게
    if len(names) < 2 or names[1] not in STAGES + ('전부',): raise SystemExit(__doc__)
    name, stage = names[0], names[1]
    cond = opt('--condition') or ('all_llm' if stage == '전부' else 'selective')
    if cond not in CONDITIONS: raise SystemExit(f"--condition 은 {' 또는 '.join(CONDITIONS)}")
    if (stage == '전부') != (cond == 'all_llm') and not opt('--edit'):
        raise SystemExit('전부 LLM 조건은 단계 "전부" 하나뿐이에요: plan.py 이름 전부 --condition all_llm  (선택적 LLM 은 대본 → 화면)')
    out = opt('--out') or os.path.join(B.DESIGN_DIR, name + '.json')
    art_p = os.path.join(B.DESIGN_DIR, name + '_기사.txt')
    article = open(art_p, encoding='utf-8').read() if os.path.exists(art_p) else None
    started = datetime.datetime.now(); ai = Caller(name, opt('--mock')); log = []
    def on_fail():                                                     # API 호출이 실패해 멈출 때도 그 회차(실패한 호출 비용 포함)를 남긴다
        write_log(out, {'이름': name, '단계': stage, '시작': started.isoformat(timespec='seconds'), '가짜_대답': ai.mock, '결과': 'API 실패',
                        '규칙_버전': RV.rules_version(), '조건': cond, '검사': log, '호출': [{k: c.get(k) for k in CALL_KEYS if k in c} for c in ai.calls],
                        '비용_합계_달러': round(ai.cost, 5), **run_meta(ai, log, name)})
    ai.on_fail = on_fail
    print(f"[규칙버전] {RV.label(RV.rules_version())}")                 # UI 실행 기록용

    # ── 사람이 분쟁을 정한 경우 ──
    if opt('--resolve'):
        who = opt('--resolve'); base = os.path.splitext(out)[0]
        if who not in ('오퍼스', '소넷'): raise SystemExit('--resolve 뒤에는 오퍼스 또는 소넷')
        if not os.path.exists(base + '_검토대기.json'): raise SystemExit(f'확인 요청이 없어요: {os.path.relpath(base, B.ROOT)}_검토대기.json')
        plan = json.load(open(base + '_검토대기.json', encoding='utf-8')); disputes = json.load(open(base + '_확인요청.json', encoding='utf-8'))['분쟁']
        meta = {k: v for k, v in plan.items() if k not in ('scenes', 'readings')}
        user = f"영상 이름: {name}\n발행일: {meta.get('date')}\n" + (f'\n# 기사 원문\n{article.strip()}\n' if article else '')
        st = Stage(stage, ai, user, meta, article, log, locked=[sc['spoken'] for sc in plan['scenes']] if stage == '화면' else None); st.author = True
        if who == '소넷':
            fix = (user + TASK[stage] + f'\n\n# 지금 {stage}\n' + st.json_of(plan) + '\n\n# 사람이 확인한 결과: 아래 지적은 소넷(팩트체크)이 맞다. 기사에 맞게 고칠 것\n'
                   + '\n'.join(f"- [{d['id']}] {d['장면']}장면 '{d['글']}' — {d['reason']}" for d in disputes) + '\n\n지적된 부분만 고친 전체 JSON 을 주세요.')
            new = st.to(ai.call(f'{stage}고치기', st.sysm, fix, st.sch), meta); log.append({'단계': stage, '검사': '사람 확인 → 소넷', '고친_내용': diff(plan, new)}); plan = new
        else: log.append({'단계': stage, '검사': '사람 확인 → 오퍼스 안 그대로'})
        plan, ok = st.rule_loop(plan, '사람 확인 뒤')
        for f in (base + '_검토대기.json', base + '_확인요청.json', base + '_확인요청.md'):   # 기록으로 보관
            keep = os.path.join(os.path.dirname(out), '_이전'); os.makedirs(keep, exist_ok=True)
            shutil.move(f, os.path.join(keep, f'{os.path.basename(f)[:-len(os.path.splitext(f)[1])]}_{started:%Y%m%d_%H%M%S}{os.path.splitext(f)[1]}'))
        return finish(out, stage, plan, '통과' if ok else '규칙 실패', ai, log, started, name, {'사람_결정': who})

    if stage == '전부':                                                # 전부 LLM: 한 번에 설계 → 검사 기록만 → 저장
        art_text = article
        if opt('--edit'):                                              # 사람이 자막을 고침: 화면 설계는 그대로, 낭독문·자막만 → 검사 기록만
            plan, changed = apply_edits(B.load(out), json.load(open(opt('--edit'), encoding='utf-8')), keep_layout=True)
            print(f'━━ {name}: 사람이 고친 대본 (전부 LLM) ━━')
            for c in changed: print(f"  {c['장면']}장면 자막 {' / '.join(c['전'])}  →  {' / '.join(c['후'])}\n    낭독문 다시 만듦: {c['낭독문']}")
            progress(2, '규칙 검사 (기록만)')
            try: res = C.before(plan)
            except Exception as e: res = [(C.ERR, '전체', f'검사기가 이 설계를 읽지 못함: {type(e).__name__}: {e}')]
            C.report(res, '규칙 검사 (전부 LLM, 사람 수정 뒤 — 기록만)')
            log.append({'단계': '전부', '검사': '규칙 사람 수정 뒤 (기록만)', '오류': [f'{w}: {m}' for lv, w, m in res if lv == C.ERR], '주의': [f'{w}: {m}' for lv, w, m in res if lv == C.WARN]})
            return finish(out, '전부', plan, '통과', ai, log, started, name, {'조건': 'all_llm', '사람_수정': changed})
        if art_text is None: raise SystemExit(f'기사 원문이 없어요: 설계/{name}_기사.txt')
        meta = dict(name=name, date=opt('--date') or datetime.date.today().strftime('%Y.%m.%d'), topic='', voice=f'쇼츠_{name}', condition='all_llm', type=None)
        if opt('--hook'): set_hook(meta, opt('--hook'))   # 후킹 포인트도 두 조건 똑같이
        if opt('--voice-type') in TYPES: meta['voice_type'] = opt('--voice-type')   # 목소리 유형 (사람이 고른 유형, 두 조건 같게)
        print(f'━━ {name}: 전부 LLM (같은 요구사항, 한 번에 · 검사는 기록만) ━━')
        plan, retry, fail = run_all_llm(name, art_text, meta, ai, log)
        extra = {'조건': 'all_llm', '스키마_재요청': retry, '스키마_실패': bool(fail), '후킹_레퍼런스': meta.get('_refs', [])}
        if fail:
            print(f'\n✘ 실패: {fail} (렌더할 수 없어요)\n[실패] {fail}')
            entry = {'이름': name, '단계': '전부', '시작': started.isoformat(timespec='seconds'), '가짜_대답': ai.mock, '결과': '실패', '규칙_버전': RV.rules_version(),
                     '검사': log, '호출': [{k: c.get(k) for k in CALL_KEYS if k in c} for c in ai.calls], **run_meta(ai, log, name),
                     '비용_합계_달러': round(ai.cost, 5), '대답_원문': [c.get('대답') for c in ai.calls], **extra}
            write_log(out, entry); sys.exit(1)
        return finish(out, '전부', plan, '통과', ai, log, started, name, extra)

    if stage == '대본' and opt('--edit'):                               # 사람이 자막을 고침 → 낭독문을 다시 만들고 검사·팩트체크 (자동으로 고치지 않음)
        if not os.path.exists(out): raise SystemExit(f'대본이 없어요: {os.path.relpath(out, B.ROOT)}')
        ep = opt('--edit'); edits = json.load(open(ep, encoding='utf-8'))
        plan, changed = apply_edits(B.load(out), edits)
        print(f'━━ {name}: 사람이 고친 대본 검사 ━━')
        for c in changed: print(f"  {c['장면']}장면 자막 {' / '.join(c['전'])}  →  {' / '.join(c['후'])}\n    낭독문 다시 만듦: {c['낭독문']}")
        if not changed: print('  바뀐 자막이 없어요 (검사만 다시 함)')
        if ai.mock and changed:                                          # 구독 모드: 예전 대본으로 쓴 뒤 단계 답(팩트체크·화면 등)은 새 대본에 맞지 않는다 → 보관 폴더로 (지우지 않음, 2026-11-29)
            folder = os.path.join(AI_TEST_DIR, ai.mock); os.makedirs(folder, exist_ok=True)
            stamp = os.path.join(folder, '_대본지문.txt')                  # 답들이 어떤 낭독문으로 쓰였나 — 같은 수정을 다시 돌릴 때(팩트체크 대기 뒤 등) 방금 받은 답까지 옮기지 않게
            now_fp = '\n'.join(sc['spoken'] for sc in plan['scenes'])
            same = os.path.exists(stamp) and open(stamp, encoding='utf-8').read() == now_fp
            old = [] if same else [f for f in glob.glob(os.path.join(folder, '*.json')) if not os.path.basename(f).startswith('대본작성_')]
            open(stamp, 'w', encoding='utf-8').write(now_fp)
            if old:
                keep = os.path.join(folder, f'_이전_{datetime.datetime.now():%Y%m%d_%H%M%S}'); os.makedirs(keep, exist_ok=True)
                for f in old: shutil.move(f, os.path.join(keep, os.path.basename(f)))
                print(f'  (구독 모드) 대본이 바뀌어 예전 답 {len(old)}개를 {os.path.relpath(keep, B.ROOT)} 로 옮겼어요')
        meta = {k: v for k, v in plan.items() if k not in ('scenes', 'readings')}
        st = Stage('대본', ai, '', meta, article, log)
        plan, result = st.run(plan, human_edit=True)
        return finish(out, '대본', plan, result, ai, log, started, name, {'사람_수정': changed, '사람_수정_차례': edits.get('차례')})

    if stage == '대본':
        meta = dict(name=name, date=opt('--date') or datetime.date.today().strftime('%Y.%m.%d'), topic=opt('--topic') or '', voice=voice_name(name), condition='selective')
        if opt('--hook'): set_hook(meta, opt('--hook'))   # 가연님이 링크와 함께 준 후킹 포인트
        if opt('--voice-type') in TYPES: meta['voice_type'] = opt('--voice-type')   # 목소리 유형 (사람이 고른 유형, 두 조건 같게)
        if meta['voice'] != f'쇼츠_{name}': print(f"  (tts_tool 에 엔진이 만들지 않은 쇼츠_{name} 파일이 있어 덮어쓰지 않게 음성 이름을 {meta['voice']} 로 씀)")
        if opt('--type') and not opt('--script'):
            if opt('--type') not in TYPES: raise SystemExit(f"--type 은 {', '.join(TYPES)} 중 하나")
            meta['type_fixed'] = opt('--type')                          # 사람이 유형을 정함 → 오퍼스는 그 유형으로만 쓴다
        if article is None and not opt('--script'): raise SystemExit(f'기사 원문이 없어요: 설계/{name}_기사.txt 에 기사를 붙여 넣어 주세요.')
        user = (f"영상 이름: {name}\n발행일: {meta['date']}\n" + (f"주제: {meta['topic']}\n" if meta['topic'] else '주제: 기사를 보고 한 단어로 (경제·복지·노동·교육·주거·기타)\n')
                + (f"기사 유형: 사람이 '{meta['type_fixed']}' 로 정했다. type 은 이것으로 하고, 이 유형의 6장면 표대로 쓴다.\n" if meta.get('type_fixed') else '')
                + hook_line(meta)
                + (f'\n# 기사 원문\n{article.strip()}\n' if article else ''))
        picked = REFS.pick(article, meta['topic']) if not opt('--script') else []      # 후킹 레퍼런스 (선택적 LLM 에만)
        user += REFS.prompt_block(picked)
        print(f'━━ {name}: 대본 ━━' + (f"\n  후킹 레퍼런스 {len(picked)}개: {', '.join(i['id'] for i in picked)} (레퍼런스 v{REFS.version()})" if picked else ''))
        st = Stage('대본', ai, user, meta, article, log)
        given = None
        if opt('--script'):
            sp = opt('--script'); sp = sp if os.path.exists(sp) else os.path.join(B.SCRIPT_DIR, sp if sp.endswith('.txt') else sp + '.txt')
            if not os.path.exists(sp): raise SystemExit(f'대본 파일이 없어요: {sp}')
            given = dict(meta, type=opt('--type'), type_reason='(사람이 지정)', stage='대본', scenes=[{'role': f'{i}장면', 'spoken': s} for i, s in enumerate(script_scenes(sp), 1)])
        plan, result = st.run(given)
        return finish(out, '대본', plan, result, ai, log, started, name, {'후킹_레퍼런스': [i['id'] for i in picked]})

    # ── 화면 ──
    if not os.path.exists(out): raise SystemExit(f'대본이 없어요: 먼저 python 코드/engine/plan.py {name} 대본')
    base = B.load(out); meta = {k: v for k, v in base.items() if k not in ('scenes', 'readings', '_path', 'stage')}
    vs, _, why = C.voice_state(base)
    if vs != '같음': raise SystemExit(f'음성이 대본과 맞지 않아요 ({why}).\n  → 먼저 음성: python 코드/engine/run.py {name} --voice')
    print(f'━━ {name}: 화면 ━━\n음성 타이밍 읽는 중 (크레딧 없음)')
    timing = voice_timing(base)
    locked = [sc['spoken'] for sc in base['scenes']]
    has_screen = any('layout' in sc for sc in base['scenes'])          # 화면을 다시 설계할 때는 자막도 AI 가 다시 짠다
    locked_subs = [sc.get('subs') if not has_screen else None for sc in base['scenes']]
    user = (f"영상 이름: {name}\n발행일: {meta.get('date')}\n주제: {base.get('topic', '')}\n"
            + (f"기사 유형: {base['type']} — 이 유형의 6장면 표(스타일 규칙 3장)의 '화면' 칸대로 장면 유형을 고른다\n" if base.get('type') else '')
            + hook_line(base)
            + (f'\n# 기사 원문\n{article.strip()}\n' if article else '')
            + '\n# 확정 대본 (녹음 완료 — 낭독문을 한 글자도 바꾸지 말 것)\n'
            + '\n'.join(f"{i}장면 [{sc.get('role', '')}]: {sc['spoken']}" + (f"\n   확정 자막: {' / '.join(t for t, _ in sub)}" if sub else '')
                        for i, (sc, sub) in enumerate(zip(base['scenes'], locked_subs), 1))
            + '\n\n# 음성 타이밍 (실제 녹음: 장면 길이, 단어@시작 초)\n' + timing + '\n')
    picked = REFS.pick(article, base.get('topic', ''))                 # 도입 화면(노랑 강조) 문구에도 후킹 레퍼런스 (선택적 LLM 에만)
    user += REFS.prompt_block(picked)
    st = Stage('화면', ai, user, meta, article, log, locked=locked, locked_subs=locked_subs)
    plan, result = st.run()
    if isinstance(plan, dict):                                         # 대본 단계의 역할(role)을 장면에 남겨 둔다
        for sc, b in zip(plan['scenes'], base['scenes']):
            if b.get('role'): sc.setdefault('role', b['role'])
    return finish(out, '화면', plan, result, ai, log, started, name, {'후킹_레퍼런스': [i['id'] for i in picked]})


if __name__ == '__main__':
    main()
