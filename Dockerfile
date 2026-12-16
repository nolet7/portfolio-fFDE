FROM python:3.12-slim
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && mkdir /state && chown 10001:10001 /state
COPY app app
COPY data data
USER 10001:10001
CMD ["uvicorn","app.main:app","--host","0.0.0.0","--port","8000","--no-access-log"]
