# Versi AWAL: sengaja belum aman, dipakai sebagai kondisi "sebelum" hardening
FROM python:3.12

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

RUN mkdir -p /data
ENV DATABASE_PATH=/data/inventaris.db
ENV APP_HOST=0.0.0.0

EXPOSE 5000

CMD ["python", "app.py"]