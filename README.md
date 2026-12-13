# Самовосстановление складского API · вариант 07

Если сервис учёта запчастей перестал отвечать, дежурный должен увидеть причину и результат восстановления. В стенде Ubuntu служба **heal07** независимо от сборок проверяет **stock07**, сама выбирает действие и останавливает повторные попытки, если причина остаётся. Рабочий запрос `GET /stock` возвращает остаток SSD. Данные учебные.

## Архитектура

```mermaid
flowchart TB
  Git["GitHub · main"] -->|Jenkinsfile и код| J["Jenkins · devops-self-healing"]
  J -->|сборка, запуск и имитация сбоев| D["Docker · stock07"]
  J -->|проверка /stock и /health| D
  S["systemd · heal07.service"] --> M["monitor.py на Ubuntu"]
  M -->|"GET /health · 127.0.0.1:18087"| D
  M -->|проверка метки и ID, start или restart| D
  M --> F["state.json и incidents.log"]
  F -->|срез событий запуска| J
  J --> A["Артефакты сборки"]
```

Jenkins воспроизводит эксперименты и хранит доказательства. Трёхсекундные проверки выполняет отдельный процесс, поэтому между сборками защита остаётся активной. Docker изолирует API. Его политика перезапуска выключена, чтобы была одна точка принятия решений. systemd запускает **наблюдатель** при загрузке Ubuntu и после аварии самого наблюдателя. Интервал 3 с начинается после завершения проверки и возможного действия. Тайм-аут сокета HTTP составляет 2 с.

```mermaid
flowchart TD
  A["Запрос /health"] --> B{"200 и ожидаемый JSON?"}
  B -->|да| C["Норма или подтверждение восстановления"]
  C -->|при инциденте нужно 2 успеха подряд| A
  B -->|нет| D{"Первая ошибка?"}
  D -->|да| E["SUSPECT · ждать следующую пробу"]
  E --> A
  D -->|нет| F{"Блокировка или идёт пауза?"}
  F -->|да| A
  F -->|нет| G{"Уже было 3 попытки?"}
  G -->|да| H["LIMIT · BLOCKED · только наблюдение"]
  H --> A
  G -->|нет| I["Сохранить попытку, проверить цель Docker"]
  I -->|остановлен| J["start"]
  I -->|работает| K["restart"]
  I -->|нет доступа или чужая цель| L["ERROR · без действий"]
  J --> A
  K --> A
  L --> A
```

## Подготовка с нуля

Нужна отдельная учебная Ubuntu с systemd, Python 3.10+, Git, curl, Docker Engine с Buildx, доступом к GitHub и Docker Hub. Для Jenkins нужны локальный пользователь и группа `jenkins`, плагины Pipeline и Git, исполнитель на узле `built-in` этой же ВМ и доступ пользователя jenkins к Docker. Зарезервируйте имя stock07 и порт 18087. Не давайте посторонним возможность менять код или запускать произвольные задания на этом узле. У группы docker высокие привилегии. Не используйте контроллер как агент в рабочей среде.

1. Проверьте запуск Docker и права. Если администратор ещё не настроил доступ доверенного jenkins к Docker на отдельной ВМ, добавьте его в группу docker и перезапустите Jenkins до работы с заданиями.

```bash
systemctl is-active docker jenkins
sudo -u jenkins docker info --format '{{.ServerVersion}}'
git clone https://github.com/Yare2z/devops-self-healing.git
cd devops-self-healing
python3 -m unittest -v
sudo bash install.sh
systemctl is-enabled heal07
systemctl is-active heal07
```

2. Скрипт ставит монитор в `/opt/heal07` и unit в `/etc/systemd/system`, включает автозапуск, оставляет журнал в `/var/lib/heal07`. До первого SETUP нет файла enabled, поэтому пустой стенд не считается аварией. После изменения monitor.py повторите установку с той же ревизии.
3. В Jenkins создайте **New Item → Pipeline → devops-self-healing**. В Definition выберите **Pipeline script from SCM → Git**, URL `https://github.com/Yare2z/devops-self-healing.git`, ветка `*/main`, Script Path `Jenkinsfile`. Сохраните. Первый **Build Now** использует SETUP. Затем выбирайте **Build with Parameters → MODE**. При отсутствии сети после клонирования используйте команды ниже.

## Как показать результат

| MODE | Ожидаемое поведение |
|---|---|
| SETUP | Тесты, сборка образа, создание контейнера, запуск наблюдения. При совпадении образа повторно используется тот же контейнер. |
| CHECK | Два снимка с паузой 7 с. Сверяются ID, время старта, нормальное состояние, ответ /health и остаток /stock. |
| STOP | Остановка контейнера. После двух ошибок монитор выполнит start. В журнале появятся OPEN, ACTION, CONFIRM и RECOVERED. |
| HANG | SIGUSR1 включает задержку 8 с. Процесс работает, запросы превышают 2 с. Монитор выполнит restart. |
| LIMIT | Файл unavailable сохраняет HTTP 503 через три перезапуска. Проверка BLOCKED длится ещё 10 с. Ожидается **FAILURE** с надписью LIMIT VERIFIED и кодом 2. |
| REPAIR | Удаляется только признак учебного сбоя. Монитор ждёт двух успешных проб, закрывает инцидент и сбрасывает счётчик. Повторите CHECK. |

**После LIMIT обязательно выполните REPAIR**, в том числе если прервали эксперимент. Красный статус сам по себе ничего не доказывает. Проверьте сообщение, код 2 и три ATTEMPT. Паузы до следующих решений отсчитываются от начала попыток (6, 12, 12 с). После третьей паузы новые действия запрещены до восстановления. Единичный успех во время инцидента лимит не сбрасывает.

Для живого показа откройте в Ubuntu два терминала. В первом наблюдайте журнал, во втором остановите **только** учебный контейнер. Одновременно с демонстрацией не запускайте сценарии Jenkins.

```bash
sudo journalctl -u heal07 -f -o cat
```

```bash
curl -i http://127.0.0.1:18087/health
sudo docker stop -t 2 stock07
watch -n 1 'curl -sS --max-time 2 http://127.0.0.1:18087/stock'
# После восстановления выйдите из watch по Ctrl+C
tail -n 15 /var/lib/heal07/incidents.log
cat /var/lib/heal07/state.json
```

### Воспроизведение без Jenkins UI

Из корня клона после установки службы. Выполняйте по одной команде. Скопируйте нужные результаты из evidence перед следующим запуском. Образ Python нужен локально или загружается при сборке.

```bash
sudo docker build --provenance=false -t stock07:lab .
# Для lab.py нужен каталог, доступный jenkins для чтения и записи.
# Создаём временную копию без .git и без секретов.
work=$(sudo -u jenkins mktemp -d)
sudo install -o jenkins -m 644 monitor.py lab.py "$work/"
sudo -u jenkins chmod 755 "$work"
cd "$work"
sudo -u jenkins python3 -u lab.py SETUP
sudo -u jenkins python3 -u lab.py CHECK
sudo -u jenkins python3 -u lab.py STOP
sudo -u jenkins python3 -u lab.py HANG
sudo -u jenkins python3 -u lab.py LIMIT
sudo -u jenkins python3 -u lab.py REPAIR
sudo -u jenkins python3 -u lab.py CHECK
```

## Где искать причину

- **Jenkins → сборка → Console Output / Artifacts**. commit.txt, tests.txt, run.txt, incidents.log и state.json. При успешном Verify также health.json и stock.json. Пустой срез событий за спокойный запуск нормален. Сохраняются последние 30 сборок.
- **Ubuntu**. В incidents.log указаны время UTC, идентификатор инцидента, событие, номер попытки и причина. Дефис у SUSPECT означает, что второй ошибки ещё не было. ACCEPTED сообщает о выполнении команды Docker. Только RECOVERED подтверждает две успешные проверки.
- **Ошибка Docker**. Проверьте службу, права, конфигурацию и журнал. Смена образа или чужая цель требуют ручной проверки. Код не удаляет контейнеры. Для планового обслуживания сначала остановите heal07, после него снова запустите службу. Не стирайте state.json ради обхода лимита.
- **Границы**. Одна ВМ не защищает от отказа всего хоста. Сервис не воссоздаёт удалённый контейнер и не исправляет ошибку в коде. Журнал рассчитан на лабораторную демонстрацию. Для постоянной эксплуатации нужны ротация, уведомления и отдельный агент с ограниченными правами.

## Файлы

`app.py` и `Dockerfile` задают API. `monitor.py` отвечает за решение и запись событий. `heal07.service` и `install.sh` подключают монитор к systemd. `test_monitor.py` проверяет граничные случаи. `lab.py` создаёт стенд и измеряет результат экспериментов. `Jenkinsfile` задаёт последовательность и публикацию доказательств.

[Синтаксис Pipeline](https://www.jenkins.io/doc/book/pipeline/syntax/) · [Политики запуска Docker](https://docs.docker.com/engine/containers/start-containers-automatically/) · [systemd.service](https://man7.org/linux/man-pages/man5/systemd.service.5.html)
