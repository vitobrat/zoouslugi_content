# Источники Humanizer-RU

Рабочий ID — `zu-humanizer-ru`. Русская адаптация выбранных операций двух
разных репозиториев, а не установка одного из них. Проверено 22.11.2026.
Сравнительный генерационный тест по поручению не выполнялся.

## Закреплённые upstream и чтение

| Источник | Commit и прочитанный материал | Лицензия |
| --- | --- | --- |
| ilyautov/humanizer-ru | `20842fe5b219ad56f79e91aa68179cf7c3710f81`: [SKILL.md v3.32.0](https://github.com/ilyautov/humanizer-ru/blob/20842fe5b219ad56f79e91aa68179cf7c3710f81/skills/humanizer-ru/SKILL.md) целиком; [catalog.md](https://github.com/ilyautov/humanizer-ru/blob/20842fe5b219ad56f79e91aa68179cf7c3710f81/skills/humanizer-ru/references/catalog.md) строки 1–100, 140–169, 234–259, 309–344 | [MIT, Ilya Utov](https://github.com/ilyautov/humanizer-ru/blob/20842fe5b219ad56f79e91aa68179cf7c3710f81/LICENSE), прочитана полностью |
| smixs/humanizer-ru | `ff990df404f78fb1a43fc574a725490bd1be8070`: [SKILL.md](https://github.com/smixs/humanizer-ru/blob/ff990df404f78fb1a43fc574a725490bd1be8070/SKILL.md) целиком; [patterns.md](https://github.com/smixs/humanizer-ru/blob/ff990df404f78fb1a43fc574a725490bd1be8070/references/patterns.md) строки 1–185, 486–656 | [MIT, Serge Shima](https://github.com/smixs/humanizer-ru/blob/ff990df404f78fb1a43fc574a725490bd1be8070/LICENSE), прочитана полностью |

Деревья без обрезки, скачанные snapshots, URL и SHA-256:
`data/diagnostics/ideation-expansion-20261122/humanizers/ilyautov--humanizer-ru/`
и соседняя `smixs--humanizer-ru/`. README сохранены, но целиком не разбирались.
Скрипты, MCP, корпуса, eval и внешние исследования не запускались и не проверялись.
Просмотренные заголовки остальных пунктов не равны полному чтению справочников.

## Полезные операции и самостоятельная адаптация

- У ilyautov: сохранение утверждений вместе с модальностью, условиями и связями;
  точечная работа по найденному месту; швы после сокращений; осмысленность образа.
- У smixs: не заменять пустой штамп синонимом; сохранять функцию текста;
  русская сочетаемость и субъект деепричастия; не править хороший текст.
- Свои русские примеры показывают ограничения задачи, а не переводят примеры
  upstream или объявляют их фактами продукта.

## Что не переносится

У обоих источников есть жёсткие запреты, включая тире; здесь их нет.
Не импортированы сканер, баллы, detect-режим и суждение об авторстве.
Не принимается правило «связное резюме первых предложений = машинный текст»:
логичную карусель или инструкцию нельзя намеренно ломать ради «живости».
Нет обязательного третьего лица, «я», юмора, идиомы, ошибки или мнения.

Некоторые upstream-примеры небезопасны для смыслосохранной правки:
в patterns.md smixs №33 «предлагает» меняется на «требует», №35 добавляет
«на 30%», №38 вводит новых конкурентов и операторов. Такие преобразования
**не перенесены**: в локальном наборе конкретика берётся только из входа.
Рекламность и сильные слова не считаются дефектом сами по себе.
Каталог ilyautov различает наблюдения и корпусные замеры; эти замеры не
перепроверялись и не являются доказательством качества местного набора.

## License notices for the adapted upstream material

Both upstream repositories use the following MIT terms with their respective
copyright notices:

Copyright (c) 2026 Ilya Utov

Copyright (c) 2026 Serge Shima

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
