FROM python:3.13-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY alembic.ini ./
COPY alembic ./alembic
# 릴리스 이름 (CI 가 v<날짜>-<번호> 를 넣는다) → 설정 화면에 표시
ARG APP_VERSION=dev
ENV APP_VERSION=$APP_VERSION
# root 로 실행하지 않는다. 업로드 임시 파일은 /tmp (RESTORE_TMP_DIR 로 바꿀 수 있음), /srv 는 읽기 전용 마운트
RUN useradd --system --uid 10010 --no-create-home console
USER console
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
