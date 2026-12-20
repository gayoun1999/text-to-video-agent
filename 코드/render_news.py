"""뉴스 쇼츠 렌더러 v0.2 — 장면 정의(코드) + 공통 디자인 틀(frame) 선택. 1080x1920, 30fps.
사용: python3 render_news.py video <틀A|B|C|D> out.mp4   /   python3 render_news.py stills out.png"""
import subprocess, sys
from PIL import Image, ImageDraw, ImageFont

W, H, FPS = 1080, 1920, 30
import os
HERE = os.path.dirname(os.path.abspath(__file__))
ICON_DIR = os.path.join(HERE, '..', '자산', '아이콘_전체') + os.sep
FB = os.path.join(HERE, '폰트', 'NotoSansCJK-Black.ttc')   # → Pretendard ExtraBold
FM = os.path.join(HERE, '폰트', 'NotoSansCJK-Bold.ttc')    # → Pretendard Bold
FS = os.path.join(HERE, '폰트', 'NotoSerifCJK-Black.ttc')  # 제호용 세리프
WHITE, SUB, RED, YELLOW, GRAY = (255,255,255), (189,189,189), (255,90,90), (255,201,77), (90,90,90)

_fc = {}
def font(p, s):
    if (p, s) not in _fc:
        for i in range(6):
            f = ImageFont.truetype(p, s, index=i)
            if 'KR' in ' '.join(f.getname()): _fc[(p, s)] = f; break
    return _fc[(p, s)]
def txt(s, p, size, fill, stroke=0, maxw=None):
    if maxw:
        while size > 20 and ImageDraw.Draw(Image.new('RGBA',(1,1))).textlength(s, font=font(p,size)) > maxw: size -= 4
    f = font(p, size); d = ImageDraw.Draw(Image.new('RGBA',(1,1)))
    l, t, r, b = d.textbbox((0,0), s, font=f, stroke_width=stroke)
    im = Image.new('RGBA', (r-l+8, b-t+8), (0,0,0,0))
    ImageDraw.Draw(im).text((4-l, 4-t), s, font=f, fill=fill, stroke_width=stroke, stroke_fill=(0,0,0))
    return im
_ic = {}
def icon(name, h):
    if (name,h) not in _ic:
        im = Image.open(f'{ICON_DIR}{name}.png').convert('RGBA')
        _ic[(name,h)] = im.resize((round(im.width*h/im.height), h), Image.LANCZOS)
    return _ic[(name,h)]

def ease_out(t): t = min(max(t,0),1); return 1-(1-t)**3
def ease_back(t): t = min(max(t,0),1); c = 1.4; return 1+(c+1)*(t-1)**3 + c*(t-1)**2

def I(img, cx, y, t0, kind='rise', dur=0.4, t1=None, float_=False): return dict(img=img, cx=cx, y=y, t0=t0, kind=kind, dur=dur, t1=t1, float_=float_)
def COUNT(value, unit, cx, y, t0, fn=210, fu=100, dur=1.2, color=WHITE):
    return dict(kind='count', value=value, unit=unit, cx=cx, y=y, t0=t0, fn=fn, fu=fu, dur=dur, color=color, t1=None)
def SUB_(lines, t0, t1):  # 자막 (아래 금지 영역 바로 위)
    return [I(txt(l, FM, 52, WHITE, stroke=7), 540, 1420+i*66, t0, 'fade', 0.25, t1) for i, l in enumerate(lines)]

def draw_items(items, t):
    cv = Image.new('RGBA', (W, H), (0,0,0,0))
    for it in items:
        if t < it['t0'] or (it['t1'] is not None and t >= it['t1']): continue
        p = min((t-it['t0'])/it['dur'], 1)
        if it['kind'] == 'count':
            k = (t-it['t0'])/it['dur']; k = min(k,1)
            fn, fu = font(FB, it['fn']), font(FB, it['fu']); d = ImageDraw.Draw(cv)
            fin = f"{it['value']:,}"; wn = d.textlength(fin, font=fn); wu = d.textlength(it['unit'], font=fu)
            x0 = it['cx'] - (wn+wu+14)/2; a = min(1, k*8); col = tuple(int(c*a) for c in it['color'])
            v = round(it['value']*ease_out(k))
            d.text((x0+wn, it['y']), f'{v:,}', font=fn, fill=col, anchor='ra')
            d.text((x0+wn+14, it['y']+it['fn']*0.97), it['unit'], font=fu, fill=col, anchor='ld'); continue
        im = it['img']; dy, sc, al = 0, 1.0, 1.0
        if it['kind'] == 'fn': im = it['draw_fn'](t-it['t0'])            # 프레임마다 그리는 장면 요소 (저울 등): 크기는 it['img'] 와 같다
        elif it['kind'] == 'grow':                                   # 아래에서 위로 자라는 막대 (크기·자리는 다 자란 모습 기준)
            full = im.height; hh = max(1, round(full*ease_out(p))); im = im.crop((0, full-hh, im.width, full)); dy = (full-hh)/2
        elif it['kind'] == 'growdown':                               # 위에서 아래로 자라는 막대 (음수·하락) [2026-11-29]
            full = im.height; hh = max(1, round(full*ease_out(p))); im = im.crop((0, 0, im.width, hh)); dy = -(full-hh)/2
        elif it['kind'] == 'rise': k = ease_out(p); dy, al = (1-k)*40, k
        elif it['kind'] == 'pop': sc, al = max(ease_back(p), 0.01), min(1, p*4)
        elif it['kind'] == 'fade': al = ease_out(p)
        if sc != 1.0: im = im.resize((max(1,round(im.width*sc)), max(1,round(im.height*sc))), Image.BILINEAR)
        if al < 1.0: im = im.copy(); im.putalpha(im.getchannel('A').point(lambda v: int(v*al)))
        if it.get('float_'):   # 둥실: 등장이 끝난 뒤 ~ float_(종료 시각, True면 계속). 진폭 12px, 주기 3초, 시작·끝 0.6초씩 서서히
            import math; q = t-it['t0']-it['dur']; end = None if it['float_'] is True else it['float_']
            if q > 0 and (end is None or t < end):
                amp = min(1, q/0.6) * (1 if end is None else max(0, min(1, (end-t)/0.6)))
                dy += 12*math.sin(2*math.pi*q/3.0)*amp
        cv.alpha_composite(im, (round(it['cx']-im.width/2), round(it['y']+it['img'].height/2-im.height/2+dy)))
    return cv

# ── 공통 디자인 틀 4안 ─────────────────────────────────────
def frame(style, n, total):
    bg = Image.new('RGB', (W,H), (0,0,0)); ov = Image.new('RGBA', (W,H), (0,0,0,0)); d = ImageDraw.Draw(ov)
    pg = f'{n:02d} / {total:02d}'
    if style == 'A':    # 마스트헤드(신문·잡지 제호)
        d.rectangle((80,92,1000,95), fill=WHITE); d.rectangle((80,104,1000,105), fill=WHITE)
        m = txt('CATCH NEWS', FS, 70, WHITE); ov.alpha_composite(m, (540-m.width//2, 128))
        s = txt('VOL.01   ·   생활경제   ·   2026.11.14', FM, 26, SUB); ov.alpha_composite(s, (540-s.width//2, 226))
        d.rectangle((80,276,1000,277), fill=GRAY); d.rectangle((80,1768,1000,1770), fill=WHITE)
        ov.alpha_composite(txt(f'NO.{n:02d}', FM, 28, SUB), (80,1792)); r = txt(pg, FM, 28, SUB); ov.alpha_composite(r, (1000-r.width,1792))
    elif style == 'B':  # 잡지 지면 테두리
        d.rectangle((40,40,1040,1880), outline=WHITE, width=4); d.rectangle((56,56,1024,1864), outline=(100,100,100), width=1)
        d.rectangle((80,20,290,74), fill=YELLOW); t = txt('NEWS', FB, 40, (0,0,0)); ov.alpha_composite(t, (185-t.width//2, 47-t.height//2))
        d.rectangle((760,24,1000,72), fill=(0,0,0)); t = txt('2026.11.14', FM, 28, SUB); ov.alpha_composite(t, (880-t.width//2, 48-t.height//2))
        d.rectangle((420,1856,660,1904), fill=(0,0,0)); t = txt(pg, FM, 28, SUB); ov.alpha_composite(t, (540-t.width//2, 1880-t.height//2))
    elif style == 'C':  # 섹션 키커 + 세로 제호
        d.rectangle((80,118,98,206), fill=YELLOW); ov.alpha_composite(txt('ECONOMY', FB, 66, WHITE), (118,112))
        ov.alpha_composite(txt('생활경제', FM, 34, YELLOW), (120,196))
        g = txt(f'{n:02d}', FB, 170, (48,48,48)); ov.alpha_composite(g, (1000-g.width, 90))
        d.rectangle((80,276,1000,279), fill=WHITE); d.rectangle((80,1768,1000,1770), fill=GRAY)
        v = txt('CATCH NEWS  ·  2026', FM, 24, SUB).rotate(90, expand=True); ov.alpha_composite(v, (26, 960-v.height//2))
        d.line((52,330,52,1560), fill=GRAY, width=2)
        ov.alpha_composite(txt('CATCH NEWS', FS, 34, WHITE), (80,1790)); r = txt(pg, FM, 28, SUB); ov.alpha_composite(r, (1000-r.width,1792))
    else:               # D 망점(인쇄 도트)
        for gy in range(0, H+36, 36):
            for gx in range(0 if (gy//36)%2==0 else 18, W+36, 36):
                dist = min(gy, H-gy); r = max(0, 1-dist/380)*15
                if r > 1.2: d.ellipse((gx-r,gy-r,gx+r,gy+r), fill=(62,62,62,255))
        d.rectangle((60,112,330,176), fill=YELLOW); t = txt('NEWS', FB, 44, (0,0,0)); ov.alpha_composite(t, (195-t.width//2, 144-t.height//2))
        d.rectangle((700,112,1020,176), fill=(0,0,0)); t = txt('2026.11.14', FM, 30, SUB); ov.alpha_composite(t, (860-t.width//2, 144-t.height//2))
        d.rectangle((60,1760,1020,1830), fill=(0,0,0)); ov.alpha_composite(txt('CATCH NEWS', FS, 36, WHITE), (80,1776)); r = txt(pg, FM, 30, SUB); ov.alpha_composite(r, (1000-r.width,1778))
    return bg, ov

# ── 장면 7개 (칸 값은 대본에서 온다) ───────────────────────
def scenes():
    S = []
    # 1 도입: 헤드라인 크게
    it = [I(icon('돈_동전',210),190,390,0.1,'pop'), I(icon('돈_지폐뭉치',320),540,335,0.0,'pop'), I(icon('변화_상승화살표',220),890,385,0.25,'pop'),
          I(txt('내년 최저임금', FB, 150, WHITE, maxw=920), 540, 790, 0.5, 'rise', 0.45),
          I(txt('올랐다', FB, 260, YELLOW), 540, 980, 0.85, 'pop', 0.5),
          I(txt('고용노동부 고시 · 2027년 적용', FM, 48, SUB), 540, 1290, 1.5, 'rise')] + SUB_(['내년 최저임금이 올랐습니다.'], 0.3, 2.8)
    S.append((2.8, it))
    # 2 ① 숫자
    it = [I(icon('변화_막대그래프',200),185,390,0.25,'pop'), I(icon('돈_지폐뭉치',300),540,340,0.1,'pop'), I(icon('변화_퍼센트',190),895,395,0.4,'pop'),
          I(txt('2027년 최저시급', FM, 76, WHITE), 540, 740, 0.8), COUNT(10700,'원',540,840,1.3,210,100,1.4),
          I(icon('변화_상승화살표',86),400,1170,3.0), I(txt('380원', FB, 80, RED), 600,1177,3.0),
          I(txt('올해보다 3.7% 인상', FM, 54, SUB), 540, 1300, 3.5)]
    it += SUB_(['고용노동부가 고시한','2027년 최저시급은 10,700원'], 0.4, 3.6) + SUB_(['올해보다 3.7% 올랐습니다.'], 3.6, 6.7)
    S.append((6.7, it))
    # 3 ② 비교
    it = [I(txt('최저임금 인상률', FM, 76, WHITE), 540, 400, 0.1),
          I(Image.new('RGBA',(4,520),(70,70,70,255)), 540, 560, 0.4, 'fade'),
          I(txt('올해', FM, 60, SUB), 300, 600, 0.5), I(icon('변화_꺾은선그래프',190),300,700,0.7,'pop'), I(txt('2.9%', FB, 150, SUB), 300, 930, 1.1),
          I(txt('내년', FM, 60, WHITE), 780, 600, 1.7), I(icon('변화_상승화살표',190),780,700,1.9,'pop'), I(txt('3.7%', FB, 175, YELLOW), 780, 920, 2.3),
          I(txt('올해보다 0.8%p 높아요', FM, 54, SUB), 540, 1200, 3.4)]
    it += SUB_(['인상률은 올해 2.9%에서'], 0.4, 2.7) + SUB_(['내년 3.7%로 높아졌습니다.'], 2.7, 5.2)
    S.append((5.2, it))
    # 4 ① 숫자 (월 환산)
    it = [I(icon('시간_시계',200),185,390,0.25,'pop'), I(icon('돈_지갑',290),540,345,0.1,'pop'), I(icon('시간_달력',200),895,390,0.4,'pop'),
          I(txt('하루 8시간 · 주 5일', FM, 76, WHITE), 540, 740, 0.8), COUNT(223,'만원',540,840,1.3,230,110,1.0),
          I(txt('정확히 223만 6,300원', FM, 56, SUB), 540, 1190, 2.8)]
    it += SUB_(['하루 8시간, 주 5일 일하면'], 0.4, 2.8) + SUB_(['월 223만 6,300원입니다.'], 2.8, 5.5)
    S.append((5.5, it))
    # 5 기본 카드: 시행일
    it = [I(icon('시간_달력',400),540,330,0.1,'pop'),
          I(txt('2027년 1월 1일', FB, 120, WHITE, maxw=920), 540, 790, 0.6), I(txt('부터 적용', FB, 110, YELLOW), 540, 950, 0.9),
          I(icon('생활_커피잔',150),270,1120,1.6,'pop'), I(icon('생활_장바구니',150),450,1120,1.8,'pop'),
          I(icon('일_서류가방',150),630,1120,2.0,'pop'), I(icon('집_아파트',150),810,1120,2.2,'pop'),
          I(txt('모든 업종 · 모든 사업장 동일 적용', FM, 52, SUB, maxw=920), 540, 1310, 2.6)]
    it += SUB_(['업종에 상관없이 모든 사업장에'], 0.4, 2.6) + SUB_(['2027년 1월 1일부터 적용됩니다.'], 2.6, 5.2)
    S.append((5.2, it))
    # 6 기본 카드: 확인 방법
    it = [I(icon('돈_계산기',200),185,400,0.3,'pop'), I(icon('도구_돋보기',330),540,340,0.1,'pop'), I(icon('돈_영수증',200),895,400,0.45,'pop'),
          I(txt('내 급여,', FB, 130, WHITE), 540, 780, 0.7), I(txt('괜찮을까?', FB, 160, YELLOW), 540, 940, 1.0, 'pop', 0.5),
          I(txt('고용노동부 최저임금 모의계산기', FM, 52, SUB, maxw=920), 540, 1200, 2.4), I(txt('moel.go.kr', FB, 46, YELLOW), 540, 1285, 2.8)]
    it += SUB_(['내 급여가 기준에 맞는지는'], 0.4, 2.8) + SUB_(['고용노동부 모의계산기로','확인할 수 있습니다.'], 2.8, 5.2)
    S.append((5.2, it))
    # 7 마무리
    it = [I(icon('알림_확성기',200),185,400,0.3,'pop'), I(icon('기관_정부건물',290),540,350,0.1,'pop'), I(icon('서류_신청서',200),895,400,0.45,'pop'),
          I(txt('CATCH NEWS', FS, 96, WHITE), 540, 760, 0.7),
          I(txt('더 자세한 내용은 원문에서 확인하세요', FM, 46, WHITE, maxw=920), 540, 960, 1.2),
          I(txt('출처: 정책브리핑', FM, 44, SUB), 540, 1120, 1.6), I(txt('(대한민국 정책기자단), 2026.08.12', FM, 38, SUB), 540, 1185, 1.7)]
    it += SUB_(['자세한 내용은 원문에서 확인하세요.'], 0.4, 3.2)
    S.append((3.2, it))
    return S

def compose(S, style, g, t_global, starts, frames):
    k = max(i for i, s in enumerate(starts) if t_global >= s); lt = t_global - starts[k]
    bg, ov = frames[k]; out = bg.convert('RGBA')
    cur = draw_items(S[k][1], lt)
    if k > 0 and lt < 0.3:   # 장면 전환: 짧은 슬라이드 0.3초
        e = ease_out(lt/0.3); prev = draw_items(S[k-1][1], S[k-1][0])
        out.alpha_composite(prev, (round(-e*W), 0)); out.alpha_composite(cur, (round((1-e)*W), 0))
    else: out.alpha_composite(cur)
    out.alpha_composite(ov); return out.convert('RGB')

def main():
    mode = sys.argv[1]; S = scenes(); total = len(S)
    starts = [sum(s[0] for s in S[:i]) for i in range(total)]
    if mode == 'stills':   # 틀 4안 비교: 장면 2(숫자)의 완성 화면
        ims = []
        for st in 'ABCD':
            fr = [frame(st, n+1, total) for n in range(total)]
            ims.append(compose(S, st, None, starts[1]+S[1][0]-0.05, starts, fr).resize((405,720), Image.LANCZOS))
        sheet = Image.new('RGB', (405*4+30, 720), (50,50,50))
        for i, im in enumerate(ims): sheet.paste(im, (i*415, 0))
        sheet.save(sys.argv[2]); return
    style, out = sys.argv[2], sys.argv[3]
    frames = [frame(style, n+1, total) for n in range(total)]
    p = subprocess.Popen(['ffmpeg','-y','-loglevel','error','-f','rawvideo','-pix_fmt','rgb24','-s',f'{W}x{H}','-r',str(FPS),'-i','-',
                          '-c:v','libx264','-preset','veryfast','-crf','18','-pix_fmt','yuv420p',out], stdin=subprocess.PIPE)
    dur = sum(s[0] for s in S)
    for n in range(int(dur*FPS)): p.stdin.write(compose(S, style, None, n/FPS, starts, frames).tobytes())
    p.stdin.close(); p.wait()
if __name__ == '__main__': main()
