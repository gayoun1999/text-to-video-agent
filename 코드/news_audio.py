"""뉴스한컷 오디오 합성: 음성(타입캐스트) + 효과음 + BGM(음성 구간에서 자동으로 줄임) → wav, 그리고 영상에 붙이기.
 사용:  python render_news2.py audio out.wav      (음성 파일이 있으면 진짜, 없으면 효과음+BGM만)
        python news_audio.py mux 영상.mp4 오디오.wav 결과.mp4
 폴더:  효과음/  (파일 이름 그대로 사용)   BGM/ (mp3·wav·m4a 아무거나, 첫 번째 파일 사용)
"""
import os, sys, glob, subprocess
import numpy as np
SR = 44100; HERE = os.path.dirname(os.path.abspath(__file__))
SFX_DIR, BGM_DIR = os.path.join(HERE, '효과음'), os.path.join(HERE, 'BGM')
# 효과음 규칙 (바꾸고 싶으면 여기만 고치면 됨)
RULES = dict(icon=('효과음_뾰롱.wav', -14, 0.7),      # 아이콘 등장: (파일, 음량 dB, 길이 상한 초)
             count=('효과음_숫자올라가기.wav', -14, 1.5),  # 숫자 카운트업 시작 (돌림판 틱). 카운트업 시간(1.1초)에 맞춰 자동으로 늘임/줄임
             scene=('효과음_장면전환.wav', -15, 0.7)) # 장면 전환: 짧은 훅 소리 (2번째 장면부터)
SFX_ON = True
SFX_KINDS = {'scene', 'count'}   # 쓸 효과음 종류. 지금: 장면 전환 + 숫자 카운트업 (아이콘은 꺼 둠)
COUNT_DUR = 1.1          # render_news2.py COUNTL 의 dur 와 같게
BGM_DB, BGM_DUCK_DB = -12, -17                        # BGM 기본 / 음성 구간 음량 (실제 음성 -12.5dBFS 기준, 말하는 동안 BGM 이 음성보다 약 19dB 낮게)

def load(path, tempo=1.0):
    raw = subprocess.run(['ffmpeg','-v','error','-i',path]+(['-af',f'atempo={tempo}'] if tempo != 1.0 else [])+['-f','f32le','-ac','1','-ar',str(SR),'-'], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32).copy()
def db(x): return 10**(x/20)
def put(buf, sig, t, g=1.0):
    i = int(t*SR); 
    if i < 0 or i >= len(buf): return
    sig = sig[:len(buf)-i]; buf[i:i+len(sig)] += sig*g
def whoosh(dur=0.35):
    n = int(dur*SR); x = np.random.RandomState(1).randn(n).astype(np.float32); y = np.zeros(n, np.float32); a = 0.0
    for k in range(n):                                   # 위로 올라가는 필터 노이즈
        c = 0.02 + 0.5*(k/n)**2; a += c*(x[k]-a); y[k] = a
    e = np.sin(np.pi*np.linspace(0, 1, n))**2; return y*e*3
def events(S, starts):
    ev = []                                              # (시각, 종류)
    if not SFX_ON: return ev
    for k, (d, items) in enumerate(S):
        if k > 0: ev.append((starts[k], 'scene'))
        for it in items:
            if 'icon' not in SFX_KINDS and 'count' not in SFX_KINDS: continue
            if it.get('icon_'): ev.append((starts[k]+it['t0'], 'icon'))
            elif it['kind'] in ('count', 'countl'): ev.append((starts[k]+it['t0'], 'count'))
    ev.sort(); out = []
    for t, kd in ev:
        if out and t-out[-1][0] < 0.12 and kd == out[-1][1]: continue
        out.append((t, kd))
    return out
def build(S, META, out_wav):
    starts = [sum(s[0] for s in S[:i]) for i in range(len(S))]; total = sum(s[0] for s in S)
    n = int((total+0.5)*SR); voice = np.zeros(n, np.float32); sfx = np.zeros(n, np.float32); bgm = np.zeros(n, np.float32)
    nv = 0
    for k, m in enumerate(META):                         # 음성: 진짜 wav 가 있는 장면만
        if m['wav']: put(voice, load(m['wav']), starts[k]+m['tm'].lead); nv += 1
    cache = {}
    for t, kd in events(S, starts):
        if kd not in SFX_KINDS: continue
        f, g, mx = RULES[kd]; p = os.path.join(SFX_DIR, f)
        if not os.path.exists(p): continue
        if kd == 'scene': t -= 0.05                      # 화면이 넘어가기 직전부터
        if f not in cache: cache[f] = load(p, 1.4/COUNT_DUR if kd == 'count' else 1.0)[:int(mx*SR)]
        s = cache[f].copy(); fo = min(len(s), int(0.1*SR)); s[-fo:] *= np.linspace(1, 0, fo); put(sfx, s, t, db(g))
    files = sorted(sum([glob.glob(os.path.join(BGM_DIR, e)) for e in ('*.mp3','*.wav','*.m4a','*.flac')], []))
    if files:
        b = load(files[0]); b = np.tile(b, int(np.ceil(n/len(b)))+1)[:n]
        env = np.convolve(np.abs(voice), np.ones(int(0.3*SR))/int(0.3*SR), 'same') > 0.01          # 음성이 나오는 구간
        gain = np.where(env, db(BGM_DUCK_DB), db(BGM_DB)).astype(np.float32)
        gain = np.convolve(gain, np.ones(int(0.25*SR))/int(0.25*SR), 'same')                          # 0.25초에 걸쳐 부드럽게 오르내림
        fo = int(1.5*SR); gain[-fo:] *= np.linspace(1, 0, fo)      # 시작 페이드인 없음, 끝에서만 1.5초 페이드아웃
        bgm = b*gain; print('BGM:', os.path.basename(files[0]))
    else: print('BGM 폴더가 비어 있어서 BGM 없이 만듦 →', BGM_DIR)
    mix = voice + sfx + bgm; pk = np.abs(mix).max()
    if pk > 0.95: mix *= 0.95/pk
    pcm = (mix*32767).astype('<i2'); import wave
    with wave.open(out_wav, 'wb') as w: w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR); w.writeframes(pcm.tobytes())
    print(f'오디오 {total:.1f}초 | 음성 장면 {nv}/{len(META)} | 효과음 {len(events(S, starts))}개 →', out_wav)
def mux(video, audio, out):
    subprocess.run(['ffmpeg','-y','-loglevel','error','-i',video,'-i',audio,'-c:v','copy','-c:a','aac','-b:a','192k','-shortest',out], check=True); print('완성:', out)
if __name__ == '__main__' and sys.argv[1] == 'mux': mux(*sys.argv[2:5])
