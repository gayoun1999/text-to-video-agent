"""클로드 API 부르기 (기사 → 장면 설계 JSON 에 쓴다).
Caller 가 하는 일:
  정해진 JSON 모양으로만 답받기(output_config.format), 긴 지시문 캐시, 거절되면 서버가 다른 모델로 이어서 답하기(fallbacks),
  한국어 오류 메시지, 부를 때마다 비용·시간 기록(self.calls → plan.py 가 설계 JSON 옆 로그로 저장), 가짜 대답으로 시험(AI시험/{시나리오}/{단계}_{n}.json)
키: tts_tool/.env 의 ANTHROPIC_API_KEY (화면·기록에 값을 남기지 않는다)
"""
import datetime, json, os, re
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(os.path.dirname(HERE))
TEST_DIR = os.path.join(HERE, 'AI시험')
MODEL = 'claude-opus-5-5'            # 장면 설계·고치기
CHECK_MODEL = 'claude-sonnet-5-5'    # 팩트체크·화면 검수 (설계한 모델과 다른 모델이 본다)
PRICE = {'claude-opus-5-5': (4.0, 20.0), 'claude-opus-5': (5.0, 25.0), 'claude-opus-4-8': (5.0, 25.0), 'claude-sonnet-5-5': (2.0, 10.0)}   # $/100만 토큰 (입력, 출력)


def api_key():
    p = os.path.join(ROOT, 'tts_tool', '.env')
    if os.path.exists(p):
        m = re.search(r'^\s*ANTHROPIC_API_KEY\s*=\s*(\S+)', open(p, encoding='utf-8-sig').read(), re.M)
        if m: return m.group(1).strip('"\'')
    return os.environ.get('ANTHROPIC_API_KEY', '')


def api_schema(s):
    """API 로 보낼 JSON 스키마: 구조화 출력이 받지 않는 개수 제한(minItems 2 이상, maxItems)을 뺀다.
    빠진 개수 제한은 받은 뒤 엔진이 본다 (plan.validate·규칙 검사). 2026-11-21 실제 API 시험에서 400 오류로 발견"""
    if isinstance(s, dict):
        out = {k: api_schema(v) for k, v in s.items() if k != 'maxItems' and not (k == 'minItems' and v not in (0, 1))}
        if isinstance(out.get('enum'), list) and len(out['enum']) > 20:   # 아이콘 이름 83개 같은 긴 목록은 문법이 너무 커진다 (400 "compiled grammar is too large")
            out.pop('enum')                                                # → 글자 칸으로 보내고, 받은 뒤 원래 스키마·검사기(아이콘 파일 확인)가 본다
        return out
    if isinstance(s, list): return [api_schema(v) for v in s]
    return s


PACK_MIN = 5      # 선택지가 이만큼 넘는 anyOf(장면 모양 13가지)는 API 로 보낼 때 접는다


def pack(s):
    """API 문법이 너무 커지는 것을 막는다 (2026-11-21 실제 API 400 "compiled grammar is too large"):
    layout 별 장면 모양 anyOf → {layout: 이름 목록, fields_json: 나머지 칸 전부를 JSON 문자열로}. 받은 뒤 unpack 으로 펼치고 원래 스키마로 검사한다"""
    if isinstance(s, dict):
        opts = s.get('anyOf')
        if isinstance(opts, list) and len(opts) >= PACK_MIN and all(isinstance(o, dict) and 'const' in (o.get('properties', {}).get('layout') or {}) for o in opts):
            names = [o['properties']['layout']['const'] for o in opts]
            return {'type': 'object', 'additionalProperties': False, 'required': ['layout', 'fields_json'],
                    'properties': {'layout': {'type': 'string', 'enum': names},
                                   'fields_json': {'type': 'string', 'description': '이 장면의 layout 외 나머지 칸 전부(spoken, subs, 그 layout 의 칸들)를 담은 JSON 객체 문자열. 지시문·예시의 장면 모양 그대로.'}}}
        return {k: pack(v) for k, v in s.items()}
    if isinstance(s, list): return [pack(v) for v in s]
    return s


def unpack(x):
    """pack 으로 접어 받은 장면 → 원래 모양으로 펼친다 (JSON 이 깨졌으면 BadJSON)"""
    if isinstance(x, dict):
        if set(x) == {'layout', 'fields_json'} and isinstance(x['fields_json'], str):
            try: f = json.loads(x['fields_json'])
            except ValueError as e: raise BadJSON(f"장면({x['layout']}) fields_json 을 읽지 못함: {e}", x['fields_json'])
            if not isinstance(f, dict): raise BadJSON(f"장면({x['layout']}) fields_json 이 객체가 아님", x['fields_json'])
            return dict({k: unpack(v) for k, v in f.items() if k != 'layout'}, layout=x['layout'])
        return {k: unpack(v) for k, v in x.items()}
    if isinstance(x, list): return [unpack(v) for v in x]
    return x


class BadJSON(ValueError):
    """AI 대답이 JSON 이 아님 (text = 받은 글자 그대로)"""
    def __init__(self, msg, text): super().__init__(msg); self.text = text


MARKS = {'스타일규칙': '# 뉴스한컷 쇼츠 스타일 규칙', '학습규칙': '# 학습 규칙 (영상 피드백', '장면설계_지시문': '# 뉴스한컷 장면 설계 지시문', '확정영상_예시': '### 예시:', '후킹레퍼런스': '# 후킹 레퍼런스 (가연님이'}


def prompt_info(sys_text, user):
    """AI 기록용: 프롬프트에 무엇이 들어갔나 (조건 비교 — 전부 LLM 에는 규칙 문서가 없어야 한다)"""
    import hashlib
    both = sys_text + '\n' + user
    return {'system_글자수': len(sys_text), 'user_글자수': len(user), '지문': hashlib.sha1(both.encode('utf-8')).hexdigest()[:8],
            '포함': {k: (m in both) for k, m in MARKS.items()}}


class Caller:
    """AI 부르기. mock 이면 AI시험/<시나리오>/{단계}_{n}.json 을 대답으로 쓴다 (키·비용 없음)"""

    def __init__(self, name, mock=None):
        self.name, self.mock, self.count, self.cost, self.calls = name, mock, {}, 0.0, []
        self.on_fail = None                                   # 실패해 멈추기 직전에 부른다 (plan.py 가 실패 회차 기록을 남긴다)
        self.client = None
        if not mock:
            key = api_key()
            if not key: raise SystemExit('클로드 API 키가 없어요. tts_tool/.env 에 ANTHROPIC_API_KEY=키 한 줄을 넣어 주세요.')
            try: import anthropic
            except ImportError: raise SystemExit('anthropic 라이브러리가 없어요. 뉴스한컷 폴더 명령창에서 python -m pip install -r requirements.txt')
            self.client = anthropic.Anthropic(api_key=key)

    def call(self, step, system, user, schema, effort='high', model=None, images=None):
        """model: 기본 오퍼스 (팩트체크·화면 검수는 소넷). images: 함께 보낼 PNG 경로 목록 (화면 검수)"""
        self.count[step] = n = self.count.get(step, 0) + 1
        t0 = datetime.datetime.now(); model = model or MODEL
        settings = {'effort': effort, 'max_tokens': 64000, 'fallbacks': 'default', 'cache': 'ephemeral', '출력': 'json_schema'}   # 동결·재현용 호출 설정
        sys_text = '\n\n'.join(b.get('text', '') for b in system) if isinstance(system, list) else system
        if self.mock:
            folder = os.path.join(TEST_DIR, self.mock); p = os.path.join(folder, f'{step}_{n}.json')
            if not os.path.exists(p):
                # 대답 파일이 없으면 API 에 보낼 요청을 그대로 남기고 멈춘다 → 구독 플랜(다른 세션·서브에이전트)이 읽고 대답 파일을 쓴다
                os.makedirs(folder, exist_ok=True); req = os.path.join(folder, f'{step}_{n}_요청.md')
                with open(req, 'w', encoding='utf-8') as f:
                    f.write(f'# 요청: {step} {n}번째 (모델 {model}, effort {effort})\n\n'
                            f'대답은 아래 "답 모양" JSON 스키마에 맞는 JSON 하나만 `{step}_{n}.json` 에 저장한다.\n\n'
                            + (('## 함께 보는 이미지\n' + '\n'.join(f'- {x}' for x in images) + '\n\n') if images else '')
                            + f'## 지시문 (system)\n\n{sys_text}\n\n## 질문 (user)\n\n{user}\n\n## 답 모양 (JSON 스키마)\n\n```json\n'
                            + json.dumps(schema, ensure_ascii=False, indent=1) + '\n```\n')
                raise SystemExit(f'가짜 대답 파일이 없어요: 코드/engine/AI시험/{self.mock}/{step}_{n}.json\n'
                                 f'  → 요청 내용을 남겼어요: 코드/engine/AI시험/{self.mock}/{step}_{n}_요청.md (이걸 보고 대답 파일을 만든 뒤 다시 실행)')
            text = open(p, encoding='utf-8').read()
            usage = {'input_tokens': (len(sys_text) + len(user)) // 2 + 1600 * len(images or []), 'output_tokens': len(text) // 2,
                     'cache_creation_input_tokens': 0, 'cache_read_input_tokens': 0}
        else:
            import anthropic, base64
            print(f"  … {step} 중 ({'소넷' if 'sonnet' in model else '오퍼스'}, 1~3분)", flush=True)
            content = user
            if images:                                                              # 이미지 먼저, 질문 글은 뒤에
                content = [{'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/png',
                                                        'data': base64.standard_b64encode(open(x, 'rb').read()).decode()}} for x in images]
                content.append({'type': 'text', 'text': user})
            def fail(msg, usage=None):                                              # 실패한 호출도 기록 (교수님 피드백: 비용에 실패한 시도 포함)
                u0 = usage or {'input_tokens': 0, 'output_tokens': 0, 'cache_creation_input_tokens': 0, 'cache_read_input_tokens': 0}
                pi, po = PRICE.get(model, PRICE.get(MODEL))
                c0 = (u0['input_tokens'] * pi + u0['cache_creation_input_tokens'] * pi * 1.25 + u0['cache_read_input_tokens'] * pi * 0.1 + u0['output_tokens'] * po) / 1e6
                self.cost += c0
                self.calls.append({'시각': t0.isoformat(timespec='seconds'), '단계': step, '차례': n, '모델': model, '가짜': False, '실패': True, '오류': msg[:200],
                                   '설정': settings, '토큰': u0, '비용_달러': round(c0, 5), '걸린_초': round((datetime.datetime.now() - t0).total_seconds(), 1),
                                   '프롬프트': prompt_info(sys_text, user), '대답': None})
                if self.on_fail: self.on_fail()
                raise SystemExit(msg)
            try:
                with self.client.beta.messages.stream(
                        model=model, max_tokens=64000,
                        betas=['server-side-fallback-2026-07-01'], fallbacks='default',      # 안전 분류기가 거절하면 서버가 다른 모델로 이어서
                        cache_control={'type': 'ephemeral'},                                 # 긴 지시문(규칙·예시)을 캐시해 두 번째부터 싸게
                        output_config={'effort': effort, 'format': {'type': 'json_schema', 'schema': api_schema(pack(schema))}},
                        system=system, messages=[{'role': 'user', 'content': content}]) as s:
                    r = s.get_final_message()
            except anthropic.AuthenticationError: fail('클로드 API 키가 맞지 않아요 (tts_tool/.env 의 ANTHROPIC_API_KEY 확인).')
            except anthropic.PermissionDeniedError: fail('이 API 키로는 이 모델을 쓸 수 없어요 (콘솔에서 권한 확인).')
            except anthropic.RateLimitError: fail('클로드 API 사용 한도에 걸렸어요. 잠시 뒤 다시 하거나 콘솔의 한도를 확인해 주세요.')
            except anthropic.BadRequestError as e: fail(f'클로드 API 가 요청을 받지 않았어요 (400): {e.message}')
            except anthropic.APIStatusError as e: fail(f'클로드 API 오류 ({e.status_code}): {e.message}')
            except anthropic.APIConnectionError: fail('클로드 API 에 연결하지 못했어요. 인터넷 연결을 확인해 주세요.')
            u = r.usage; model = r.model                                               # 거절돼 다른 모델이 답했으면 그 모델
            usage = {k: getattr(u, k, 0) or 0 for k in ('input_tokens', 'output_tokens', 'cache_creation_input_tokens', 'cache_read_input_tokens')}
            if r.stop_reason == 'refusal': fail(f"AI 가 이 요청을 거절했어요 ({getattr(r.stop_details, 'category', None)}). 사람이 확인해 주세요.", usage)
            if r.stop_reason == 'max_tokens': fail('AI 대답이 너무 길어 잘렸어요. 다시 시도해 주세요.', usage)
            # 답하던 중 거절돼 다른 모델이 이어 쓰면 글자 블록이 여러 개 → 순서대로 이어야 JSON 전체가 된다
            text = ''.join(b.text for b in r.content if b.type == 'text')
            if not text: fail('AI 대답에 글자가 없어요. 다시 시도해 주세요.', usage)
        pin, pout = PRICE.get(model, PRICE.get(MODEL))
        cost = (usage['input_tokens'] * pin + usage['cache_creation_input_tokens'] * pin * 1.25
                + usage['cache_read_input_tokens'] * pin * 0.1 + usage['output_tokens'] * pout) / 1e6
        self.cost += cost
        rec = {'시각': t0.isoformat(timespec='seconds'), '단계': step, '차례': n, '모델': model, '가짜': bool(self.mock), '설정': settings,
               '비용_근거': '모의 응답 — 글자 수로 추정' if self.mock else 'API usage 기록',
               '토큰': usage, '비용_달러': round(cost, 5), '걸린_초': round((datetime.datetime.now() - t0).total_seconds(), 1),
               '프롬프트': prompt_info(sys_text, user)}
        try: data = json.loads(text)
        except ValueError as e:                                     # JSON 이 깨짐 → 기록은 남기고 부른 쪽이 정한다 (전부 LLM 조건: 스키마 재요청)
            self.calls.append(dict(rec, 대답=None, 오류=f'JSON 을 읽지 못함: {e}'))
            raise BadJSON(f'JSON 을 읽지 못함: {e}', text)
        try: data = unpack(data)                                    # 접어 보낸 장면(fields_json)을 펼친다
        except BadJSON as e:
            self.calls.append(dict(rec, 대답=None, 오류=str(e))); raise
        self.calls.append(dict(rec, 대답=data))                       # plan.py 가 설계 JSON 옆 {이름}_AI기록.json 에 저장
        print(f"  · {step} ({model}{', 가짜' if self.mock else ''}) — 약 ${cost:.4f}")
        return data
