"""뉴스한컷 엔진: 설계 JSON 하나로 대본 → 음성 → 장면 분할 → 렌더 → 합성까지.
  순서 (plan.py 참고): plan.py 이름 대본 → run.py 이름 --voice → plan.py 이름 화면 → run.py 이름
  설계가 아직 대본 단계(화면 없음)면 --voice 는 음성만 만들고 멈춘다.

  python 코드/engine/run.py --check                 이 컴퓨터에 필요한 게 다 있는지 확인 (아무것도 만들지 않음)
  python 코드/engine/run.py 최저임금                 미리보기: 음성이 대본과 같으면 그 음성으로, 다르거나 없으면 가짜 타이밍으로 (크레딧 0)
  python 코드/engine/run.py 최저임금 --voice         대본이 바뀌었을 때만 타입캐스트로 음성을 새로 만든다 (크레딧 사용, 확인을 받음)
  python 코드/engine/run.py 최저임금 --voice --yes   확인 없이 (글자 수 = 크레딧은 그대로 보여 줌)
  python 코드/engine/run.py 최저임금 --check         규칙 검사만
  python 코드/engine/run.py 최저임금 --still 3       3장면 완성 화면 PNG

  '최저임금' 자리에는 설계/최저임금.json 경로를 써도 된다.
  결과: 영상/뉴스한컷_{이름}_v{번호}.mp4 (같은 이름이 있으면 번호를 올린다. 덮어쓰지 않음)
        음성이 없거나 대본과 다르면 영상/미리보기/뉴스한컷_{이름}_미리보기_v{번호}.mp4 (소리 없음)
"""
import json, os, sys, shutil, tempfile, datetime, subprocess
sys.stdout.reconfigure(encoding='utf-8', line_buffering=True)
import build as B
import checks as C
RN = B.RN
OUT_DIR = os.path.join(B.ROOT, '영상')


def next_path(folder, stem):
    os.makedirs(folder, exist_ok=True); n = 1
    while os.path.exists(os.path.join(folder, f'{stem}_v{n}.mp4')): n += 1
    return os.path.join(folder, f'{stem}_v{n}.mp4')


def render_video(S, date, out_mp4):
    """render_news2.main 의 video 와 같은 방식. 자막 영역에 글자가 없는 프레임 수를 돌려준다 (규칙 6: 공백 프레임 없음)"""
    starts = [sum(s[0] for s in S[:i]) for i in range(len(S))]; bg = RN.background(date); total = sum(s[0] for s in S)
    p = subprocess.Popen(['ffmpeg', '-y', '-loglevel', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{RN.W}x{RN.H}', '-r', str(RN.FPS), '-i', '-',
                          '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '18', '-pix_fmt', 'yuv420p', out_mp4], stdin=subprocess.PIPE)
    gaps, n_all = [], int(total * RN.FPS)
    for n in range(n_all):
        fr = RN.compose(S, bg, starts, n / RN.FPS)
        if fr.crop((80, 1410, 1000, 1540)).convert('L').getextrema()[1] < 200: gaps.append(n)
        p.stdin.write(fr.tobytes())
        if n % 150 == 0: print(f'   그리는 중 {n}/{n_all} 프레임', flush=True)
    p.stdin.close(); p.wait()
    return gaps


def make_voice(plan, yes=False):
    """대본 파일을 쓰고 타입캐스트로 통짜 음성을 만든다. 이미 같은 대본의 음성이 있으면 부르지 않는다"""
    print('\n[진행] 3 AI 음성 생성', flush=True)
    st, meta, why = C.voice_state(plan)
    if st == '같음':
        print('음성: 이미 지금 대본과 같은 음성이 있어요 → 크레딧을 쓰지 않았어요\n[크레딧] 0\n[음성건너뜀]'); return True
    sys.path.insert(0, os.path.join(B.ROOT, 'tts_tool')); import make_voice as MV
    text = B.script_text(plan); script = os.path.join(B.SCRIPT_DIR, plan['voice'] + '.txt')
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    pron = MV.load_pron_dict(); tts = []
    for l in lines:
        for a, b in pron: l = l.replace(a, b)
        tts.append(l)
    credits = len(' '.join(tts))
    print(f"음성: {why}\n  → 타입캐스트로 새로 만들어요: {plan['voice']} ({len(lines)}줄, 약 {credits}크레딧)")
    if not yes:
        try: ans = input('  진행할까요? (y/n) ').strip().lower()
        except EOFError: ans = ''
        if ans not in ('y', 'yes', 'ㅛ'): print('  음성을 만들지 않았어요.'); return False
    key = MV.load_env()
    if not key: raise SystemExit('tts_tool/.env 에 TYPECAST_API_KEY 가 없어요.')
    # 덮어쓰기 전에 지금 대본·음성을 보관 (지우지 않는다)
    keep = os.path.join(B.ROOT, 'tts_tool', 'output', '_이전', datetime.datetime.now().strftime('%Y%m%d_%H%M%S'))
    olds = [script] + [os.path.join(B.ROOT, 'tts_tool', 'output', plan['voice'] + e) for e in ('.wav', '.srt', '_timestamps.json')]
    if any(os.path.exists(f) for f in olds):
        os.makedirs(keep, exist_ok=True)
        for f in olds:
            if os.path.exists(f): shutil.copy2(f, keep)
        print(f'  지금 대본·음성을 보관했어요 → {os.path.relpath(keep, B.ROOT)}')
    os.makedirs(B.SCRIPT_DIR, exist_ok=True); open(script, 'w', encoding='utf-8').write(text)
    cfg, vt, v = voice_cfg(plan)
    print(f"  목소리: {v.get('name') or cfg['voice_id']} ({vt or '기본'}{' — 사람이 고름' if plan.get('voice_type') else ' — 유형에 맞춰'}, {cfg.get('emotion_preset')} {cfg.get('emotion_intensity')})")
    MV.process(script, key, cfg, pron, False, out_name=plan['voice'], out_dir='output')
    j = os.path.join(B.ROOT, 'tts_tool', 'output', plan['voice'] + '_timestamps.json')     # 어떤 목소리로 만들었는지 남긴다 (목소리가 바뀌면 다시 만들게)
    try:
        m = json.load(open(j, encoding='utf-8')); m.update(voice_id=cfg['voice_id'], voice_name=v.get('name', ''), voice_type=vt or '')
        json.dump(m, open(j, 'w', encoding='utf-8'), ensure_ascii=False)
    except (OSError, ValueError): pass
    print(f'[크레딧] {credits}')
    return True


voice_cfg = C.voice_cfg   # 유형별 목소리 (checks.voice_cfg)


T0 = datetime.datetime.now()
def took(): return f'  (시작부터 {(datetime.datetime.now() - T0).total_seconds():.0f}초)'


def stem_of(name, cond):
    """영상 파일 이름: 조건을 붙인다 (뉴스한컷_{이름}_selective_v1 / 뉴스한컷_{이름}_all_llm_v1). 조건을 안 주면 예전 이름 그대로"""
    if not cond: return f'뉴스한컷_{name}'
    return f'뉴스한컷_{name}' + ('' if name.endswith('_' + cond) else '_' + cond)


def main():
    args = sys.argv[1:]; flags = {a for a in args if a.startswith('--')}; names = [a for a in args if not a.startswith('--')]
    if '--still' in flags:
        i = args.index('--still'); still = int(args[i + 1]); names = [a for a in names if a != args[i + 1]]
    cond = None
    if '--condition' in flags:
        i = args.index('--condition'); cond = args[i + 1] if i + 1 < len(args) else ''
        names = [a for j, a in enumerate(args) if not a.startswith('--') and j != i + 1 and not ('--still' in flags and j == args.index('--still') + 1)]
        if cond not in ('selective', 'all_llm'): raise SystemExit('--condition 은 selective 또는 all_llm')
    if not names:
        if '--check' in flags: import setup_check; return setup_check.main()
        raise SystemExit(__doc__)
    plan = B.load(names[0]); name = plan['name']
    cond = cond or (plan.get('condition') if plan.get('condition') == 'all_llm' else None)
    if cond == 'all_llm':                                             # 전부 LLM: 검사기는 기록만, 렌더할 수 있으면 렌더하고 못 하면 '실패'
        try: return main_all_llm(plan, flags)
        except SystemExit: raise
        except Exception as e:
            print(f'\n✘ 렌더 실패: {type(e).__name__}: {e}\n[렌더실패] {type(e).__name__}: {str(e)[:200]}'); sys.exit(1)
    print(f"━━ {name} ({os.path.relpath(plan['_path'], B.ROOT)}) ━━")
    if all('layout' not in sc for sc in plan['scenes']):              # 대본 단계: 화면 설계 전 → 음성만
        from plan import HUMAN_SOFT   # 말투 규칙은 plan.py(대본 단계)가 관문 — AI 대본은 거기서 이미 고쳤고, 사람이 고친 말투는 주의만이라 여기서 다시 막지 않는다 (2026-11-29)
        res = [(C.WARN, w, m + ' (말투 — plan.py 대본 단계에서 확인함)') if lv == C.ERR and m.startswith(HUMAN_SOFT) else (lv, w, m) for lv, w, m in C.script_rules(plan)]
        if not C.report(res, '대본 검사'): print('\n오류를 고친 뒤 다시 실행해 주세요.'); sys.exit(1)
        if '--voice' not in flags:
            print(f'\n대본 단계예요 (화면 설계 전). 음성 먼저: python 코드/engine/run.py {name} --voice'); return
        if make_voice(plan, yes='--yes' in flags):
            print('음성 단계 끝' + took())
            print(f'\n다음: 음성 타이밍에 맞춰 화면 설계 → python 코드/engine/plan.py {name} 화면')
        return
    from plan import HUMAN_SOFT   # 대본 말투 규칙은 plan.py 대본 단계가 관문 — 녹음된 낭독문을 렌더 단계에서 다시 막지 않는다 (2026-11-29)
    pre = [(C.WARN, w, m + ' (말투 — 대본 단계에서 확인함)') if lv == C.ERR and m.startswith(HUMAN_SOFT) else (lv, w, m) for lv, w, m in C.before(plan)]
    if not C.report(pre, '장면 설계 검사'): print('\n오류를 고친 뒤 다시 실행해 주세요. (영상은 만들지 않았어요)'); sys.exit(1)

    if '--voice' in flags: make_voice(plan, yes='--yes' in flags); print('음성 단계 끝' + took())
    st, _, why = C.voice_state(plan)
    if st == '같음':
        B.scenes(plan); RN.split_voice()                       # 통짜 음성 → 장면별 (크레딧 없음)
        real = True
    else:
        print(f'\n음성: {why}\n  → 가짜 타이밍으로 미리보기를 만들어요 (소리 없음). 음성을 만들려면 --voice')
        os.environ['NEWS_MOCK'] = '1'; real = False
    S = B.scenes(plan)
    res = C.after(plan, S, voice=real); ok = C.report(res, '화면·음성 검사')
    print(f"[화면검사] 오류 {sum(1 for r in res if r[0] == C.ERR)} 주의 {sum(1 for r in res if r[0] == C.WARN)}")   # UI 실행 기록용
    total = sum(d for d, _ in S)
    if '--check' in flags: return
    if '--still' in flags:
        starts = [sum(s[0] for s in S[:i]) for i in range(len(S))]; k = still - 1
        p = os.path.join(OUT_DIR, '미리보기', f'뉴스한컷_{name}_{still}장면.png'); os.makedirs(os.path.dirname(p), exist_ok=True)
        RN.compose(S, RN.background(plan.get('date')), starts, starts[k] + S[k][0] - 0.05).save(p); print('완성 화면 →', p); return

    tmp = tempfile.mkdtemp(prefix='뉴스한컷_')
    try:
        print(f'\n[진행] 6 렌더링 중\n렌더: {len(S)}장면, {total:.1f}초')
        print('렌더 시작' + took())
        silent = os.path.join(tmp, 'video.mp4'); gaps = render_video(S, plan.get('date'), silent)
        print('렌더 끝' + took())
        if gaps: print(f'  ✘ 자막이 없는 프레임 {len(gaps)}개: {gaps[:10]} (규칙 6)'); ok = False
        if real:
            import news_audio
            wav = os.path.join(tmp, 'audio.wav'); news_audio.build(S, RN.META, wav)
            out = next_path(OUT_DIR, stem_of(name, cond)); news_audio.mux(silent, wav, out)
        else:
            out = next_path(os.path.join(OUT_DIR, '미리보기'), f'뉴스한컷_{name}_미리보기'); shutil.copy2(silent, out)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"\n{'✔' if ok else '△'} 완성: {os.path.relpath(out, B.ROOT)} ({total:.1f}초){'' if ok else ' — 위 검사 결과를 확인해 주세요'}" + took())
    if real: print(f'[완성] {os.path.relpath(out, B.ROOT)} | {total:.1f}\n[진행] 7 생성 완료')     # UI 실행 기록용 (영상 경로 | 길이 초)
    return out


def main_all_llm(plan, flags):
    """전부 LLM 조건: 설계 검사를 '막는 문'으로 쓰지 않는다 (결과만 기록). 음성 → 장면 → 렌더 → 합성. 중간에 깨지면 바깥에서 '렌더 실패'"""
    name = plan['name']
    print(f"━━ {name} (전부 LLM) ━━")
    try: pre = C.before(plan)
    except Exception as e: pre = [(C.ERR, '전체', f'검사기가 이 설계를 읽지 못함: {type(e).__name__}: {e}')]
    C.report(pre, '장면 설계 검사 (전부 LLM — 기록만, 막지 않음)')
    print(f"[설계검사] 오류 {sum(1 for r in pre if r[0] == C.ERR)} 주의 {sum(1 for r in pre if r[0] == C.WARN)}")
    if '--voice' in flags:
        if not make_voice(plan, yes='--yes' in flags): return
        print('음성 단계 끝' + took())
    st, _, why = C.voice_state(plan)
    if st != '같음': raise SystemExit(f'음성이 없어 최종 영상을 만들 수 없어요 ({why}). --voice 를 붙여 주세요.')
    B.scenes(plan); RN.split_voice(); S = B.scenes(plan)
    res = C.after(plan, S, voice=True); C.report(res, '화면·음성 검사 (기록만)')
    print(f"[화면검사] 오류 {sum(1 for r in res if r[0] == C.ERR)} 주의 {sum(1 for r in res if r[0] == C.WARN)}")
    total = sum(d for d, _ in S); tmp = tempfile.mkdtemp(prefix='뉴스한컷_')
    try:
        print(f'\n[진행] 6 렌더링 중\n렌더: {len(S)}장면, {total:.1f}초')
        silent = os.path.join(tmp, 'video.mp4'); gaps = render_video(S, plan.get('date'), silent)
        if gaps: print(f'  △ 자막이 없는 프레임 {len(gaps)}개 (기록만)')
        import news_audio
        wav = os.path.join(tmp, 'audio.wav'); news_audio.build(S, RN.META, wav)
        out = next_path(OUT_DIR, stem_of(name, 'all_llm')); news_audio.mux(silent, wav, out)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"\n✔ 완성: {os.path.relpath(out, B.ROOT)} ({total:.1f}초)" + took())
    print(f'[완성] {os.path.relpath(out, B.ROOT)} | {total:.1f}\n[진행] 7 생성 완료')
    return out


if __name__ == '__main__':
    main()
