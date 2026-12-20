# -*- coding: utf-8 -*-
"""
대본(.txt) → 타입캐스트 AI 음성(.wav) + 음성에 시간이 맞춰진 한 줄 자막(.srt)

사용법
  python make_voice.py                 # scripts 폴더의 모든 대본 처리
  python make_voice.py 쇼츠_최저임금   # 파일 이름에 쇼츠_최저임금이 들어간 대본만 처리
  python make_voice.py --list-voices   # 쓸 수 있는 한국어 목소리 목록 보기 (voices.csv 저장)
  python make_voice.py --mock          # API 없이 가짜 음성으로 동작만 시험 (크레딧 안 씀)
  python make_voice.py 쇼츠_최저임금 --compare   # config.json의 compare_voices 목소리들로 같은 대본을 만들어 비교
  python make_voice.py 쇼츠_최저임금 --compare-emotion  # 같은 목소리로 compare_emotions 말투들을 만들어 비교
  python make_voice.py 쇼츠_최저임금 --compare-all      # compare_voices × compare_emotions 모든 조합을 만들어 비교
  python make_voice.py --regap         # 크레딧 없이: 저장된 원본 음성에 sentence_gap_ms 간격만 다시 적용

대본 파일 규칙 (scripts/*.txt)
  - 한 줄 = 자막 한 컷
  - 빈 줄은 무시
  - 대본 전체를 한 번에 음성으로 만들고, 글자별 시간을 이용해 줄마다 자막 시간을 정한다

필요한 것: 파이썬 3.8 이상 (추가 설치 없음)
"""
import base64, json, os, sys, time, wave, struct, urllib.request, urllib.error, csv

BASE = os.path.dirname(os.path.abspath(__file__))
API_TTS = "https://api.typecast.ai/v1/text-to-speech/with-timestamps?granularity=char"
API_VOICES = "https://api.typecast.ai/v3/voices?model={model}"


# ---------- 설정 읽기 ----------
def load_env():
    """같은 폴더의 .env 에서 TYPECAST_API_KEY 를 읽는다. 키는 화면에 출력하지 않는다."""
    path = os.path.join(BASE, ".env")
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    return os.environ.get("TYPECAST_API_KEY", "")


def load_config():
    with open(os.path.join(BASE, "config.json"), encoding="utf-8") as f:
        return json.load(f)


def load_pron_dict():
    """발음사전.txt: '원문=읽을 말' 한 줄에 하나. 자막은 원문 그대로, 음성만 읽을 말로 만든다."""
    path = os.path.join(BASE, "발음사전.txt")
    pairs = []
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            line = line.rstrip("\n")
            if line.strip() and not line.startswith("#") and "=" in line:
                a, b = line.split("=", 1)
                pairs.append((a.strip(), b.strip()))
    return pairs


# ---------- API ----------
def http_json(url, key, body=None, retries=3):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    for attempt in range(1, retries + 1):
        req = urllib.request.Request(url, data=data, method="POST" if data else "GET")
        req.add_header("X-API-KEY", key)
        if data:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            msg = e.read().decode("utf-8", "ignore")
            if e.code in (429, 500, 502, 503) and attempt < retries:
                wait = 5 * attempt
                print(f"  ! 서버 응답 {e.code}, {wait}초 후 다시 시도 ({attempt}/{retries})")
                time.sleep(wait)
                continue
            hint = {401: "API 키가 틀렸어요. .env 를 확인하세요.",
                    402: "크레딧이 부족해요.",
                    404: "목소리(voice_id)를 찾을 수 없어요. config.json 을 확인하세요.",
                    422: "읽을 수 없는 글자나 기호가 있어요. 대본을 확인하세요.",
                    429: "요청이 너무 많아요. 잠시 후 다시 실행하세요."}.get(e.code, "")
            raise SystemExit(f"[오류 {e.code}] {msg}\n{hint}")
        except urllib.error.URLError as e:
            if attempt < retries:
                time.sleep(5 * attempt)
                continue
            raise SystemExit(f"[연결 오류] 인터넷 연결을 확인하세요: {e}")


def list_voices(key, model):
    voices = http_json(API_VOICES.format(model=model), key)
    rows = []
    for v in voices:
        name = v.get("voice_name") or {}
        emos = next((m.get("emotions", []) for m in v.get("models", []) if m.get("version") == model), [])
        rows.append([name.get("kor", ""), name.get("eng", ""), v.get("voice_id"), v.get("gender"),
                     v.get("age"), "/".join(v.get("use_cases", [])), "/".join(emos), v.get("preview_url") or ""])
    out = os.path.join(BASE, "voices.csv")
    with open(out, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["한국어이름", "영어이름", "voice_id", "성별", "나이", "용도", "감정", "미리듣기"])
        w.writerows(rows)
    for r in rows[:40]:
        print(f"{r[0] or r[1]:<12} {r[2]}  {r[3]} {r[4]}  {r[5]}")
    print(f"\n전체 {len(rows)}개를 voices.csv 에 저장했어요. 엑셀로 열어 미리듣기 링크로 들어보세요.")


def tts(key, cfg, text):
    body = {"voice_id": cfg["voice_id"], "text": text, "model": cfg.get("model", "ssfm-v30"),
            "language": "kor", "output": {"audio_format": "wav"}}
    emo = cfg.get("emotion_preset")
    if cfg.get("emotion_type") == "smart" and cfg.get("model", "ssfm-v30") == "ssfm-v30":
        body["prompt"] = {"emotion_type": "smart"}  # 문맥을 보고 감정을 자동으로 정함
    elif emo and cfg.get("model", "ssfm-v30") == "ssfm-v30":
        body["prompt"] = {"emotion_type": "preset", "emotion_preset": emo,
                          "emotion_intensity": cfg.get("emotion_intensity", 1.0)}
    out = body["output"]
    if cfg.get("audio_tempo") is not None: out["audio_tempo"] = cfg["audio_tempo"]
    if cfg.get("audio_pitch") is not None: out["audio_pitch"] = cfg["audio_pitch"]
    if cfg.get("target_lufs") is not None: out["target_lufs"] = cfg["target_lufs"]
    if cfg.get("remove_silence_ms") is not None: out["remove_silence_ms"] = cfg["remove_silence_ms"]
    return http_json(API_TTS, key, body)


def mock_tts(text):
    """API 없이 시험: 글자당 0.15초짜리 무음 wav 와 가짜 글자 시간을 만든다."""
    chars, t = [], 0.1
    for ch in text:
        d = 0.06 if ch == " " else (0.25 if ch in ".,?!" else 0.15)
        chars.append({"text": ch, "start": round(t, 3), "end": round(t + d, 3)})
        t += d
    dur = t + 0.3
    import io
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(44100)
        w.writeframes(struct.pack("<h", 0) * int(44100 * dur))
    return {"audio": base64.b64encode(buf.getvalue()).decode(), "audio_format": "wav",
            "audio_duration": dur, "characters": chars, "words": None}


# ---------- 나열 쉼표 처리 ----------
def flatten_list_commas(lines_tts, repl=""):
    """한 문장 안에 쉼표가 2개 이상이면(직무 나열 등) 음성용 대본에서만 쉼표를 빼서
    쉼표마다 끝음이 올라가는 것을 막는다. 숫자 속 쉼표(6,260)는 그대로 둔다. 자막은 바뀌지 않는다."""
    import re
    comma = re.compile(r"(?<!\d),(?!\d)")
    out, sent = list(lines_tts), []
    for i, l in enumerate(lines_tts):
        sent.append(i)
        if l.rstrip().endswith((".", "?", "!")) or i == len(lines_tts) - 1:
            if sum(len(comma.findall(lines_tts[j])) for j in sent) >= 2:
                for j in sent:
                    out[j] = comma.sub(repl, out[j]).strip()
            sent = []
    return out


# ---------- 문장 사이 간격 넣기 ----------
def add_sentence_gaps(res, gap_ms):
    """문장 끝(. ? !) 뒤마다 gap_ms 만큼 쉼을 넣고, 뒤쪽 글자 시간을 그만큼 민다. (wav 전용)
    소리가 끊기지 않도록, 두 문장 사이에서 가장 조용한 지점을 찾아 넣고 앞뒤를 부드럽게 이어 붙인다."""
    if not gap_ms or res.get("audio_format") != "wav" or not res.get("characters"):
        return res
    import io, array
    chars = res["characters"]
    gap = gap_ms / 1000.0
    with wave.open(io.BytesIO(base64.b64decode(res["audio"]))) as w:
        params = w.getparams()
        raw = w.readframes(w.getnframes())
    if params.sampwidth != 2 or params.nchannels != 1:
        return res
    fr = params.framerate
    samples = array.array("h", raw)
    n = len(samples)
    win = max(1, int(fr * 0.01))  # 10ms 단위로 소리 크기 측정

    def level(i):
        seg = samples[max(0, i):min(n, i + win)]
        return sum(abs(x) for x in seg) / max(1, len(seg))

    points = []
    for i, c in enumerate(chars):
        if c["text"] in ".?!":
            nxt = next((x for x in chars[i + 1:] if x["text"].strip()), None)
            if nxt is None:
                continue
            # 문장 끝 글자 끝 ~ 다음 글자 시작 사이에서 가장 조용한 10ms 구간을 찾는다
            a = int(c["end"] * fr)
            b = max(a + win, int(nxt["start"] * fr))
            best, best_lv = None, None
            for j in range(a, b - win + 1, win):
                lv = level(j)
                if best_lv is None or lv < best_lv:
                    best, best_lv = j + win // 2, lv
            if best is not None:
                points.append(best)
    if not points:
        return res
    fade = int(fr * 0.015)  # 15ms 페이드
    silence = array.array("h", [0]) * int(fr * gap)
    out = array.array("h")
    last = 0
    for cut in points:
        seg = samples[last:cut]
        for k in range(min(fade, len(seg))):          # 잘리는 앞부분을 서서히 줄임
            idx = len(seg) - 1 - k
            seg[idx] = int(seg[idx] * (k / fade))
        out.extend(seg)
        out.extend(silence)
        last = cut
        nxt_seg_len = min(fade, n - cut)               # 이어지는 뒷부분을 서서히 키움
        for k in range(nxt_seg_len):
            samples[cut + k] = int(samples[cut + k] * (k / fade))
    out.extend(samples[last:])
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setparams(params)
        w.writeframes(out.tobytes())
    times = [p / fr for p in points]
    new_chars = []
    for c in chars:
        shift = gap * sum(1 for t in times if t <= c["start"])
        new_chars.append({"text": c["text"], "start": round(c["start"] + shift, 3), "end": round(c["end"] + shift, 3)})
    return dict(res, audio=base64.b64encode(buf.getvalue()).decode(), characters=new_chars,
                audio_duration=res["audio_duration"] + gap * len(points))


# ---------- 자막 시간 맞추기 ----------
def align(lines_tts, chars, duration):
    """대본 줄(공백 제외 글자 수)과 API 글자 시간을 맞춰 줄마다 (시작, 끝) 초를 구한다."""
    seq = [c for c in chars if c["text"].strip()]           # 공백 제외 글자들
    api_str = "".join(c["text"] for c in seq)
    want = "".join("".join(l.split()) for l in lines_tts)
    spans, i = [], 0
    if api_str == want:
        for l in lines_tts:
            n = len("".join(l.split()))
            spans.append((seq[i]["start"], seq[i + n - 1]["end"]))
            i += n
        exact = True
    else:
        # 글자가 정확히 맞지 않으면(숫자 읽기 변환 등) 글자 수 비율로 나눈다
        total = sum(len("".join(l.split())) for l in lines_tts)
        t0 = seq[0]["start"] if seq else 0.0
        t1 = seq[-1]["end"] if seq else duration
        acc = 0
        for l in lines_tts:
            n = len("".join(l.split()))
            a = t0 + (t1 - t0) * acc / total
            acc += n
            b = t0 + (t1 - t0) * acc / total
            spans.append((a, b))
        exact = False
    # 자막이 끊기지 않게: 각 줄은 다음 줄 시작까지 유지, 마지막 줄은 음성 끝까지
    out = []
    for k, (a, b) in enumerate(spans):
        end = spans[k + 1][0] if k + 1 < len(spans) else max(b, duration)
        out.append((max(0.0, a), max(end, a + 0.3)))
    out[0] = (0.0, out[0][1])  # 첫 자막은 0초부터
    return out, exact


def tc(x):
    ms = int(round(x * 1000))
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"


def process(path, key, cfg, pron, mock, out_name=None, out_dir="output"):
    name = out_name or os.path.splitext(os.path.basename(path))[0]
    # 대본별 개별 설정 (config.json 의 per_script: {"쇼츠_최저임금": {"audio_pitch": -1}})
    for k, o in (cfg.get("per_script") or {}).items():
        if k in os.path.basename(path):
            cfg = dict(cfg, **o)
            print(f"  (개별 설정 적용: {o})")
    lines = [l.strip() for l in open(path, encoding="utf-8") if l.strip()]
    lines_tts = []
    for l in lines:
        for a, b in pron:
            l = l.replace(a, b)
        lines_tts.append(l)
    if cfg.get("flatten_list_commas"):
        lines_tts = flatten_list_commas(lines_tts, cfg.get("list_comma_replace", ""))
    text = " ".join(lines_tts)
    if len(text) > 2000:
        raise SystemExit(f"{name}: 대본이 2000자를 넘어요 ({len(text)}자). 나눠 주세요.")
    print(f"▶ {name}  ({len(lines)}줄, {len(text)}자{' / 가짜 음성' if mock else ''})")
    res = mock_tts(text) if mock else tts(key, cfg, text)
    # 타입캐스트 원본(쉼 넣기 전)도 저장해 둔다 → 간격만 바꿀 때 크레딧 없이 다시 만들 수 있음
    raw_dir = os.path.join(BASE, out_dir, "원본")
    os.makedirs(raw_dir, exist_ok=True)
    with open(os.path.join(raw_dir, f"{name}_raw.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False)
    res = add_sentence_gaps(res, cfg.get("sentence_gap_ms", 0))

    os.makedirs(os.path.join(BASE, out_dir), exist_ok=True)
    ext = res.get("audio_format", "wav")
    audio_path = os.path.join(BASE, out_dir, f"{name}.{ext}")
    with open(audio_path, "wb") as f:
        f.write(base64.b64decode(res["audio"]))

    spans, exact = align(lines_tts, res.get("characters") or [], res["audio_duration"])
    srt = "\n".join(f"{k}\n{tc(a)} --> {tc(b)}\n{line}\n" for k, ((a, b), line) in enumerate(zip(spans, lines), 1))
    with open(os.path.join(BASE, out_dir, f"{name}.srt"), "w", encoding="utf-8") as f:
        f.write(srt)
    meta = {k: v for k, v in res.items() if k != "audio"}
    meta.update({"lines": lines, "lines_tts": lines_tts, "exact_alignment": exact,
                 "settings": {k: v for k, v in cfg.items()}})
    with open(os.path.join(BASE, out_dir, f"{name}_timestamps.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    flag = "글자 단위로 정확히 맞춤" if exact else "⚠ 글자가 일부 달라 비율로 맞춤 (자막 시간 확인 필요)"
    print(f"  ✔ 음성 {res['audio_duration']:.1f}초 → {out_dir}/{name}.{ext}, .srt  [{flag}]")


def regap(cfg, filters):
    """output/원본 의 타입캐스트 원본으로 문장 사이 간격만 다시 적용한다 (API 호출 없음)."""
    out = os.path.join(BASE, "output")
    raw_dir = os.path.join(out, "원본")
    if not os.path.isdir(raw_dir):
        raise SystemExit("output/원본 폴더가 없어요. 먼저 python make_voice.py 로 음성을 만들어 주세요.")
    gap = cfg.get("sentence_gap_ms", 0)
    done = 0
    for f in sorted(os.listdir(raw_dir)):
        if not f.endswith("_raw.json") or (filters and not any(x in f for x in filters)):
            continue
        name = f[:-len("_raw.json")]
        meta_path = os.path.join(out, f"{name}_timestamps.json")
        if not os.path.exists(meta_path):
            continue
        raw = json.load(open(os.path.join(raw_dir, f), encoding="utf-8"))
        meta = json.load(open(meta_path, encoding="utf-8"))
        res = add_sentence_gaps(raw, gap)
        with open(os.path.join(out, f"{name}.wav"), "wb") as fw:
            fw.write(base64.b64decode(res["audio"]))
        spans, exact = align(meta["lines_tts"], res.get("characters") or [], res["audio_duration"])
        srt = "\n".join(f"{k}\n{tc(a)} --> {tc(b)}\n{line}\n" for k, ((a, b), line) in enumerate(zip(spans, meta["lines"]), 1))
        with open(os.path.join(out, f"{name}.srt"), "w", encoding="utf-8") as fw:
            fw.write(srt)
        newmeta = {k: v for k, v in res.items() if k != "audio"}
        newmeta.update({"lines": meta["lines"], "lines_tts": meta["lines_tts"], "exact_alignment": exact,
                        "settings": dict(meta.get("settings", {}), sentence_gap_ms=gap)})
        with open(meta_path, "w", encoding="utf-8") as fw:
            json.dump(newmeta, fw, ensure_ascii=False, indent=1)
        print(f"  ✔ {name}: 문장 사이 {gap}ms 적용 → {res['audio_duration']:.1f}초")
        done += 1
    print(f"\n완료! {done}개를 크레딧 없이 다시 만들었어요." if done else "다시 만들 원본이 없어요.")


def main():
    args = sys.argv[1:]
    mock = "--mock" in args
    cfg = load_config()
    if "--regap" in args:
        return regap(cfg, [a for a in args if not a.startswith("--")])
    key = "" if mock else load_env()
    if not mock and not key:
        raise SystemExit(".env 파일에 TYPECAST_API_KEY=발급받은키 를 넣어 주세요.")
    if "--list-voices" in args:
        return list_voices(key, cfg.get("model", "ssfm-v30"))
    compare = "--compare" in args
    if "--regap" in args:
        return regap(cfg, [a for a in args if not a.startswith("--")])
    if "--compare-all" in args:
        voices = cfg.get("compare_voices") or {}
        sets = cfg.get("compare_emotions") or []
        sdir = os.path.join(BASE, "scripts")
        flt = [a for a in args if not a.startswith("--")]
        files = sorted(os.path.join(sdir, f) for f in os.listdir(sdir) if f.endswith(".txt") and (not flt or any(x in f for x in flt)))
        if not voices or not sets or not files:
            raise SystemExit("config.json 의 compare_voices, compare_emotions 와 scripts 대본을 확인하세요.")
        base = os.path.splitext(os.path.basename(files[0]))[0]
        pron = load_pron_dict()
        total = len(voices) * len(sets)
        print(f"목소리 {len(voices)}개 × 말투 {len(sets)}개 = {total}개를 '{base}' 대본으로 만들어요.\n")
        n = 0
        for vname, vid in voices.items():
            for j, o in enumerate(sets):
                c = {k: v for k, v in cfg.items() if k not in ("emotion_type",)}
                c.update(o)
                c["voice_id"] = vid
                process(files[0], key, c, pron, mock, out_name=f"{base}__{vname}_{o.get('name', '말투' + str(j + 1))}",
                        out_dir=os.path.join("output", "목소리x말투비교"))
                n += 1
                if not mock and n < total:
                    time.sleep(1)
        print("\n완료! output/목소리x말투비교 폴더에서 들어 보고 마음에 드는 조합을 알려 주세요.")
        return
    if "--compare-emotion" in args:
        sets = cfg.get("compare_emotions") or []
        sdir = os.path.join(BASE, "scripts")
        flt = [a for a in args if not a.startswith("--")]
        files = sorted(os.path.join(sdir, f) for f in os.listdir(sdir) if f.endswith(".txt") and (not flt or any(x in f for x in flt)))
        if not sets or not files:
            raise SystemExit("config.json 의 compare_emotions 와 scripts 대본을 확인하세요.")
        base = os.path.splitext(os.path.basename(files[0]))[0]
        pron = load_pron_dict()
        print(f"말투 {len(sets)}개로 '{base}' 대본을 만들어 비교해요.\n")
        for i, o in enumerate(sets):
            c = {k: v for k, v in cfg.items() if k not in ("emotion_type",)}
            c.update(o)
            process(files[0], key, c, pron, mock, out_name=f"{base}__{o.get('name','말투'+str(i+1))}",
                    out_dir=os.path.join("output", "말투비교"))
            if not mock and i + 1 < len(sets):
                time.sleep(1)
        print("\n완료! output/말투비교 폴더에서 들어 보고 마음에 드는 설정을 알려 주세요.")
        return
    if not mock and not compare and (not cfg.get("voice_id") or cfg["voice_id"].startswith("여기에")):
        raise SystemExit("config.json 의 voice_id 를 정해 주세요. (python make_voice.py --list-voices 로 목록 확인)")
    filters = [a for a in args if not a.startswith("--")]
    sdir = os.path.join(BASE, "scripts")
    files = sorted(os.path.join(sdir, f) for f in os.listdir(sdir) if f.endswith(".txt"))
    if filters:
        files = [f for f in files if any(x in os.path.basename(f) for x in filters)]
    if not files:
        raise SystemExit("scripts 폴더에 처리할 대본(.txt)이 없어요.")
    pron = load_pron_dict()
    if compare:
        voices = cfg.get("compare_voices") or {}
        if not voices:
            raise SystemExit("config.json 에 compare_voices 를 넣어 주세요.")
        f = files[0]
        base = os.path.splitext(os.path.basename(f))[0]
        print(f"목소리 {len(voices)}개로 '{base}' 대본을 만들어 비교해요.\n")
        for i, (vname, vid) in enumerate(voices.items()):
            c = dict(cfg, voice_id=vid)
            process(f, key, c, pron, mock, out_name=f"{base}__{vname}", out_dir=os.path.join("output", "목소리비교"))
            if not mock and i + 1 < len(voices):
                time.sleep(1)
        print("\n완료! output/목소리비교 폴더에서 들어 보고, 고른 목소리의 ID를 config.json 의 voice_id 에 넣으세요.")
        return
    for i, f in enumerate(files):
        process(f, key, cfg, pron, mock)
        if not mock and i + 1 < len(files):
            time.sleep(1)  # 요청 사이 간격
    print("\n완료! output 폴더에서 음성과 자막을 프리미어에 0초 위치로 함께 놓으세요.")


if __name__ == "__main__":
    main()
