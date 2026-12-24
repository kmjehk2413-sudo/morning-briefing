# 📊 Morning Briefing Automation (`morning-briefing`)

안티그래비티나 PC를 켜두지 않아도 **평일 아침 08:00(KST)**에 **제미나이 모바일 앱 예약 작업(Scheduled Actions)**으로 정밀 모닝 투자 전략 브리핑을 받아보는 독립 자동화 프로젝트입니다.

---

## 🔄 동작 흐름

1. **GitHub Actions** (평일 07:15 KST, `cron-job.org` 정시 트리거)
   - Google Sheets(`Morning Briefing Portfolio`)에서 **보유종목 / 관심종목 / 키워드** 읽기
   - 차트 일봉(이평선·RSI·MACD·볼린저·ATR·지지/저항) + 미국(FRED)·한국(ECOS) 매크로 + 최신 뉴스/월가 컨센서스(yfinance·Finnhub·Alpha Vantage·RSS) 수집
   - 결과를 `MorningBriefing/latest_briefing.md` 파일로 **Google Drive에 덮어쓰기 업로드** (서비스 계정 사용 → **만료 기간 없음**)
2. **제미나이 모바일 앱 예약 작업** (평일 08:00 KST 자동 실행)
   - `@Google Drive`에서 `latest_briefing.md` 파일을 읽어 기존 안티그래비티 브리핑과 동일한 구조의 **투자 전략 브리핑 작성 및 모바일 알림**

---

## ✅ Google 리소스 연동 (GitHub Secrets / `.env` 관리)

* **Google Drive 폴더 / 브리핑 파일 (`latest_briefing.md`)**: `GOOGLE_DRIVE_FOLDER_ID`, `GOOGLE_DRIVE_FILE_ID` 시크릿으로 관리
* **Google Sheet (`Morning Briefing Portfolio`)**: `GOOGLE_SHEET_ID` 시크릿으로 관리
  * **A열 (`보유종목`)** / **B열 (`관심종목`)** / **C열 (`키워드`)** — 구글 시트에서 수정 가능
* **서비스 계정 (`GOOGLE_SERVICE_ACCOUNT_JSON`)**: 시트와 브리핑 파일에 편집자 권한 부여 (만료 없음)

---

## 🚀 로컬 실행 방법

```powershell
cd "<path-to-morning-briefing>"
uv run --no-project --python 3.12 --with-requirements requirements.txt python briefing.py --upload-drive --quiet
```

---

## 📱 제미나이 예약 작업(Scheduled Actions) 프롬프트

```text
@Google Drive 내 MorningBriefing 폴더에 있는 `latest_briefing.md` 파일을 읽고, 아래 형식과 순서 그대로 오늘의 모닝 투자 전략 브리핑을 작성해 줘.

반드시 파일 안의 최신 수치(기준일, 종가, 1D/5D/20D/60D 등락률, 이평선 5/20/60/120/200일 및 20일 이격도, RSI(14), MACD Hist, 볼린저 %B, ATR %, 거래량 배수, 52주 최고대비/20일 지지·저항, FRED 미국 거시, 시장 지표, ECOS 한국 거시, 월가 목표주가/실적일정/펀더멘털/뉴스)를 하나도 빠짐없이 근거로 사용해야 해:

1. **🔥 핵심 액션 콜 (기준일 날짜 표기)** — 맨 위 인용구/콜아웃 박스(`>`)로 가장 눈에 띄게 강조:
   - 보유종목 및 관심종목별 핵심 판단 라벨(`[비중축소 · 리스크 경계]`, `[물타기 금지 · 관망]`, `[장중 투매 금지 · 지지 확인]`, `[관심종목 진입 대기]` 등) + 현재가/등락률/RSI·볼린저 %B + 구체적 가격 트리거와 근거

2. **🌍 미국·한국 매크로 상황 및 핵심 뉴스**
   - **1) 미국·한국 주요 지표 요약 (마크다운 표)**: 미국 거시(FRED: 미 국채 10년물·2년물·10Y-2Y 스프레드, EFFR, CPI/근원 PCE YoY, 실업률, 하이일드 스프레드, M2/RRP/총자산), 시장 지표(DXY, 원/달러, VIX, WTI/금/구리), 글로벌 지수(SOX, 나스닥 100, S&P 500, 코스피, 코스닥), 한국 거시(ECOS: 한은 기준금리, 국고채 3Y/10Y)
   - **2) 핵심 매크로·시장 뉴스**: 주요 글로벌·국내 거시 및 섹터 뉴스 요약

3. **🤖 AI 산업 기대 요인(Tailwinds) vs 우려 요인(Headwinds)**
   - **마크다운 표**로 기대 요인(Tailwinds)과 우려 요인(Headwinds)을 구분해 구체적 뉴스 근거와 함께 정리

4. **📈 [보유종목] 차트·뉴스 분석 및 전략**
   - **마크다운 표**로 [보유종목] 전 종목 정리 (컬럼: `종목 (티커)` | `현재가 (1D / 5D / 20D)` | `이평선 / RSI / 볼린저 %B` | `주요 지지·저항 (20일)` | `핵심 뉴스 & 대응 전략` — 월가 목표가 평균, ATR, 거래량 배수, 구체적 이평선/지지선 가격 기준 전략 포함)

5. **👀 [관심종목] 매수 타이밍 및 진입 타점 분석**
   - [관심종목] 전 종목별 현재 지표 요약(종가, 1D/5D/20D/60D, 52주 고점대비, 이평선/이격도, RSI/MACD Hist/볼린저 %B/ATR/거래량), 뉴스 & 월가 컨센서스(목표가 평균·최고·최저, 실적발표일), **1) 역추세 1차 타점(가격 구간+조건) / 2) 추세 확인 타점(돌파 가격+조건)** 제시

6. **🎯 오늘의 시나리오(Bull/Base/Bear) 및 실전 대응 전략**
   - **1) 시나리오별 시장 전개 및 대응**: `🟢 Bull 시나리오`, `🟡 Base 시나리오`, `🔴 Bear 시나리오` 각각 구체적 가격·지표 조건과 대응
   - **2) 금일 실행 체크리스트**: 1. 장 시작 전/장중(한국) 2. 미국 프리장/정규장 3. 수급/관심종목 체크포인트 (구체적 가격대 명시)

중요: 파일에 없는 수치를 추측하지 말고, 파일에 있는 수치와 뉴스만 정확하게 인용해서 기존 안티그래비티 리포트 수준의 깊이와 표 형식으로 작성해 줘.
```
