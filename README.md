# Курсовой проект № 11 — мониторинг серверов

Учебный стенд мониторинга серверов: Kubernetes в kind, Prometheus для
сбора метрик, Grafana для дашбордов и Loki для журналов. Тестовый HTTP-сервис
показывает, как запрос к приложению превращается в точку на графике.

## Файлы

- `helm/lab6-values.yaml` — параметры релиза мониторинга `loki-stack`.
  Для повторяемости закреплена версия чарта `2.10.3`; чарт устарел.
- `grafana/lab6-node.json` — собственный дашборд курсовой: CPU, память,
  файловая система `/var`, сетевой трафик и счётчик запросов к сервису.
- `demo_service.py`, `Dockerfile`, `kubernetes/demo-service.yaml` — тестовый
  HTTP-сервис, его образ и манифесты Kubernetes.

## Подготовка стенда

Для запуска нужны Docker, kind, kubectl, Helm и Python для тестов. На Windows
Docker работает в Docker Desktop, а kind, kubectl и Helm запускаются из Ubuntu
под WSL 2. Команды ниже рассчитаны на контекст `kind-lab6`.

Если кластера `lab6` ещё нет, в Ubuntu из корня проекта выполните:

```bash
kind create cluster --name lab6 --image kindest/node:v1.31.0 --wait 120s
helm repo add grafana https://grafana.github.io/helm-charts
helm upgrade --install loki-stack grafana/loki-stack --version 2.10.3 \
  --kube-context kind-lab6 -n monitoring --create-namespace \
  -f helm/lab6-values.yaml --wait --timeout 5m
```

Если локальный кластер уже создан, этот шаг повторять не нужно.

## Проверка существующего стенда

В PowerShell при работающем Docker Desktop запустить только узел стенда:

```powershell
docker --context desktop-linux start lab6-control-plane
```

В Ubuntu (WSL) дождаться готовности узла и подов, затем открыть локальный доступ к Grafana:

```bash
kubectl --context kind-lab6 wait --for=condition=Ready node/lab6-control-plane --timeout=120s
kubectl --context kind-lab6 -n monitoring wait --for=condition=Ready pod --all --timeout=120s
kubectl --context kind-lab6 -n monitoring port-forward svc/loki-stack-grafana 8080:80
```

Открыть `http://localhost:8080`. Если дашборд ещё не сохранён в Grafana,
импортировать `grafana/lab6-node.json` и выбрать источник `Prometheus`.
После проверки завершить проброс порта и остановить узел из PowerShell:

```powershell
docker --context desktop-linux stop lab6-control-plane
```

## Демонстрация счётчика запросов

Для первой сборки или после изменения сервиса в PowerShell из корня проекта:

```powershell
py -B -m unittest discover -s tests -v
docker --context desktop-linux build -t coursework-demo:v0.1.0 .
wsl.exe -d Ubuntu -- kind load docker-image coursework-demo:v0.1.0 --name lab6
```

С работающим кластером в Ubuntu из корня проекта:

```bash
kubectl --context kind-lab6 apply -f kubernetes/demo-service.yaml
kubectl --context kind-lab6 -n monitoring rollout status deployment/coursework-demo
kubectl --context kind-lab6 -n monitoring port-forward svc/coursework-demo 18081:8080
```

Если образ пересобран с тем же тегом, перед `rollout status` перезапусти под
командой `kubectl --context kind-lab6 -n monitoring rollout restart deployment/coursework-demo`.

В отдельном терминале Ubuntu сначала проверить текущее значение, затем отправить
10 запросов и снова прочитать метрику:

```bash
curl -fsS http://localhost:18081/metrics
for i in {1..10}; do curl -fsS http://localhost:18081/ >/dev/null || break; done
curl -fsS http://localhost:18081/metrics
```

На панели «Запросы к тестовому сервису» новое значение появится после
очередного опроса Prometheus, обычно в течение минуты. Счётчик растёт только
при `GET /`; `/health` и `/metrics` на него не влияют. При перезапуске пода
счётчик обнуляется.

## Особенности измерения

Метрики относятся к Linux-узлу внутри kind. Это стенд для проверки мониторинга,
поэтому его показатели не следует выдавать за метрики отдельного физического
сервера. В дисковой панели используется `/var`: у текущего Node Exporter
есть ряд для `/var`, а ряда для `/` нет.

В текущем стенде Prometheus опрашивает cAdvisor и Node Exporter раз в минуту.
`rate()` требует минимум два измерения. Проверка метрики CPU контейнеров
показала, что запрос с окном `1m` возвращает пустой результат, а с `5m` —
данные. В собственном дашборде запросы для CPU и сети используют окно `5m`.
