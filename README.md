# YouTube 자막 일괄 수집기 (GitHub Pages + GitHub Actions)

웹페이지에 YouTube URL을 붙여넣고 버튼을 누르면 **GitHub Actions**가 `yt-dlp`로 영상 정보와 자막을 수집합니다. 결과는 **UTF-8 BOM TXT, CSV, JSON**으로 저장할 수 있습니다. 내 PC에 Python을 설치하거나 PC를 켜둘 필요가 없습니다.

**웹페이지:** https://jonghhhh.github.io/youtube_transcript/

## 사용 방법 (3단계)

1. **토큰 연결**: [Fine-grained 토큰](https://github.com/settings/personal-access-tokens/new)을 만듭니다.
   - Repository access: *Only select repositories* → `youtube_transcript`
   - Repository permissions → **Actions: Read and write** (다른 권한은 필요 없음)
   - 웹페이지 왼쪽의 **GitHub 토큰** 칸에 붙여넣고 **연결 확인**을 누릅니다.
2. **URL 입력·실행**: URL을 한 줄에 하나씩 넣습니다. **한 번에 최대 100개**까지 입력할 수 있습니다. 언어를 고른 뒤 **▶ 자막 수집 시작**을 누릅니다.
3. **결과 확인·저장**: 수집이 끝나면 결과 카드가 자동으로 표시됩니다. 여기서 자막 보기·검색과 통합 TXT/CSV/JSON 저장을 할 수 있습니다.
   - 결과를 자동으로 불러오지 못하면, Actions 실행 페이지의 **Artifacts → youtube-subtitles** ZIP을 받습니다. 그 ZIP을 웹페이지 결과 영역에 끌어다 놓으면 결과가 표시됩니다.

토큰은 브라우저 메모리에만 있고 어디에도 저장되지 않습니다. 새로고침하면 지워집니다.

## 수집이 안 될 수 있는 영상

- **자막(수동·자동)이 없는 영상**: 음성 인식은 하지 않습니다.
- **어린이용(아동용) 영상, 연령 제한 영상**: 로그인이 필요하거나 자막 접근이 제한될 수 있습니다.
- 비공개·삭제·멤버십 전용·지역 제한 영상, 시작 전인 라이브 방송
- **YouTube의 '봇 확인' 차단**: YouTube는 GitHub 서버(데이터센터 IP)의 접속을 자주 차단합니다. 이 경우 아래 *내 PC 러너*나 *로컬 모드*를 이용하세요.

실패한 영상은 결과에 사유와 함께 기록되고, 나머지 영상은 계속 처리됩니다.

## 내 PC 러너 (self-hosted) — 봇 확인으로 막힐 때

1. 저장소 **Settings → Actions → Runners → New self-hosted runner**에서 운영체제를 선택하고, 안내된 명령(다운로드 → `config.cmd`)을 실행합니다.
2. PC에 Python 3.10 이상이 필요합니다. 수집할 때는 러너 폴더에서 `run.cmd`를 실행해 둡니다.
3. 웹페이지의 **실행 위치**를 **내 PC 러너**로 바꿔 실행합니다.

보안상 self-hosted 러너는 비공개 저장소에서 사용하는 것을 권장합니다.

## 로컬 모드 (GitHub 없이 내 PC에서 바로 실행)

```bash
python -m pip install -U "yt-dlp[default]"
python youtube_subtitles_server.py     # http://127.0.0.1:8765 이 열립니다 (youtube_subtitles.html 사용)
```

## 파일 구성

| 파일 | 역할 |
|---|---|
| `index.html` | GitHub Pages 웹페이지(Actions 실행·진행 상황·결과 보기) |
| `.github/workflows/extract.yml` | Actions 워크플로(`workflow_dispatch`) |
| `extract_batch.py` | 일괄 처리. `output/`에 `all_subtitles.txt`, `results.json`, `videos/*.txt` 생성 |
| `youtube_subtitles_server.py` | 추출 함수(`normalize_url`, `parse_vtt`, `extract`) + 로컬 서버 |
| `youtube_subtitles.html` | 로컬 모드용 페이지 |
| `requirements.txt` | `yt-dlp[default]` |

Actions 탭의 **Run workflow** 버튼으로 수동 실행할 수도 있습니다(URL은 공백 또는 줄바꿈으로 구분).

## 유의사항

- 결과는 Artifact로 **7일간** 보관되며 저장소에 커밋되지 않습니다. 이 저장소는 **공개 저장소**라서, 실행 기록(입력 URL)과 결과를 다른 GitHub 사용자도 볼 수 있습니다.
- 수집한 자막의 저작권은 원저작자에게 있습니다. 연구·학습 등 정당한 범위에서 이용하고 YouTube 약관을 지키세요.
- 토큰을 저장소에 커밋하거나 다른 사람과 공유하지 마세요.
