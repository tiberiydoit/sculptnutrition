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

### Кабінет клієнта (бета, 16.12, друга версія)

- **Палітра як на референсах тренера:** фон `#18181b`, картки `#232327`, іконки/активне `#2f2f35`, сірий текст `#8e8e93`. Діє на весь застосунок.
- **Кабінет** — крайня права вкладка меню. Аватар (фото з Telegram або літера), ім'я, ціль, дзвіночок нагадувань. Блок «Прогрес» — 4 квадратні плитки: Статистика (колишній «Прогрес»), Вага, Заміри, Фото. Нижче «Налаштування → Нагадування».
- Плитки відкривають **окремі сторінки** (виїжджають справа, кнопка «назад» і кнопка Telegram Back): `openStatsPage`, `openMeasPage`, `openPhotosPage`, `openNewMeasure`.
- **Заміри:** «Тіло / Список». Тіло — об'ємна фігура (SVG з градієнтами) з підписами зліва/справа і лініями до зон; торкнешся — графік, історія і підказка «Де / Як / Важливо». Список — групи Верх / Руки Л-П / Корпус / Ноги Л-П. Історія замірів за датами.
- **Новий замір (+):** Скасувати / Зберегти, дата (сьогодні, вчора, позавчора), тіло із зонами; зона відкриває шторку з лінійкою (тягнеш шкалу, ±1 / ±0,5, тап по числу — ввести вручну) і підказкою, як міряти. ✓ записує і відкриває наступну порожню зону; на тілі світиться «стрічка» навколо зони.
- 14 зон: `neck, shoulders, chest, bicep_r/l, forearm_r/l, waist, belly, hips, thigh_r/l, calf_r/l`. Старі `bicep/thigh/calf` показуються як праві.
- Сервер: як у першій версії (`day_log.picks.mz` / `bp`, `track.body`, `measure` / `unbody`, повідомлення тренеру, нагадування раз на 2 тижні / щотижня).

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
