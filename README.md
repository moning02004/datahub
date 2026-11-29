# homelab data console

홈랩 data VM의 Postgres · MySQL · RustFS(S3)를 한 화면에서 관리하는 콘솔.
Next.js 16 + FastAPI + Postgres. 자세한 구조와 개발 규칙, 다음 작업은 [CLAUDE.md](./CLAUDE.md).

## 빠른 시작 (data VM)

```bash
cp .env.example .env && chmod 600 .env      # 비밀번호와 BIND_IP 채우기
sudo mkdir -p /srv/{postgres,mysql,rustfs/data,rustfs/logs,volumes,backups}
sudo chown -R 10001:10001 /srv/rustfs
docker compose up -d --build
```

콘솔: `http://127.0.0.1:3000` (리버스 프록시 + SSO 뒤에 두고 사용)
