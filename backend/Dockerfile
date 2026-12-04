FROM python:3.13-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY alembic.ini ./
COPY alembic ./alembic
# root 로 실행하지 않는다. 업로드 임시 파일은 /tmp (RESTORE_TMP_DIR 로 바꿀 수 있음), /srv 는 읽기 전용 마운트
RUN useradd --system --uid 10010 --no-create-home console
USER console
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
