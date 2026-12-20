"""뉴스한컷 렌더러 v0.3 — 모던 에디토리얼 틀 + 로고 + 2개 기사 종합 8장면.  python3 render_news2.py video out.mp4 | still 초 out.png"""
import json, os, re, subprocess, sys, datetime
from PIL import Image, ImageDraw
HERE = os.path.dirname(os.path.abspath(__file__))
from render_news import txt, icon, font, FB, FM, FS, W, H, FPS, WHITE, SUB, RED, YELLOW, GRAY, I, draw_items, ease_out, SUB_
FL = os.path.join(HERE,'폰트','NotoSansCJK-Light.ttc')   # → Pretendard Light
LOGO = os.path.join(HERE,'..','자산','로고_뉴스한컷.png')
GRID, HEAD = 184, 232          # HEAD = 로고 아래 흰 선의 y
SHOW_TOP, SHOW_BOTTOM = False, True   # 확정(2026.11.14): 맨 위 선 없음, 로고 아래 이중선
BOTTOM_DOUBLE = True   # True면 로고 아래 선을 이중선(굵은선+가는선)으로, 로고는 LOGO_Y 에 놓음
LOGO_Y = 56   # 로고 위 이중선 / 로고 아래 선 표시 여부
LOGO_H, TOP_RULE = 146, 30      # 로고 높이, 위쪽 이중선의 y (로고와 18px 이상 떨어뜨림)
SUB = WHITE; BODY = WHITE   # 회색 글자 전부 흰색으로 (확정 2026.11.14, 굵기는 그대로)

# ── 배경 틀 (고정) ─────────────────────────────────────────
def background(date=None):
    date = date or datetime.date(2026, 11, 14).strftime('%Y.%m.%d')
    cv = Image.new('RGBA', (W, H), (0,0,0,255)); d = ImageDraw.Draw(cv)
    for i in range(6): d.line((80+i*GRID, 0, 80+i*GRID, H), fill=(20,20,20), width=1)
    for k in range(0, 10):
        y = HEAD + k*GRID
        if 0 <= y < H: d.line((0,y,W,y), fill=(20,20,20), width=1)
    if SHOW_TOP: d.rectangle((0,TOP_RULE,W,TOP_RULE+2), fill=WHITE); d.rectangle((0,TOP_RULE+12,W,TOP_RULE+12), fill=WHITE)          # 위쪽 이중선 (복원)
    if SHOW_BOTTOM and BOTTOM_DOUBLE: d.rectangle((0,HEAD,W,HEAD+2), fill=WHITE); d.rectangle((0,HEAD+12,W,HEAD+12), fill=WHITE)
    elif SHOW_BOTTOM: d.rectangle((0,HEAD,W,HEAD+1), fill=WHITE)                                            # 아래쪽 선 (복원, 흰색 2px)
    lg = Image.open(LOGO).convert('RGBA'); lg = lg.resize((round(lg.width*LOGO_H/lg.height), LOGO_H), Image.LANCZOS)
    cv.alpha_composite(lg, ((W-lg.width)//2, LOGO_Y if LOGO_Y is not None else TOP_RULE+12+1+18))                                 # 로고는 선 위에 얹음
    d.rectangle((0,HEAD+8*GRID,W,HEAD+8*GRID+1), fill=WHITE)
    cv.alpha_composite(txt('발행  '+date, FL, 30, SUB), (80, HEAD+8*GRID+26))
    return cv

# ── 장면 도우미 ────────────────────────────────────────────
def L(img, x, y, t0, kind='rise', dur=0.4, t1=None): return I(img, x+img.width/2, y, t0, kind, dur, t1)
def T(s, p, size, fill, x, y, t0, kind='rise', maxw=None, dur=0.4, t1=None): return L(txt(s, p, size, fill, maxw=maxw), x, y, t0, kind, dur, t1)
def R(s, p, size, fill, xr, y, t0, kind='rise'):   # 오른쪽 정렬
    im = txt(s, p, size, fill); return L(im, xr-im.width, y, t0, kind)
def RULE(y, t0, c=(90,90,90), w=2): return I(Image.new('RGBA',(W,w),c+(255,)), W/2, y, t0, 'fade', 0.4)
def VLINE(x, y0, y1, t0, c=(90,90,90)): return I(Image.new('RGBA',(2,y1-y0),c+(255,)), x, y0, t0, 'fade', 0.4)
def DOT(x, y, t0):
    im = Image.new('RGBA',(40,40),(0,0,0,0)); ImageDraw.Draw(im).ellipse((4,4,36,36), fill=YELLOW); return I(im, x, y, t0, 'pop', 0.35)
def COUNTL(value, unit, x, y, t0, fn, fu, dur=1.4):
    return dict(kind='countl', value=value, unit=unit, x=x, y=y, t0=t0, fn=fn, fu=fu, dur=dur, t1=None)
def kicker(s, t0=0.1): return T(s, FL, 40, SUB, 80, 290, t0)

# ── 새 장면 모양용 도구 (2026-11-18 찬반·원인결과 수정사항) ─────────────────────
GREEN = (61, 220, 132)      # 찬성 색 [임의] #3DDC84 (스타일 규칙 3-3)
def BAR(x, base_y, w, segs, t0, dur=0.8):
    """아래에서 위로 자라는 막대. x=왼쪽 끝, segs=[(높이, 색), ...] 아래부터 쌓는다 (다 자란 모습 기준 위치)"""
    h = sum(sh for sh, _ in segs); im = Image.new('RGBA', (w, h), (0, 0, 0, 0)); y = h
    for sh, c in segs: y -= sh; ImageDraw.Draw(im).rectangle((0, y, w, y + sh), fill=tuple(c) + (255,))
    return I(im, x + w/2, base_y - h, t0, 'grow', dur)
def BAR_DOWN(x, top_y, w, segs, t0, dur=0.8):
    """위에서 아래로 자라는 막대 (음수·하락). x=왼쪽 끝, top_y=0 기준선, segs=[(높이, 색), ...] 위부터 쌓는다 [2026-11-29]"""
    h = sum(sh for sh, _ in segs); im = Image.new('RGBA', (w, h), (0, 0, 0, 0)); y = 0
    for sh, c in segs: ImageDraw.Draw(im).rectangle((0, y, w, y + sh), fill=tuple(c) + (255,)); y += sh
    return I(im, x + w/2, top_y, t0, 'growdown', dur)
def BLOCK(x, y, w, h, c, t0, kind='fade', dur=0.4):
    """색 칸 (x, y = 왼쪽 위)"""
    return I(Image.new('RGBA', (w, h), tuple(c) + (255,)), x + w/2, y, t0, kind, dur)
def DASH(x0, x1, y, t0, c=YELLOW, th=6, dash=26, gap=16):
    """가로 점선"""
    im = Image.new('RGBA', (x1 - x0, th), (0, 0, 0, 0)); d = ImageDraw.Draw(im); x = 0
    while x < im.width: d.rectangle((x, 0, min(x + dash, im.width), th), fill=tuple(c) + (255,)); x += dash + gap
    return I(im, (x0 + x1)/2, y - th/2, t0, 'fade', 0.4)
def PILL(s, w, h, cx, y, t0, fill=None, outline=WHITE, tc=WHITE, size=52, kind='rise', ow=4):
    """둥근 모서리 칸 안에 글자 (버튼·체인 단계). fill 없으면 윤곽선만"""
    im = Image.new('RGBA', (w, h), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, w - 1, h - 1), radius=h//4, fill=tuple(fill) + (255,) if fill else None, outline=tuple(outline) + (255,) if outline else None, width=ow)
    t = txt(s, FB, size, tc, maxw=w - 40); im.alpha_composite(t, ((w - t.width)//2, (h - t.height)//2)); return I(im, cx, y, t0, kind, 0.4)
def ARROW_DOWN(cx, y, h, t0, c=YELLOW, w=64):
    """노란 아래 화살표 (원인 → 결과 체인)"""
    im = Image.new('RGBA', (w, h), (0, 0, 0, 0)); d = ImageDraw.Draw(im); head = min(h//2, 34)
    d.rectangle((w//2 - 7, 0, w//2 + 7, h - head), fill=tuple(c) + (255,)); d.polygon([(0, h - head - 2), (w, h - head - 2), (w//2, h)], fill=tuple(c) + (255,))
    return I(im, cx, y, t0, 'rise', 0.35)
def BADGE(s, cx, cy, d_, t0, fill=YELLOW, tc=(0, 0, 0), size=58):
    """동그란 배지 (VS)"""
    im = Image.new('RGBA', (d_, d_), (0, 0, 0, 0)); ImageDraw.Draw(im).ellipse((0, 0, d_ - 1, d_ - 1), fill=tuple(fill) + (255,), outline=(0, 0, 0, 255), width=6)
    t = txt(s, FB, size, tc); im.alpha_composite(t, ((d_ - t.width)//2, (d_ - t.height)//2)); return I(im, cx, cy - d_/2, t0, 'pop', 0.45)
def SCALE(cx, pivot_y, t0, half=300, hang=210, pan_w=210, settle=2.6, amp=13.0):
    """저울: 양쪽이 흔들리다가 기울지 않고 멈춘다 (t0 부터 settle 초 안에 수평). 프레임마다 그리는 요소"""
    import math
    bw, bh = 2 * half + 2 * pan_w, hang + 330; ox, oy = cx - bw/2, pivot_y - 120
    def frame(tau):
        k = 2; cv = Image.new('RGBA', (bw * k, bh * k), (0, 0, 0, 0)); d = ImageDraw.Draw(cv)
        a = math.radians(amp * math.sin(2 * math.pi * 0.62 * tau) * math.exp(-tau / (settle / 3.2))) if tau < settle * 1.6 else 0.0
        px, py = (cx - ox) * k, (pivot_y - oy) * k
        d.rectangle((px - 8*k//2, py, px + 8*k//2, py + 300*k), fill=(255, 255, 255, 255))                  # 기둥
        d.rectangle((px - 110*k//2, py + 300*k, px + 110*k//2, py + 312*k), fill=(255, 255, 255, 255))       # 받침
        ends = []
        for sgn in (-1, 1):
            ex, ey = px + sgn * half * k * math.cos(a), py + sgn * half * k * math.sin(a); ends.append((ex, ey))
        d.line([ends[0], ends[1]], fill=(255, 255, 255, 255), width=14*k)
        for ex, ey in ends:
            d.line([(ex, ey), (ex - pan_w*k//3, ey + hang*k)], fill=tuple(YELLOW) + (255,), width=4*k); d.line([(ex, ey), (ex + pan_w*k//3, ey + hang*k)], fill=tuple(YELLOW) + (255,), width=4*k)
            d.rounded_rectangle((ex - pan_w*k//2, ey + hang*k, ex + pan_w*k//2, ey + hang*k + 16*k), radius=8*k, fill=tuple(YELLOW) + (255,))
        d.ellipse((px - 14*k, py - 14*k, px + 14*k, py + 14*k), fill=tuple(YELLOW) + (255,))
        out = cv.resize((bw, bh), Image.LANCZOS)
        if tau < 0.35: out.putalpha(out.getchannel('A').point(lambda v: int(v * max(0.0, tau) / 0.35)))      # 처음 0.35초 서서히
        return out
    final = frame(99.0); it = I(final, cx, oy, t0, 'fn', 0.01); it['draw_fn'] = frame; return it

def draw(items, t):
    base = [i for i in items if i['kind'] != 'countl']; cv = draw_items(base, t)
    d = ImageDraw.Draw(cv)
    for it in items:
        if it['kind'] != 'countl' or t < it['t0']: continue
        k = min((t-it['t0'])/it['dur'], 1); fn, fu = font(FB, it['fn']), font(FB, it['fu']); a = min(1, k*8)
        col = tuple(int(c*a) for c in WHITE); v = f"{round(it['value']*ease_out(k)):,}"; wn = d.textlength(f"{it['value']:,}", font=fn)
        d.text((it['x']+wn, it['y']), v, font=fn, fill=col, anchor='ra')
        d.text((it['x']+wn+16, it['y']+it['fn']*0.97), it['unit'], font=fu, fill=col, anchor='ld')
    return cv

META = []
FLOAT_REMAIN = 2.0   # 둥실 규칙: 음성이 끝나기까지 이만큼 이상 남았을 때만
TTS_OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'tts_tool', 'output')
EFFECT_LEAD = 0.1   # 효과가 해당 단어보다 이만큼 먼저 나온다. 실제 음성을 듣고 늦게 느껴지면 이 값을 키운다 (예: 0.2)
VOICE_PREFIX = '뉴스한컷'   # 영상마다 다름: tts_tool/output/{접두어}_s{n}.wav
TTS_SPLIT = os.path.join(TTS_OUT, '_장면분할')   # split 명령이 통짜 음성을 장면별로 자른 결과가 들어가는 곳
SCENE_TAIL = 0.4    # 장면 마지막 말이 끝난 뒤 다음 장면으로 넘어가기까지의 여백(초)
PRON_FILE = os.path.join(TTS_OUT, '..', '발음사전.txt')
_PRON = None
def pron_pairs():
    """tts_tool/발음사전.txt '원문=읽을 말' (make_voice 가 대본에 적용하는 순서 그대로)"""
    global _PRON
    if _PRON is None:
        _PRON = []
        if os.path.exists(PRON_FILE):
            for l in open(PRON_FILE, encoding='utf-8'):
                l = l.rstrip('\n')
                if l.strip() and not l.startswith('#') and '=' in l:
                    a, b = l.split('=', 1); _PRON.append((a.strip(), b.strip()))
    return _PRON
def tts_origins(spoken):
    """음성(발음사전 적용 뒤)의 글자(공백 제외)마다 낭독문의 몇 번째 글자에서 왔는지 → [{낭독문 글자 위치}, ...]
    발음사전이 글자 수를 바꾸면('AI'→'에이아이') 바뀐 글자들이 원래 글자들 전체에 묶인다. 글자 수가 같으면 한 글자씩 짝짓는다."""
    L = [(c, {i}) for i, c in enumerate(spoken)]
    for a, b in pron_pairs():
        if not a or a not in ''.join(c for c, _ in L): continue
        s = ''.join(c for c, _ in L); out, p = [], 0
        while True:
            q = s.find(a, p)
            if q < 0: out += L[p:]; break
            out += L[p:q]; seg = L[q:q + len(a)]
            an = [o for c, o in seg if c.strip()]; bn = [c for c in b if c.strip()]
            if len(an) == len(bn):
                it = iter(an); out += [(c, next(it) if c.strip() else set()) for c in b]
            else:
                u = set().union(*[o for _, o in seg]); out += [(c, set(u)) for c in b]
            p = q + len(a)
        L = out
    return [o for c, o in L if c.strip()]
def tts_count(spoken): return len(tts_origins(spoken))
def raw_origins(spoken): return [{i} for i, c in enumerate(spoken) if c.strip()]
def origins_for(spoken, n):
    """음성 글자 n 개와 맞는 짝짓기: 발음사전 적용 뒤 글자 수가 맞으면 그것, 아니면 낭독문 글자 그대로 (발음사전이 바뀌기 전에 녹음한 음성)"""
    o = tts_origins(spoken)
    if len(o) == n: return o
    r = raw_origins(spoken)
    return r if len(r) == n else None
def load_real(i):
    j = os.path.join(TTS_SPLIT, f'{VOICE_PREFIX}_s{i}_timestamps.json'); w = os.path.join(TTS_SPLIT, f'{VOICE_PREFIX}_s{i}.wav')
    if os.path.exists(j) and os.path.exists(w) and not os.environ.get('NEWS_MOCK'):
        d = json.load(open(j, encoding='utf-8'))
        if d.get('characters'): return dict(characters=d['characters'], wav=w)
    return None

def script_name(): return '쇼츠_최저임금' if VOICE_PREFIX == '뉴스한컷' else f'쇼츠_{VOICE_PREFIX}'     # 통짜 대본/음성 파일 이름: scripts/쇼츠_{영상}.txt → output/쇼츠_{영상}.wav
def split_voice():
    """통짜 음성(쇼츠_{영상}.wav + _timestamps.json)을 장면별 wav/타임스탬프로 자른다 (크레딧 없음). 장면 사이 빈 구간은 버린다."""
    import wave, numpy as np
    name = script_name(); j = os.path.join(TTS_OUT, name + '_timestamps.json'); w = os.path.join(TTS_OUT, name + '.wav')
    if not (os.path.exists(j) and os.path.exists(w)): raise SystemExit(f'통짜 음성이 없어요: {w}')
    d = json.load(open(j, encoding='utf-8')); seq = [c for c in d['characters'] if c['text'].strip()]
    need = [tts_count(m['spoken']) for m in META]   # 발음사전으로 글자 수가 바뀌어도 음성 글자 수로 센다
    if sum(need) != len(seq) and sum(len(raw_origins(m['spoken'])) for m in META) == len(seq): need = [len(raw_origins(m['spoken'])) for m in META]   # 예전 사전으로 녹음한 음성
    if sum(need) != len(seq): raise SystemExit(f'대본 글자 수({sum(need)})와 음성 글자 수({len(seq)})가 달라요. 대본(scripts/{name}.txt)을 다시 만들고 음성을 새로 생성하세요.')
    with wave.open(w) as wf: sr = wf.getframerate(); assert wf.getsampwidth() == 2 and wf.getnchannels() == 1, '16bit 모노 wav 만 지원'; y = np.frombuffer(wf.readframes(wf.getnframes()), '<i2').astype('float32')/32768
    os.makedirs(TTS_SPLIT, exist_ok=True); k = 0
    for i, n in enumerate(need, 1):
        part = seq[k:k+n]; k += n
        a = max(0.0, part[0]['start'] - 0.08); b = min(len(y)/sr, part[-1]['end'] + 0.06)
        seg = y[int(a*sr):int(b*sr)].copy(); f = int(0.01*sr)
        if len(seg) > 2*f: seg[:f] *= np.linspace(0, 1, f); seg[-f:] *= np.linspace(1, 0, f)
        with wave.open(os.path.join(TTS_SPLIT, f'{VOICE_PREFIX}_s{i}.wav'), 'wb') as wo: wo.setnchannels(1); wo.setsampwidth(2); wo.setframerate(sr); wo.writeframes((np.clip(seg, -1, 1)*32767).astype('<i2').tobytes())
        ch = [dict(text=c['text'], start=round(c['start']-a, 3), end=round(c['end']-a, 3)) for c in part]
        json.dump(dict(characters=ch, audio_duration=round(len(seg)/sr, 3)), open(os.path.join(TTS_SPLIT, f'{VOICE_PREFIX}_s{i}_timestamps.json'), 'w', encoding='utf-8'), ensure_ascii=False)
        print(f'  장면 {i}: {len(seg)/sr:.2f}초')
    print('장면 분할 완료 →', os.path.abspath(TTS_SPLIT))

# ── 음성 타임라인: 낭독문의 글자별 시작/끝 시각. (지금은 추정치 mock, 나중에 타입캐스트 글자 시간으로 교체) ──
def warn(msg):
    """렌더러는 설계 규칙 위반으로 멈추지 않는다 (두 조건이 같은 렌더러를 쓰고, 위반은 검사기가 기록한다). 선택적 LLM 은 검사에서 먼저 막혀 여기까지 오지 않는다"""
    print(f'[렌더경고] {msg}', flush=True)

class Timeline:
    LEAD = 0.2   # 장면이 열린 뒤 음성이 시작되기까지 (mock일 때만)
    n = 0        # 몇 번째 장면인지
    def __init__(self, spoken, chars=None):
        Timeline.n += 1; self.idx = Timeline.n
        real = load_real(self.idx)           # tts_tool/output/뉴스한컷_s{n}_timestamps.json 이 있으면 진짜 글자 시간 사용
        if real and origins_for(spoken, sum(1 for c in real['characters'] if c['text'].strip())) is None:
            print(f'⚠ {VOICE_PREFIX}_s{self.idx}: 대본과 음성 글자 수가 달라요(대본 수정 후 음성을 다시 만들어야 해요). 이 장면은 추정 타이밍·음성 없이 만들어요.'); real = None
        if chars is None and real: chars = real['characters']; self.wav = real['wav']
        else: self.wav = None
        META.append(dict(spoken=spoken, wav=self.wav, tm=self))
        self.spoken, self.start, self.end = spoken, [], []
        if chars:        # 타입캐스트 characters: [{'text','start','end'}...] (공백 제외)
            seq = [c for c in chars if c['text'].strip()]; prev = 0.0
            org = origins_for(spoken, len(seq)) or raw_origins(spoken); src = {}
            for j, o in enumerate(org[:len(seq)]):          # 낭독문 글자 → 그 글자를 읽은 음성 글자들
                for i in o: src.setdefault(i, []).append(j)
            for i, ch in enumerate(spoken):
                js = src.get(i) if ch.strip() else None
                if js: self.start.append(seq[min(js)]['start']); self.end.append(seq[max(js)]['end']); prev = seq[max(js)]['end']
                else: self.start.append(prev); self.end.append(prev)
            self.lead = 0.0
        else:            # mock: 음절 0.17초, 쉼표 0.22초, 마침표 0.45초
            t = 0.0
            for ch in spoken:
                d = 0.07 if ch == ' ' else 0.22 if ch == ',' else 0.45 if ch in '.?!' else 0.17
                self.start.append(t); t += d; self.end.append(t)
            self.lead = self.LEAD
        self._tail = self.end[-1] if self.end else 0
    @property
    def speech_end(self): return self.lead + self._tail
    def hold_count(self, key, dur):
        """카운트업이 있는 장면: 음성이 그 숫자를 말하기 전에 카운트업(dur)이 끝나도록, 모자라면 음성 시작을 늦춘다(스포 방지). 항목(A) 만들기 전에 먼저 호출."""
        i = self.spoken.find(key); need = 0.3 + dur + 0.15; cur = self.lead + self.start[i]
        if cur < need: self.lead += need - cur
    def at(self, key, lead_in=None):
        if lead_in is None: lead_in = EFFECT_LEAD
        """낭독문에서 key 가 들리는 시각 - lead_in(효과는 단어가 들리기 0.1초 전에 등장)"""
        i = self.spoken.find(key)
        if i < 0: warn(f'낭독문에 없는 단어: {key} → 장면 시작에 둠'); return max(0.05, self.lead - lead_in)   # 막지 않고 그린다 (검사기가 오류로 기록)
        return max(0.05, self.lead + self.start[i] - lead_in)
    @property
    def dur(self): return self.speech_end + SCENE_TAIL

def IC(name, h, cx, cy, t0, kind='pop'):
    """아이콘을 '가운데 좌표'로 놓는다 → 한 개면 중앙(540), 두 개면 540 ± 같은 거리, 세 개면 중앙 + 양옆."""
    im = icon(name, h); it = I(im, cx, cy-im.height/2, t0, kind, 0.4); it['icon_'] = True; return it
def ROW(specs, cy, gap=60):
    """아이콘 여러 개를 가로로: specs=[(이름, 높이, 등장시각)...]. 아이콘 사이 간격(gap)을 똑같이 두고 전체를 화면 가운데(540)에 맞춘다."""
    ws = [icon(n, h).width for n, h, _ in specs]; x = 540 - (sum(ws) + gap*(len(ws)-1))/2; out = []
    for (n, h, t0), w in zip(specs, ws): out.append(IC(n, h, x + w/2, cy, t0)); x += w + gap
    return out
def CT(s, p, size, fill, cx, y, t0, kind='rise', maxw=None):   # 가운데 정렬 글자
    im = txt(s, p, size, fill, maxw=maxw); return I(im, cx, y, t0, kind, 0.4)
SUB_SIZE = 55   # 자막 글자 크기 (확정 2026.11.14, 테두리 없음, 한 줄)
SUB_MAX_W = 800   # 자막 한 줄의 최대 폭(px). 55px 기준 한글 14~15자. 짧게 끊긴 자막은 이 안에서 이어 붙인다 (확정: 한 줄)
def sub_text(s):
    """화면에 보일 자막 글자: 줄 끝 마침표(.)는 뺀다 (확정 2026-11-15). 물음표·느낌표·쉼표·말줄임표(...)는 그대로. 대본·음성은 마침표를 그대로 둔다"""
    return re.sub(r'(?<!\.)\.\s*$', '', s).rstrip()
def merge_chunks(chunks):
    """붙여도 한 줄(SUB_MAX_W 이하)이면 앞뒤 자막을 하나로 합쳐 자막이 너무 자주 바뀌지 않게 한다. 시작 시각은 앞 조각 기준.
    폭은 화면에 보일 글자(줄 끝 마침표 뺀 것)로 잰다. 합친 자막 가운데의 마침표는 남는다"""
    out = []
    for lines, key in chunks:
        if out and not any(c.isdigit() for c in lines[0]) and txt(sub_text(out[-1][0][0] + ' ' + lines[0]), FM, SUB_SIZE, WHITE).width <= SUB_MAX_W:
            out[-1] = ([out[-1][0][0] + ' ' + lines[0]], out[-1][1])      # 숫자가 든 자막(강조 키워드)은 그 화면 효과와 같이 나와야 하므로 앞 자막에 합치지 않는다
        else: out.append((list(lines), key))
    return out
def land(tm, key, dur):
    """카운트업 시작 시각: 숫자가 올라가는 동안 음성은 그 숫자를 말하지 않고, 음성이 숫자를 말하기 직전에 화면 숫자가 완성된다(스포 방지)."""
    return max(0.3, tm.at(key, lead_in=0.0) - dur - 0.15)
def subs(tm, chunks):
    """chunks=[(자막 줄들, 시작 단어(낭독문)), ...]. 첫 자막은 0초부터, 각 자막은 그 말이 시작될 때 바뀌고, 다음 자막이 나올 때까지 유지(공백 프레임 없음)."""
    chunks = merge_chunks(chunks)
    D = tm.dur; starts = [0.0] + [tm.at(k) for _, k in chunks[1:]]; out = []   # 자막도 화면 효과와 같은 시각(EFFECT_LEAD)에 바뀐다 → 미세하게 어긋나 프레임이 튀지 않게
    for i, (lines, _) in enumerate(chunks):
        t0 = starts[i]; t1 = starts[i+1] if i+1 < len(chunks) else D + 0.5
        if t1 <= t0: warn(f'자막 순서가 뒤바뀜: {lines[0]}'); t1 = t0 + 0.05
        if len(lines) != 1: warn(f'자막은 한 줄만: {lines}'); lines = [' '.join(lines)]   # 확정: 두 줄 자막 금지 (검사기가 오류로 기록)
        im = txt(sub_text(lines[0]), FM, SUB_SIZE, WHITE)
        if im.width > 800: warn(f'자막이 너무 길어요({im.width}px): {lines[0]}')   # 글자 크기 고정, 테두리 없음, 줄 끝 마침표 없음. 넘쳐도 그린다 (검사기가 오류로 기록)
        it = I(im, 540, 1426, t0, 'cut', 0.001, t1); it['sub_'] = lines[0]; out.append(it)   # 바닥 y≈1498, 폭 800 이하(쇼츠 UI). sub_ = 대본 그대로의 자막 글자(검사·비교용)
    return out

def postprocess(S):
    """둥실 규칙: 한 화면에 아이콘이 딱 1개일 때만, 음성이 끝나기 2초 전까지만 둥실 (모든 영상 공통)"""
    for (d, items), m in zip(S, META):
        ics = [i for i in items if i.get('icon_')]
        if len(ics) == 1:   # 확정(2026.11.14): 아이콘은 문구보다 먼저 나오지 않는다 → 마지막 문구와 같은 시각에
            ts = [i['t0'] for i in items if not i.get('icon_') and i['kind'] != 'cut' and (i['kind'] in ('count','countl') or (i['img'].width > 60 and i['img'].height > 6))]
            if ts: ics[0]['t0'] = max(ics[0]['t0'], max(ts))
            end = m['tm'].speech_end - FLOAT_REMAIN
            if end > ics[0]['t0'] + ics[0]['dur'] + 0.6: ics[0]['float_'] = end

# ── 장면 (2개 기사 종합) : 효과는 낭독문의 해당 단어 0.1초 전에 등장 ───
def scenes():
    S = []; Timeline.n = 0; META.clear()
    # 1 도입
    tm = Timeline('내년 최저임금, 얼마나 올랐을까요?'); A = tm.at
    it = [T('2027년 적용', FL, 40, SUB, 80, 440, 0.1), T('내년 최저임금은', FB, 130, WHITE, 80, 520, A('내년'), maxw=852),
          T('얼마나 올랐나?', FB, 160, YELLOW, 80, 690, A('얼마나'), 'pop', maxw=852, dur=0.5),
          ] + [IC('돈_지폐뭉치', 240, 540, 1200, A('최저임금'))]   # 도입부는 아이콘 1개만 (시선이 멘트에 가도록)
    S.append((tm.dur, it + subs(tm, [(['내년 최저임금,'], ''), (['얼마나 올랐을까요?'], '얼마나')])))
    # 2 ④ 순서·일정
    tm = Timeline('칠 월 최저임금위원회 결정, 팔 월 고용노동부 고시, 이천이십칠 년 일 월 일 일부터 적용됩니다.'); A = tm.at
    ys = [690, 880, 1070]; ds = ['7월 14일', '8월 5일', '2027년 1월 1일']; ts = ['최저임금위원회 결정', '고용노동부 고시', '새 최저임금 적용']; ic = ['일_악수', '기관_정부건물', '시간_달력']
    t0s = [A('칠 월'), A('팔 월'), A('이천이십칠')]
    it = [kicker('결정부터 시행까지'), T('최저임금은', FB, 84, WHITE, 80, 350, 0.1), T('이렇게 정해졌어요', FB, 84, WHITE, 80, 450, 0.25)]
    for i in range(3):
        it += [DOT(110, ys[i]+20, t0s[i]), T(ds[i], FB, 64, WHITE, 170, ys[i], t0s[i]), T(ts[i], FL, 40, BODY, 170, ys[i]+84, t0s[i]), IC(ic[i], 120, 790, ys[i]+54, t0s[i])]
        if i < 2: it.append(VLINE(110, ys[i]+62, ys[i+1]+16, t0s[i]+0.5, c=(235,235,235)))
    S.append((tm.dur, it + subs(tm, [(['7월 최저임금위원회 결정,'], ''), (['8월 고용노동부 고시,'], '팔 월'), (['2027년 1월 1일부터'], '이천이십칠'), (['적용됩니다.'], '적용됩니다')])))
    # 3 ① 숫자
    tm = Timeline('내년 최저시급은 만 칠백 원. 올해보다 삼백팔십 원, 삼점칠 퍼센트 올랐습니다.'); tm.hold_count('만 칠백', 1.1); A = tm.at
    it = [kicker('정답은', 0.1), T('2027년 최저시급', FB, 72, WHITE, 80, 350, A('내년')), T('고용노동부 고시', FL, 34, SUB, 80, 450, A('내년')), COUNTL(10700, '원', 80, 590, land(tm, '만 칠백', 1.1), 220, 90, 1.1),
          RULE(930, A('올해보다'), WHITE, 3), VLINE(540, 960, 1160, A('올해보다')),
          T('인상액', FL, 34, SUB, 80, 962, A('삼백팔십')), L(icon('변화_상승화살표', 84), 80, 1030, A('삼백팔십'), 'pop'), T('380원', FB, 104, RED, 184, 1022, A('삼백팔십')),
          T('인상률', FL, 34, SUB, 580, 962, A('삼점칠')), T('3.7%', FB, 104, WHITE, 580, 1022, A('삼점칠')), IC('돈_지폐뭉치', 190, 540, 1270, A('올랐습니다'))]
    S.append((tm.dur, it + subs(tm, [(['내년 최저시급은'], ''), (['10,700원'], '만 칠백'), (['올해보다 380원,'], '올해보다'), (['3.7% 올랐습니다.'], '삼점칠')])))
    # 4 ② 비교 (올해 → 내년 순서로 말하고, 그 순서대로 화면에 등장)
    tm = Timeline('월급으로 환산하면 올해 이백십오만 육천팔백팔십 원, 내년 이백이십삼만 육천삼백 원. 월 칠만 구천사백이십 원 늘어납니다.'); A = tm.at
    it = [kicker('월급으로 환산하면'), T('월 환산 최저임금', FB, 72, WHITE, 80, 350, A('월급으로')), T('주 40시간 · 월 209시간 기준', FL, 34, SUB, 80, 450, A('월급으로')),
          T('올해', FL, 44, SUB, 80, 550, A('올해')), T('215만 6,880원', FB, 100, SUB, 80, 605, A('올해'), maxw=852),
          RULE(780, A('내년')), T('내년', FL, 44, WHITE, 80, 820, A('내년')), T('223만 6,300원', FB, 130, WHITE, 80, 875, A('내년'), maxw=852),
          IC('돈_지갑', 190, 540, 1190, A('늘어납니다'))]
    S.append((tm.dur, it + subs(tm, [(['월급으로 환산하면'], ''), (['올해 215만 6,880원,'], '올해'), (['내년 223만 6,300원'], '내년'), (['월 7만 9,420원 늘어납니다.'], '월 칠만')])))
    # 6 노사 입장 (두 열의 중심이 540 ± 250)
    tm = Timeline('노동계는 인상 폭이 부족하다, 경영계는 인건비 부담이 크다는 입장입니다.'); A = tm.at
    def col(cx, who, ic, lines, t0):
        return [IC(ic, 160, cx, 650, t0), CT(who, FB, 72, WHITE, cx, 760, t0)] + [CT(l, FL, 34, BODY, cx, 870+i*54, t0+0.25) for i, l in enumerate(lines)]
    it = [kicker('엇갈리는 시각'), T('노사 입장은 달라요', FB, 80, WHITE, 80, 350, 0.1), VLINE(509, 560, 1190, A('노동계는'))]
    it += col(260, '노동계', '알림_확성기', ['“인상 폭이 생활비에', '비해 충분하지 않아요”'], A('노동계는'))
    it += col(758, '경영계', '일_서류가방', ['“인건비 부담이 걱정돼요”', '음식점·소매업 등', '영세 자영업자 부담이', '커질 수 있다는 분석'], A('경영계는'))
    S.append((tm.dur, it + subs(tm, [(['노동계는 인상 폭이 부족하다,'], ''), (['경영계는 인건비 부담이'], '경영계는'), (['크다는 입장입니다.'], '크다는')])))
    # 7 확인 + 마무리 (출처 없음)
    tm = Timeline('내 급여는 기준을 넘을까요? 고용노동부 모의계산기로 확인해 보세요. 이번 인상 폭, 적당한가요?'); A = tm.at
    it = [kicker('확인해 보세요'), T('내 급여는', FB, 96, WHITE, 80, 350, A('내 급여는')), T('기준을 넘을까?', FB, 120, WHITE, 80, 470, A('기준을'), maxw=852),
          T('고용노동부 최저임금 모의계산기', FL, 44, SUB, 80, 680, A('고용노동부')), T('moel.go.kr', FB, 56, YELLOW, 80, 750, A('고용노동부')),
          IC('돈_계산기', 250, 540-210, 1030, A('모의계산기')), IC('도구_돋보기', 250, 540+210, 1030, A('확인해'))]
    S.append((tm.dur, it + subs(tm, [(['내 급여는 기준을 넘을까요?'], ''), (['고용노동부 모의계산기로'], '고용노동부'), (['확인해 보세요.'], '확인해'), (['이번 인상 폭, 적당한가요?'], '이번')])))
    postprocess(S)
    return S

def compose(S, bg, starts, t):
    k = max(i for i, s in enumerate(starts) if t >= s); lt = t - starts[k]; out = bg.copy(); cur = draw(S[k][1], lt)
    if k > 0 and lt < 0.3:
        e = ease_out(lt/0.3); prev = draw(S[k-1][1], S[k-1][0]); out.alpha_composite(prev, (round(-e*W), 0)); out.alpha_composite(cur, (round((1-e)*W), 0))
    else: out.alpha_composite(cur)
    return out.convert('RGB')

# 유튜브 쇼츠 UI 안전 영역 (주 내용은 이 안쪽에만): 자료마다 값이 달라 가장 안전한 쪽으로 잡음
SAFE = dict(top=288, bottom=1530, left=60, right=940)   # 위 288px / 아래 390px / 왼쪽 60px / 오른쪽 140px 는 UI 가 가릴 수 있음
def safe_check(S):
    """장면마다 여러 시각에서 '내용 레이어'(배경 제외)가 안전 영역을 벗어나는지 검사. 벗어나면 (장면, 시각, 방향) 목록 반환"""
    bad = []
    for k, (d, items) in enumerate(S, 1):
        items = [i for i in items if i['kind'] in ('count','countl') or i['img'].width < W]   # 가로 전체 선(장식)은 제외
        for t in [d*f for f in (0.3, 0.6, 0.9, 1.0)]:
            bb = draw(items, min(t, d-0.01)).getchannel('A').point(lambda v: 255 if v > 40 else 0).getbbox()
            if not bb: continue
            x0, y0, x1, y1 = bb; w = []
            if x0 < SAFE['left']: w.append('왼쪽')
            if x1 > SAFE['right']: w.append(f'오른쪽(x={x1})')
            if y0 < SAFE['top']: w.append(f'위(y={y0})')
            if y1 > SAFE['bottom']: w.append(f'아래(y={y1})')
            if w: bad.append((k, round(t, 1), ','.join(w)))
    return bad

def main(scenes_fn=None, prefix=None):
    global VOICE_PREFIX
    if prefix: VOICE_PREFIX = prefix
    S = (scenes_fn or scenes)()
    if sys.argv[1] == 'safe':
        b = safe_check(S); print('안전 영역 벗어남:', len(b)); [print(' ', x) for x in b]; sys.exit()
    if sys.argv[1] == 'script':      # 타입캐스트용 통짜 대본: 장면은 빈 줄로, 문장은 줄바꿈으로 나눈다 (make_voice.py 쇼츠_{영상} 으로 음성 1개 생성)
        sd = os.path.join(TTS_OUT, '..', 'scripts'); os.makedirs(sd, exist_ok=True); import re
        blocks = ['\n'.join(x.strip() for x in re.split(r'(?<=[.?!])\s+', m['spoken']) if x.strip()) for m in META]
        pth = os.path.join(sd, script_name() + '.txt'); open(pth, 'w', encoding='utf-8').write('\n\n'.join(blocks) + '\n')
        print(len(META), '장면 →', os.path.abspath(pth)); sys.exit()
    if sys.argv[1] == 'split': split_voice(); sys.exit()
    if sys.argv[1] == 'audio':       # 음성+효과음+BGM 합성 → wav
        import news_audio; news_audio.build(S, META, sys.argv[2]); sys.exit()
    starts = [sum(s[0] for s in S[:i]) for i in range(len(S))]; bg = background(); total = sum(s[0] for s in S)
    if sys.argv[1] == 'still': compose(S, bg, starts, float(sys.argv[2])).save(sys.argv[3]); sys.exit()
    p = subprocess.Popen(['ffmpeg','-y','-loglevel','error','-f','rawvideo','-pix_fmt','rgb24','-s',f'{W}x{H}','-r',str(FPS),'-i','-','-c:v','libx264','-preset','veryfast','-crf','18','-pix_fmt','yuv420p',sys.argv[2]], stdin=subprocess.PIPE)
    gaps = []
    for n in range(int(total*FPS)):
        fr = compose(S, bg, starts, n/FPS)
        if fr.crop((80,1410,1000,1540)).convert('L').getextrema()[1] < 200: gaps.append(n)   # 자막 영역에 흰 글자가 없는 프레임
        p.stdin.write(fr.tobytes())
    p.stdin.close(); p.wait(); print('total', total, '자막 없는 프레임:', len(gaps), gaps[:10])

if __name__ == '__main__': main()
