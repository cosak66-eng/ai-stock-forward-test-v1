# 2026-12-16 | Independent clock handoff — review only
운영 미설치. 이 PR만 병합해도 외부 실행기는 가동되지 않는다.
12/15 KST 21~22시 GitHub Run 0건. 21:00, 21:07은 같은 schedule 서비스.
Run 생성 전 원인은 미확정. 별도 장애: 기존 패치는 V1 적용 실패, V2 수동 이벤트 차단 및 start/full 이중 요청.
현재 두 저장소 evening-execution-rights 존재, protected=false. 보호 및 쓰기 권한 실증 전 발송 금지.

## 전환 조건 (별도 승인)
- 전용 실행기, GitHub App 권한, 실행권 ref 보호와 create-only 제약, KRX 영업일, 실제 소요시간+기동 지연+여유부터 확인.
- 승인 후 별도 배포에서만 evening_bridge.patch 적용. 21:00 기본 유지, 21:07 GitHub 예비 슬롯은 독립 시계로 교체. 병행 금지.
- 발송기 CLOCK_MODE=external, GRACE_SECONDS=420, BUDGET_SECONDS(최소 1800, 21:59 이전 완료), SESSION_DAY, APPROVED_SHA, ACTIONS_TOKEN, CLAIM_TOKEN.
- 수신기 변수 EVENING_CLOCK_MODE=external, EVENING_CLOCK_ACTOR(전용 App bot), CERTIFIED_KRX_DAY, APPROVED_EVENING_SHA, EVENING_BUDGET_SECONDS. 수신기 쓰기는 기존 github.token 사용.
- 외부 실행기는 승인된 당일 21:07 KST에 send 한 번만. 21:20 이후 진입 금지. 발송 응답 불명 시 재발송 금지.
- send.json은 발송권, cloud_admission.py만 start.json과 V2 full.json을 생성. 옛 start/full CLI 호출 금지.
- 운영 전 dry check: python evening_bridge.py v1 preflight (GET only). 격리시험: python -m unittest test_cloud_admission test_evening_bridge test_bridge_git
- 복구: 발송기 중지, 진행 중 권한 확인, 배포 변경 revert. 과거 claim 유지. 운영 검증은 실제 수집→Gate→잠금→백업 기준.
- V1 shared는 원자료 보관 전용. V1.0 잠금 및 ETF 모델 변경 없음.

## 이전 검토 기록 (과거 기준, 위 절차 우선)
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
- 12/15 수정: 별도 저장소 조회 404(부재/권한 구분 불가). 양쪽 모두 각자 저장소의
  전용 evening-execution-rights 브랜치만 사용하도록 변경. 과거 미실행의 원인으로 단정하지 않는다.
  운영 승인 전 생성 금지. 적용 시 workflow 없는 고립 브랜치에 claims/v1/ 또는 claims/v2/ 초기화.
  전용 App은 ruleset으로 main·원장·나머지 ref 쓰기 차단, 토큰은 보호된 실행기에만 제공.
  경로별 create-only 중계 및 백업/삭제 방지 입증 전에는 설치 금지. 디렉터리 1000건 전 교체 계획 필요.
  기존 방식과 동시 가동 금지. 송수신이 같은 브랜치를 사용해야 한다.
  당일 UTC 전일자 조회를 12시대 생성 + 전체 기간의 main 미완료 상태 검사로 분리했다.
  기동 시 actual run ID/attempt/branch/event/path/SHA와 생성시각 재확인. 수신자 Actions read 필요.
  생성 시각이 예정일을 보증하지 않으므로 여러 날 지연 가능성이 있으면 세션 인증 보류.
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

## 12/15 추가 설치 검사
외부 실행기에서 python evening_bridge.py v1 preflight (또는 v2 preflight).
GET 전용으로 승인 SHA, 전용 브랜치 보호 표시, 송수신 코드 바이트,
활성 workflow 경로와 실행권 단계 설치 여부를 확인한다. CLI send에도 선행한다.
이는 정적 검사이며 write 권한·실행 순서·보호규칙 유효성·시간 예산을 증명하지 않는다.
현재 두 저장소 모두 전용 브랜치 조회 결과 Branch not found. 운영 배포 금지.
test_bridge_git.py: 오프라인 bare Git, 단계별 8개 경쟁 작업, 응답 유실 및 재시작.
GitHub Contents API 경합은 모의이며 운영 확인이 별도로 필요하다.
