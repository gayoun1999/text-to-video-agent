"""규칙 버전: 영상을 어떤 규칙으로 만들었는지 남기기 위한 것 (plan.py·feedback.py·UI 가 같이 쓴다)
  학습 규칙 버전 = 코드/engine/규칙/학습규칙.json 의 version (등록·빼기마다 +1, 스냅숏은 규칙/버전/v{n}.json)
  후킹 레퍼런스 버전 = 코드/engine/규칙/후킹_레퍼런스.json 의 version (refs.py, 스냅숏 규칙/버전/레퍼런스_v{n}.json)
  스타일 규칙 지문 = 문서/스타일_규칙_v2.md 내용의 sha1 앞 8자리 (한 글자라도 바뀌면 달라진다)
"""
import hashlib, json, os
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(os.path.dirname(HERE))
RULE_DIR = os.path.join(HERE, '규칙')
LEARNED = os.path.join(RULE_DIR, '학습규칙.json')
STYLE = os.path.join(ROOT, '문서', '스타일_규칙_v2.md')
LEARNED_MD = os.path.join(ROOT, '문서', '학습_규칙.md')


def ledger():
    try: d = json.load(open(LEARNED, encoding='utf-8'))
    except (OSError, ValueError): d = {}
    d.setdefault('version', 0); d.setdefault('rules', []); d.setdefault('history', []); d.setdefault('frozen', None)
    return d


def style_hash():
    try: return hashlib.sha1(open(STYLE, 'rb').read()).hexdigest()[:8]
    except OSError: return '없음'


REFS = os.path.join(RULE_DIR, '후킹_레퍼런스.json')


def refs_version():
    try: return json.load(open(REFS, encoding='utf-8')).get('version', 0)
    except (OSError, ValueError): return 0


def rules_version():
    """→ {'학습규칙': 'v3', '레퍼런스': 'v5', '스타일규칙': 'a1b2c3d4', '동결': bool}"""
    led = ledger()
    return {'학습규칙': f"v{led['version']}", '레퍼런스': f'v{refs_version()}', '스타일규칙': style_hash(), '동결': bool(led['frozen'])}


def label(v):
    """실행 기록에 보일 짧은 이름: '학습 v3 · 레퍼런스 v5 · 스타일 a1b2c3d4 (동결)'"""
    return (f"학습 {v['학습규칙']} · 레퍼런스 {v.get('레퍼런스', 'v0')} · 스타일 {v['스타일규칙']}" + (' (동결)' if v.get('동결') else '')) if v else ''
