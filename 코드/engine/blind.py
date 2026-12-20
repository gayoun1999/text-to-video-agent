"""블라인드 테스트용 사본: 같은 기사를 두 조건으로 만든 최신 영상 2개를 조건 표시 없는 이름으로 복사한다.

  python 코드/engine/blind.py 이름
    영상/뉴스한컷_{이름}_selective_v*.mp4 (최신) + 영상/뉴스한컷_{이름}_all_llm_v*.mp4 (최신)
    → 영상/블라인드/{이름}_A.mp4, {이름}_B.mp4  (A·B 는 무작위)
    매핑표: 기록/블라인드_매핑표.json (영상 폴더와 따로 — 평가하는 사람에게 보내지 않는다)
  원본은 지우거나 바꾸지 않는다. 같은 이름의 사본이 있으면 {이름}_2_A.mp4 처럼 번호를 붙인다.
"""
import datetime, glob, json, os, random, re, shutil, sys
sys.stdout.reconfigure(encoding='utf-8', line_buffering=True)
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(os.path.dirname(HERE))
VIDEO, OUT = os.path.join(ROOT, '영상'), os.path.join(ROOT, '영상', '블라인드')
MAP = os.path.join(ROOT, '기록', '블라인드_매핑표.json')


def latest(name, cond):
    vs = glob.glob(os.path.join(VIDEO, f'뉴스한컷_{name}_{cond}_v*.mp4'))
    return max(vs, key=lambda p: int(re.search(r'_v(\d+)\.mp4$', p).group(1))) if vs else None


def make(name):
    a, b = latest(name, 'selective'), latest(name, 'all_llm')
    if not a or not b: raise SystemExit(f"두 조건의 영상이 모두 있어야 해요 (selective: {'있음' if a else '없음'}, all_llm: {'있음' if b else '없음'})")
    os.makedirs(OUT, exist_ok=True)
    tag, n = name, 1
    while os.path.exists(os.path.join(OUT, f'{tag}_A.mp4')): n += 1; tag = f'{name}_{n}'
    pair = [('selective', a), ('all_llm', b)]; random.shuffle(pair)
    rows = []
    for letter, (cond, src) in zip('AB', pair):
        dst = os.path.join(OUT, f'{tag}_{letter}.mp4'); shutil.copy2(src, dst)
        rows.append({'사본': os.path.relpath(dst, ROOT).replace('\\', '/'), '조건': cond, '원본': os.path.relpath(src, ROOT).replace('\\', '/')})
    try: m = json.load(open(MAP, encoding='utf-8'))
    except (OSError, ValueError): m = {'설명': '블라인드 사본 ↔ 조건. 평가가 끝날 때까지 평가자에게 보여 주지 않는다.', '목록': []}
    m['목록'].append({'시각': datetime.datetime.now().isoformat(timespec='seconds'), '영상': name, '묶음': tag, '사본': rows})
    os.makedirs(os.path.dirname(MAP), exist_ok=True); json.dump(m, open(MAP, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print(f"✔ 블라인드 사본: {', '.join(r['사본'] for r in rows)}\n  매핑표: {os.path.relpath(MAP, ROOT)}")
    return rows


if __name__ == '__main__':
    if len(sys.argv) < 2: raise SystemExit(__doc__)
    make(sys.argv[1])
