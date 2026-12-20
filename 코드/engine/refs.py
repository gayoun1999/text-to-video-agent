"""후킹 레퍼런스: 가연님이 모은 잘된 시사·뉴스 쇼츠 도입 멘트 (스타일 규칙 3-6)

  저장: 코드/engine/규칙/후킹_레퍼런스.json  {version, items:[{id, 멘트, 유형, 분야, 링크, 메모, 날짜}], history}
  바꿀 때마다 version +1, 그때 목록 전체를 규칙/버전/레퍼런스_v{n}.json 에 남긴다.
  학습 규칙 동결 스위치가 켜져 있으면 추가·수정·삭제를 하지 않는다.
  쓰임: 선택적 LLM 의 대본·화면 설계 프롬프트에 비슷한 분야·여러 유형으로 몇 개 골라 예시로 넣는다 (표현 복사 금지, 방식만 참고).
        전부 LLM 에는 주지 않는다.

  python 코드/engine/refs.py --list
"""
import datetime, json, os, re, sys
import rulever as RV

FILE = os.path.join(RV.RULE_DIR, '후킹_레퍼런스.json')
VERSION_DIR = os.path.join(RV.RULE_DIR, '버전')
KINDS = ['질문', '놀람', '숫자', '대비', '기타']
KIND_DESC = {'질문': '질문형', '놀람': '놀람·반응형', '숫자': '숫자 앞세우기', '대비': '대비', '기타': '기타'}
FIELDS = ['경제', '복지', '노동', '교육', '주거', '정치', '사회', '국제', '기술', '환경', '기타']
PICK = 6


def now(): return datetime.datetime.now().isoformat(timespec='seconds')


def load():
    try: d = json.load(open(FILE, encoding='utf-8'))
    except (OSError, ValueError): d = {}
    d.setdefault('version', 0); d.setdefault('items', []); d.setdefault('history', [])
    return d


def version(): return load()['version']


def _save(d, action, item):
    fz = RV.ledger()['frozen']
    if fz: raise SystemExit(f"규칙이 동결돼 있어요 (학습 v{fz['version']}{', ' + fz['reason'] if fz.get('reason') else ''}). 동결을 풀어야 레퍼런스를 바꿀 수 있어요.")
    d['version'] += 1
    d['history'].append({'version': d['version'], 'time': now(), 'action': action, 'id': item['id'], '멘트': item['멘트'][:60]})
    os.makedirs(os.path.dirname(FILE), exist_ok=True)
    json.dump(d, open(FILE, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    os.makedirs(VERSION_DIR, exist_ok=True)
    json.dump({'version': d['version'], 'time': now(), 'action': f"{action} {item['id']}", 'items': d['items']},
              open(os.path.join(VERSION_DIR, f"레퍼런스_v{d['version']}.json"), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    return d['version']


def _clean(x):
    m = re.sub(r'\s+', ' ', (x.get('멘트') or '')).strip()
    if not m: raise SystemExit('멘트가 비어 있어요')
    if len(m) > 300: raise SystemExit('멘트가 너무 길어요 (300자까지)')
    k = x.get('유형') if x.get('유형') in KINDS else None
    if not k: raise SystemExit(f"유형은 {', '.join(KINDS)} 중 하나")
    link = (x.get('링크') or '').strip()
    if link and not re.match(r'^https?://', link): raise SystemExit('출처 링크는 http:// 또는 https:// 로')
    return {'멘트': m, '유형': k, '분야': (x.get('분야') or '기타').strip()[:20] or '기타', '링크': link[:500], '메모': (x.get('메모') or '').strip()[:300]}


def add(x):
    d = load(); n = max([int(i['id'][1:]) for i in d['items']] or [0]) + 1
    item = dict(_clean(x), id=f'H{n}', 날짜=datetime.date.today().isoformat())
    d['items'].append(item); return _save(d, '추가', item), item['id']


def update(hid, x):
    d = load(); it = next((i for i in d['items'] if i['id'] == hid), None)
    if not it: raise SystemExit(f'레퍼런스가 없어요: {hid}')
    it.update(_clean(x)); it['고친_날짜'] = datetime.date.today().isoformat()
    return _save(d, '수정', it)


def delete(hid):
    d = load(); it = next((i for i in d['items'] if i['id'] == hid), None)
    if not it: raise SystemExit(f'레퍼런스가 없어요: {hid}')
    d['items'] = [i for i in d['items'] if i['id'] != hid]
    return _save(d, '삭제', it)


def pick(article, topic='', n=PICK):
    """비슷한 분야를 먼저, 유형이 고루 섞이게 n개 → [item]. 분야: 주제가 같거나 분야 이름이 기사에 나오면 '비슷함'"""
    items = load()['items']
    if not items: return []
    text = (topic or '') + ' ' + (article or '')[:3000]
    def score(i):
        f = i.get('분야', '')
        return (2 if topic and f == topic else 1 if f and f != '기타' and f in text else 0, i.get('날짜', ''))
    ranked = sorted(items, key=score, reverse=True); out, seen = [], set()
    for i in ranked:                                       # 1차: 유형마다 하나씩 (비슷한 분야 먼저)
        if i['유형'] not in seen: out.append(i); seen.add(i['유형'])
        if len(out) >= n: return out
    for i in ranked:                                       # 2차: 남은 자리는 점수 순
        if i not in out: out.append(i)
        if len(out) >= n: break
    return out


def prompt_block(items):
    if not items: return ''
    return ('\n\n# 후킹 레퍼런스 (가연님이 모은 잘된 쇼츠 도입 멘트 — 표현을 그대로 복사하지 말고, 어떤 방식으로 시선을 끄는지만 참고)\n'
            + '\n'.join(f"- [{KIND_DESC.get(i['유형'], i['유형'])} · {i['분야']}] {i['멘트']}" + (f" (메모: {i['메모']})" if i.get('메모') else '') for i in items)
            + '\n도입 멘트의 사실 부분은 반드시 이 기사에 근거가 있어야 한다.\n')


if __name__ == '__main__':
    if '--list' in sys.argv:
        d = load(); print(f"후킹 레퍼런스 v{d['version']} · {len(d['items'])}개")
        for i in d['items']: print(f"  {i['id']} [{i['유형']}·{i['분야']}] {i['멘트']}" + (f"  — {i['메모']}" if i.get('메모') else ''))
    else: print(__doc__)
