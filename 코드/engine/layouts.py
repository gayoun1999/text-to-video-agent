"""장면 유형(layout) 8가지 → 기존 render_news2 그리기 함수(T, IC, COUNTL ...) 호출로 바꾼다.

JSON 칸(slot) 공통 규칙
- 글자 칸: "문자열" 또는 {"text": ..., "at": "낭독문 속 단어"} / {"t": 초}
  필요할 때만 덮어쓰기: size, x, y, font(B/M/L), color(white/sub/yellow/red/gray), kind(rise/pop/fade), maxw, dur
- 아이콘 칸: "이름" 또는 {"name": ..., "at": ...}, 덮어쓰기: h, cx, cy
- "at" 이 가리키는 단어가 들리기 0.1초 전에 등장한다 (render_news2.EFFECT_LEAD).
"""
import json, os
import render_news2 as RN
from render_news2 import T, L, R, RULE, VLINE, DOT, COUNTL, IC, CT, kicker, icon, land, FB, FM, FL, WHITE, YELLOW, RED
from render_news2 import GREEN, BAR, BLOCK, DASH, PILL, ARROW_DOWN, BADGE, SCALE

# ── 화면값: 영상 피드백으로 바뀔 수 있는 기본 크기 (feedback.py 가 승인된 규칙으로 규칙/화면값.json 에 덮어쓴다) ──
KNOB_DEFAULTS = {     # 키: (기본값, 설명) — 기본값은 확정 영상들의 값
    'icon.intro': (240, '도입 장면 아이콘 높이(px)'),
    'icon.count_split': (190, '핵심 숫자(카운트업) 장면 아이콘 높이(px)'),
    'icon.big_number': (190, '큰 숫자 장면 아이콘 높이(px)'),
    'icon.stack': (190, '위아래 비교 장면 아이콘 높이(px)'),
    'icon.list_rows': (190, '항목 나열 장면 아이콘 높이(px)'),
    'icon.two_col': (160, '2단 대비 장면 아이콘 높이(px, 칸마다)'),
    'icon.timeline': (120, '일정 장면 아이콘 높이(px, 줄마다)'),
    'icon.closing': (250, '마무리 장면 아이콘 높이(px)'),
    'icon.vs': (340, '찬반 대립 장면 아이콘 높이(px, 칸마다) — 2단 대비(160)의 2배 이상 [확정 2026-11-18]'),
    'text.intro.title': (130, '도입 큰 제목 글자 크기(px)'),
    'text.intro.highlight': (160, '도입 노랑 질문 글자 크기(px)'),
    'text.big_number.number': (230, '큰 숫자 장면의 숫자 글자 크기(px)'),
    'text.list_rows.value': (110, '항목 나열 오른쪽 빨강 값 글자 크기(px)'),
    'text.closing.title': (120, '마무리 흰 큰 글자 크기(px)'),
    'text.closing.question': (150, '마무리 노랑 질문 글자 크기(px)'),
}
KNOB_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), '규칙', '화면값.json')


def knob_overrides():
    try: return {k: v for k, v in json.load(open(KNOB_FILE, encoding='utf-8')).items() if k in KNOB_DEFAULTS}
    except (FileNotFoundError, ValueError): return {}


KNOBS = knob_overrides()                       # 프로세스가 시작할 때 한 번 읽는다 (run.py·plan.py 는 매번 새로 시작)
def K(key): return KNOBS.get(key, KNOB_DEFAULTS[key][0])


FONTS = {'B': FB, 'M': FM, 'L': FL}
COLORS = {'white': WHITE, 'sub': RN.SUB, 'yellow': YELLOW, 'red': RED, 'green': GREEN, 'gray': (90, 90, 90)}
ARROWS = {'up': '변화_상승화살표', 'down': '변화_하락화살표'}
STYLE_KEYS = ('font', 'size', 'color', 'x', 'y', 'kind', 'maxw', 'dur')


def when(tm, s, default=None):
    """칸의 등장 시각: t(초) > at(단어) > 기본값"""
    if isinstance(s, dict):
        if 't' in s: return s['t']
        if 'at' in s: return tm.at(s['at'])
    if default is None: raise SystemExit(f'등장 시각("at" 또는 "t")이 없어요: {s}')
    return default


def text(tm, s, d, t0=None):
    """글자 칸 하나 → T(...). d = 장면 유형이 정한 기본 스타일"""
    if isinstance(s, str): s = {'text': s}
    st = dict(d)
    for k in STYLE_KEYS:
        if k in s: st[k] = s[k]
    if t0 is None: t0 = when(tm, s, st.get('t'))
    return T(s['text'], FONTS[st['font']], st['size'], COLORS[st['color']], st['x'], st['y'], t0,
             st.get('kind', 'rise'), maxw=st.get('maxw'), dur=st.get('dur', 0.4))


def ic(tm, s, d, t0=None):
    """아이콘 칸 하나 → IC(...) (가운데 좌표 기준)"""
    if isinstance(s, str): s = {'name': s}
    if t0 is None: t0 = when(tm, s, d.get('t'))
    return IC(s['name'], s.get('h', d['h']), s.get('cx', d.get('cx', 540)), s.get('cy', d['cy']), t0)


ICON_ROW_STEP, ICON_ROW_MAX = 0.18, 10      # [임의 2026-11-22 가연님 "폰 아이콘 8개 띵띵띵"] 하나씩 0.18초 간격 (효과음이 겹치지 않게 0.12초 넘게)


def icon_row(tm, s, cy, max_h=130, width=780, gap=18):
    """같은 아이콘 n 개를 가로 한 줄로, at 단어부터 하나씩 pop (아이콘마다 효과음). 가운데 540 ± 390 = 안전영역(60~940) 안에 들어가게 크기를 줄인다"""
    n = max(1, min(int(s.get('n', 1)), ICON_ROW_MAX)); h = s.get('h', max_h)
    while h > 40 and icon(s['name'], h).width * n + gap * (n - 1) > width: h -= 4
    w = icon(s['name'], h).width; x = 540 - (w * n + gap * (n - 1)) / 2; t0 = when(tm, s); out = []
    for i in range(n):
        it = IC(s['name'], h, x + w / 2, s.get('cy', cy), t0 + i * s.get('step', ICON_ROW_STEP)); it['row_'] = True   # 줄 전체가 가운데 정렬 (정렬 검사는 줄 단위)
        out.append(it); x += w + gap
    return out


RATIO_ICON, RATIO_H, RATIO_GAP = '사람_한명', 120, 40   # [2026-11-22 가연님 시안 A] 10명 중 k명: 빈 칸 = 하얀 윤곽선, 칠한 칸 = 원래 아이콘


def _outline(im, w=6):
    """아이콘 실루엣 바깥 윤곽선만 (하양). 가장자리가 잘리지 않게 w 만큼 여백을 둔다"""
    from PIL import Image, ImageChops, ImageFilter
    pad = Image.new('RGBA', (im.width + 2 * w, im.height + 2 * w), (0, 0, 0, 0)); pad.alpha_composite(im, (w, w))
    a = pad.split()[3].point(lambda v: 255 if v > 40 else 0)
    edge = ImageChops.subtract(a.filter(ImageFilter.MaxFilter(w * 2 + 1)), a)
    out = Image.new('RGBA', pad.size, (0, 0, 0, 0)); out.paste(Image.new('RGBA', pad.size, WHITE + (255,)), (0, 0), edge); return out


def ratio_count(pct):
    """퍼센트 → 10칸 중 칠할 칸 (반올림, 38% → 4)"""
    return int(float(pct) / 10 + 0.5)


def ratio_grid(tm, s, top, show_t):
    """10명 중 k명 (5명씩 2줄): show_t 에 빈 윤곽선 10개 → at 단어부터 앞에서 k개가 하나씩 칠해짐(효과음) → 아래 문구 '38% · 10명 중 약 4명'"""
    k = ratio_count(s['percent']); im = icon(RATIO_ICON, RATIO_H); ol = _outline(im); w = im.width
    x0 = 540 - (5 * w + 4 * RATIO_GAP) / 2; tf = when(tm, s); out = []
    for i in range(10):
        r, c = divmod(i, 5); cx = x0 + c * (w + RATIO_GAP) + w / 2; y = top + r * (RATIO_H + 30)
        ft = tf + i * ICON_ROW_STEP if i < k else None
        o = RN.I(ol, cx, y - 6, show_t, 'fade', 0.4, ft); o['row_'] = True; out.append(o)          # 칠해지는 순간 윤곽선은 사라진다
        if i < k: f = IC(RATIO_ICON, RATIO_H, cx, y + RATIO_H / 2, ft); f['row_'] = True; out.append(f)
    cap = f"{s['text']} · 10{s.get('unit', '명')} 중 약 {k}{s.get('unit', '명')}"
    out.append(CT(cap, FL, 38, RN.SUB, 540, top + 2 * RATIO_H + 30 + 22, tf + max(k - 1, 0) * ICON_ROW_STEP))
    return out


def kick(tm, s):
    """맨 위 작은 머리말 (y=290)"""
    if isinstance(s, str): s = {'text': s}
    return kicker(s['text'], when(tm, s, 0.1))


def color(c, default):
    return COLORS[c] if isinstance(c, str) else tuple(c) if c else default


# ── 1 도입: 작은 제목 + 큰 제목 + 노랑 강조 + 아이콘 1개 ─────────────
def fit_size(s, font, size, minsize, maxw=852):
    """문구가 한 줄(maxw)에 들어가는 가장 큰 글자 크기 (size 이하). minsize 보다 작아져야 하면 minsize (그때는 두 줄로 접힘)"""
    s = s if isinstance(s, str) else s['text']
    while size > minsize and RN.txt(s, font, size, WHITE).width > maxw: size -= 2
    return size


def intro(tm, sc):
    if sc.get('_fit'):          # 도입 큰 제목은 문구 길이에 맞춰 크기 조절 [확정 2026-11-21 가연님, 선택적 LLM]: 흰 줄은 한 줄, 노랑 줄은 너무 길면 두 줄
        ts = fit_size(sc['title'], FB, K('text.intro.title'), 80); hs = fit_size(sc['highlight'], FB, K('text.intro.highlight'), 112)
        hy = 520 + round(ts * 1.31)
        return [text(tm, sc['label'], dict(font='L', size=40, color='sub', x=80, y=440, t=0.1)),
                text(tm, sc['title'], dict(font='B', size=ts, color='white', x=80, y=520, maxw=852)),
                text(tm, sc['highlight'], dict(font='B', size=hs, color='yellow', x=80, y=hy, kind='pop', maxw=852, dur=0.5)),
                ic(tm, sc['icon'], dict(h=K('icon.intro'), cy=1200))]
    return [text(tm, sc['label'], dict(font='L', size=40, color='sub', x=80, y=440, t=0.1)),
            text(tm, sc['title'], dict(font='B', size=K('text.intro.title'), color='white', x=80, y=520, maxw=852)),
            text(tm, sc['highlight'], dict(font='B', size=K('text.intro.highlight'), color='yellow', x=80, y=690, kind='pop', maxw=852, dur=0.5)),
            ic(tm, sc['icon'], dict(h=K('icon.intro'), cy=1200))]


# ── 2 일정: 날짜 3개 + 설명 + 아이콘, 점과 세로선 ─────────────────────
def timeline(tm, sc):
    it = [kick(tm, sc['kicker'])]
    for i, s in enumerate(sc['titles']):
        it.append(text(tm, s, dict(font='B', size=84, color='white', x=80, y=350 + 100 * i, t=round(0.1 + 0.15 * i, 2))))
    rows = sc['rows']; y0, gap = sc.get('row_y', 690), sc.get('row_gap', 190)
    ys = [y0 + gap * i for i in range(len(rows))]
    for i, r in enumerate(rows):
        t0, y = when(tm, r), ys[i]
        it += [DOT(110, y + 20, t0), T(r['date'], FB, 64, WHITE, 170, y, t0), T(r['desc'], FL, 40, RN.BODY, 170, y + 84, t0),
               IC(r['icon'], K('icon.timeline'), 790, y + 54, t0)]
        if i < len(rows) - 1: it.append(VLINE(110, y + 62, ys[i + 1] + 16, t0 + 0.5, c=(235, 235, 235)))
    return it


# ── 3 핵심 숫자: 카운트업 + 아래 2칸(왼쪽 증감 빨강 / 오른쪽 값) ─────────
def count_split(tm, sc):
    c = sc['count']; dur = c.get('dur', 1.1)
    tm.hold_count(c['say'], dur)            # 스포 방지: 다른 시각을 계산하기 전에 음성 시작을 늦춘다
    left, right = sc['left'], sc['right']
    rule_t = when(tm, sc['rule']) if 'rule' in sc else when(tm, left)
    it = [kick(tm, sc['kicker']),
          text(tm, sc['title'], dict(font='B', size=72, color='white', x=80, y=350)),
          text(tm, sc['note'], dict(font='L', size=34, color='sub', x=80, y=450)),
          COUNTL(c['value'], c['unit'], 80, 590, land(tm, c['say'], dur), 220, 90, dur),
          RULE(930, rule_t, WHITE, 3), VLINE(540, 960, 1160, rule_t)]
    lt = when(tm, left)
    it += [text(tm, left['label'], dict(font='L', size=34, color='sub', x=80, y=962), lt),
           L(icon(ARROWS[left.get('arrow', 'up')], 84), 80, 1030, lt, 'pop'),
           text(tm, dict(left.get('value_style', {}), text=left['value']), dict(font='B', size=104, color='red', x=184, y=1022), lt)]
    rt = when(tm, right)
    it += [text(tm, right['label'], dict(font='L', size=34, color='sub', x=580, y=962), rt),
           text(tm, dict(right.get('value_style', {}), text=right['value']), dict(font='B', size=104, color='white', x=580, y=1022), rt)]
    it += icon_row(tm, sc['icon_row'], 1270) if 'icon_row' in sc else [ic(tm, sc['icon'], dict(h=K('icon.count_split'), cy=1270))]
    return it


# ── 4 큰 숫자: 큰 숫자 + (선택) 선 아래 라벨·순위·증감 ───────────────────
def big_number(tm, sc):
    it = [kick(tm, sc['kicker']),
          text(tm, sc['title'], dict(font='B', size=72, color='white', x=80, y=350, maxw=852)),
          text(tm, sc['note'], dict(font='L', size=34, color='sub', x=80, y=450))]
    if 'lead' in sc: it.append(text(tm, sc['lead'], dict(font='L', size=44, color='sub', x=80, y=600)))
    it.append(text(tm, sc['number'], dict(font='B', size=K('text.big_number.number'), color='white', x=80, y=540, kind='pop', maxw=852)))
    if 'rule' in sc:      # 노랑 큰 글자(rank)가 있으면 선 → 라벨 → 큰 글자 순서로 (선 850, 라벨 890, 큰 글자 960: 확정 영상과 같게)
        it.append(RULE(sc['rule'].get('y', 850 if 'rank' in sc else 930), when(tm, sc['rule']), WHITE, 3))
    if 'label' in sc:     # 노랑 큰 글자(rank)가 있으면 라벨은 선 위로 (확정 영상 고령빈곤·서논술형에서 손으로 정한 자리와 같게)
        ld = dict(font='L', size=44, color='sub', x=80, y=890) if 'rank' in sc else dict(font='L', size=34, color='sub', x=80, y=962)
        it.append(text(tm, sc['label'], ld))
    if 'rank' in sc: it.append(text(tm, sc['rank'], dict(font='B', size=260, color='yellow', x=80, y=960, kind='pop', maxw=852)))   # 길면 폭에 맞춰 줄인다
    if 'delta' in sc:
        d = sc['delta']; t0 = when(tm, d)
        it += [L(icon(ARROWS[d.get('arrow', 'up')], 84), 80, d.get('arrow_y', 1030), t0, 'pop'),
               text(tm, {k: d[k] for k in ('text', 'size', 'y', 'color') if k in d}, dict(font='B', size=104, color='red', x=184, y=1022), t0)]
    if 'ratio' in sc: it += ratio_grid(tm, sc['ratio'], 960, when(tm, sc['number']))   # 퍼센트 → 10명 중 k명 그림 (선·라벨·아이콘 자리를 쓴다)
    elif 'icon_row' in sc: it += icon_row(tm, sc['icon_row'], 1290)          # 개수가 핵심이면 큰 아이콘 하나 대신 n 개 한 줄
    else: it.append(ic(tm, sc['icon'], dict(h=K('icon.big_number'), cy=1290)))
    return it


# ── 5 위아래 비교: 라벨+숫자 두 묶음, 사이에 선 ─────────────────────────
def stack(tm, sc):
    it = [kick(tm, sc['kicker']), text(tm, sc['title'], dict(font='B', size=72, color='white', x=80, y=350))]
    if 'note' in sc: it.append(text(tm, sc['note'], dict(font='L', size=34, color='sub', x=80, y=450)))
    base = [dict(label_y=550, value_y=605, value_size=100), dict(label_y=820, value_y=875, value_size=130)]
    ru = sc.get('rule', {})
    for i, r in enumerate(sc['rows']):
        t0 = when(tm, r); b = base[min(i, 1)]
        if i > 0: it.append(RULE(ru.get('y', 780), t0, color(ru.get('color'), (90, 90, 90)), ru.get('w', 2)))
        tv = tm.at(r['value_at']) if r.get('value_at') else t0          # 숫자가 라벨보다 늦게 들리면 value_at
        it += [T(r['label'], FL, r.get('label_size', 44), WHITE, 80, r.get('label_y', b['label_y']), t0),
               T(r['value'], FB, r.get('value_size', b['value_size']), WHITE, 80, r.get('value_y', b['value_y']), tv, r.get('kind', 'rise'), maxw=852)]
    it.append(ic(tm, sc['icon'], dict(h=K('icon.stack'), cy=1190)))
    return it


# ── 6 항목 나열: 항목 3개 + 오른쪽 빨강 값 ─────────────────────────────
def list_rows(tm, sc):
    it = [kick(tm, sc['kicker']), text(tm, sc['title'], dict(font='B', size=84, color='white', x=80, y=350, maxw=852))]
    for i, r in enumerate(sc['rows']):
        t0 = when(tm, r); y = 560 + 220 * i
        it += [RULE(y - 20, t0), T(r['label'], FB, 56, WHITE, 80, y + 40, t0), R(r['value'], FB, K('text.list_rows.value'), RED, 900, y + 10, t0)]
    it.append(ic(tm, sc['icon'], dict(h=K('icon.list_rows'), cy=1290)))
    return it


# ── 7 2단 대비: 아이콘·제목·(큰 숫자)·설명, 가운데 세로선 ───────────────
def two_col(tm, sc):
    it = [kick(tm, sc['kicker']), text(tm, sc['title'], dict(font='B', size=80, color='white', x=80, y=350, t=0.1, maxw=852))]
    dv = sc.get('divider', {})
    it.append(VLINE(509, 560, dv.get('y1', 1190), when(tm, dv) if ('at' in dv or 't' in dv) else when(tm, sc['cols'][0])))
    for cx, c in zip(sc.get('cx', [260, 758]), sc['cols']):
        g = lambda k, d: c.get(k, sc.get(k, d))
        t0 = when(tm, c)
        it += [IC(c['icon'], K('icon.two_col'), cx, 650, t0), CT(c['head'], FB, g('head_size', 72), WHITE, cx, 760, t0)]
        if 'big' in c: it.append(CT(c['big'], FB, 120, WHITE, cx, 850, t0))
        # 큰 숫자(y 850, 120px → 아래 끝 약 951)가 있으면 설명 줄은 그 아래서 시작 [2026-11-29: 평가 영상 거의 모두가 첫 작성 때 여기서 겹침]
        y0, dl = g('lines_y', 990 if 'big' in c else 870), g('lines_delay', 0.25)
        it += [CT(l, FL, 34, RN.BODY, cx, y0 + i * 54, t0 + dl) for i, l in enumerate(c.get('lines', []))]
    return it


# ── 8 마무리: 글자 줄 여러 개 + 아이콘 1~2개 (질문 한 문장으로 끝) ────────
CLOSING_STYLES = {   # 마무리 글자 줄의 역할 → 스타일 (AI 는 역할만 고른다)
    'title': dict(font='B', size=120, color='white', maxw=852),
    'question': dict(font='B', size=150, color='yellow', kind='pop', maxw=852, dur=0.5),
    'note': dict(font='L', size=44, color='sub'),
    'link': dict(font='B', size=56, color='yellow')}


SUB_TOP = 1390    # 자막 띠 위쪽 (이 위로 글자·아이콘을 끝낸다)


def closing(tm, sc):
    lines, icons = sc['lines'], sc.get('icons', [])
    CLOSING_ICON_H = K('icon.closing')
    styles = dict(CLOSING_STYLES, title=dict(CLOSING_STYLES['title'], size=K('text.closing.title')),
                  question=dict(CLOSING_STYLES['question'], size=K('text.closing.question')))
    manual = any(isinstance(s, dict) and ('y' in s or 'size' in s) for s in lines)   # 줄 자리·크기를 손으로 정한 설계는 그대로

    def lay(f):
        """줄을 위에서부터 쌓는다. f = 글자 크기 배율 (손으로 정하지 않은 줄만). → (요소들, 마지막 줄 아래 y)"""
        out, y = [], 350
        for s in lines:
            if isinstance(s, dict) and s.get('type') == 'rule':         # 줄 사이 가로선 {"type": "rule", "at": ...}
                ry = s.get('y', y + 10); out.append(RULE(ry, when(tm, s), WHITE, 3)); y = ry + 50; continue
            d = dict(styles.get(s.get('style', 'title') if isinstance(s, dict) else 'title'), x=80, y=y)
            if not manual:          # 자동 배치: 물음표 같은 글자가 오른쪽 안전선(940)을 넘지 않게 폭을 840 으로
                d['maxw'] = 840
                if f < 1: d['size'] = round(d['size'] * f)
            out.append(text(tm, s, d))
            size = s.get('size', d['size']) if isinstance(s, dict) else d['size']
            y = (s.get('y', y) if isinstance(s, dict) else y) + round(size * 1.4)   # y 를 안 적으면 앞 줄 아래에 자동으로 쌓는다
        return out, y

    vote = sc.get('vote'); VOTE_H = 150 if vote else 0       # 투표형 마무리: 질문 아래 "찬성 / 반대" 두 버튼 (찬반 유형, 2026-11-18)
    body, end = lay(1.0)
    if not manual:      # 줄이 많아 아이콘 자리까지 내려오면 글자를 조금씩 줄인다 (최대 60%까지)
        room = SUB_TOP - VOTE_H - (CLOSING_ICON_H + 20 if icons else 0); f = 1.0
        while end > room and f > 0.6: f = round(f - 0.05, 2); body, end = lay(f)
    it = [kick(tm, sc['kicker'])] + body
    if vote:      # 투표 버튼은 질문 줄 바로 아래, 아이콘이 있으면 그 아래로 밀린다
        tvt = when(tm, vote); by = min(end + 20, SUB_TOP - 130)
        it += [D(PILL(vote['labels'][0], 380, 110, 290, by, tvt, fill=GREEN, outline=None, tc=(0, 0, 0), size=64, kind='pop')),
               D(PILL(vote['labels'][1], 380, 110, 710, by, tvt, fill=RED, outline=None, tc=WHITE, size=64, kind='pop'))]
        end += VOTE_H
    cy = 1050 if manual else max(1050, end + 10 + CLOSING_ICON_H // 2)   # 아이콘은 마지막 줄 아래 (예전 기본 자리 1050 보다 위로는 안 감)
    cxs = {1: [540], 2: [330, 750], 3: [270, 540, 810]}.get(len(icons), [540] * len(icons))
    for s, cx in zip(icons, cxs):
        it.append(ic(tm, s, dict(h=CLOSING_ICON_H, cy=cy, cx=cx)))
    return it


def D(it):
    """일부러 겹치게 쌓는 장식 요소 표시 (겹침·정렬 검사에서 뺀다)"""
    it['deco'] = True; return it


# ══ 새 장면 모양 (2026-11-18 가연님 수정사항: 찬반·원인결과 유형) ═══════════════════════
# 선택적 LLM 조건에서만 AI 에게 알려 준다 (plan.schema(new=True)). 전부 LLM(all_llm)은 이 모양을 모른다.

# ── 9 막대 비교: 두 숫자가 막대로 자라고, 격차를 노랑으로 ─────────────────
def bars(tm, sc):
    bs = sc['bars']
    it = [kick(tm, sc['kicker']), text(tm, sc['title'], dict(font='B', size=72, color='white', x=80, y=350, maxw=852))]
    if 'note' in sc: it.append(text(tm, sc['note'], dict(font='L', size=34, color='sub', x=80, y=450)))
    if all(float(b['num']) < 0 or str(b['value']).strip()[:1] in '-−▼' for b in bs):
        return it + bars_down(tm, sc)                     # 둘 다 하락(음수) → 위에서 아래로 [2026-11-29: 평가 E6 하락을 위로 그림]
    nums = [abs(float(b['num'])) for b in bs]; mx = max(nums); H, base, BW, cxs = 560, 1200, 300, (290, 710)
    hs = [round(H * n / mx) for n in nums]
    for i, b in enumerate(bs):
        t0 = when(tm, b); tv = tm.at(b['value_at']) if b.get('value_at') else t0 + 0.6
        it += [BAR(cxs[i] - BW // 2, base, BW, [(hs[i], WHITE)], t0),
               CT(b['value'], FB, 100, WHITE, cxs[i], base - hs[i] - 125, tv, maxw=400),
               CT(b['label'], FM, 48, WHITE, cxs[i], base + 18, t0)]
    g = sc.get('gap')
    if g and len(bs) == 2:
        hi, lo = (0, 1) if hs[0] >= hs[1] else (1, 0); tg = when(tm, g)
        it += [D(BAR(cxs[hi] - BW // 2, base - hs[lo], BW, [(hs[hi] - hs[lo], YELLOW)], tg, 0.5)),         # 큰 막대의 윗부분(격차)이 노랗게
               D(DASH(cxs[0] + BW // 2, cxs[1] - BW // 2, base - hs[lo], tg)),
               CT(g['text'], FB, 56, YELLOW, 500, base + 105, tg, maxw=860)]
    return it


def bars_down(tm, sc):
    """bars 의 하락(음수) 모양: 위쪽 0 기준선에서 아래로 자라는 막대, 이름은 기준선 위, 값은 막대 끝 아래, 격차는 긴 막대의 아랫부분이 노랗게"""
    bs = sc['bars']; nums = [abs(float(b['num'])) for b in bs]; mx = max(nums) or 1; H, top, BW, cxs = 480, 600, 300, (290, 710)
    hs = [max(1, round(H * n / mx)) for n in nums]; it = []
    for i, b in enumerate(bs):
        t0 = when(tm, b); tv = tm.at(b['value_at']) if b.get('value_at') else t0 + 0.6
        it += [RN.BAR_DOWN(cxs[i] - BW // 2, top, BW, [(hs[i], WHITE)], t0),
               CT(b['value'], FB, 100, WHITE, cxs[i], top + hs[i] + 20, tv, maxw=400),
               CT(b['label'], FM, 48, WHITE, cxs[i], top - 78, t0)]
    g = sc.get('gap')
    if g and len(bs) == 2:
        hi, lo = (0, 1) if hs[0] >= hs[1] else (1, 0); tg = when(tm, g)
        it += [D(RN.BAR_DOWN(cxs[hi] - BW // 2, top + hs[lo], BW, [(hs[hi] - hs[lo], YELLOW)], tg, 0.5)),
               D(DASH(cxs[0] + BW // 2, cxs[1] - BW // 2, top + hs[lo], tg)),
               CT(g['text'], FB, 56, YELLOW, 500, top + H + 150, tg, maxw=860)]
    return it


# ── 10 찬반 대립: 좌우 분할 + 찬성 초록 / 반대 빨강 + 가운데 VS + 큰 아이콘 ────
def vs(tm, sc):
    it = [kick(tm, sc['kicker']), text(tm, sc['title'], dict(font='B', size=80, color='white', x=80, y=350, t=0.1, maxw=852))]
    tones = [GREEN, RED]; dark = [(10, 48, 30), (60, 18, 18)]; xs = [(60, 425), (515, 425)]; cxs = [272, 727]
    for c, tone, dk, (x0, w), cx in zip(sc['cols'], tones, dark, xs, cxs):
        t0 = when(tm, c)
        it += [D(BLOCK(x0, 540, w, 820, dk, t0)), D(BLOCK(x0, 540, w, 10, tone, t0)),
               CT(c['head'], FB, 80, tone, cx, 580, t0, maxw=w - 40),
               IC(c['icon'], K('icon.vs'), cx, 940, t0)]
        it += [CT(l, FL, 34, RN.BODY, cx, 1135 + i * 54, t0 + 0.25, maxw=w - 30) for i, l in enumerate(c.get('lines', []))]
    dv = sc.get('divider', {}); tdv = when(tm, dv) if ('at' in dv or 't' in dv) else when(tm, sc['cols'][1])
    it += [VLINE(500, 560, 1340, when(tm, sc['cols'][0]), c=(0, 0, 0)), D(BADGE('VS', 500, 640, 130, tdv))]       # 검은 가운데 선: 두 칸 아이콘이 이 선 기준으로 대칭임을 검사기에 알린다
    return it


# ── 11 원인 → 결과 체인: 단계 상자를 노란 화살표로 잇는다 (원인·결과 유형의 시그니처 장면) ──
def chain(tm, sc):
    ns = sc['nodes']; n = len(ns); NH, y0 = 120, 500
    gap = max(50, min(90, (1380 - y0 - n * NH) // max(n - 1, 1)))
    it = [kick(tm, sc['kicker']), text(tm, sc['title'], dict(font='B', size=72, color='white', x=80, y=350, maxw=852))]
    for i, nd in enumerate(ns):
        t0 = when(tm, nd); y = y0 + i * (NH + gap); last = i == n - 1
        if i: it.append(ARROW_DOWN(500, y - gap + 8, gap - 16, max(0.05, t0 - 0.2)))
        it.append(PILL(nd['text'], 780, NH, 500, y, t0, fill=YELLOW if last else None, outline=None if last else WHITE, tc=(0, 0, 0) if last else WHITE, size=52))
    return it


# ── 12 상한선 게이지: 필요한 만큼 막대 + 상한 점선 + 넘친 만큼 빨강 "못 올림" ──
def gauge(tm, sc):
    need, cap = float(sc['needed']), float(sc['cap']); H, base, CX, BW = 620, 1260, 270, 300
    ch = round(H * cap / need); b, cp, ov = sc['bar'], sc['cap_mark'], sc['over']
    t0 = when(tm, b); tv = tm.at(b['value_at']) if b.get('value_at') else t0 + 0.6
    it = [kick(tm, sc['kicker']), text(tm, sc['title'], dict(font='B', size=72, color='white', x=80, y=350, maxw=852))]
    if 'note' in sc: it.append(text(tm, sc['note'], dict(font='L', size=34, color='sub', x=80, y=450)))
    it += [BAR(CX - BW // 2, base, BW, [(ch, WHITE), (H - ch, RED)], t0),
           CT(b['value'], FB, 100, WHITE, CX, base - H - 125, tv, maxw=400), CT(b['label'], FM, 48, WHITE, CX, base + 18, t0)]
    tc = when(tm, cp); ly = base - ch
    it += [D(DASH(100, 940, ly, tc)), T(cp['text'], FB, 56, YELLOW, 480, ly + 14, tc, maxw=440)]
    to = when(tm, ov); it.append(T(ov['text'], FB, 56, RED, 480, base - H + (H - ch) // 2 - 32, to, maxw=440))
    return it


# ── 13 저울: 양쪽에 올린 두 가지가 흔들리다가 기울지 않고 멈춘다 ─────────────
SCALE_STYLES = {'title': dict(font='B', size=96, color='white', maxw=840), 'question': dict(font='B', size=104, color='yellow', kind='pop', maxw=840, dur=0.5),
                'note': dict(font='L', size=40, color='sub', maxw=840), 'link': dict(font='B', size=52, color='yellow', maxw=840)}


def scale(tm, sc):
    it = [kick(tm, sc['kicker']), SCALE(500, 640, when(tm, sc['scale']))]
    for s_, cx in zip((sc['left'], sc['right']), (190, 810)):
        it.append(CT(s_['text'], FB, 44, WHITE, cx, 1075, when(tm, s_), maxw=330))
    y = 1160
    for s_ in sc.get('lines', []):
        d = dict(SCALE_STYLES[s_.get('style', 'title')], x=80, y=y); it.append(text(tm, s_, d)); y += round(d['size'] * 1.3)
    return it


LAYOUTS = dict(intro=intro, timeline=timeline, count_split=count_split, big_number=big_number,
               stack=stack, list_rows=list_rows, two_col=two_col, closing=closing,
               bars=bars, vs=vs, chain=chain, gauge=gauge, scale=scale)
NEW_LAYOUTS = ('bars', 'vs', 'chain', 'gauge', 'scale')    # 2026-11-18 이후 선택적 LLM 만 아는 장면 모양 (all_llm 스키마에서는 뺀다)
