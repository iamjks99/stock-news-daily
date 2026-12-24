# 주요 주식 뉴스 자동 수집기

GitHub Actions로 매일 한국시간(KST) 오전 9시에 국내증시·미국/글로벌·경제/금리 RSS 헤드라인을 자동 수집하고, 180일(6개월)이 지난 기사는 자동으로 삭제합니다.

## 구성
- `collect.py`: RSS 수집, 중복 제거, 6개월(180일) 이전 기사 자동 정리
- `.github/workflows/collect.yml`: 매일 자동 실행 및 `data/news.json` 커밋 워크플로우
- `docs/index.html`: GitHub Pages용 정적 웹 뷰어
- `data/news.json` / `docs/data/news.json`: 수집된 기사 데이터

## 수동 실행
GitHub 저장소의 **Actions → Daily Stock News Collector → Run workflow** 버튼으로 언제든 바로 수집할 수 있습니다.
