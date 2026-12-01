# Фирменное движение

Здесь лежат готовые функции GSAP для локального HyperFrames. Выбирайте их по замыслу сцены из `manifest.json`; ориентиры по монтажу и стилю — `brand_assets/editing-taste.md` и `brand_assets/frame.md`. Для использования скопируйте нужные скрипты, `scene.js`, GSAP и бренд-ресурсы в исходник текущего запроса. Примеры HTML — в `examples/`.

Экспорт видео из подготовленного `source/index.html`:

```bash
python -m pi_runtime.video "$PI_WORK_DIR/source" "$PI_WORK_DIR/output/Ролик.mp4"
```
