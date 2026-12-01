# Источники визуальной карусели и русская адаптация

22.11.2026. Основа изменений — конкретная обратная связь владельца после
пилота, а не обещанная эффективность чужой методики.
Взяты отдельные операции из открытых инструкций; плагины не установлены.
Книги, на которые ссылаются upstream-skills, целиком не заявлены прочитанными.

## Что изучено и перенесено

### 1. Wondel.ai — jobs-to-be-done

Commit `c37678106e63ef1c5472d848fb3d8b8c5b33fafe`.
Прочитаны [SKILL.md](https://github.com/wondelai/skills/blob/c37678106e63ef1c5472d848fb3d8b8c5b33fafe/jobs-to-be-done/SKILL.md)
и [innovation-process.md](https://github.com/wondelai/skills/blob/c37678106e63ef1c5472d848fb3d8b8c5b33fafe/jobs-to-be-done/references/innovation-process.md).

Берём: конкретные обстоятельства, желаемое изменение и препятствие;
проверку, существует ли задача без названия нашего продукта.
Перенос — в source-research и начало visual-carousel.

Русская адаптация: внутренний вопрос «что человек пытается сделать и где
застревает?» вместо публичного «нанимает продукт на работу».
Пример: комод помещается у стены, но ящик упирается в стол;
проверка открытого положения на чертеже объясняет пользу услуги мастерской.
Это заданное учебное условие, не придуманное интервью.

Исключены: оценка 10/10, обязательное заполнение всех эмоциональных/социальных
мотивов и четырёх сил, квота интервью для каждого поста, готовые обещания
гарантий/экономии, прямое копирование клиентских цитат без разрешения.
Не переносим категорические тезисы об аудиториях и причинах оттока.
Трудность и способность продукта помочь требуют разных оснований.

### 2. BlackTwist — carousel-writer-sms

Commit `4f85b07069983b3b0b9bbe6519fed7017edcce81`.
Прочитан целиком [SKILL.md](https://github.com/blacktwist/social-media-skills/blob/4f85b07069983b3b0b9bbe6519fed7017edcce81/skills/carousel-writer-sms/SKILL.md),
включая примеры и раздел Carousel Caption vs. Slide Copy.

Берём: разные задачи надписей и подписи, содержательный заголовок,
проверку самостоятельной пользы кадра. Адаптируем шире оригинала:
карусель проектируется совместно с изображением, а не только как текст.
Подробности разрешены в подписи, но основной аргумент завершён на карточках.

Русская адаптация: короткая мысль + нужная предметная подпись вместо
английского «8 слов в заголовке / 30 в body». Местный ориентир 10–25 слов
учитывает **весь** видимый текст и проверяется по реальному кадру с кириллицей.
Это не доказанная норма и не валидатор качества.

Исключены: обязательные cover/context/body/CTA-шаблоны и 8–10 слайдов,
интрига на каждом кадре, FOMO, «сохрани и перешли» в каждом материале,
неподтверждённые проценты охватов, универсальные ограничения платформ,
BlackTwist MCP, календарь, публикация, обязательный файл контекста upstream.
Отдельный caption-writer целиком в пакет не импортируется.

### 3. Wondel.ai — refactoring-ui

Тот же commit Wondel.ai.
Исследователем прочитаны [SKILL.md](https://github.com/wondelai/skills/blob/c37678106e63ef1c5472d848fb3d8b8c5b33fafe/refactoring-ui/SKILL.md)
и [data-visualization.md](https://github.com/wondelai/skills/blob/c37678106e63ef1c5472d848fb3d8b8c5b33fafe/refactoring-ui/references/data-visualization.md).

Берём: главный акцент, группировку связанных элементов и самый простой
понятный способ сравнения. Русская адаптация сохраняет читабельность кириллицы
и настоящие масштабы frame; второстепенное не становится мелким/нечитаемым.
Числа Tailwind, новая палитра и self-score не переносятся.
Это открытый skill по мотивам книги, не импорт книги.

### 4. Jim Liu — baoyu-xhs-images

Commit `bf1ff076e25f8da4a339eb1c8cf03361fea5ea4c`.
Исследователем прочитаны [SKILL.md](https://github.com/JimLiu/baoyu-skills/blob/bf1ff076e25f8da4a339eb1c8cf03361fea5ea4c/skills/baoyu-xhs-images/SKILL.md)
и references `workflows/analysis-framework.md`, `workflows/outline-template.md`,
`elements/canvas.md`.

Берём только соответствие «мысль → способ показать» и проверку движения серии.
Русская адаптация: один предмет/сценарий раскрывается в разных состояниях,
подпись стоит рядом с тем, что поясняет. Не калька текста Xiaohongshu.
Исключены raster-only, обязательная генерация картинок, стили/layout presets,
рейтинги hooks, FOMO и обещания алгоритмического продвижения.

Исследовательский разбор последних двух источников и отклонённого
`visual-storytelling-design` — [research-visual](../research-visual-20261122.md).
У отклонённого источника нет ясной лицензии переноса; его инструкции не включены.

## Происхождение местных решений

Разделение short copy/visual/caption, совместное авторство и фактический PNG-review
уже согласуются с каноном студии. Пользователь 22.11 потребовал короткую,
красивую, связанную карусель с реальной проблемой и продающим решением.
Он отметил улучшение языка, отверг сценку про собак и перегруз рекламного текста.
Это не одобрение новых примеров или качества новой версии навыков.

Учебные комод/этикетки написаны самостоятельно. Результаты прежнего пилота
сохранены отдельно и не переписаны. Версия 2 ещё не испытана генерацией/PNG.
Snapshots: `data/diagnostics/ideation-visual-research-20261122/`;
точные URL и SHA-256 — `main-sources/manifest.json` и
`visual-subagent-snapshot-manifest.json`.

## Лицензионные уведомления

Все три репозитория, из которых адаптированы операции, используют MIT.
Полные тексты оригинальных LICENSE сохранены со snapshots.
Общие условия ниже распространяются на соответствующие заимствования
с сохранением каждого уведомления:

**wondelai/skills:** Copyright (c) 2025 Wondel.ai sp. z o.o.

**blacktwist/social-media-skills:** Copyright (c) 2026 Social Media Skills Contributors

**JimLiu/baoyu-skills:** Copyright (c) 2026 Jim Liu

MIT License

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
