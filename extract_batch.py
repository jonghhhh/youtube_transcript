#!/usr/bin/env python3
"""GitHub Actions batch runner for YouTube subtitles.

Reuses normalize_url(), extract() and LANG from youtube_subtitles_server.py
(importing it does NOT start the local HTTP server thanks to its __main__ guard).

Inputs (environment variables, set by .github/workflows/extract.yml):
  INPUT_URLS        URLs separated by newlines or spaces (max 100)
  INPUT_LANGUAGE    subtitle language code, e.g. ko, en, zh-Hans
  INPUT_TIMESTAMPS  'true' / 'false'
  INPUT_REQUEST_ID  identifier sent by the web page
  TIME_BUDGET_SEC   stop starting new videos after this many seconds (default 6600)

Outputs (folder output/):
  all_subtitles.txt   every video in one UTF-8 BOM text file
  videos/NNN_title.txt one file per video
  results.json        machine readable results (read by index.html)
"""
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path

from youtube_subtitles_server import LANG, extract, normalize_url

MAX_URLS = 100
KST = timezone(timedelta(hours=9))
START = time.monotonic()

lang = os.getenv('INPUT_LANGUAGE', 'ko').strip() or 'ko'
timestamps = os.getenv('INPUT_TIMESTAMPS', 'false').strip().lower() == 'true'
request_id = os.getenv('INPUT_REQUEST_ID', 'manual').strip()[:80]
budget = float(os.getenv('TIME_BUDGET_SEC', '6600'))
raw_urls = [u.strip() for u in re.split(r'\s+', os.getenv('INPUT_URLS', '')) if u.strip()]

out = Path('output')
(out / 'videos').mkdir(parents=True, exist_ok=True)


def fail(msg):
    """Write an error result so the web page can still show what went wrong."""
    (out / 'results.json').write_text(json.dumps({
        'request_id': request_id, 'language': lang, 'timestamps': timestamps,
        'fatal_error': msg, 'records': []}, ensure_ascii=False, indent=2), encoding='utf-8')
    (out / 'all_subtitles.txt').write_text('﻿' + msg + '\n', encoding='utf-8')
    print('ERROR:', msg, flush=True)
    sys.exit(1)


if not LANG.fullmatch(lang):
    fail(f'잘못된 언어 코드입니다: {lang!r}')
if not raw_urls:
    fail('URL이 입력되지 않았습니다.')
if len(raw_urls) > MAX_URLS:
    fail(f'한 번에 최대 {MAX_URLS}개 URL만 처리할 수 있습니다. (입력: {len(raw_urls)}개)')


def friendly(text):
    """Translate common yt-dlp error messages into Korean explanations."""
    t = (text or '').lower()
    rules = [
        ('confirm your age', '연령 제한 영상입니다. 로그인 없이 자막을 가져올 수 없습니다.'),
        ('age-restricted', '연령 제한 영상입니다. 로그인 없이 자막을 가져올 수 없습니다.'),
        ('made for kids', '아동용(어린이 보호) 영상으로 제한되어 자막을 가져올 수 없습니다.'),
        ("not a bot", 'YouTube가 GitHub 서버 접속을 봇으로 판단해 차단했습니다. 잠시 후 다시 시도하거나 "내 PC 러너"·로컬 모드를 이용하세요.'),
        ('http error 429', 'YouTube 요청 제한(429)에 걸렸습니다. 잠시 후 URL 수를 줄여 다시 시도하세요.'),
        ('private video', '비공개 영상입니다.'),
        ('video unavailable', '영상을 볼 수 없습니다(삭제·비공개·지역 제한 등).'),
        ('members-only', '채널 멤버십 전용 영상입니다.'),
        ('join this channel', '채널 멤버십 전용 영상입니다.'),
        ('premieres in', '아직 공개되지 않은 예정(프리미어) 영상입니다.'),
        ('live event will begin', '아직 시작하지 않은 라이브 방송입니다.'),
        ('not available in your country', '지역 제한 영상입니다.'),
    ]
    for key, msg in rules:
        if key in t:
            return msg
    return None


def fmt(value):
    return '미확인' if value is None or value == '' else str(value)


def date(v):
    v = str(v or '')
    return f'{v[:4]}-{v[4:6]}-{v[6:]}' if re.fullmatch(r'\d{8}', v) else fmt(v or None)


def duration(v):
    if not isinstance(v, (int, float)):
        return '미확인'
    v = int(v)
    return f'{v // 3600:02d}:{v % 3600 // 60:02d}:{v % 60:02d}'


STATUS = {'ok': '완료', 'error': '실패', 'no_subtitles': '자막 없음', 'invalid': '잘못된 URL',
          'duplicate': '중복(건너뜀)', 'stopped': '미처리(시간 초과)'}
KIND = {'manual': '수동 자막', 'auto': '자동 생성 자막', 'unknown': '출처 미확인'}


def block(r):
    m = r.get('meta') or {}
    lines = ['=' * 70, f"[{r['index']:03d}] {fmt(m.get('title'))}", '=' * 70,
             f"제목: {fmt(m.get('title'))}",
             f"URL: {fmt(m.get('url'))}",
             f"입력 URL: {r['input_url']}",
             f"영상 ID: {fmt(m.get('id'))}",
             f"채널: {fmt(m.get('channel') or m.get('uploader'))}",
             f"채널 URL: {fmt(m.get('channel_url'))}",
             f"게시일: {date(m.get('upload_date'))}",
             f"영상 길이: {duration(m.get('duration'))}",
             f"조회수: {fmt(m.get('view_count'))}",
             f"좋아요: {fmt(m.get('like_count'))}",
             f"수집 시각: {fmt(m.get('collected_at'))}",
             f"자막 언어: {fmt(r.get('language'))}",
             f"자막 유형: {KIND.get(r.get('kind'), '미확인')}",
             f"상태: {STATUS.get(r['status'], r['status'])}"]
    if r['status'] == 'ok':
        lines += ['', '[자막 본문]', r.get('text') or '']
    else:
        lines += ['', '[수집 결과]', r.get('error') or STATUS.get(r['status'], r['status'])]
        if m.get('available_manual'):
            lines.append('수동 자막 언어: ' + ', '.join(m['available_manual']))
        if m.get('available_auto'):
            auto = m['available_auto']
            lines.append('자동 자막 언어: ' + ', '.join(auto[:30]) + (' …' if len(auto) > 30 else ''))
    return '\n'.join(lines)


def safe(s):
    return (re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', str(s))[:80].rstrip('. ') or 'video')


records, seen = [], {}
for raw in raw_urls:
    r = {'index': len(records) + 1, 'input_url': raw}
    try:
        url = normalize_url(raw)
    except ValueError as e:
        r.update(status='invalid', error=str(e), meta={'url': raw})
        records.append(r)
        continue
    if url in seen:
        r.update(status='duplicate', error=f"{seen[url]}번과 같은 영상이라 건너뛰었습니다.", meta={'url': url})
        records.append(r)
        continue
    seen[url] = r['index']
    r['meta'] = {'url': url}
    records.append(r)

todo = [r for r in records if 'status' not in r]
print(f'Request {request_id}: {len(records)} URL(s), {len(todo)} to process, lang={lang}, timestamps={timestamps}', flush=True)


def save():
    ok = sum(r.get('status') == 'ok' for r in records)
    done = [r for r in records if r.get('status')]
    header = ['YouTube 자막 수집 결과',
              f"생성 시각: {datetime.now(KST).strftime('%Y-%m-%d %H:%M:%S')} (KST)",
              f"요청 ID: {request_id} · 언어: {lang} · 시간 정보: {'포함' if timestamps else '미포함'}",
              f'전체 {len(records)}개 / 성공 {ok}개 / 실패·기타 {len(done) - ok}개', '']
    (out / 'all_subtitles.txt').write_text(
        '﻿' + '\n'.join(header) + '\n' + '\n\n'.join(block(r) for r in done) + '\n', encoding='utf-8')
    (out / 'results.json').write_text(json.dumps({
        'request_id': request_id, 'language': lang, 'timestamps': timestamps,
        'generated_at': datetime.now(KST).isoformat(timespec='seconds'),
        'yt_dlp_version': yt_dlp_version, 'records': records}, ensure_ascii=False, indent=2), encoding='utf-8')


try:
    import importlib.metadata
    yt_dlp_version = importlib.metadata.version('yt-dlp')
except Exception:
    yt_dlp_version = None

for n, r in enumerate(todo, 1):
    if time.monotonic() - START > budget:
        r.update(status='stopped', error='작업 시간 한도에 도달해 처리하지 못했습니다. 이 URL만 다시 실행하세요.')
        continue
    print(f'::group::[{n}/{len(todo)}] {r["meta"]["url"]}', flush=True)
    try:
        res = extract(r['meta']['url'], lang, timestamps)
    except subprocess.TimeoutExpired:
        res = {'status': 'error', 'error': '영상 처리 시간 초과(180초).'}
    except Exception as e:  # keep going with the next video
        res = {'status': 'error', 'error': f'{type(e).__name__}: {e}'}
    meta = res.pop('meta', None) or {}
    r['meta'] = {**r['meta'], **{k: v for k, v in meta.items() if k != 'input_url'}}
    r.update(res)
    if r['status'] != 'ok':
        hint = friendly(r.get('error'))
        if r['status'] == 'no_subtitles' and not hint:
            hint = f"'{lang}' 언어 자막(수동·자동)이 없는 영상입니다."
        if hint:
            r['reason'] = hint
            r['error'] = hint + ('\n\n[상세]\n' + r['error'] if r.get('error') and r['error'] != hint else '')
    else:
        r.pop('warning', None)
    print(f"-> {r['status']} {r['meta'].get('title') or ''} ({len(r.get('text') or '')} chars)", flush=True)
    print('::endgroup::', flush=True)
    save()
    if n < len(todo):
        time.sleep(2)

save()
for r in records:
    name = f"{r['index']:03d}_{safe((r.get('meta') or {}).get('title') or r['status'])}.txt"
    (out / 'videos' / name).write_text('﻿' + block(r) + '\n', encoding='utf-8')

ok = sum(r['status'] == 'ok' for r in records)
print(f'Complete: {ok}/{len(records)} successful', flush=True)

summary = os.getenv('GITHUB_STEP_SUMMARY')
if summary:
    rows = ['## YouTube 자막 수집 결과', '',
            f'성공 **{ok}** / 전체 **{len(records)}** · 언어 `{lang}` · 요청 ID `{request_id}`', '',
            '| # | 상태 | 제목 | 글자 수 |', '|---:|---|---|---:|']
    for r in records:
        title = ((r.get('meta') or {}).get('title') or r['input_url']).replace('|', '\\|')
        rows.append(f"| {r['index']} | {STATUS.get(r['status'], r['status'])} | {title} | "
                    f"{len(r.get('text') or ''):,} |")
    rows += ['', '결과 파일은 아래 **Artifacts › youtube-subtitles** 에서 ZIP으로 받을 수 있습니다.']
    with open(summary, 'a', encoding='utf-8') as f:
        f.write('\n'.join(rows) + '\n')
