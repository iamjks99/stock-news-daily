# 주요 주식 뉴스 자동 수집기

GitHub Actions로 매시간 17분에 국내증시·미국/글로벌·경제/금리 RSS 헤드라인을 자동 수집하고, 5일이 지난 기사는 자동으로 삭제합니다.

## 구성
- `collect.py`: RSS 수집, 중복 제거, 5일 보관 이후 기사 자동 정리
  - **경제·금리** 탭은 구글 뉴스에서 `환율 · 기준금리 · 금리 · 물가지수 · 소비자물가 · CPI · PPI · 연준 · FOMC · 국채금리 · 인플레이션` 거시 지표 기사만 수집합니다. 제목에 환율·금리·물가 등 거시 키워드가 하나도 없는 기사는 저장하지 않습니다.
- `.github/workflows/collect.yml`: 매시간 17분 자동 실행 및 `docs/data/news.json` 커밋 워크플로우 (동시 실행 제어 포함)
- `docs/index.html`: GitHub Pages용 정적 웹 뷰어 (탭 바 클릭·방향키·좌우 스와이프 이동, 검색, 더 보기 지원)
- `docs/data/news.json`: 수집된 기사 데이터 단일 저장소 (5일 보관, 경량 JSON)

## 수동 실행 (관리자 전용)
GitHub 저장소의 **Actions → Daily Stock News Collector → Run workflow** 버튼, 또는 사이트 오른쪽 위의 **관리자 수동 수집** 링크로 언제든 바로 수집할 수 있습니다.
`workflow_dispatch`(수동 실행)는 GitHub에 로그인해 저장소 쓰기 권한이 있는 사람만 실행할 수 있으므로, 저장소 관리자(`@iamjks99`)만 실행할 수 있고 일반 방문자는 실행할 수 없습니다.
