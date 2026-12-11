# Курсовой проект № 11 — мониторинг серверов

Учебный стенд мониторинга серверов: Kubernetes в kind, Prometheus для
сбора метрик, Grafana для дашбордов и Loki для журналов. Тестовый HTTP-сервис
показывает, как запрос к приложению превращается в точку на графике. Собственный
журнал инцидентов связывает сигнал мониторинга, реакцию дежурного и восстановление.

## Файлы

- `helm/lab6-values.yaml` — параметры релиза мониторинга `loki-stack`.
  Для повторяемости закреплена версия чарта `2.10.3`; чарт устарел.
- `grafana/lab6-node.json` — собственный дашборд курсовой: CPU, память,
  файловая система `/var`, сетевой трафик и счётчик запросов к сервису.
- `demo_service.py`, `Dockerfile`, `kubernetes/demo-service.yaml` — тестовый
  HTTP-сервис, его образ и манифесты Kubernetes.
- `incident_service.py`, `Dockerfile.incidents`, `kubernetes/incident-service.yaml` —
  веб-журнал инцидентов и его развёртывание с постоянным хранилищем.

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
docker --context desktop-linux build -t coursework-demo:v0.2.0 .
wsl.exe -d Ubuntu -- kind load docker-image coursework-demo:v0.2.0 --name lab6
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

## Оповещения в Telegram

Telegram подключается отдельным файлом `helm/telegram-values.yaml`. В нём
шесть правил: на недоступность `coursework-demo` и на пять условий ниже.
Alertmanager отправляет сообщение при срабатывании и ещё одно при снятии
оповещения. Для запуска CI настройки Telegram не нужны.

| Дополнительное оповещение | Условие |
| --- | --- |
| Мало места на диске | Доступно менее 15% на `/var` |
| Высокая загрузка CPU | Выше 80% в течение 5 минут; загрузка усредняется по ядрам и за 5 минут |
| Мало памяти | Доступно менее 15% памяти узла kind |
| Частые перезапуски | Не менее трёх зарегистрированных перезапусков контейнера `demo` за 10 минут |
| Высокая доля HTTP 5xx | Более 5% ответов за 5 минут; `/health` и `/metrics` не учитываются |

Проверка 4 декабря 2026 г.:

- **Недоступность сервиса:** при временном отключении и возврате реплики
  получены сообщения в 17:51 и 17:52 по времени в чате. Повторный автоматический
  тест подтвердил две отправки без ошибок.
- **HTTP 5xx:** 12 ответов 200 и 2 ответа 501 вызвали оповещение. После 60
  успешных ответов оно снялось. Alertmanager зарегистрировал обе отправки
  без ошибок.
- **Диск, CPU, память, перезапуски:** условия проверены на тестовых рядах
  в `promtool`. Доставку проверили учебными событиями через Alertmanager:
  четыре предупреждения и четыре сообщения о снятии, ошибок отправки нет.
  Диск, ресурсы узла и контейнеры ради этой проверки не нагружали.

1. Создать бота через [@BotFather](https://t.me/BotFather), открыть с ним личный
   чат и отправить `/start`. Запустить команду из корня проекта в Ubuntu (WSL)
   при работающем кластере:

   ```bash
   python3 scripts/telegram-setup.py
   ```

   Скрипт запрашивает токен скрытым вводом. Отправьте показанный код в личный
   чат с ботом и нажмите Enter в терминале. Скрипт проверит чат, сохранит
   токен в Kubernetes Secret и покажет числовой ID чата.
2. Для существующего релиза введите полученный ID и примените настройки:

   ```bash
   read -r -p 'ID чата: ' CHAT_ID
   helm upgrade loki-stack grafana/loki-stack --version 2.10.3 \
     --kube-context kind-lab6 -n monitoring --reuse-values \
     -f helm/telegram-values.yaml \
     --set "prometheus.alertmanager.config.receivers[1].telegram_configs[0].chat_id=$CHAT_ID" \
     --wait --timeout 3m
   ```

   Значение `chat_id: 0` в файле — заглушка: команда выше заменяет его.
   Файл с токеном монтируется из Secret в Alertmanager. Токен не входит
   в параметры Helm. Для правила HTTP 5xx нужен образ `coursework-demo:v0.2.0`:
   он выдаёт счётчик ответов по классам статусов в `/metrics`.
3. Для демонстрации временно уменьшите число реплик `coursework-demo` с
   одной до нуля и дождитесь сообщения о сбое. Верните одну реплику и
   дождитесь сообщения о восстановлении. Опрос Prometheus и выдержка
   правила занимают время: уведомление о сбое не приходит мгновенно.

## Журнал инцидентов

Alertmanager передаёт оповещения журналу по HTTP. Повторная доставка по тому же
оповещению и времени начала не создаёт новую карточку. Кнопка «Взять в работу»
записывает время реакции; восстановление отмечается после снятия оповещения.
История хранится в SQLite на постоянном томе кластера. Ссылка в карточке открывает
Grafana через локальный проброс на порту `8080`.

1. Собрать образ в PowerShell из корня проекта и загрузить его в существующий kind:

   ```powershell
   docker --context desktop-linux build -f Dockerfile.incidents -t coursework-incidents:v0.1.0 .
   wsl.exe -d Ubuntu -- kind load docker-image coursework-incidents:v0.1.0 --name lab6
   ```

2. В Ubuntu проверить манифест, применить его и дождаться готовности:

   ```bash
   kubectl --context kind-lab6 -n monitoring apply --dry-run=server -f kubernetes/incident-service.yaml
   kubectl --context kind-lab6 -n monitoring apply -f kubernetes/incident-service.yaml
   kubectl --context kind-lab6 -n monitoring rollout status deployment/coursework-incidents --timeout=120s
   ```

3. При подключённом Telegram повторить команду Helm из раздела выше, сохранив
   параметр ID чата, и добавить в неё два параметра:

   ```bash
   --set-string 'prometheus.alertmanager.config.receivers[1].webhook_configs[0].url=http://coursework-incidents.monitoring.svc:8080/webhook' \
   --set 'prometheus.alertmanager.config.receivers[1].webhook_configs[0].send_resolved=true'
   ```

   На чистом стенде без Telegram можно применить оба файла значений в этом
   порядке: `helm/telegram-values.yaml`, `helm/incidents-ci-values.yaml`.
   В варианте CI оповещения направляются только в журнал. Он предназначен для отдельного
   тестового кластера без токена.

4. Открыть журнал через отдельный локальный проброс:

   ```bash
   kubectl --context kind-lab6 -n monitoring port-forward svc/coursework-incidents 18082:8080
   ```

   Страница: `http://127.0.0.1:18082`. Обновляйте её после прихода событий.
   Проверка `5xx`: на свежих счётчиках отправить 12 запросов `GET /` и два
   `POST /` к тестовому приложению (оно отвечает `501` на этот метод).
   После появления карточки отметить её «В работе» и отправить ещё 60 успешных
   запросов. Дать Prometheus и Alertmanager обработать данные, затем проверить,
   что карточка с тем же номером перешла в историю. Отклик `/health` не
   подтверждает отсутствие ошибок на пользовательском маршруте.

Журнал рассчитан на доверенный учебный кластер и локальный доступ оператора.
Время в карточке указано в UTC; интервал между началом и снятием оповещения
не равен полному времени пользовательского сбоя.

## Особенности измерения

Метрики относятся к Linux-узлу внутри kind. Это стенд для проверки мониторинга,
поэтому его показатели не следует выдавать за метрики отдельного физического
сервера. В дисковой панели используется `/var`: у текущего Node Exporter
есть ряд для `/var`, а ряда для `/` нет.

В текущем стенде Prometheus опрашивает cAdvisor и Node Exporter раз в минуту.
`rate()` требует минимум два измерения. Проверка метрики CPU контейнеров
показала, что запрос с окном `1m` возвращает пустой результат, а с `5m` —
данные. В собственном дашборде запросы для CPU и сети используют окно `5m`.
