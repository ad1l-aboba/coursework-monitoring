FROM python:3.12-alpine
WORKDIR /app
COPY demo_service.py .
USER 10001:10001
EXPOSE 8080
CMD ["python", "-B", "-u", "demo_service.py"]
