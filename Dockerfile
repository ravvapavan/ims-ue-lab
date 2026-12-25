FROM python:3.12-slim
WORKDIR /lab
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt requirements-ims.txt ./
RUN pip install --no-cache-dir -r requirements.txt -r requirements-ims.txt
COPY app/ ./
COPY app/sample.js ./demo/sample.js
COPY tests/proxy.py LICENSE NOTICE ./
COPY config/ims.yaml config/ue-a.yaml config/ue-b.yaml ./config/
RUN mkdir /lab/.state && chown 10001:0 /lab/.state && chmod 0770 /lab/.state
USER 10001
CMD ["python","-B","lab.py"]
