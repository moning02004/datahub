# 관리 대상 Postgres = 공식 이미지 + pg_hba 생성 엔트리포인트 (entrypoint-hba.sh).
# CI 가 ghcr.io/<owner>/<repo>-postgres 로 올린다 → data VM 에 저장소 파일을 따로 둘 필요가 없다.
# 메이저 버전을 올리면 데이터 폴더 업그레이드가 필요하다 (README '업그레이드').
FROM postgres:18
COPY --chmod=755 entrypoint-hba.sh /usr/local/bin/entrypoint-hba.sh
ENTRYPOINT ["/usr/local/bin/entrypoint-hba.sh"]
# ENTRYPOINT 를 바꾸면 부모 이미지의 CMD 가 사라진다 → 다시 지정 (compose 의 command 가 덮어씀)
CMD ["postgres"]
