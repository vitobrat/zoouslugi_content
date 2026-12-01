# Источники и русская адаптация

Дата чтения: 22.11.2026. Это новый локальный набор, не установка upstream
skills и не подтверждённое улучшение генерации. Прочитаны полные файлы,
перечисленные ниже; книги и исследования, на которые они ссылаются,
независимо не проверялись.

## Зафиксированные срезы

### Artem Novitckii — content-skills / storytelling

Commit: `1c6e909c975b15d80f6ffcb0e2b60904b7da6656`
(GitHub API, HEAD master при чтении; commit от 20.06.2026).

- [storytelling/SKILL.md](https://github.com/artemnovitckii/content-skills/blob/1c6e909c975b15d80f6ffcb0e2b60904b7da6656/storytelling/SKILL.md)
- [LICENSE](https://github.com/artemnovitckii/content-skills/blob/1c6e909c975b15d80f6ffcb0e2b60904b7da6656/LICENSE)

MIT, Copyright (c) 2026 Artem Novitckii. Полный текст лицензии сохранён
рядом с точным snapshot файла.

### Wondel.ai — skills / made-to-stick

Commit: `c37678106e63ef1c5472d848fb3d8b8c5b33fafe`
(GitHub API, HEAD main при чтении; commit от 21.11.2026).

Реально прочитаны:

- [SKILL.md](https://github.com/wondelai/skills/blob/c37678106e63ef1c5472d848fb3d8b8c5b33fafe/made-to-stick/SKILL.md)
- [references/concrete.md](https://github.com/wondelai/skills/blob/c37678106e63ef1c5472d848fb3d8b8c5b33fafe/made-to-stick/references/concrete.md)
- [references/emotional.md](https://github.com/wondelai/skills/blob/c37678106e63ef1c5472d848fb3d8b8c5b33fafe/made-to-stick/references/emotional.md)
- [references/stories.md](https://github.com/wondelai/skills/blob/c37678106e63ef1c5472d848fb3d8b8c5b33fafe/made-to-stick/references/stories.md)
- [references/unexpected.md](https://github.com/wondelai/skills/blob/c37678106e63ef1c5472d848fb3d8b8c5b33fafe/made-to-stick/references/unexpected.md)
- [LICENSE](https://github.com/wondelai/skills/blob/c37678106e63ef1c5472d848fb3d8b8c5b33fafe/LICENSE)

MIT, Copyright (c) 2025 Wondel.ai sp. z o.o. Полный текст лицензии сохранён.
Это лицензия репозитория, не разрешение копировать книгу Chip Heath и Dan
Heath *Made to Stick*, сторонние цитаты, чужие кампании или визуальные материалы.
Сюжеты, численные примеры и заявления о когнитивных исследованиях из upstream
не используются как наши продуктовые факты или независимо установленные законы.

Двух источников достаточно для этой ветки; альтернативы не добавлялись.
Их методы прочитаны как инструменты работы автора, а не как доказательство
эффективности или обещание удержания внимания.

## Где лежат оригиналы

От корня проекта:

`data/diagnostics/ideation-rebuild-20261122/lively-russian/upstream/`

- `content-skills/` — `LICENSE` и `storytelling/SKILL.md`;
- `wondelai-skills/` — `LICENSE`, `made-to-stick/SKILL.md`
  и четыре перечисленных reference-файла.

Это frozen исходники для аудита, не runtime-пакет. Не загружать их целиком
на каждый вызов и не исполнять ссылки upstream на другие skills.

## Что оставлено, изменено и отвергнуто

| Прочитанный метод | Решение | Русское применение и причина |
| --- | --- | --- |
| Story Lens: искать необычную оптику | Оставлен поиск до письма; провокация необязательна | «Список дел» → «видно ли из строки, с чего начать». Получаем предмет разбора, а не просто новое прилагательное |
| Invert villain / failure as asset | Адаптировано до проверки предположения | Вместо обязательного «врага» — «мы сортируем бумаги для полки или для поиска?». Бытовой текст не нуждается в обвиняемом и вымышленном провале |
| BUT/THEREFORE между каждым эпизодом, запрет AND THEN | Отвергнута буквальная механика; оставлена проверка связи | «Крышку закроет следующая коробка — подпиши и сбоку». Русский допускает бессоюзную связь, «поэтому», «если», «зато». В инструкции «затем» не дефект |
| First/last before middle, last dab, loop | Оставлены рабочие опоры; убраны обязательные слоган и петля | Начало инструкции задаёт действие, конец — «читается ли подпись в стопке». Полезное завершение важнее эффектного афоризма |
| Rhythm: one sentence per line / jagged edge | Только вспомогательный черновой приём | Проверяем произносимость и работу фраз. Не создаём английскую рубленую cadence и не считаем длины доказательством живости |
| One close friend | Сужено до одного уважительного собеседника в ситуации | «Посмотри, пожалуйста, вступление» вместо фамильярного «ну что, дружище». Прямое обращение не требует «ты» в каждом предложении |
| Viral-hooks, ориентир ~2 words/sec | Не перенесены зависимость и норматив | Самостоятельное содержательное начало; русская длительность определяется реальной озвучкой, не английским числом слов |
| Concrete: camera test, ladder, show me | Оставлены упражнения с ограничением | «Понятная маркировка» → «можно отнести коробку на место, не открывая». Абстрактное определение не обязано целиком помещаться в кадр |
| Точные некруглые числа убедительнее, никогда не округлять результаты | Отвергнуто как рецепт правдоподобия | «Видно, куда отнести коробку» не требует выдуманных «47 секунд». Число, точность и округление определяет источник |
| Перевести любой feature в измеримый outcome | Адаптировано до ближайшего наблюдаемого действия | «Ссылка в приглашении» → «не нужно искать документ в переписке». Не выводим из этого счастливую семью, карьерный рост или гарантированную экономию |
| Unexpected: expectation → violation → resolution | Оставлено как один путь, не стандарт каждого текста | «Глубокая полка вмещает больше; что будет у дальней стенки?» — уточнение условия, а не «всё, что ты знал, неверно» |
| Curiosity gaps | Только заслуженный вопрос с ответом | Не задерживаем нужную инструкцию; не выдаём догадку о читателе за факт. Объяснение может сразу сообщить ответ |
| Emotional: single person, why care | Адаптировано до значения задачи для человека | Показать, какой ответ нужен коллеге. Не придумывать ему тревогу, семью и реплики ради узнавания |
| Люди действуют на эмоциях, а не фактах; identity/Maslow; 3–5 triggers | Не перенесены универсальные утверждения, квоты и давление | Не «настоящие заботливые владельцы поступают так», а ясная задача и критерий. Разумное объяснение без эмоционального нажима полноценно |
| Stories: challenge / connection / creativity | Условный выбор по реальной фактуре | Нужен ли рассказ о выборе или достаточно разбора? Нет обязательной борьбы, знакомства с героем и победы |
| Story collection, source + permission | Оставлена проверяемая опора, не новая инфраструктура | Для первого лица нужны переданные заметки и разрешённый рассказчик. Нет доступа к интервью — нет выдуманного интервью |
| Named character + number + quote в каждой истории | Отвергнута обязательность | Рассказ может закончиться решением без измеренного результата; неназванный учебный разбор не притворяется отзывом |
| SUCCESs и scoring 10/10 | Набор приёмов вместо чек-листа оценок | Для сообщения достаточно точной просьбы; для сравнения — общего критерия. Не требуем шесть качеств одновременно |

## Что именно сделано по-русски

- Различены вопрос, действие и состояние готовности: «уточни, как записаться»
  не заменяется на «уже записан». Русская гладкость не оправдывает смену смысла.
- Связность строится отношениями между мыслями, не повторением переводных
  BUT/THEREFORE. Сохранены условие, уточнение, пример и обычная последовательность.
- «Разговорность» не равна калькам англоязычного sales copy, многократному «ты»,
  сленгу, коротким обрывкам и финальной громкой фразе.
- Проверяется порядок известного и нового, понятность действующего лица,
  естественное ударение и произносимость. Нет запретов на русскую пунктуацию
  или части речи. Отсутствие конечной точки у одиночной экранной подписи
  не переносится на абзацы: границы предложений нельзя стирать или склеивать.
- Даны разные формы: объяснение, инструкция, сравнение, рабочая просьба,
  описание идеи, тёплое приглашение, рассказ и адресная строка.
  Не всякая полезность — продажа,
  не всякая живость — история.

Все русские примеры и разборы в этом каталоге оригинальные, написаны при
адаптации. Они не являются переводами историй о Sarah, Maria, Priya,
кампании Texas, ролика о pottery studio или других upstream-кейсов.
Упражнения «переставь центр внимания», «деталь с последствием», «долг первой
строки», «карта переходов» — локальная переработка прочитанных методов,
а не заявление о новом научно проверенном подходе.

## Лицензионные уведомления

Адаптация использует методы и элементы инструкций двух MIT-источников.
Уведомления и условия сохранены полностью:

**content-skills**

MIT License

Copyright (c) 2026 Artem Novitckii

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

**wondelai/skills**

MIT License

Copyright (c) 2025 Wondel.ai sp. z o.o.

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

## Границы результата

Созданы инструкции и учебные примеры. Runtime, manifest, общие документы,
пользовательские правила и прежние outputs не изменены. Inference, установки,
плагины, новые зависимости, тесты, сборки и форматтеры не запускались.
Никакая самостоятельная оценка набора не означает, что владелец принял
язык или что качество/скорость production уже доказаны.
