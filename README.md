# KB시세 빠른조회

전국 17개 시·도 아파트·주상복합·오피스텔 KB시세 및 월별 실거래가 히스토리를 빠르게 조회하는 웹 앱입니다.

## 주요 기능
- 전국 17개 시·도 / 시군구 / 법정동 / 유형별 필터 및 키워드 검색
- 평형별 KB 매매·전세 시세(하한/일반/상한), 평당가, 전세가율, 최근 실거래가(매매·전세)
- 평형별 1·3·5·10년 실거래가 히스토리 차트 및 월별 거래 내역
- 최근 조회한 단지 로컬 저장

## 로컬 실행 방법

```bash
pip install -r requirements.txt
python app.py
```

브라우저에서 `http://localhost:5000` 으로 접속하면 됩니다.

## 배포 (Render / Railway 등)
- Build Command: `pip install -r requirements.txt`
- Start Command: `gunicorn app:app`
