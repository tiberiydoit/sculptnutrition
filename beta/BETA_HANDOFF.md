# Бета Sculpt Nutrition — бриф для окремого чату

Встав цей текст першим повідомленням у новому чаті (робоча папка: `/Users/tiberiy/Downloads/sculptnutrition`).

---

Працюємо **тільки з бета-версією** бота харчування Sculpt Nutrition. Основний бот (`bot/`, корінь `index.html`) **не чіпати**: ним займається інший чат. Нові функції спершу робимо тут, тестуємо, а переносить в основний бот уже основний чат.

## Де що лежить

| Що | Де |
|---|---|
| Бот у Telegram | `@sculptnutritionbot` (основний: `@sculptnutrition_bot`, різниця тільки в підкресленні) |
| Міні-застосунок | `beta/index.html` + `beta/knowledge.js` (тексти: уроки, кухні, заміни, гайди; uk + ru) |
| Сервер бота | `beta/bot/nutrition_bot.py` (+ Dockerfile, requirements.txt) |
| Публічний репозиторій | `tiberiydoit/sculptnutrition`, GitHub Pages: `https://tiberiydoit.github.io/sculptnutrition/beta/` |
| Render | сервіс `sculptnutrition-beta` (srv-dce6f58u01pc73ea71l0), Free, Oregon, Root Directory `beta/bot`, автодеплой з `main`. Основний сервіс має root `bot`, тому зміни в `beta/` його не перезапускають |
| URL сервера | `https://sculptnutrition-beta.onrender.com` (безкоштовний: засинає, перше відкриття до ~50 с) |
| Дані клієнтів | приватний репозиторій `tiberiydoit/sculptnutrition-data-beta`: тестові клієнти test1, test2 (uk), test3 (ru) без імен + копія бібліотеки (рецепти/продукти). Нові рецепти з основного бота самі **не** приходять |
| База щоденних даних | Supabase, проєкт `sculptnutrition-beta` (ref `cbhsscrtcyjrcxegyiaa`, Europe), таблиці `weights`, `day_log`, `reminders` |

## Секрети: тільки ключі, без значень

- Змінні на Render: `NUTRITION_BOT_TOKEN`, `GITHUB_TOKEN`, `SUPABASE_KEY` (це legacy **service_role**, бо `anon` дає 401 «permission denied»), `SUPABASE_URL`, `DATA_REPO`, `GITHUB_REPO`, `OWNER_ID`, `MINI_APP_URL`, `BOT_USERNAME`.
- Значення секретів вводить у Render/Supabase **тільки користувач сам**. У чат їх не вставляти й не друкувати.
- Для пушу локально: `set -a; . bot/.env; set +a` (там `GITHUB_TOKEN`, `GITHUB_REPO`). Токен не виводити. `.env` не комітити.

## Як викладати зміни

Git локально не налаштований. Коміт іде через GitHub API скриптом (його треба створити заново в scratchpad, якщо немає):

```bash
cd /Users/tiberiy/Downloads/sculptnutrition/beta
set -a; . ../bot/.env; set +a
python3 <scratchpad>/ghcommit.py "$GITHUB_REPO" "Бета: …

Co-Authored-By: …" index.html=beta/index.html knowledge.js=beta/knowledge.js bot/nutrition_bot.py=beta/bot/nutrition_bot.py
```

`ghcommit.py owner/repo "msg" local=remote ...`: читає `GITHUB_TOKEN` з env, робить один коміт у `main` через Git Data API (blobs → tree → commit → ref), друкує `OK <n> files <sha> main`.

Після пушу:
- Pages оновлюється за ~1 хв. Перевірка: `curl -s "https://tiberiydoit.github.io/sculptnutrition/beta/?v=$RANDOM" | grep -c '<нова функція>'`.
- Render передеплоїться сам, якщо змінювались файли в `beta/bot/`.
- Telegram кешує сторінку. Користувачу треба надіслати `/start` і відкрити план **новою** кнопкою.

## Як тестувати локально

Через `<base href=".../sculptnutrition/">` у `beta/index.html` сторінку не можна відкрити напряму. Робимо тестову копію:
1. Згенерувати JSON плану тестового клієнта: імпортувати `nutrition_bot` з `beta/bot` з `DATA_REPO=tiberiydoit/sculptnutrition-data-beta`, взяти `_public_plan(client)` + `_public_library()` і підкласти фейковий `track` (ваги, кілька днів).
2. У копії `index.html` замінити `telegram-web-app.js` на заглушку `window.Telegram.WebApp` і `fetch`-мок (`/api/plan` → цей JSON). Скрипт `beta/knowledge.js?v=1` вставити інлайном.
3. Роздати: `python3 -m http.server 18799`, відкрити у вбудованому браузері в режимі mobile (375×812). Перевіряти **uk і ru**. У тестовій сторінці підмінити `matchMedia('(prefers-reduced-motion)')` на false, бо інакше анімації вимкнені.

## Що зараз у беті (з 2026-12-16)

16.12 бету **повернули один в один до основного** (основний коміт `749b051`: скляне нижнє меню, свайп по вкладках). Відмінності від основного лише три:
- `<base href="https://tiberiydoit.github.io/sculptnutrition/">`, щоб із `beta/` працювали фото з кореня;
- заголовок `План харчування · BETA`;
- `DEFAULT_API = https://sculptnutrition-beta.onrender.com`.

`beta/bot/nutrition_bot.py` = `bot/nutrition_bot.py` без змін. `beta/knowledge.js` зараз не підключений (лишився на майбутнє).

Попередні бета-функції 11.12 (заставка-капсула, 🆘 тривожна кнопка, система з 5 правил, питання-чат, покупки по днях, шторки стосом, порції ½/×1,5, `skip`) **відкочено**. Їх код є в коміті `a8c8425` (`beta/index.html`, `beta/knowledge.js`, `beta/bot/nutrition_bot.py`), якщо щось знадобиться повернути.

### Профіль (бета, 16.12)

Вкладка «Прогрес» у нижньому меню стала **«Профіль»**. Вгорі аватар, ім'я, ціль і три цифри: вага, талія, серія днів. Далі перемикач:
- **Прогрес:** колишня вкладка (календар, вага, тижні).
- **Заміри:** покроковий замір 9 точок (підготовка-чекліст → точки зі схемою тіла → підсумок: вечір напередодні, день циклу, коментар), таблиця «зараз / від минулого / від старту» (зелений — у бік цілі), графік по кожній точці, історія, «Як підготуватися», «8 помилок».
- **Фото:** фото прогресу спереду / збоку / ззаду на цей тиждень, «Було / стало» по ракурсу, історія, правила зйомки.

Сервер (`beta/bot`):
- заміри лежать у `day_log.picks.mz`, фото прогресу — у `day_log.picks.bp` (`pf`/`ps`/`pb` → file_id). Нових таблиць і SQL не треба;
- `track.body` — дні із замірами/фото за 2 роки;
- нові операції `/api/track`: `measure` і `unbody`; `/api/photo` приймає `k: pf|ps|pb`;
- тренеру в Telegram приходить повідомлення із замірами й різницею з минулими; фото прогресу йдуть у фото-канал тренера (як фото тарілок);
- нагадування: заміри раз на 2 тижні + фото щотижня, у вибраний день (за замовчуванням неділя) о часі зважування. Налаштування — в `client.prog_rem` у репозиторії даних. Кнопка в повідомленні відкриває `?open=profile` або `?open=photos`.

## Що ще в планах (фаза 2)

- подія заздалегідь (ресторан/свято) з «банком калорій» і нагадуванням;
- автоперерахунок порцій решти прийомів;
- правила «якщо… то…» в онбордингу;
- режими «Відпустка» / «Хвороба»;
- відповіді бота в чаті з урахуванням залишку дня.

## Правила роботи

- Пишемо українською; в UI завжди дві мови (uk/ru), не змішувати.
- Мінімалізм: не додавати нових екранів без потреби, вбудовувати в існуючі місця.
- Дані клієнтів приватні; у бету — лише анонімні тестові клієнти.
- Після змін: перевірити локально обома мовами → задеплоїти → перевірити Pages/Render → попросити користувача перевірити в `@sculptnutritionbot`.
