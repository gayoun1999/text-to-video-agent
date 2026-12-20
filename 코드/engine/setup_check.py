"""이 컴퓨터에서 뉴스한컷 영상을 만들 준비가 됐는지 확인한다. 아무것도 만들거나 바꾸지 않는다. API 키 값은 보여 주지 않는다.
  python 코드/engine/run.py --check"""
import os, re, sys, json, glob, shutil
HERE = os.path.dirname(os.path.abspath(__file__)); CODE = os.path.dirname(HERE); ROOT = os.path.dirname(CODE)
PY_MIN = (3, 10)


def requirements():
    """requirements.txt → [(패키지 이름, 최소 버전 또는 "", 설명)]"""
    p = os.path.join(ROOT, 'requirements.txt'); out = []
    for line in open(p, encoding='utf-8') if os.path.exists(p) else []:
        body, _, note = line.partition('#')
        m = re.match(r'\s*([A-Za-z0-9_.\-]+)\s*(?:>=\s*([0-9.]+))?', body)
        if m and body.strip(): out.append((m.group(1), m.group(2) or '', note.strip()))
    return out


def installed_version(name):
    from importlib import metadata
    try: return metadata.version(name)
    except metadata.PackageNotFoundError: return None


def version_tuple(v): return tuple(int(x) for x in re.findall(r'\d+', v)[:3])


def main():
    bad = []

    def row(ok, name, detail='', fix=''):
        print(f"  {'✔' if ok else '✘'} {name}" + (f'  ({detail})' if detail else ''))
        if not ok: bad.append(f'{name}: {fix}')
        return ok

    print('\n[프로그램]')
    v = sys.version_info
    row(v >= PY_MIN, '파이썬', f'{v.major}.{v.minor}.{v.micro}', f'파이썬 {PY_MIN[0]}.{PY_MIN[1]} 이상을 설치해 주세요 (python.org)')
    reqs = requirements()
    if not reqs: row(False, 'requirements.txt', '', '뉴스한컷 폴더에 requirements.txt 가 있어야 해요 (폴더를 통째로 다시 옮겨 주세요)')
    libs = True
    for name, need, why in reqs:
        have = installed_version(name); fix = '뉴스한컷 폴더의 명령창에서 python -m pip install -r requirements.txt'
        if have is None and '선택' in why: print(f'  – {name} 없음 ({why})'); continue
        if have is None: ok = row(False, name, '없음' + (f' — {why}' if why else ''), fix)
        elif need and version_tuple(have) < version_tuple(need): ok = row(False, name, f'{have} — {need} 이상 필요', fix.replace('install -r', 'install --upgrade -r'))
        else: ok = row(True, name, have)
        if name.lower() in ('pillow', 'numpy') and not ok: libs = False
    for exe in ('ffmpeg', 'ffprobe'):
        p = shutil.which(exe)
        row(bool(p), exe, p or '', 'ffmpeg 를 설치해 주세요 (명령창에서 winget install Gyan.FFmpeg 후 명령창을 다시 열기)')

    print('\n[폴더와 파일]  ' + ROOT)
    must = {'코드/render_news.py': '렌더 코드', '코드/render_news2.py': '렌더 코드', '코드/news_audio.py': '소리 합성',
            '자산/로고_뉴스한컷.png': '로고', 'tts_tool/make_voice.py': '음성 프로그램', 'tts_tool/config.json': '음성 설정'}
    for f, what in must.items():
        row(os.path.exists(os.path.join(ROOT, f)), f, what, '뉴스한컷 폴더를 통째로 다시 옮겨 주세요 (파일 이름이 바뀌면 못 찾아요)')
    for f in ('NotoSansCJK-Black.ttc', 'NotoSansCJK-Bold.ttc', 'NotoSansCJK-Light.ttc'):
        row(os.path.exists(os.path.join(CODE, '폰트', f)), '폰트 ' + f, '', '코드/폰트 폴더에 이 글꼴을 넣어 주세요')
    icons = glob.glob(os.path.join(ROOT, '자산', '아이콘_전체', '*.png'))
    row(len(icons) > 0, '아이콘', f'{len(icons)}개', '자산/아이콘_전체 폴더에 아이콘 PNG 를 넣어 주세요')
    sys.path.insert(0, CODE)
    try:
        import news_audio
        for kd in sorted(news_audio.SFX_KINDS):
            f = news_audio.RULES[kd][0]
            row(os.path.exists(os.path.join(news_audio.SFX_DIR, f)), '효과음 ' + f, '', '코드/효과음 폴더에 이 파일을 넣어 주세요 (이름 그대로)')
        bgm = sorted(sum([glob.glob(os.path.join(news_audio.BGM_DIR, e)) for e in ('*.mp3', '*.wav', '*.m4a', '*.flac')], []))
        row(bool(bgm), 'BGM', os.path.basename(bgm[0]) if bgm else '', '코드/BGM 폴더에 BGM 파일을 넣어 주세요 (지금 규칙: Steady_Groove.wav)')
    except Exception as e:
        row(False, 'news_audio', str(e), 'pillow·numpy 설치 뒤 다시 확인해 주세요')
    designs = glob.glob(os.path.join(ROOT, '설계', '*.json'))
    for p in designs:                                      # 설계 JSON 이 쓰는 아이콘이 다 있는지
        try: plan = json.load(open(p, encoding='utf-8'))
        except Exception as e: row(False, os.path.basename(p), f'JSON 을 읽을 수 없음: {e}', '쉼표·따옴표를 확인해 주세요'); continue
        sys.path.insert(0, HERE); from checks import icon_names
        names = {n for sc in plan.get('scenes', []) for n in icon_names(sc)}
        miss = [n for n in sorted(names) if not os.path.exists(os.path.join(ROOT, '자산', '아이콘_전체', n + '.png'))]
        row(not miss, f'설계/{os.path.basename(p)} 아이콘 {len(names)}개', '없는 파일: ' + ', '.join(miss) if miss else '', '자산/아이콘_전체 에 넣거나 JSON 의 아이콘 이름을 고쳐 주세요')

    print('\n[API 키]  (값은 보여 주지 않아요)')
    env = os.path.join(ROOT, 'tts_tool', '.env'); text = open(env, encoding='utf-8-sig').read() if os.path.exists(env) else ''
    row(bool(re.search(r'^\s*TYPECAST_API_KEY\s*=\s*\S+', text, re.M)), '타입캐스트 API 키', 'tts_tool/.env',
        'tts_tool/.env 파일에 TYPECAST_API_KEY=발급받은키 를 넣어 주세요 (음성 만들 때 필요)')
    if re.search(r'^\s*ANTHROPIC_API_KEY\s*=\s*\S+', text, re.M): row(True, '클로드 API 키', 'tts_tool/.env')
    else: print('  – 클로드 API 키 아직 없음 (기사 → 장면 설계 자동화 때 tts_tool/.env 에 ANTHROPIC_API_KEY=키 한 줄)')

    if bad:
        print(f'\n준비가 안 된 것 {len(bad)}개:'); [print('  · ' + b) for b in bad]; raise SystemExit(1)
    print('\n모두 준비됐어요. 예: python 코드/engine/run.py 최저임금')


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8'); main()
