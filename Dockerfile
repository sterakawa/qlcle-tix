FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && useradd --system --uid 10001 --no-create-home tix \
    && install -d -o tix -g "$(id -gn tix)" -m 0700 /data
COPY --chown=tix:tix tix/ ./tix/
USER tix
CMD ["python", "-m", "waitress", "--listen=0.0.0.0:5000", "--max-request-body-size=106954752", "--call", "tix:create_app"]
