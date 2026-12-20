"""설계 JSON(설계/{영상}.json) → 장면 목록(S). 그리기·타이밍·자막 규칙은 기존 render_news2 를 그대로 쓴다."""
import json, os, re, sys
HERE = os.path.dirname(os.path.abspath(__file__)); CODE = os.path.dirname(HERE); ROOT = os.path.dirname(CODE)
if CODE not in sys.path: sys.path.insert(0, CODE)
if HERE not in sys.path: sys.path.insert(0, HERE)
import render_news2 as RN
from layouts import LAYOUTS

DESIGN_DIR = os.path.join(ROOT, '설계')
SCRIPT_DIR = os.path.join(ROOT, 'tts_tool', 'scripts')


def load(name_or_path):
    """'최저임금' 또는 '설계/최저임금.json' 경로"""
    p = name_or_path if name_or_path.lower().endswith('.json') else os.path.join(DESIGN_DIR, name_or_path + '.json')
    if not os.path.exists(p): raise SystemExit(f'설계 파일이 없어요: {p}')
    plan = json.load(open(p, encoding='utf-8'))
    plan.setdefault('voice', f"쇼츠_{plan['name']}")       # 통짜 음성 이름: tts_tool/output/{voice}.wav
    plan['_path'] = os.path.abspath(p)
    return plan


def use(plan):
    """render_news2 가 이 영상의 음성을 쓰도록 맞춘다 (장면 분할 파일 접두어 = name, 통짜 음성 = voice)"""
    RN.VOICE_PREFIX = plan['name']
    RN.script_name = lambda: plan['voice']


FRONT_GAP = 0.3   # 화면 먼저 [확정 2026-11-21 가연님]: 장면 안 화면 요소 묶음 사이 간격(초)
VOICE_TIMED = {'vs'}   # 화면 먼저의 예외 [확정 2026-11-21]: 찬반 대립은 찬성을 말할 때 찬성, 반대를 말할 때 반대가 나온다 (음성 단어에 맞춤)


def front_loaded(plan):
    """화면 먼저 규칙을 쓰는 설계: 선택적 LLM 설계만 (확정 4편·전부 LLM 은 예전처럼 음성 단어에 맞춘다)"""
    return plan.get('condition') == 'selective'


GAP_MAX = 2.0     # [임의 2026-11-21] 앞 화면 요소 뒤로 이만큼(초) 넘게 비면 빈 화면이 길다고 본다
MAX_PULL = 2      # [임의 2026-11-21] 장면마다 앞당기는 묶음은 최대 이만큼


def front_load(items, first):
    """스타일 규칙 9장 (2026-11-21 가연님 수정: '전부 0.3초 간격' 은 이상해서 되돌림)
    - 1장면(도입): 화면 문구·아이콘이 첫 프레임부터 다 보인다. 음성은 그 위에서 읽는다.
    - 나머지 장면: 기본은 음성에 맞춰 등장 (해당 단어 0.1초 전). 단 앞 묶음 뒤로 GAP_MAX 초 넘게 비면
      다음 묶음을 앞 묶음 + GAP_MAX 로 당긴다 = 빈 시간이 GAP_MAX 를 넘지 않게 (장면마다 최대 MAX_PULL 묶음, 몰려 나오지 않게). 원래(음성) 시각은 t0_voice 에 남긴다.
      장면 시작부터 첫 묶음까지가 GAP_MAX 넘게 비어도 같다. 자막(cut)은 음성에 맞춘 그대로."""
    eff = [i for i in items if i['kind'] != 'cut']
    if not eff: return
    if first:
        for i in eff: i['t0'], i['dur'] = 0.0, min(i['dur'], 0.01)
        return
    new, prev, pulled = {}, 0.0, 0
    for t in sorted({round(i['t0'], 2) for i in eff}):        # 묶음(같은 시각에 나오던 것) 순서대로
        if t - prev > GAP_MAX and pulled < MAX_PULL:               # 빈 시간이 GAP_MAX 를 넘지 않게: 앞 묶음 + GAP_MAX 로 (몰려 나오지 않게)
            new[t] = round(prev + GAP_MAX, 2); pulled += 1
        else: new[t] = t
        prev = new[t]
    for i in eff:
        t = round(i['t0'], 2)
        if new[t] != t: i['t0_voice'] = i['t0']; i['t0'] = new[t]


def scenes(plan):
    use(plan); S = []; RN.Timeline.n = 0; RN.META.clear()
    for k, sc in enumerate(plan['scenes'], 1):
        if sc.get('layout') not in LAYOUTS:
            raise SystemExit(f"{k}장면: 모르는 장면 유형 '{sc.get('layout')}' (가능: {', '.join(LAYOUTS)})")
        tm = RN.Timeline(sc['spoken'])
        items = LAYOUTS[sc['layout']](tm, dict(sc, _fit=True) if front_loaded(plan) else sc)   # _fit: 도입 큰 제목 크기 자동 맞춤 (선택적 LLM)
        if front_loaded(plan) and sc['layout'] not in VOICE_TIMED: front_load(items, k == 1)
        S.append((tm.dur, items + RN.subs(tm, [([s], key) for s, key in sc['subs']])))
    RN.postprocess(S)
    return S


def script_text(plan):
    """타입캐스트용 통짜 대본: 장면은 빈 줄, 문장은 줄바꿈 (render_news2 script 명령과 같은 방식)"""
    blocks = ['\n'.join(x.strip() for x in re.split(r'(?<=[.?!])\s+', sc['spoken']) if x.strip()) for sc in plan['scenes']]
    return '\n\n'.join(blocks) + '\n'
