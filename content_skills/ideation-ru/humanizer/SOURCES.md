# Источник и границы Humanizer

Проверено чтением 22.11.2026, без установки, исполнения upstream или модельного
сравнения. Рабочий ID — `zu-humanizer`. Это русская адаптация выбранных операций,
не неизменённый upstream и не AI detector.

## Закреплённый источник

- Репозиторий: `blader/humanizer`.
- Commit: `a32f24407364c74c812b43c15926d638bee1e072`.
- [SKILL.md, версия в файле 4.0.0](https://github.com/blader/humanizer/blob/a32f24407364c74c812b43c15926d638bee1e072/SKILL.md).
- [MIT LICENSE](https://github.com/blader/humanizer/blob/a32f24407364c74c812b43c15926d638bee1e072/LICENSE).
- Прочитаны полностью SKILL.md и LICENSE. README сохранён, но не использован
  как методическое основание. Исследования и Wikipedia, упомянутые upstream,
  отдельно не проверялись, их тексты и статистика сюда не перенесены.
- Приватный snapshot, полное дерево и SHA-256 каждого скачанного файла:
  `data/diagnostics/ideation-expansion-20261122/humanizers/blader--humanizer/`.

## Что перенесено

Сохранение утверждений и голоса; риторическое объявление вместо сообщения;
пустой контраст; повторная мораль; принудительная тройка синонимов; раздутый образ;
обвязка чат-ответа в публикации; возможность оставить работающий текст.
Примеры написаны самостоятельно на русском с явными исходными условиями.

## Что изменено или исключено

- Не переносим запрет тире, английские слова-маркеры, правила дефисов и кавычек.
- У upstream есть отдельное снятие рекламного языка. Здесь реклама остаётся
  рекламой: сохраняются сильная выгода, предложение, CTA и аргументы.
- Не добавляем реакции «от лица автора»: биография, эмоция и опыт не возникают
  из требования звучать человечнее.
- Не выводим первый черновик и второй черновик по умолчанию; один текст
  редактируется в существующем процессе без новых стадий.
- Не трактуем стилевую находку как доказательство происхождения текста.
  Эффективность этой локальной адаптации пока не измерена и человеком не принята.

## License notice for the adapted upstream material

MIT License

Copyright (c) 2025 Siqi Chen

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
