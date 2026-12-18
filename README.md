# Demo Node App (Express + PostgreSQL)

## التشغيل محليا
    docker compose up --build

## التجربة
    curl http://localhost:3000/health
    curl -X POST http://localhost:3000/notes -H "Content-Type: application/json" -d '{"text":"hello"}'
    curl http://localhost:3000/notes

المتوقع من /health:  {"status":"ok","db":"connected"}

## النشر على Floci
    python deploy.py --image YOUR_DOCKERHUB_USER/demo-node:latest --port 3000
