# TTD Auto Price V2

ETOR 시세를 참고하여 price 생성합니다

## 시세 데이터

| 서버 | 다운로드 |
|---|---|
| 정규 시즌 (Standard) | [ttd_price.json](https://raw.githubusercontent.com/DiabloTTD/generate_ttd_prices/main/tools/generated/standard/ttd_price.json) |
| 하드코어 시즌 (Hardcore) | [ttd_price.json](https://raw.githubusercontent.com/DiabloTTD/generate_ttd_prices/main/tools/generated/hardcore/ttd_price.json) |

## 주요 기능

- 정규 및 하드코어 시세 10분 주기 자동 갱신
- 최신 시즌 자동 탐색
- 한글 아이템 이름 및 분류 자동 갱신
- 신규 아이템 자동 추가
- 데이터 수집 오류 시 이전 정상 데이터 유지

## 참고 사항

- 시세 단위는 최초의 불꽃 결정(FE)입니다.
- ETOR 시세를 참고한 데이터로 실제 거래소 가격과 차이가 있을 수 있습니다.
- GitHub Actions 및 ETOR 서버 상태에 따라 갱신이 지연될 수 있습니다.

## 출처 및 감사의 말

- 아이템 정보: [TLIDB](https://tlidb.com/ko/)
- 개발 참고: [mTTD - 리스틸님](https://github.com/listil/mttd)

시세 데이터 수집 및 변환 방법에 도움을 주신
리스틸님께 감사드립니다.


## License

MIT License — [LICENSE](LICENSE)
