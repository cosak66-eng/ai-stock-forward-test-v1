# Evening bridge — review only, NOT installed
2026-12-15 | 대상: V1 Shared Evening Research Collection 및 V2 Scheduler.
진단: 2026-10-29 이후 12/14 UTC까지 조회한 V2 schedule 31건 중 24건은
UTC 12시대 밖 생성, 7건은 안에서 생성, 성공 0건. V1 Shared 31건 중 6건 성공.
이벤트 생성일은 예정일이 아니다. 12/14 UTC 생성 Run은 두 저장소 모두 미확인.
최근 실패 48931692509/1, 48931924283/1은 12/12 KST 원천 요청 전 시간 차단.
10/29·30 Full 40873309045,41055349364의 config 계약 불일치는 과거 이슈.
현재 실제 config와 합성 입력의 1.1 경로 및 89.9% 거부 시험 통과. 정규 복구 미입증.

## 별도 승인 이후에만 적용
- evening_bridge.patch는 검토용이다. 적용 전후 main 재대조, 운영 배포 승인 필수.
  V1 daily.yml은 LOCKED 전용. V1 연구 수집은 archive only로 순위·신호를 만들지 않는다.
  V2는 기존 Scheduler → Full → Research를 보존. ETF 전용 Gate/잠금은 별도 과제.
- 기존 21시 cron 유지. 외부 신뢰 실행기(기존 운영 인프라 필요)가 유예 후
  python evening_bridge.py v1 send 또는 v2 send를 호출하는 설계.
  외부 시계와 호출 권한이 없으면 설치 금지. Actions 자체 장애는 우회하지 못한다.
  21시대 접수된 실행이 대기 중이면 무조건 차단. 중복 방지 우선.
- 독립 private cosak66-eng/ai-stock-execution-claims main에 v1/, v2/가 필요.
  전용 GitHub App contents 권한은 이 저장소에만 한정. 삭제/갱신 금지 강제,
  독립 백업, 접근권한 및 보호 환경 검토 전 사용 금지. 연도별 보관 설계 필요
  (목록 1000건에서 차단). 신호 원장과 혼용 금지. 경합 시 양쪽 모두 실패할 수 있다.
- 송신 측: SESSION_DAY(공식 KRX 개장일 YYYY-MM-DD), APPROVED_SHA(병합 후
  검증한 전체 main SHA), GRACE_SECONDS, BUDGET_SECONDS, CLAIM_TOKEN,
  ACTIONS_TOKEN(해당 모델 Actions write, Contents read). 수신 측: 패치의
  vars/secrets 참조. 롤링 달력/주말·임시휴장 검증은 신뢰 운영자가 제공한다.
  SESSION_DAY와 CERTIFIED_KRX_DAY, SHA, 예산을 일치시키고 날짜별 고정한다.
  날짜 전환 전 지연된 작업을 점검한다. 원래 cron 이벤트의 예정일을 생성시각으로
  확정하지 않는다. 액터는 전용 App으로 제한. PR에는 비밀을 전달하지 않는다.
- 예산은 기동 지연 + 실제 수집 상한 + 여유. 테스트의 숫자를 운영에 쓰지 않는다.
  기동·호출자·다중 호스트 경합·강제 종료·당일 연계 실증 전 NO-GO.
  최소 잔여시간 검사는 종료 보장이 아니다. HTTP 응답 불명 시 재시도/삭제 금지.
  검증은 격리 저장소와 가짜 수집기로만 진행. 진단·수동 실행도 패치 적용 시
  허용된 주체 이외 차단된다. 운영 워크플로로 권한 시험 금지.
- python -m unittest test_evening_bridge / git apply --check evening_bridge.patch
- 롤백은 차기 거래일 전 외부 호출 중지 → 진행/불명 권한 대조 → 검토 패치만 revert.
  당일 재개·소급·기존 권한 삭제 금지. 정규 성공은 동일일 실제 SHA/원문/90%/
  Gate/잠금/백업 원본 일치 후에만 인정.
