# AskMeNow

Учебный сервис вопросов и ответов на Django и PostgreSQL. Гости читают вопросы и ответы. После регистрации можно редактировать профиль, задавать вопросы, отвечать и голосовать. Автор вопроса может выбрать один верный ответ и получает письмо о новых ответах.

## Настройка окружения

Скопируйте `.env.example` в `.env.docker` и `.env.local`. Для каждого файла заполните `SECRET_KEY` случайной строкой, а в `POSTGRES_PASSWORD` задайте пароль базы. Если оба способа запуска используют один PostgreSQL, значения `POSTGRES_DB`, `POSTGRES_USER` и `POSTGRES_PASSWORD` должны совпадать.

- В `.env.docker` установите `DB_HOST=db` и `DB_PORT=5432`.
- В `.env.local` оставьте `DB_HOST=127.0.0.1` и укажите порт локального PostgreSQL.
- Для Docker заполните `CENTRIFUGO_HTTP_API_KEY` и `CENTRIFUGO_CLIENT_TOKEN_HMAC_SECRET_KEY` двумя разными случайными строками. Если `.env.docker` остался от ДЗ4, добавьте эти переменные и `CENTRIFUGO_CLIENT_ALLOWED_ORIGINS` из шаблона.

Случайные значения можно получить командой `python -c "import secrets; print(secrets.token_urlsafe(50))"` (на Linux/macOS также `python3`). Если установлен только Docker, используйте `docker run --rm python:3.14-slim python -c "import secrets; print(secrets.token_urlsafe(50))"`.

## Запуск через Docker Compose

Выполните из корня проекта:

```bash
docker compose up -d --build
docker compose exec web python manage.py createsuperuser
```

Compose ждёт готовности PostgreSQL и Redis, применяет миграции, собирает статику и запускает Django через Gunicorn с двумя воркерами. Nginx проксирует запросы к Gunicorn и WebSocket к Centrifugo. Статика доступна по `/static/`, аватары по `/uploads/`. Старые ссылки `/media/` используют тот же том с аватарами. После правок Python-кода пересоберите образ командой `docker compose up -d --build`.

- Сайт — [localhost](http://localhost/), админка — [localhost/admin/](http://localhost/admin/). Адрес [localhost:8000](http://localhost:8000/) также работает.
- Тестовые письма — [MailDev](http://localhost:1080/).
- Отдельное WSGI-приложение — [localhost:8081](http://localhost:8081/?tag=django&tag=python&empty=).

Если запускаете ДЗ6 со старым `.env.docker`, обновите `CENTRIFUGO_CLIENT_ALLOWED_ORIGINS` и `SITE_URL` по `.env.example`. Если порт 80 занят, задайте другой свободный порт, например `$env:HTTP_PORT = '8080'` в PowerShell, и добавьте этот адрес в настройки Origin и `SITE_URL`.

`docker compose down` останавливает сервисы. PostgreSQL, аватары и Redis сохраняют данные в именованных томах.

При обновлении с ДЗ3 миграция сохраняет все ответы. Если у вопроса уже было несколько верных ответов, отмеченным останется самый ранний по дате создания, а при совпадении дат — по меньшему ID. Откат схемы не восстанавливает снятые отметки.

Миграция `0005` заполняет рейтинги вопросов и ответов из существующих голосов. PostgreSQL обновляет рейтинг при изменении голосов. Списки выводят по 20 вопросов, страница вопроса — по 30 ответов.

## Запуск Django напрямую

Нужен Python 3.12+ и запущенный PostgreSQL с настройками из `.env.local`. Чтобы запустить только базу через Docker, выполните `docker compose up -d --wait db`. Для проверки фоновых задач, писем и WebSocket запустите весь стек через Compose.

Windows (PowerShell):

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py createsuperuser
.\.venv\Scripts\python.exe manage.py runserver
```

Linux/macOS:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python manage.py migrate
.venv/bin/python manage.py createsuperuser
.venv/bin/python manage.py runserver
```

## Демонстрационные данные

Сразу после миграций можно открыть сайт и проверить пустые списки. Чтобы добавить небольшой набор выполните:

```bash
docker compose exec web python manage.py fill_db 20
```

При локальном запуске используйте `python manage.py fill_db 20` из виртуального окружения. Команда добавляет `ratio` пользователей, профилей и тегов, `ratio × 10` вопросов, `ratio × 100` ответов и `ratio × 200` оценок. Минимальный `ratio` равен `2` из-за ограничения на уникальные оценки. Без аргумента команда использует `10001`, чтобы превысить все пороги ДЗ3. Каждый запуск добавляет новый набор, для полной проверки запустите команду на пустой базе.

После заполнения откройте `/`, `/hot/`, выберите тег в боковой панели и откройте отдельный вопрос. У части вопросов есть вторая страница ответов, у части ответов пока нет.

## Проверки

1. Зарегистрируйтесь на `/signup/` и откройте настройки профиля. Загрузите JPG, PNG или WebP до 2 МБ. После сохранения аватар виден в шапке и профиле.
2. Задайте вопрос на `/ask/`, укажите теги через запятую. В отдельной сессии войдите вторым пользователем, оставьте ответ и поставьте оценку вопросу и ответу. Смена лайка на дизлайк меняет рейтинг на два пункта. Повторный клик по выбранной кнопке снимает оценку.
3. Вернитесь к учётной записи автора вопроса, отметьте верный ответ и перезагрузите страницу. Отметка должна сохраниться. У второго пользователя кнопка выбора верного ответа отсутствует.
4. Нажмите «Выйти» на странице вопроса. Вы останетесь на ней, а кнопки голосования и публикации ответа станут недоступными.

При `DEBUG=True` доступна Django Debug Toolbar. В автоматических тестах панель выключена.

```bash
docker compose exec -T web python manage.py check
docker compose exec -T web python manage.py makemigrations --check --dry-run
docker compose exec -T web python manage.py test
```

Django создаёт отдельную тестовую базу PostgreSQL, поэтому пользователю БД нужны права `CREATEDB`.

## Проверки ДЗ5

1. Начните вводить часть заголовка или слова из текста вопроса в поиске. Подсказки появляются через 300 мс после остановки ввода. Нажмите на подсказку, чтобы открыть вопрос. PostgreSQL использует GIN-индексы для русского и английского текста.
2. Откройте один вопрос в двух браузерных сессиях. Из второй добавьте ответ. Первая страница обновится с тем же порядком и лимитом в 30 карточек. Если новый ответ оказался на другой странице, появится ссылка на него. На второй и последующих страницах появится уведомление со ссылкой. После переподключения список сверяется с сервером. В MailDev проверьте письмо автору: ссылка открывает страницу, где ответ находится на момент перехода.
3. Проверьте боковую колонку. Популярность тегов считается по вопросам за три календарных месяца. Участники ранжируются по наибольшему рейтингу одного их вопроса или ответа за семь дней. Beat обновляет два кеша каждые пять минут, а Django сам заполняет пустой кеш при запросе.

Redis использует базы `0` для кеша, `1` для брокера и `2` для расписания RedBeat. Номера можно изменить в окружении. Частота обновления задаётся через `SIDEBAR_REFRESH_SECONDS`. Для диагностики фоновых задач используйте `docker compose logs worker beat`, для WebSocket — `docker compose logs centrifugo nginx`. Для нестандартного адреса сайта обновите `SITE_URL` и `CENTRIFUGO_CLIENT_ALLOWED_ORIGINS`.

Записи для email и WebSocket сохраняются в PostgreSQL вместе с новым ответом. Beat каждые две секунды запускает обработку ожидающих уведомлений. После восстановления Redis обработка продолжится. При ошибке SMTP или Centrifugo задача повторит попытку через 15 секунд.

Встроенный [Centrifuge JavaScript SDK](https://github.com/centrifugal/centrifuge-js) версии 5.8.0 загружается из статики проекта. Лицензия находится рядом с файлом SDK.

## Проверки ДЗ6

Откройте [localhost/sample.html](http://localhost/sample.html) в браузере. Если задан `HTTP_PORT`, используйте его в адресе. Маршруты замеров используют файл, который копирует `collectstatic`. Стек Compose собирает его при запуске. Для прямого запуска Django выполните `python manage.py collectstatic` перед проверкой этих маршрутов.

В PowerShell выполните следующие команды после запуска Compose.

```powershell
$site = if ($env:HTTP_PORT) { "http://localhost:$env:HTTP_PORT" } else { 'http://localhost' }
(Get-Content nginx/default.conf).Count
docker compose exec -T nginx nginx -t
docker compose exec -T web cat /proc/1/task/1/children
curl.exe -sSI -H "Accept-Encoding: gzip" "$site/sample.html"
curl.exe -sS -d "tag=python&tag=&name=%D0%BC%D0%B8%D1%80" "http://localhost:8081/?tag=django&empty="
curl.exe -sS -D - -o NUL "$site/benchmark/cached"
curl.exe -sS -D - -o NUL "$site/benchmark/cached"
```

Число строк конфига — 50. Команда `cat` показывает PID двух воркеров Gunicorn. Статика возвращает `Cache-Control: max-age=86400` и при запросе gzip — `Content-Encoding: gzip`. В JSON поля `GET` и `POST` содержат отдельные упорядоченные списки пар. У запроса демонстрационного маршрута с холодным кешем заголовок `X-Cache-Status` будет `MISS`, у следующего — `HIT`. Запросы с cookie или `Authorization` обходят кеш. У этой проверки срок жизни записи 60 секунд.

### Нагрузочные замеры

Для сопоставимых результатов запускайте стек с `DEBUG=False` без другой нагрузки. Apache Benchmark работает внутри сети Compose и обращается напрямую к `web` и `nginx`. Пример для PowerShell, из корня проекта.

```powershell
$site = if ($env:HTTP_PORT) { "http://localhost:$env:HTTP_PORT" } else { 'http://localhost' }
$web = docker compose ps -q web
$network = docker inspect --format '{{range $key, $value := .NetworkSettings.Networks}}{{$key}}{{end}}' $web
$targets = @(
  'http://nginx/sample.html',
  'http://web:8000/sample.html',
  'http://web:8000/benchmark/dynamic',
  'http://nginx/benchmark/dynamic',
  'http://nginx/benchmark/cached'
)
foreach ($url in $targets) {
    if ($url.EndsWith('/cached')) {
        curl.exe -fsS -D - -o NUL "$site/benchmark/cached"
        curl.exe -fsS -D - -o NUL "$site/benchmark/cached"
    }
    docker run --rm --network $network --entrypoint ab httpd:2.4-alpine -n 2000 -c 10 -H 'Host: localhost' $url
}
```

Прогрев находится за пределами замера. Перед пятым запуском проверьте `HIT` по второму выводу `curl`. Все сценарии используют одинаковое тело по размеру, число запросов и параллельность. Keep-alive и сжатие в замере выключены. [Полный вывод Apache Benchmark](benchmarks/hw6-ab.txt).

В трёх сериях на Docker Desktop каждый ответ содержал 1881 байт. Все 30 000 запросов завершились без ошибок. В таблице приведены медианы RPS и p95 по трём сериям.

| Сценарий | Запросов/с | p95, мс |
|---|---:|---:|
| Статика напрямую через nginx | 4601,44 | 3 |
| Статика напрямую через Gunicorn | 2076,58 | 7 |
| Динамика напрямую через Gunicorn | 2497,55 | 6 |
| Динамика через nginx без кеша | 2000,34 | 7 |
| Динамика через nginx с прогретым кешем | 3913,60 | 3 |

Статика nginx дала в 1,84 раза больше запросов в секунду, чем прямая динамика Gunicorn, и в 2,22 раза больше, чем тот же статический файл через Gunicorn. Прогретый proxy cache увеличил пропускную способность динамического маршрута в 1,96 раза. Эти цифры получены на локальной сети Docker для небольших документов и динамического обработчика без запросов к PostgreSQL.
