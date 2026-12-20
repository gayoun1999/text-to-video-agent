"""평가 회차 동결 매니페스트 — 동결한 순간의 엔진·규칙·설정·평가 기사의 지문(sha256)을 한 파일에 남긴다

  python 코드/engine/manifest.py            매니페스트 만들기 → 기록/동결_매니페스트.json (+ 평가 기사 본문 스냅샷 기록/평가기사_스냅샷/)
  python 코드/engine/manifest.py --verify   지금 파일들이 매니페스트와 같은지 확인 (다르면 무엇이 바뀌었는지)

동결 스위치(학습 규칙 등록·빼기 막기)는 feedback.py --freeze 가 켠다. 이 파일은 '무엇을 동결했나' 의 증거다.
"""
import datetime, glob, hashlib, json, os, re, sys
sys.stdout.reconfigure(encoding='utf-8', line_buffering=True)
import build as B
import ai as AI
import plan as P
import rulever as RV

ROOT = B.ROOT
OUT = os.path.join(ROOT, '기록', '동결_매니페스트.json')
SNAP = os.path.join(ROOT, '기록', '평가기사_스냅샷')
ARTICLES = os.path.join(ROOT, '문서', '평가회차_기사목록.md')

FILES = {   # 이름 → 경로 (ROOT 기준). 영상을 만드는 데 영향을 주는 것 전부
    '엔진': ['코드/engine/' + f for f in ('plan.py', 'ai.py', 'factcheck.py', 'checks.py', 'build.py', 'layouts.py', 'run.py',
                                        'feedback.py', 'rulever.py', 'refs.py', 'blind.py', 'manifest.py')]
           + ['코드/render_news2.py', '코드/render_news.py', '코드/news_audio.py', 'tts_tool/make_voice.py'],
    '규칙': ['문서/스타일_규칙_v2.md', '문서/학습_규칙.md', '코드/engine/규칙/학습규칙.json', '코드/engine/규칙/화면값.json',
           '코드/engine/규칙/후킹_레퍼런스.json', '코드/engine/지시문/장면설계.md'],
    '음성': ['tts_tool/config.json', 'tts_tool/발음사전.txt', 'tts_tool/발음_주의.txt'],
    'UI': ['코드/ui/server.py', '코드/ui/index.html'],
}


def sha(path):
    with open(path, 'rb') as f: return hashlib.sha256(f.read()).hexdigest()


def sha_text(s): return hashlib.sha256(s.encode('utf-8')).hexdigest()


def files_now():
    out = {}
    for group, paths in FILES.items():
        for p in paths:
            fp = os.path.join(ROOT, p)
            out[p] = {'묶음': group, 'sha256': sha(fp) if os.path.exists(fp) else '없음'}
    return out


def folder_hash(pattern):
    """폴더 안 파일 이름+내용 전체의 지문 (아이콘·예시 설계)"""
    h = hashlib.sha256(); names = sorted(glob.glob(pattern))
    for n in names: h.update(os.path.basename(n).encode('utf-8')); h.update(open(n, 'rb').read())
    return {'개수': len(names), 'sha256': h.hexdigest()}


def articles():
    """평가회차_기사목록.md 의 표 → [(번호, 링크)]"""
    rows = []
    for l in open(ARTICLES, encoding='utf-8'):
        m = re.match(r'^\| ([SE]\d) \|.*\| (https?://\S+) \|\s*$', l.strip())
        if m: rows.append((m.group(1), m.group(2)))
    return rows


def snapshot_articles():
    sys.path.insert(0, os.path.join(ROOT, '코드', 'ui'))
    import server
    os.makedirs(SNAP, exist_ok=True); out = {}
    for no, url in articles():
        try:
            r = server.fetch_article(url); text = r if isinstance(r, str) else (r.get('text') or r.get('body') or '')
            title = r.get('title', '') if isinstance(r, dict) else ''
            open(os.path.join(SNAP, f'{no}.txt'), 'w', encoding='utf-8').write(f'{title}\n{url}\n\n{text}')
            out[no] = {'링크': url, '제목': title, '본문_글자': len(text), '본문_sha256': sha_text(text)}
            print(f'  {no} {len(text):,}자 {title[:40]}')
        except Exception as e:
            out[no] = {'링크': url, '오류': f'{type(e).__name__}: {e}'}; print(f'  {no} ✘ {e}')
    return out


def build():
    v = RV.rules_version()
    m = {'만든_시각': datetime.datetime.now().isoformat(timespec='seconds'),
         '규칙_버전': v, '규칙_버전_이름': RV.label(v),
         '모델': {'설계': AI.MODEL, '검사': AI.CHECK_MODEL, '호출_설정': {'effort': 'high', 'max_tokens': 64000, '출력': 'json_schema', 'cache': 'ephemeral'},
                '자동_수정_최대': P.MAX_FIX, '전부LLM_스키마_재요청_최대': P.ALL_MAX_RETRY},
         '목소리': json.load(open(os.path.join(ROOT, 'tts_tool', 'config.json'), encoding='utf-8')).get('type_voices'),
         '오퍼스_예시_영상': {n: sha(os.path.join(B.DESIGN_DIR, n + '.json')) for n in P.DEV_EXAMPLES},
         '시스템_프롬프트_sha256': {'선택적': sha_text(P.system_prompt()[0]['text']), '전부LLM': sha_text(P.all_llm_system()[0]['text'])},
         '스키마_sha256': {'선택적_화면': sha_text(json.dumps(P.schema(), ensure_ascii=False, sort_keys=True)),
                        '전부LLM': sha_text(json.dumps(P.all_schema(), ensure_ascii=False, sort_keys=True))},
         '아이콘': folder_hash(os.path.join(ROOT, '자산', '아이콘_전체', '*.png')),
         '파일': files_now()}
    print('평가 기사 본문 스냅샷:'); m['평가_기사'] = snapshot_articles()
    json.dump(m, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print(f"✔ 매니페스트: {os.path.relpath(OUT, ROOT)} · {m['규칙_버전_이름']} · 파일 {len(m['파일'])}개 · 아이콘 {m['아이콘']['개수']}개 · 기사 {len(m['평가_기사'])}편")


def verify():
    if not os.path.exists(OUT): raise SystemExit('매니페스트가 없어요. 먼저 만들어 주세요.')
    m = json.load(open(OUT, encoding='utf-8')); bad = []
    for p, x in files_now().items():
        old = m['파일'].get(p, {}).get('sha256')
        if old != x['sha256']: bad.append(f"[{x['묶음']}] {p}")
    for key, now in (('아이콘', folder_hash(os.path.join(ROOT, '자산', '아이콘_전체', '*.png'))),):
        if m[key]['sha256'] != now['sha256']: bad.append(f'{key} 폴더 ({m[key]["개수"]} → {now["개수"]}개)')
    sp = {'선택적': sha_text(P.system_prompt()[0]['text']), '전부LLM': sha_text(P.all_llm_system()[0]['text'])}
    for k, h in sp.items():
        if m['시스템_프롬프트_sha256'][k] != h: bad.append(f'시스템 프롬프트 ({k})')
    print(f"동결 매니페스트 {m['만든_시각']} · {m['규칙_버전_이름']}")
    if not bad: print('✔ 모두 같아요 (동결 뒤 바뀐 것 없음)')
    else:
        print(f'✘ 바뀐 것 {len(bad)}개:'); [print('  ', b) for b in bad]
        if all(b.startswith('[UI]') for b in bad): print('  (UI 화면 파일만 바뀜 — 영상 만드는 방식에는 영향 없음)')
    return not bad


if __name__ == '__main__':
    sys.exit(0 if verify() else 1) if '--verify' in sys.argv else build()
