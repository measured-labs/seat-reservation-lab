# decisions — 선택 질문과 답 (훅이 자동 기록)

## 2026-12-03 20:41:24 (toolu_01RVaLFamL8bCfXZhXrYg7zF)

### 응답 압축
- 질문: 응답 압축은 어디까지 켤까요? 바이트 캐시(gzip)는 이미 gzip 바이트를 들고 있다가 그대로 내줍니다. 그래서 서버 전체 압축(server.compression)을 켜지 않아도 좌석 맵은 gzip으로 나갑니다(2단계 리뷰에서 실행으로 확인). 서버 전체 압축을 켜면 2KB가 넘는 다른 JSON 응답도 모두 압축되어, 좌석 맵이 아닌 API의 응답 형태도 바뀝니다. ADR-019 결정 절의 후속 목록에는 server.compression도 들어 있습니다.
- 선택지: 좌석 맵만 (Recommended) / 서버 전체 압축도 켬
- 답: 좌석 맵만 (Recommended)

### 맞지 않는 구성
- 질문: 만료 방식이 sweep이 아닌 구성(lazy · lazy-sweep · derived)을 좌석 맵 키 없이 띄우면 어떻게 할까요? event는 sweep에서만 동작합니다. 그래서 기본값이 event가 되면 이 구성은 지금 기동 검사에 걸려 거부됩니다.
- 선택지: 거부 + 안내 (Recommended) / 자동으로 none
- 답: 거부 + 안내 (Recommended)

### 기존 테스트
- 질문: 기존 테스트는 어떻게 할까요? 테스트 프로필은 지금 좌석 맵 모드를 정하지 않아 기본값(none)으로 돕니다. 기본값이 event가 되면 테스트 전부가 event로 돌게 되고, lazy · derived 만료를 쓰는 테스트(ADR-014 · 015 · 019 기동 시험 등 7파일)는 기동이 거부됩니다.
- 선택지: 테스트 프로필에서 none (Recommended) / 기본값 event로 다 돌림
- 답: 테스트 프로필에서 none (Recommended)

### 진행 방식
- 질문: stakes(위험도) · 자율성 · 발행은 어떻게 할까요? 기본 조회 경로가 바뀌고(공개 API 응답 경로), 맞지 않는 구성의 기동이 거부됩니다.
- 선택지: 높음 · auto · 병합까지 (Recommended) / 높음 · auto · PR까지
- 답: 높음 · auto · 병합까지 (Recommended)

## 2026-12-03 20:43:41 (toolu_01Ct3jopd7Hehxkd7DS7WDuE)

### 명세 합의
- 질문: ADR-019 기본값 교체 명세에 합의할까요? (docs/plans/2026-12-03/adr-019-default-switch/requirement-spec.md)  ① 기본값: 코드 기본값과 application.yml을 함께 바꿉니다. mode=event, cache-form=bytes, bytes-encoding=gzip(지금도 gzip)입니다. ② 응답 압축: 서버 전체 압축은 켜지 않습니다. 좌석 맵만 바이트 캐시의 gzip으로 나갑니다. ③ 맞지 않는 구성: sweep이 아닌 만료 방식을 키 없이 띄우면 기동을 거부하고, 처음 나오는 거부 메시지에 seat.seat-map.mode=none을 안내합니다. ④ 다른 기동 검사의 거부 메시지가 lazy-sweep · derived로 띄우라고 안내하는 곳에는 좌석 맵 안내를 함께 넣습니다. 안내대로 띄웠는데 다시 거부되는 일을 막기 위해서입니다. ⑤ 테스트 프로필은 none으로 둡니다. 새 기본값은 blind 계약 테스트 7종이 검증합니다. ⑥ 좌석 맵 동작 코드는 바꾸지 않습니다. application.yml 주석과 README에 '앱 한 대 전제(여러 대면 none 또는 redis를 명시)'를 적습니다. ⑦ 검증: 전체 테스트, 스모크 3종, 듀얼 리뷰 루프(최대 3회)를 거칩니다. 끝나면 결과를 보고한 뒤 push · PR · 병합까지 진행합니다.
- 선택지: 합의, auto로 진행 (Recommended) / 고칠 것 있음
- 답: 합의, auto로 진행 (Recommended)

## 2026-12-03 22:32:25 (toolu_019rA2msuVCwhf2cx7pWkjEJ)

### 테스트 프로필
- 질문: 테스트 프로필을 어떻게 둘까요? 명세에는 'seat-map.mode: none 한 줄'과 '기존 테스트 단언은 바꾸지 않고 지금 구성 그대로 돈다'를 함께 적었습니다. 그런데 담는 형태(cache-form)의 기본값이 bytes로 바뀌면, 모드만 지정하는 기존 시험(ttl · redis · event)이 bytes로 돌게 되고 '기본 objects' 단언이 깨집니다. 구현 워커는 프로필에 cache-form: objects 줄을 하나 더 넣어 둘째 조건을 지켰고, 두 리뷰어는 둘 다 이것이 합의와 다르다고 짚었습니다. 전체 테스트는 지금 방식으로 1891건 모두 통과했습니다.
- 선택지: 프로필 두 줄 유지 (Recommended) / 한 줄만 + 시험에 명시
- 답: 프로필 두 줄 유지 (Recommended)

## 2026-12-03 23:35:17 (toolu_01S2EvEW8TWYHaJABQ7fhX5L)

### 안내 사슬
- 질문: 리뷰 루프 2 감사에서 '안내를 따랐는데 다시 거부되는' 경로가 또 나왔습니다. 이 유형은 두 번째입니다(루프 1에서는 좌석 맵 메시지를 고쳤음). 이번 경로는 Flyway를 끈 기동입니다. 묶음 검사나 보상 검사가 먼저 거부하면, 그 메시지는 '좌석 맵 none'만 더해 안내합니다. 그래서 안내대로 고쳐도 확정 모드 규칙 · 보상 검사에 다시 걸립니다. 한 칸씩 고치면 검사마다 같은 문제가 반복됩니다. 어떻게 할까요?
- 선택지: 공통 안내 하나로 (Recommended) / 범위를 좌석 맵 안내로 좁힘
- 답: 공통 안내 하나로 (Recommended)
