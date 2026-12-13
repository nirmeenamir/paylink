FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
WORKDIR /app
COPY mocks/requirements.txt /app/mocks/requirements.txt
RUN pip install --no-cache-dir -r /app/mocks/requirements.txt
COPY mocks/ /app/mocks/
RUN useradd --create-home --uid 10001 mockuser
USER mockuser
EXPOSE 9001 9002 9003 9004
CMD ["uvicorn", "mocks.electroco.app:app", "--host", "0.0.0.0", "--port", "9001"]
